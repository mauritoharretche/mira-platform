"""Exact isolated payment commands and durable acceptance receipts.

Inventory gate -> Orders subject -> Payment rows. The simulated external effect
and evidence publication are separate committed phases. Neither asks for an
Orders lock while retaining a Payments-only transaction. No financial POST retry.
"""
from datetime import timedelta
from decimal import Decimal
from uuid import UUID, uuid4, uuid5

from django.db import transaction
from django.utils import timezone
from audit import application as audit
from identity.application import require_capability
from identity.contracts import Capability
from inventory.locking import inventory_transaction
from orders import payments as orders
from orders.safety import isolated_orders
from . import simulator
from .contracts import (PaymentConflictError, PaymentNotFoundError, PaymentValidationError,
                        cents, fingerprint, identifier, money, payload, version)
from .models import (PaymentIntent, PaymentCommand, PaymentOperation, PaymentEvent,
                     InboxEvidence, Reconciliation)

CAPABILITIES = {"intent": Capability.PAY_MANAGE, "attempt": Capability.PAY_MANAGE,
    "refund": Capability.PAY_REFUND, "dispatch": Capability.PAY_SIMULATE,
    "recover": Capability.PAY_SIMULATE, "notify": Capability.PAY_SIMULATE,
    "advance": Capability.PAY_SIMULATE, "reconcile": Capability.PAY_RECONCILE}
EXTERNAL_PHASE = frozenset(("dispatch", "recover", "notify", "advance", "reconcile"))


def _event(actor, intent, action, command=None, details=None):
    event = PaymentEvent.objects.create(intent=intent, actor_id=actor.actor_id, action=action,
        command_id=command.pk if command else None, details=details or {})
    audit.record_payment_event(actor=actor, event_id=event.pk, intent_id=intent.pk, action=action)
    return event


def _owned(actor, intent_id):
    intent = PaymentIntent.objects.filter(pk=intent_id, actor_id=actor.actor_id).first()
    if intent is None:
        raise PaymentNotFoundError("Payment intent not observed or not owned")
    if hasattr(intent, "provider_binding"):
        raise PaymentConflictError("External intents cannot use simulator commands")
    return intent


def _subject(principal, intent, capability):
    subject = orders.subject(principal=principal, order_id=intent.order_id, capability=capability)
    if (subject["amount_ars"] != cents(intent.amount_ars) or subject["currency"] != intent.currency
            or fingerprint(subject["snapshot"]) != intent.snapshot_sha256):
        raise PaymentConflictError("Immutable commercial binding differs")
    return subject


def _command(actor, command_id):
    command = PaymentCommand.objects.select_related("intent").filter(pk=command_id, intent__actor_id=actor.actor_id).first()
    if command is None:
        raise PaymentNotFoundError("Payment command not observed or not owned")
    if command.provider != "SIMULATOR":
        raise PaymentConflictError("External commands cannot use simulator dispatch")
    return command


def _totals(intent):
    rows = list(intent.commands.all())
    captured = sum((r.amount_ars for r in rows if r.kind == "CHARGE" and r.state == "CAPTURED"), Decimal(0))
    refunded = sum((r.amount_ars for r in rows if r.kind == "REFUND" and r.state == "REFUNDED"), Decimal(0))
    held = sum((r.amount_ars for r in rows if r.kind == "REFUND" and r.state not in {"REJECTED", "REFUNDED"}), Decimal(0))
    if not Decimal(0) <= refunded + held <= captured <= intent.amount_ars:
        raise PaymentConflictError("Payment conservation invariant violated")
    return captured, refunded, held


def _funding(principal, intent, subject, actor, event_id, capability):
    captured, refunded, held = _totals(intent)
    net = captured - refunded - held
    # A funded order could only reach FULFILLED after require_coverage passed.
    # Later duplicate evidence must not relabel that prior capture as late.
    covered = subject["eligible"] or subject["state"] == "FULFILLED"
    state = "PENDING" if captured == 0 else "BLOCKED" if net != intent.amount_ars else "COVERED" if covered else "EXCEPTION"
    orders.update_funding(principal=principal, order_id=intent.order_id, intent_id=intent.pk,
        state=state, secured_ars=net, event_id=event_id, capability=capability)


def _snapshot(intent, subject):
    captured, refunded, held = _totals(intent)
    return {"id": str(intent.pk), "order_id": str(intent.order_id), "actor_id": intent.actor_id,
        "amount_ars": cents(intent.amount_ars), "currency": "ARS", "provenance": "SIMULATOR",
        "captured_ars": cents(captured), "refunded_ars": cents(refunded), "refund_held_ars": cents(held),
        "funding": subject["funding"], "order_eligible": subject["eligible"], "order_version": subject["version"],
        "commands": [{"id": str(c.pk), "kind": c.kind, "amount_ars": cents(c.amount_ars), "state": c.state,
            "revision": str(c.revision), "scenario": c.scenario} for c in intent.commands.order_by("created_at", "id")[:100]],
        "history": [{"id": str(e.pk), "actor_id": e.actor_id, "action": e.action,
            "occurred_at": e.occurred_at.isoformat(), "details": e.details} for e in intent.events.order_by("-occurred_at", "-id")[:50]],
        "reconciliations": [{"id": str(r.pk), "snapshot": r.snapshot, "sha256": r.snapshot_sha256}
            for r in intent.reconciliations.order_by("-created_at", "-id")[:10]],
        "notice": "Simulación aislada. Solicitud aceptada no significa cobro. No se movió dinero ni caja POS."}


def _receipt(operation):
    return {"operation_id": str(operation.pk), "actor_id": operation.actor_id, "action": operation.action,
        "request_sha256": operation.request_sha256, "request": operation.request,
        "command_outcome": "ACCEPTED", "result": operation.result}


@inventory_transaction
def _accept(principal, operation_id, action, request):
    capability = CAPABILITIES[action]
    actor = require_capability(principal=principal, capability=capability)
    digest = fingerprint({"actor_id": actor.actor_id, "action": action, "payload": request})
    prior = PaymentOperation.objects.filter(pk=operation_id).first()
    if prior:
        if prior.actor_id != actor.actor_id or prior.action != action or prior.request_sha256 != digest:
            raise PaymentConflictError("Operation identity belongs to different actor/action/content")
        return _receipt(prior), None
    command = None
    if action == "intent":
        subject = orders.subject(principal=principal, order_id=identifier(request["order_id"]), capability=capability)
        if not subject["eligible"] or subject["version"] != request["expected_version"]:
            raise PaymentConflictError("Current eligible order version required")
        amount = money(subject["amount_ars"], positive=True)
        if PaymentIntent.objects.filter(order_id=subject["id"]).exists():
            raise PaymentConflictError("Order already has a persistent payment intent")
        intent = PaymentIntent.objects.create(order_id=subject["id"], actor_id=actor.actor_id,
            snapshot_sha256=fingerprint(subject["snapshot"]), amount_ars=amount)
        event = _event(actor, intent, "intent.created")
        _funding(principal, intent, subject, actor, event.pk, capability)
    else:
        if "command_id" in request:
            command = _command(actor, identifier(request["command_id"]))
            intent = command.intent
        else:
            intent = _owned(actor, identifier(request["intent_id"]))
        subject = _subject(principal, intent, capability)  # Orders before Payment row locks.
        intent = PaymentIntent.objects.select_for_update().get(pk=intent.pk)
        if command:
            command = PaymentCommand.objects.select_for_update().get(pk=command.pk)
        if action in ("attempt", "refund"):
            if intent.commands.count() >= 100:
                raise PaymentConflictError("Payment command history bound reached")
            if action == "attempt":
                if not subject["eligible"] or intent.commands.filter(kind="CHARGE").exclude(state="REJECTED").exists():
                    raise PaymentConflictError("Eligible order and no unresolved or captured charge required")
                command = PaymentCommand.objects.create(intent=intent, kind="CHARGE", amount_ars=intent.amount_ars, scenario=request["scenario"])
                _event(actor, intent, "attempt.created", command)
            else:
                captured, refunded, held = _totals(intent)
                amount = money(request["amount_ars"], positive=True)
                if amount > captured - refunded - held:
                    raise PaymentConflictError("Refund exceeds captured amount after pending and confirmed refunds")
                command = PaymentCommand.objects.create(intent=intent, kind="REFUND", amount_ars=amount, scenario=request["scenario"])
                event = _event(actor, intent, "refund.requested", command, {"reason": request["reason"]})
                _funding(principal, intent, subject, actor, event.pk, capability)
        elif action == "dispatch":
            if command.state != "QUEUED":
                raise PaymentConflictError("Dispatch only once; query the persistent economic identity")
            command.state = "DISPATCHING"; command.claimed_at = timezone.now()
            command.save(update_fields=["state", "claimed_at"])
            _event(actor, intent, "dispatch.claimed", command)
        elif action == "recover":
            if command.state == "QUEUED":
                raise PaymentConflictError("Queued command was not dispatched")
            if command.state == "DISPATCHING" and command.claimed_at > timezone.now() - timedelta(seconds=30):
                raise PaymentConflictError("Dispatch lease is still active; do not resend")
        elif action == "reconcile" and intent.reconciliations.count() >= 100:
            raise PaymentConflictError("Reconciliation history bound reached")
    result = {"intent_id": str(intent.pk), "command_id": str(command.pk) if command else None,
              "provenance": "SIMULATOR", "financial_result": "NOT_ESTABLISHED_BY_ACCEPTANCE"}
    operation = PaymentOperation.objects.create(operation_id=operation_id, actor_id=actor.actor_id,
        action=action, request_sha256=digest, request=request, result=result)
    return _receipt(operation), {"intent": intent, "command": command, "actor": actor}


@inventory_transaction
def _unknown(principal, command_id, *, authority=Capability.PAY_SIMULATE):
    if authority not in {Capability.PAY_SIMULATE, Capability.WEB_PAY}:
        raise PaymentValidationError('Invalid evidence authority')
    actor = require_capability(principal=principal, capability=authority)
    command = _command(actor, command_id)
    _subject(principal, command.intent, authority)
    command = PaymentCommand.objects.select_for_update().get(pk=command.pk)
    if command.state in {"DISPATCHING", "UNKNOWN"}:
        if command.state != "UNKNOWN":
            command.state = "UNKNOWN"; command.save(update_fields=["state"])
            _event(actor, command.intent, "dispatch.unknown", command)


def _publish(actor, command, observation, event_id, hint):
    """Durable inbox + audit atomically; no Orders/Inventory lock is requested."""
    with transaction.atomic():
        # Serialize bounded inbox admission without acquiring the Inventory gate.
        # Commit this Payments-only transaction before starting _apply.
        PaymentIntent.objects.select_for_update().get(pk=command.intent_id)
        prior = InboxEvidence.objects.filter(pk=event_id).first()
        if prior:
            if prior.command_id != command.pk or prior.revision_hint != hint:
                raise PaymentConflictError("Notification identity has different content")
            return
        if InboxEvidence.objects.filter(command__intent=command.intent).count() >= 500:
            raise PaymentConflictError("Evidence history bound reached")
        InboxEvidence.objects.create(id=event_id, command=command, revision_hint=hint, observation=observation)
        _event(actor, command.intent, "evidence.received", command,
            {"inbox_id": str(event_id), "provenance": "SIMULATOR"})


@inventory_transaction
def _apply(principal, event_id, *, authority=Capability.PAY_SIMULATE):
    if authority not in {Capability.PAY_SIMULATE, Capability.WEB_PAY}:
        raise PaymentValidationError('Invalid evidence authority')
    actor = require_capability(principal=principal, capability=authority)
    inbox = InboxEvidence.objects.select_related("command__intent").get(pk=event_id)
    intent = _owned(actor, inbox.command.intent_id)
    subject = _subject(principal, intent, authority)
    intent = PaymentIntent.objects.select_for_update().get(pk=intent.pk)
    command = PaymentCommand.objects.select_for_update().get(pk=inbox.command_id)
    inbox = InboxEvidence.objects.select_for_update().get(pk=event_id)
    if inbox.applied:
        return
    if command.state == "QUEUED":
        raise PaymentConflictError("Undispatched command has no established financial evidence")
    observation = inbox.observation
    expected = {"economic_id": str(command.pk), "kind": command.kind,
                "amount_ars": cents(command.amount_ars), "currency": "ARS",
                "account": "FICTIONAL_PILOT", "mode": "SIMULATOR"}
    if not isinstance(observation, dict) or set(observation) != set(expected) | {"state", "revision"} or any(observation.get(k) != v for k,v in expected.items()):
        raise PaymentConflictError("Evidence does not match economic identity, account, mode or exact amount")
    revision = version(observation["revision"])
    allowed = {"PENDING", "REJECTED", "CAPTURED" if command.kind == "CHARGE" else "REFUNDED"}
    if observation["state"] not in allowed:
        raise PaymentConflictError("Evidence has incompatible financial meaning")
    stale = revision <= command.revision
    if not stale:
        if command.state in {"CAPTURED", "REFUNDED", "REJECTED"} and command.state != observation["state"]:
            raise PaymentConflictError("Terminal evidence cannot be silently reversed")
        command.state = observation["state"]; command.revision = revision
        command.save(update_fields=["state", "revision"])
    event = _event(actor, intent, "evidence.applied", command, {"inbox_id": str(inbox.pk), "stale": stale})
    _funding(principal, intent, subject, actor, event.pk, authority)
    inbox.applied = True; inbox.save(update_fields=["applied"])


@inventory_transaction
def _reconcile(principal, intent_id, resources):
    actor = require_capability(principal=principal, capability=Capability.PAY_RECONCILE)
    intent = _owned(actor, intent_id)
    subject = _subject(principal, intent, Capability.PAY_RECONCILE)
    PaymentIntent.objects.select_for_update().get(pk=intent.pk)
    rows = []
    for command in intent.commands.order_by("id"):
        remote = resources.get(str(command.pk))
        matched = bool(remote and remote["economic_id"] == str(command.pk) and remote["kind"] == command.kind
            and remote["amount_ars"] == cents(command.amount_ars)
            and remote["state"] == command.state and remote["currency"] == "ARS"
            and remote["account"] == "FICTIONAL_PILOT" and remote["mode"] == "SIMULATOR")
        rows.append({"command_id": str(command.pk), "matched": matched,
            "local_state": command.state, "observed_state": remote["state"] if remote else "NOT_OBSERVED"})
    captured, refunded, held = _totals(intent)
    snapshot = {"rows": rows, "matched": bool(rows) and all(r["matched"] for r in rows),
        "captured_ars": cents(captured), "refunded_ars": cents(refunded), "refund_held_ars": cents(held),
        "settlement": "NOT_OBSERVED", "fees": "NOT_OBSERVED", "provenance": "SIMULATOR"}
    row = Reconciliation.objects.create(intent=intent, actor_id=actor.actor_id, snapshot=snapshot, snapshot_sha256=fingerprint(snapshot))
    event = _event(actor, intent, "reconciliation.recorded", details={"reconciliation_id": str(row.pk), "matched": snapshot["matched"]})
    _funding(principal, intent, subject, actor, event.pk, Capability.PAY_RECONCILE)


@isolated_orders
def execute(*, principal, operation_id, action, value):
    capability = CAPABILITIES.get(action)
    if capability is None:
        raise PaymentValidationError("Explicit payment action required")
    require_capability(principal=principal, capability=capability)
    if not isinstance(operation_id, UUID):
        raise PaymentValidationError("Typed operation identity required")
    request = payload(action, value)
    if action in EXTERNAL_PHASE and transaction.get_connection().in_atomic_block:
        raise RuntimeError("Dispatch/recovery must not run inside an outer business transaction")
    receipt, work = _accept(principal, operation_id, action, request)
    if work is None or action not in EXTERNAL_PHASE:
        return receipt
    command, intent, actor = work["command"], work["intent"], work["actor"]
    if action == "reconcile":
        resources = {str(c.pk): simulator.read(c.pk) for c in intent.commands.all()}
        _reconcile(principal, intent.pk, resources)
        return receipt
    if action == "dispatch":
        try:
            observation = simulator.submit(economic_id=command.pk, kind=command.kind,
                amount=command.amount_ars, scenario=command.scenario)
        except simulator.InterruptedDispatch:
            _unknown(principal, command.pk)
            return receipt
    elif action == "advance":
        observation = simulator.advance(command.pk, request["state"])
    else:
        observation = simulator.read(command.pk)
    if observation is None:
        _unknown(principal, command.pk)
        return receipt
    event_id = identifier(request["event_id"]) if action == "notify" else uuid5(operation_id, "payments.evidence")
    hint = version(request["revision"]) if action == "notify" else version(observation["revision"])
    _publish(actor, command, observation, event_id, hint)
    _apply(principal, event_id)
    return receipt


@isolated_orders
@inventory_transaction
def read_intent(*, principal, intent_id):
    actor = require_capability(principal=principal, capability=Capability.PAY_READ)
    intent = _owned(actor, intent_id)
    return _snapshot(intent, _subject(principal, intent, Capability.PAY_READ))


@isolated_orders
def lookup_operation(*, principal, operation_id):
    actor = require_capability(principal=principal, capability=Capability.PAY_RECOVER)
    operation = PaymentOperation.objects.filter(pk=operation_id, actor_id=actor.actor_id).first()
    if operation is None:
        raise PaymentNotFoundError("Operation not observed; absence does not prove failure")
    return _receipt(operation)


@isolated_orders
@inventory_transaction
def rejected_receipt(*, principal, operation_id, action, value):
    """Bound immediate rejection only if acceptance never committed.

    Failure after acceptance is uncertain processing, not a rejected command.
    Absence on a later GET is never immediate server rejection evidence.
    """
    actor = require_capability(principal=principal, capability=CAPABILITIES[action])
    request = payload(action, value)
    if PaymentOperation.objects.filter(pk=operation_id).exists():
        return None
    return {"operation_id": str(operation_id), "actor_id": actor.actor_id,
        "action": action, "request": request, "status": "REJECTED",
        "request_sha256": fingerprint({"actor_id": actor.actor_id, "action": action, "payload": request})}


@isolated_orders
@inventory_transaction
def for_order(*, principal, order_id):
    actor = require_capability(principal=principal, capability=Capability.PAY_READ)
    orders.subject(principal=principal, order_id=order_id, capability=Capability.PAY_READ)
    intent = PaymentIntent.objects.filter(order_id=order_id, actor_id=actor.actor_id).first()
    return None if intent is None else _snapshot(intent, _subject(principal, intent, Capability.PAY_READ))
