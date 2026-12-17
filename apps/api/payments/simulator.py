"""Deterministic fictional external store. Never opens a socket or uses credentials."""
from django.db import connection, transaction
from .contracts import PaymentConflictError, cents
from .models import SimulatorResource
from orders.safety import require_orders_test_context


class InterruptedDispatch(RuntimeError):
    pass


def _outside_business_transaction():
    if connection.in_atomic_block:
        raise RuntimeError("Simulator dispatch/query must be outside business transaction")
    require_orders_test_context()


def submit(*, economic_id, kind, amount, scenario):
    _outside_business_transaction()
    final = "CAPTURED" if kind == "CHARGE" else "REFUNDED"
    state = "REJECTED" if scenario == "REJECT" else "PENDING" if scenario == "PENDING" else final
    with transaction.atomic():
        resource, created = SimulatorResource.objects.get_or_create(economic_id=economic_id,
            defaults={"kind": kind, "amount_ars": amount, "state": state})
        if not created and (resource.kind != kind or resource.amount_ars != amount):
            raise PaymentConflictError("Economic identity has different content")
    if scenario == "INTERRUPTED":
        raise InterruptedDispatch("Fictional remote effect persisted; delivery interrupted")
    return None if scenario == "LOST" else read(economic_id)


def read(economic_id):
    _outside_business_transaction()
    resource = SimulatorResource.objects.filter(pk=economic_id).first()
    if resource is None:
        return None  # Absence cannot establish failure or authorize a new charge.
    return {"economic_id": str(resource.pk), "kind": resource.kind,
            "amount_ars": cents(resource.amount_ars), "currency": resource.currency,
            "account": resource.account, "mode": resource.mode,
            "state": resource.state, "revision": str(resource.revision)}


def advance(economic_id, state):
    _outside_business_transaction()
    with transaction.atomic():
        resource = SimulatorResource.objects.select_for_update().filter(pk=economic_id).first()
        if resource is None or resource.state != "PENDING":
            raise PaymentConflictError("Only a pending fictional resource can resolve")
        resource.state = "REFUNDED" if state == "CAPTURED" and resource.kind == "REFUND" else state
        resource.revision += 1
        resource.save(update_fields=["state", "revision"])
    return read(economic_id)
