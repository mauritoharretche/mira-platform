"""Fictional provider preparation/claim and authorized read facade.

The existing PaymentCommand remains the economic identity. Authorized GETs
share C's durable journal and negative quarantine, without positive funding
from legacy lookup. No transaction/Inventory gate spans provider I/O.
"""
from datetime import timedelta
from uuid import UUID, uuid4, uuid5

from django.db import connection, transaction, IntegrityError
from django.utils import timezone
from identity.application import require_capability
from identity.contracts import Capability, ActorContext
from identity.integrations import PaymentIntegration, require_payment_integration, GuestCheckoutAuthority, require_guest_checkout
from inventory.locking import inventory_transaction, lock_inventory
from orders import provider as order_provider
from orders.safety import isolated_orders
from orders.web_policy import ExternalPaymentTerms
from .application import _event, _receipt
from .contracts import PaymentConflictError, PaymentValidationError, canonical, fingerprint
from .models import (PaymentIntent, PaymentOperation, PaymentCommand, ProviderBinding,
                     ProviderAttempt, ProviderResource, ProviderObservation)
from .providers.contracts import CheckoutContext, CreateOutcome, LookupOutcome
from .providers.mercadopago import MercadoPagoOrders, checkout_body


def _authorize(principal):
    return require_capability(principal=principal, capability=Capability.PAY_PROVIDER)


def _checkout_actor(principal):
    if type(principal) is GuestCheckoutAuthority:
        return require_guest_checkout(principal=principal, order_id=principal.order_id)
    return require_capability(principal=principal, capability=Capability.PAY_PROVIDER)


def _typed(value):
    if not isinstance(value, UUID):
        raise PaymentValidationError("Persistent UUID required")
    return value


def _terms(binding):
    return ExternalPaymentTerms(binding.receiver, binding.application)


def _observed_money(binding):
    # A mutable latest-read projection cannot erase a possibly paid resource.
    # Include stale observations too: read ordering is not proof of no charge.
    from .models import ProviderFetch
    return (ProviderObservation.objects.filter(attempt__binding=binding,
        snapshot__observation__paid_ars__isnull=False).exclude(
        snapshot__observation__paid_ars="0.00").exists()
        or ProviderFetch.objects.filter(attempt__binding=binding,
            snapshot__observation__paid_ars__isnull=False).exclude(snapshot__observation__paid_ars="0.00").exists())


def _unresolved_resource_conflict(binding):
    # B has no authority to clear quarantined identity evidence through GET.
    from django.db.models import Q
    from .models import ProviderApplication
    from .provider_reconciliation import historical_capture_contradiction
    return (ProviderObservation.objects.filter(attempt__binding=binding,
        snapshot__resource_identity_conflict=True).exists()
        or historical_capture_contradiction(binding)
        or ProviderApplication.objects.filter(kind="EXCEPTION").exclude(reason="STALE_WORKER_EVIDENCE").filter(
            Q(intent=binding.intent)|Q(receipt__resource_id__in=ProviderResource.objects.filter(
                attempt__binding=binding,kind="ORDER").values("external_id"),
                receipt__provider=binding.provider,receipt__mode=binding.mode,
                receipt__receiver=binding.receiver,receipt__application=binding.application)).exists())


def _reconciliation_pending(binding):
    from .models import ProviderJob
    return ProviderJob.objects.filter(attempt__binding=binding,state__in=["CLAIMED","REVIEW"]).exists()


def _context(attempt):
    return CheckoutContext(_terms(attempt.binding), attempt.external_reference,
        str(attempt.idempotency_key), format(attempt.command.amount_ars, ".2f"),
        attempt.deadline, attempt.created_at)


def _integration(binding):
    return PaymentIntegration(binding.pk, binding.intent.order_id, binding.intent.actor_id,
        binding.provider, binding.mode, binding.receiver, binding.application)


@isolated_orders
@inventory_transaction
def prepare(*, principal, operation_id, order_id, terms):
    # Existing public staff contract must not accept a guest delegation.
    require_capability(principal=principal, capability=Capability.PAY_PROVIDER)
    return _prepare(principal=principal, operation_id=operation_id, order_id=order_id, terms=terms)


@isolated_orders
@inventory_transaction
def _prepare(*, principal, operation_id, order_id, terms, action="provider_prepare", expected_version=None):
    actor = _checkout_actor(principal)
    if action == "guest_checkout":
        require_guest_checkout(principal=principal, order_id=order_id)
    elif action != "provider_prepare" or type(principal) is GuestCheckoutAuthority:
        raise PaymentValidationError("Closed preparation action required")
    _typed(operation_id); _typed(order_id)
    if type(terms) is not ExternalPaymentTerms:
        raise PaymentValidationError("No default external configuration exists")
    request = {"order_id": str(order_id), "terms": terms.snapshot()}
    if action == "guest_checkout":
        request["expected_version"] = expected_version
    digest = fingerprint({"actor_id": actor.actor_id, "action": action, "payload": request})
    prior = PaymentOperation.objects.filter(pk=operation_id).first()
    if prior:
        if prior.actor_id != actor.actor_id or prior.action != action or prior.request_sha256 != digest:
            raise PaymentConflictError("Provider operation identity content differs")
        return _receipt(prior)
    existing = PaymentIntent.objects.filter(order_id=order_id).first()
    binding = ProviderBinding.objects.filter(intent=existing).first() if existing else None
    if existing and binding is None:
        raise PaymentConflictError("An existing simulator intent cannot become external")
    binding_id = binding.pk if binding else uuid4()
    scope = order_provider.scope_for_order(principal=principal, order_id=order_id, binding_id=binding_id, terms=terms)
    subject = order_provider.subject(principal=scope)
    if action == "guest_checkout" and (subject["version"] != expected_version or existing):
        raise PaymentConflictError("Guest checkout requires a fresh first attempt and current version")
    if not subject["eligible"] or (subject["deadline"] - timezone.now()).total_seconds() < 180:
        raise PaymentConflictError("Current original reservation with experimental margin required")
    if binding:
        if (binding.terms_sha256 != fingerprint(terms.snapshot())
                or existing.snapshot_sha256 != fingerprint(subject["snapshot"])
                or format(existing.amount_ars, ".2f") != subject["amount_ars"]):
            raise PaymentConflictError("Immutable provider binding differs")
        if (binding.attempts.exclude(knowledge="CLOSED_UNPAID").exists()
                or existing.commands.exclude(state="REJECTED").exists()
                or _observed_money(binding)
                or _unresolved_resource_conflict(binding)
                or _reconciliation_pending(binding)
                or existing.commands.count() >= 100):
            raise PaymentConflictError("Previous attempt is not demonstrably closed unpaid")
    else:
        intent = PaymentIntent.objects.create(order_id=order_id, actor_id=subject["owner_actor_id"],
            snapshot_sha256=fingerprint(subject["snapshot"]), amount_ars=subject["amount_ars"])
        binding = ProviderBinding.objects.create(id=binding_id, intent=intent,
            receiver=terms.receiver, application=terms.application, policy=terms.policy,
            terms_sha256=fingerprint(terms.snapshot()), external_reference=uuid4().hex)
        event = _event(actor, intent, "provider.bound", details={"binding_id": str(binding.pk),
            "initiator_actor_id": subject["owner_actor_id"], "profile": "FICTIONAL_REST_V1"})
        order_provider.attach_pending(principal=scope, intent_id=intent.pk, event_id=event.pk)
    command = PaymentCommand.objects.create(intent=binding.intent, provider="MERCADO_PAGO",
        kind="CHARGE", amount_ars=binding.intent.amount_ars, scenario="")
    reference, key = uuid5(binding.pk, str(command.pk)).hex, uuid4()
    context = CheckoutContext(terms, reference, str(key), subject["amount_ars"], subject["deadline"], timezone.now())
    body = checkout_body(context, subject["snapshot"]["lines"], now=timezone.now())
    import json
    attempt = ProviderAttempt.objects.create(command=command, binding=binding,
        external_reference=reference, idempotency_key=key, request_body=json.loads(body),
        request_sha256=fingerprint({"terms": terms.snapshot(), "key": str(key), "body": json.loads(body)}),
        deadline=subject["deadline"])
    _event(actor, binding.intent, "provider.prepared", command, {"binding_id": str(binding.pk),
        "request_sha256": attempt.request_sha256, "initiator_actor_id": binding.intent.actor_id})
    row = PaymentOperation.objects.create(operation_id=operation_id, actor_id=actor.actor_id,
        action=action, request_sha256=digest, request=request,
        result={"intent_id": str(binding.intent_id), "binding_id": str(binding.pk), "command_id": str(command.pk),
                "provenance": "FICTIONAL_REST_V1", "financial_outcome": "NOT_CONFIRMED"})
    return _receipt(row)


def _attempt(command_id, *, lock=False):
    query = ProviderAttempt.objects.select_related("command", "binding__intent")
    if lock:
        query = query.select_for_update(of=("self",))
    row = query.filter(pk=_typed(command_id)).first()
    if row is None:
        raise PaymentConflictError("Provider command not observed")
    if lock:
        # A joined command may have been read before waiting on the attempt lock.
        # Re-read/lock it after that wait, in the same attempt -> command order.
        row.command = PaymentCommand.objects.select_for_update().get(pk=row.pk)
    if row.command.provider != "MERCADO_PAGO" or row.binding.intent_id != row.command.intent_id:
        raise PaymentConflictError("Command binding differs")
    if row.request_sha256 != fingerprint({"terms": _terms(row.binding).snapshot(),
            "key": str(row.idempotency_key), "body": row.request_body}):
        raise PaymentConflictError("Immutable provider payload fingerprint differs")
    return row


def _before_io():
    if connection.in_atomic_block:
        raise PaymentConflictError("Provider I/O requires an outer committed boundary")


def _latest_send(attempt):
    duration = attempt.request_body["expiration_time"]
    seconds = int(duration.removeprefix("PT").removesuffix("S"))
    now = timezone.now()
    if (attempt.deadline - now).total_seconds() < 180 or now > attempt.deadline - timedelta(seconds=seconds):
        raise PaymentConflictError("Prepared TTL is no longer safe; do not modify payload or resend")


def _safe_prior_attempts(attempt):
    if (_observed_money(attempt.binding) or _unresolved_resource_conflict(attempt.binding)
            or _reconciliation_pending(attempt.binding)
            or attempt.binding.attempts.exclude(pk=attempt.pk).exclude(knowledge="CLOSED_UNPAID").exists()):
        raise PaymentConflictError("Previous economic evidence requires review before any provider send")


def _dispatch_subject(command_id):
    # Caller holds the existing Inventory-first gate before any row locks.
    # Inspect the original Orders-owned reservation; never allocate a replacement.
    attempt = _attempt(command_id)
    subject = order_provider.subject(principal=_integration(attempt.binding))
    if (not subject["eligible"] or subject["deadline"] != attempt.deadline
            or subject["amount_ars"] != format(attempt.binding.intent.amount_ars, ".2f")
            or fingerprint(subject["snapshot"]) != attempt.binding.intent.snapshot_sha256):
        raise PaymentConflictError("Original order or allocation is no longer eligible for dispatch")
    return attempt


@isolated_orders
def dispatch(*, principal, command_id, port):
    _before_io(); actor = _checkout_actor(principal)
    if type(port) is not MercadoPagoOrders:
        raise PaymentValidationError("Only the fake Checkout Pro adapter is enabled")
    with transaction.atomic():
        lock_inventory()
        actor = _checkout_actor(principal)  # Refresh authority after waiting on the gate.
        _dispatch_subject(command_id)
        attempt = _attempt(command_id, lock=True)
        if type(principal) is GuestCheckoutAuthority:
            actor = require_guest_checkout(principal=principal, order_id=attempt.binding.intent.order_id)
            if actor.actor_id != attempt.binding.intent.actor_id:
                raise PaymentConflictError("Guest command owner differs")
        if _context(attempt).terms != port.transport.terms:
            raise PaymentConflictError("Transport account differs from frozen binding")
        if attempt.command.state != "QUEUED" or attempt.knowledge != "PREPARED":
            raise PaymentConflictError("Dispatch is single-use; query the original identity")
        _safe_prior_attempts(attempt)
        _latest_send(attempt)
        attempt.command.state, attempt.command.claimed_at = "DISPATCHING", timezone.now()
        attempt.command.save(update_fields=["state", "claimed_at"])
        attempt.generation += 1
        attempt.save(update_fields=["generation"])
        generation = attempt.generation
        context, body = _context(attempt), canonical(attempt.request_body).encode()
        _event(actor, attempt.binding.intent, "dispatch.claimed", attempt.command,
               {"binding_id": str(attempt.binding_id), "profile": "FICTIONAL_REST_V1"})
    _latest_send(attempt)  # Account for delay after the durable claim, before send.
    with transaction.atomic():
        lock_inventory()
        _checkout_actor(principal)
        current = _dispatch_subject(command_id)
        if type(principal) is GuestCheckoutAuthority:
            actor = require_guest_checkout(principal=principal, order_id=current.binding.intent.order_id)
            if actor.actor_id != current.binding.intent.actor_id:
                raise PaymentConflictError("Guest command owner differs")
        _latest_send(current)
        _safe_prior_attempts(current)
    # No local transaction/lock spans I/O. Cancellation after this final commit
    # can still race the future remote action; C/E must resolve that boundary.
    result = port.create(context, body)
    _record(command_id, generation, result.outcome.value, result.observation, result.reason)
    return result


@isolated_orders
def lookup(*, principal, command_id, port):
    # Every authorized GET shares C's durable journal and negative authority.
    # Legacy lookup remains observation-only; it cannot create capture proof.
    from .provider_reconciliation import authorized_lookup
    return authorized_lookup(principal=principal,command_id=command_id,port=port)


def _record(command_id, generation, outcome, observation, reason):
    with transaction.atomic():
        attempt = _attempt(command_id, lock=True)
        scope = _integration(attempt.binding)
        actor = require_payment_integration(principal=scope, binding_id=scope.binding_id,
            order_id=scope.order_id, owner_actor_id=scope.owner_actor_id, provider=scope.provider,
            mode=scope.mode, receiver=scope.receiver, application=scope.application)
        prior = ProviderObservation.objects.filter(attempt=attempt, generation=generation).first()
        snapshot = {"outcome": outcome, "reason": reason, "observation": observation}
        if prior:
            # Conflict annotation is a processing result, not changed input.
            if prior.result != outcome or {key: prior.snapshot.get(key) for key in snapshot} != snapshot:
                raise PaymentConflictError("Observation identity already has different content")
            return
        stale = generation != attempt.generation or generation <= attempt.applied_generation
        state = attempt.knowledge
        resources = ([] if observation is None else [("ORDER", observation["resource_id"])]
                     + [("PAYMENT", p["id"]) for p in observation["payments"]])
        if stale and observation is not None:
            # Do not bind resources from an obsolete read, but retain any known
            # conflicting ownership as quarantined evidence, even with zero paid.
            if any(ProviderResource.objects.filter(provider=attempt.binding.provider,
                    mode=attempt.binding.mode, receiver=attempt.binding.receiver,
                    kind=kind, external_id=external_id).exclude(attempt=attempt).exists()
                    for kind, external_id in resources):
                snapshot["resource_identity_conflict"] = True
        if not stale and observation is not None:
            try:
                with transaction.atomic():
                    for kind, external_id in resources:
                        row, _ = ProviderResource.objects.get_or_create(provider=attempt.binding.provider,
                            mode=attempt.binding.mode, receiver=attempt.binding.receiver, kind=kind, external_id=external_id,
                            defaults={"attempt": attempt})
                        if row.attempt_id != attempt.pk:
                            raise PaymentConflictError("Resource is associated with another economic attempt")
            except (IntegrityError, PaymentConflictError):
                # Keep the sanitized economic input intact. The conflicting
                # resource remains with its original owner, never rebound here.
                snapshot["resource_identity_conflict"] = True
                state = "REVIEW"
            else:
                proposed = observation["knowledge"]
                payment_seen = observation["paid_ars"] != "0.00" or _observed_money(attempt.binding)
                if _unresolved_resource_conflict(attempt.binding):
                    state = "REVIEW"
                elif state == "REVIEW" and payment_seen:
                    # GET cannot erase a contradictory positive-paid history.
                    state = "REVIEW"
                elif proposed == "CLOSED_UNPAID" and payment_seen:
                    state = "REVIEW"
                elif state == "CAPTURE_OBSERVED" and proposed != state:
                    state = "REVIEW" if proposed == "CLOSED_UNPAID" else state
                elif state == "CLOSED_UNPAID" and proposed != state:
                    state = "REVIEW"
                else:
                    state = proposed
        elif not stale and state not in {"CAPTURE_OBSERVED", "CLOSED_UNPAID", "REVIEW"}:
            state = "UNKNOWN"
        ProviderObservation.objects.create(attempt=attempt, generation=generation,
            result=outcome, snapshot=snapshot, applied_to_knowledge=not stale)
        if not stale:
            attempt.knowledge, attempt.applied_generation = state, generation
            attempt.save(update_fields=["knowledge", "applied_generation"])
            command = PaymentCommand.objects.select_for_update().get(pk=attempt.pk)
            if command.state not in {"REJECTED", "CAPTURED"}:
                command.state = "REJECTED" if state == "CLOSED_UNPAID" else "UNKNOWN" if state in {"UNKNOWN", "REVIEW"} else "PENDING"
                command.revision = max(command.revision + 1, generation)
                command.save(update_fields=["state", "revision"])
        _event(actor, attempt.binding.intent, "provider.observed" if outcome in {o.value for o in LookupOutcome}
            else "provider.result", attempt.command, {"binding_id": str(attempt.binding_id),
            "generation": str(generation), "stale": stale, "knowledge": state,
            "initiator_actor_id": attempt.binding.intent.actor_id,
            "reason": "RESOURCE_IDENTITY_CONFLICT" if snapshot.get("resource_identity_conflict")
                else "UNRESOLVED_RESOURCE_IDENTITY_CONFLICT" if _unresolved_resource_conflict(attempt.binding)
                else snapshot["reason"]})
