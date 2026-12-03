"""Narrow Orders integration. Inventory alone owns FEFO and stock writes."""
from uuid import UUID

from django.db import transaction
from django.utils import timezone

from identity.application import require_capability
from identity.contracts import AccessDenied, Capability
from .contracts import StockConflictError, InventoryValidationError
from .locking import inventory_transaction, lock_inventory
from .pos_safety import require_test_sale_context, isolated_sale as isolated_inventory
from .reservations import _availability, _create_reservation, _eligible, _find, _transition_reservation

_READERS = frozenset((Capability.ORDERS_READ, Capability.ORDERS_PREPARE, Capability.ORDERS_READY,
    Capability.ORDERS_FULFILL, Capability.ORDERS_CANCEL, Capability.ORDERS_RECONCILE, Capability.ORDERS_CREATE))


def _caller_transaction():
    if not transaction.get_connection("default").in_atomic_block:
        raise transaction.TransactionManagementError("Orders Inventory write requires caller-owned transaction")
    lock_inventory()


def _actor(principal, capability):
    require_test_sale_context()  # Existing public Inventory isolated-destination guard, no POS authority.
    return require_capability(principal=principal, capability=capability)


@isolated_inventory
@inventory_transaction
def order_stock(*, principal, variant_ids: tuple[UUID, ...], capability: Capability):
    if capability not in {Capability.ORDERS_DISCOVER, Capability.ORDERS_QUOTE, Capability.ORDERS_CREATE}:
        raise AccessDenied("Orders availability denied")
    _actor(principal, capability)
    if not isinstance(variant_ids, tuple) or len(variant_ids) > 50 or len(set(variant_ids)) != len(variant_ids) or any(not isinstance(v, UUID) for v in variant_ids):
        raise InventoryValidationError("Bounded variant identities required")
    now = timezone.now()
    return {variant_id: _availability(variant_id, now) for variant_id in variant_ids}


def _owned(actor, reservation_id, order_id):
    if not isinstance(reservation_id, UUID) or not isinstance(order_id, UUID):
        raise InventoryValidationError("Typed Orders ownership required")
    reservation = _find(reservation_id)
    if reservation.actor_id != actor.actor_id or reservation.source != "ORDERS-01" or reservation.reference != str(order_id):
        raise AccessDenied("Reservation does not belong to this Orders context")
    return reservation


def _state(reservation):
    now = timezone.now()
    allocations = list(reservation.allocations.select_related("balance__lot", "balance__location").order_by("id"))
    effective = reservation.state
    if effective == "ACTIVE":
        if reservation.expires_at <= now:
            effective = "EXPIRED"
        elif not allocations or any(not _eligible(a.balance, now) or a.balance.quantity < a.quantity for a in allocations):
            effective = "INVALIDATED"
    elif effective == "RELEASED" and reservation.events.filter(action="reservation.invalidated").exists():
        effective = "INVALIDATED"
    return {"id": str(reservation.pk), "state": reservation.state, "effective_state": effective,
        "expires_at": reservation.expires_at.isoformat(), "allocations": [{"id": str(a.pk),
            "variant_id": str(a.balance.lot.variant_id), "base_quantity": str(a.quantity),
            "lot_id": str(a.balance.lot_id), "lot_code": a.balance.lot.code,
            "location_id": str(a.balance.location_id), "location_code": a.balance.location.code,
            "movement_id": str(a.stock_movement_id) if a.stock_movement_id else None} for a in allocations]}


@isolated_inventory
def reserve_order(*, principal, operation_id, order_id, expires_at, lines):
    _caller_transaction()
    actor = _actor(principal, Capability.ORDERS_CREATE)
    if not isinstance(order_id, UUID):
        raise InventoryValidationError("Order UUID required")
    result = _create_reservation(actor=actor, operation_id=operation_id, source="ORDERS-01",
        reference=str(order_id), expires_at=expires_at, lines=lines)
    return _state(_owned(actor, UUID(result['id']), order_id))


@isolated_inventory
@inventory_transaction
def inspect_order(*, principal, reservation_id, order_id, capability):
    if capability not in _READERS:
        raise AccessDenied("Orders reservation read denied")
    actor = _actor(principal, capability)
    return _state(_owned(actor, reservation_id, order_id))


@isolated_inventory
def finish_order_reservation(*, principal, operation_id, reservation_id, order_id, consume: bool):
    _caller_transaction()
    if type(consume) is not bool:
        raise InventoryValidationError("Explicit consumption decision required")
    capability = Capability.ORDERS_FULFILL if consume else Capability.ORDERS_CANCEL
    actor = _actor(principal, capability)
    reservation = _owned(actor, reservation_id, order_id)
    state = _state(reservation)
    if state['effective_state'] != "ACTIVE":
        raise StockConflictError("Order reservation is not effectively active")
    result = _transition_reservation(actor=actor, operation_id=operation_id, reservation_id=reservation_id,
        action="consume" if consume else "release")
    if result['state'] != ("CONSUMED" if consume else "RELEASED"):
        raise StockConflictError("Order reservation transition did not complete")
    return _state(reservation.__class__.objects.get(pk=reservation.pk))


@isolated_inventory
def reconcile_order_reservation(*, principal, operation_id, reservation_id, order_id, commercial_invalid=False):
    _caller_transaction()
    if type(commercial_invalid) is not bool:
        raise InventoryValidationError("Explicit commercial decision required")
    actor = _actor(principal, Capability.ORDERS_RECONCILE)
    reservation = _owned(actor, reservation_id, order_id)
    before = _state(reservation)
    if reservation.state == "ACTIVE" and (before['effective_state'] != "ACTIVE" or commercial_invalid):
        _transition_reservation(actor=actor, operation_id=operation_id, reservation_id=reservation_id,
            action="expire" if before['effective_state'] == "EXPIRED" else "release")
        reservation.refresh_from_db()
    return _state(reservation)
