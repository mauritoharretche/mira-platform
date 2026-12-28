"""Inventory-owned paid allocation commitment; never creates or consumes stock.

The future Orders financial application supplies verified evidence and a trusted
binding-scoped integration principal. PAY-03B does not wire provider observations
to this command. Global Inventory/POS capabilities are never granted by the scope.
"""
from uuid import UUID
import hashlib
import json

from django.db import transaction
from django.utils import timezone
from identity.integrations import PaymentIntegration, require_payment_integration
from .contracts import StockConflictError
from .locking import lock_inventory
from .models import PaidReservationCommitment
from .pos_safety import isolated_sale
from .reservations import _find, _eligible, _event


def _owned(principal, reservation_id):
    if type(principal) is not PaymentIntegration or not isinstance(reservation_id, UUID):
        raise StockConflictError("Typed scoped paid allocation request required")
    if not transaction.get_connection().in_atomic_block:
        raise transaction.TransactionManagementError("Paid commitment requires caller transaction")
    lock_inventory()
    actor = require_payment_integration(principal=principal, binding_id=principal.binding_id,
        order_id=principal.order_id, owner_actor_id=principal.owner_actor_id,
        provider=principal.provider, mode=principal.mode, receiver=principal.receiver,
        application=principal.application)
    reservation = _find(reservation_id)
    if (reservation.source != "ORDERS-WEB" or reservation.reference != str(principal.order_id)
            or reservation.actor_id != principal.owner_actor_id):
        raise StockConflictError("Paid allocation scope does not match the original reservation")
    return reservation, actor


@isolated_sale
def inspect_order(*, principal, reservation_id):
    reservation, _ = _owned(principal, reservation_id)
    from .orders import _state
    return _state(reservation)


@isolated_sale
def commit_paid_allocation(*, principal, reservation_id, evidence_id):
    reservation, actor = _owned(principal, reservation_id)
    if not isinstance(evidence_id, UUID):
        raise StockConflictError("Persistent verified evidence identity required")
    prior = PaidReservationCommitment.objects.filter(reservation=reservation).first()
    if prior:
        if prior.binding_id != principal.binding_id:
            raise StockConflictError("Paid allocation is already bound elsewhere")
        return prior.pk
    now = timezone.now()
    allocations = list(reservation.allocations.select_related("balance__lot", "balance__location").order_by("id"))
    if (reservation.state != "ACTIVE" or reservation.expires_at <= now or not allocations
            or any(not _eligible(a.balance, now) or a.balance.quantity < a.quantity for a in allocations)):
        raise StockConflictError("Cannot revive expired, released or unsafe allocations")
    rows = [(str(a.pk), str(a.balance_id), str(a.quantity)) for a in allocations]
    digest = hashlib.sha256(json.dumps(rows, separators=(",", ":")).encode()).hexdigest()
    row = PaidReservationCommitment.objects.create(reservation=reservation, binding_id=principal.binding_id,
        evidence_id=evidence_id, owner_actor_id=reservation.actor_id, executor_actor_id=actor.actor_id,
        allocations_sha256=digest, original_expires_at=reservation.expires_at)
    _event(actor, "reservation.paid_committed", reservation=reservation, operation_id=evidence_id,
        details={"binding_id": str(principal.binding_id), "evidence_id": str(evidence_id),
                 "allocations_sha256": digest, "initiator_actor_id": reservation.actor_id})
    return row.pk
