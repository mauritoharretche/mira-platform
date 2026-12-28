"""Orders-owned narrow funding contract. Never writes Payments/Inventory tables."""
from decimal import Decimal
from uuid import UUID, uuid5
from django.db import transaction
from identity.application import require_capability
from identity.contracts import AccessDenied, Capability
from inventory.locking import lock_inventory
from . import application
from .contracts import OrderConflictError, MAX_INTEGER, TERMINAL
from .models import OrderFunding
from .web_policy import check_coverage, requires_full_payment
from .safety import isolated_orders

CAPABILITIES = frozenset((Capability.PAY_READ, Capability.PAY_MANAGE, Capability.PAY_SIMULATE,
                          Capability.PAY_REFUND, Capability.PAY_RECONCILE, Capability.WEB_PAY))

def requires_web_payment(order, *, creation=None):
    if order.channel != "ISOLATED_STOREFRONT":
        return False
    if creation is None:
        creation = order.events.filter(version=1, action="orders.created").first()
    if (creation is None or creation.order_id != order.pk or creation.version != 1
            or creation.action != "orders.created" or creation.quote_id != order.quote_id
            or creation.actor_id != order.actor_id or not isinstance(creation.details, dict)):
        raise OrderConflictError("Missing order policy evidence")
    # Only the exact pre-PAY-02 creation shape qualifies as legacy.
    return requires_full_payment(creation.details, order.method, order.reservation_id)


def web_status(order, *, creation=None):
    if not requires_web_payment(order, creation=creation):
        return {}
    row = OrderFunding.objects.filter(order=order).first()
    state = row.state if row else "REQUIRED"
    if state == "COVERED" and row.secured_ars != order.total_ars:
        state = "BLOCKED"
    if state == "COVERED" and order.state in TERMINAL and order.state != "FULFILLED":
        state = "EXCEPTION"
    return {"web_payment": state}


def _payment_order(principal, actor, order_id, capability):
    if capability != Capability.WEB_PAY:
        return application._owned_order(actor, str(order_id), lock=True)
    from identity.guests import guest_owner
    owner = guest_owner(principal=principal)
    order = application._owned_order(actor, str(order_id), lock=True, customer_owner=owner.pk)
    if order.actor_id != actor.actor_id or not requires_web_payment(order):
        raise AccessDenied("Web payment authority denied")
    return order


@isolated_orders
def subject(*, principal, order_id, capability):
    if capability not in CAPABILITIES:
        raise AccessDenied("Payment subject access denied")
    actor = require_capability(principal=principal, capability=capability)
    if not transaction.get_connection().in_atomic_block:
        raise transaction.TransactionManagementError("Caller transaction required")
    lock_inventory()
    order = _payment_order(principal, actor, order_id, capability)
    if hasattr(order, "external_payment_terms"):
        raise OrderConflictError("External terms cannot use simulated payment subject")
    # Preserve the established Catalog -> Inventory row lock direction.
    commercial = application._commercial_current(principal, order, capability)
    reservation = application._reservation(principal, order, capability)
    funding = OrderFunding.objects.filter(order=order).first()
    return {"id": str(order.pk), "actor_id": actor.actor_id, "version": str(order.version),
            "currency": order.currency, "amount_ars": format(order.total_ars, ".2f"),
            "snapshot": order.quote.snapshot, "eligible": commercial and
                order.state not in TERMINAL and reservation["effective_state"] == "ACTIVE",
            "state": order.state, "funding": None if funding is None else {
                "intent_id": str(funding.intent_id), "state": funding.state,
                "secured_ars": format(funding.secured_ars, ".2f")}}


@isolated_orders
def update_funding(*, principal, order_id, intent_id, state, secured_ars, event_id, capability):
    if capability not in CAPABILITIES - {Capability.PAY_READ}:
        raise AccessDenied("Payment funding update denied")
    actor = require_capability(principal=principal, capability=capability)
    if not transaction.get_connection().in_atomic_block:
        raise transaction.TransactionManagementError("Caller transaction required")
    lock_inventory()
    order = _payment_order(principal, actor, order_id, capability)
    if not isinstance(intent_id, UUID) or not isinstance(event_id, UUID) or not isinstance(secured_ars, Decimal) or not secured_ars.is_finite() or not Decimal(0)<=secured_ars<=order.total_ars or state not in {"PENDING", "COVERED", "BLOCKED", "EXCEPTION"}:
        raise OrderConflictError("Invalid typed funding projection")
    if state == "COVERED" and secured_ars != order.total_ars:
        raise OrderConflictError("Complete exact coverage required")
    current = OrderFunding.objects.select_for_update().filter(order=order).first()
    if current and current.intent_id != intent_id:
        raise OrderConflictError("An order has one persistent funding identity")
    if current and (current.state, current.secured_ars) == (state, secured_ars):
        return
    if current is None and order.state in TERMINAL:
        raise OrderConflictError("Cannot attach funding to terminal order")
    if order.version >= MAX_INTEGER:
        raise OrderConflictError("Order version exhausted")
    if current:
        current.state, current.secured_ars = state, secured_ars
        current.save(update_fields=["state", "secured_ars"])
    else:
        OrderFunding.objects.create(order=order, intent_id=intent_id, state=state, secured_ars=secured_ars)
    order.version += 1
    order.save(update_fields=["version", "updated_at"])
    application._event(actor, uuid5(event_id, "orders.funding"), order.quote,
        "orders.funding_updated" if current else "orders.funding_required", order=order,
        details={"intent_id": str(intent_id), "state": state, "secured_ars": format(secured_ars, ".2f"),
                 "provenance": "SIMULATOR"})


def require_coverage(order):
    if hasattr(order, "external_payment_terms"):
        raise OrderConflictError("External payment fulfillment is not activated in PAY-03B")
    requirement = OrderFunding.objects.select_for_update().filter(order=order).first()
    web_required = requires_web_payment(order)
    check_coverage(web_required, order.total_ars, requirement)
    return web_required
