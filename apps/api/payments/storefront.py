"""One explicit guest charge. No staff command, tender, or provider surface."""
from datetime import timedelta
from uuid import UUID, uuid5

from django.db import transaction
from django.utils import timezone

from identity.application import require_capability
from identity.contracts import Capability
from identity.guests import reserve_guest_attempt
from identity.guest_safety import isolated_storefront
from inventory.locking import inventory_transaction
from orders import payments as orders
from orders.safety import isolated_orders
from . import application as engine, simulator
from .contracts import PaymentConflictError, PaymentValidationError, fingerprint, money, version
from .models import PaymentCommand, PaymentIntent, PaymentOperation

AUTHORITY = Capability.WEB_PAY


@inventory_transaction
def _claim(principal, order_id, operation_id, expected_version, recover):
    actor = require_capability(principal=principal, capability=AUTHORITY)
    subject = orders.subject(principal=principal, order_id=order_id, capability=AUTHORITY)
    request = {"channel": "ISOLATED_STOREFRONT", "order_id": str(order_id),
               "expected_version": expected_version}
    digest = fingerprint({"actor_id": actor.actor_id, "action": "dispatch", "payload": request})
    prior = PaymentOperation.objects.filter(pk=operation_id).first()
    if prior:
        if (prior.actor_id != actor.actor_id or prior.action != "dispatch"
                or prior.request_sha256 != digest):
            raise PaymentConflictError("Operation identity conflict")
        if prior.result.get("rejected"):
            return actor, None, False
        command = engine._command(actor, UUID(prior.result["command_id"]))
        if command.kind != "CHARGE" or command.intent.order_id != order_id:
            raise PaymentConflictError("Charge identity mismatch")
        if (recover and command.state == "DISPATCHING"
                and command.claimed_at > timezone.now() - timedelta(seconds=30)):
            raise PaymentConflictError("Dispatch lease active. Do not resend.")
        return actor, command, False
    if recover:
        raise PaymentConflictError("No matching receipt observed. Do not resend.")

    def record(result):
        PaymentOperation.objects.create(operation_id=operation_id, actor_id=actor.actor_id,
            action="dispatch", request_sha256=digest, request=request, result=result)

    if (not subject["eligible"] or subject["version"] != expected_version
            or subject["funding"] or PaymentIntent.objects.filter(order_id=order_id).exists()):
        record({"rejected": True})
        return actor, None, False

    amount = money(subject["amount_ars"], positive=True)
    intent = PaymentIntent.objects.create(order_id=order_id, actor_id=actor.actor_id,
        snapshot_sha256=fingerprint(subject["snapshot"]), amount_ars=amount)
    created = engine._event(actor, intent, "intent.created")
    engine._funding(principal, intent, subject, actor, created.pk, AUTHORITY)
    command = PaymentCommand.objects.create(intent=intent, kind="CHARGE", amount_ars=amount,
        scenario="APPROVE")
    engine._event(actor, intent, "attempt.created", command)
    command.state = "DISPATCHING"
    command.claimed_at = timezone.now()
    command.save(update_fields=["state", "claimed_at"])
    engine._event(actor, intent, "dispatch.claimed", command)
    record({"intent_id": str(intent.pk), "command_id": str(command.pk),
            "provenance": "SIMULATOR", "financial_result": "NOT_ESTABLISHED_BY_ACCEPTANCE"})
    return actor, command, True


@isolated_storefront
@isolated_orders
def pay(*, principal, order_id, operation_id, expected_version, recover=False):
    require_capability(principal=principal, capability=AUTHORITY)
    if not isinstance(order_id, UUID) or not isinstance(operation_id, UUID) or type(recover) is not bool:
        raise PaymentValidationError("Typed web payment request required")
    version(expected_version)
    if transaction.get_connection().in_atomic_block:
        raise RuntimeError("Web payment requires independent committed phases")
    reserve_guest_attempt(principal=principal, action="payment")
    actor, command, dispatch = _claim(principal, order_id, operation_id, expected_version, recover)
    response = {"order_id": str(order_id), "operation_id": str(operation_id),
                "expected_version": expected_version, "provenance": "SIMULATOR"}
    if command is None:
        return {**response, "outcome": "REJECTED"}

    # Only the caller that committed the initial claim may submit. A replay
    # returns its original acceptance. Explicit recovery only queries evidence.
    if dispatch or recover:
        try:
            observation = (simulator.submit(economic_id=command.pk, kind="CHARGE",
                amount=command.amount_ars, scenario=command.scenario)
                if dispatch else simulator.read(command.pk))
        except simulator.InterruptedDispatch:
            observation = None
        if observation is None:
            if dispatch:
                engine._unknown(principal, command.pk, authority=AUTHORITY)
        else:
            revision = version(observation["revision"])
            event_id = uuid5(command.pk, f"storefront.evidence.{revision}")
            engine._publish(actor, command, observation, event_id, revision)
            engine._apply(principal, event_id, authority=AUTHORITY)
    return {**response, "outcome": "ACCEPTED"}
