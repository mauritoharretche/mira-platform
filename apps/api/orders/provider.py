"""Orders-owned historical subject for an explicitly scoped fake integration.

No guest session is borrowed and no Catalog/Inventory ORM is imported. External
fulfillment and authoritative financial reconciliation remain disabled in B.
"""
from decimal import Decimal
from uuid import UUID, uuid5

from django.db import transaction
from identity.integrations import PaymentIntegration, require_payment_integration
from identity.application import require_capability
from identity.contracts import Capability
from inventory.locking import lock_inventory
from inventory import paid
from . import application
from .contracts import OrderConflictError, MAX_INTEGER, TERMINAL
from .models import Order, OrderFunding
from .safety import isolated_orders
from .web_policy import ExternalPaymentTerms, requires_full_payment


@isolated_orders
def scope_for_order(*, principal, order_id, binding_id, terms):
    require_capability(principal=principal, capability=Capability.PAY_PROVIDER)
    if (type(terms) is not ExternalPaymentTerms or not isinstance(order_id, UUID)
            or not isinstance(binding_id, UUID) or not transaction.get_connection().in_atomic_block):
        raise OrderConflictError("Typed transactional external subject required")
    lock_inventory()
    order = Order.objects.select_for_update(of=("self",)).select_related("external_payment_terms").filter(pk=order_id).first()
    if order is None or not hasattr(order, "external_payment_terms") or order.external_payment_terms.context != terms.snapshot():
        raise OrderConflictError("Configured receiver does not match immutable order terms")
    return PaymentIntegration(binding_id, order.pk, order.actor_id,
        terms.provider, terms.mode, terms.receiver, terms.application)


def _subject(principal):
    if type(principal) is not PaymentIntegration:
        raise OrderConflictError("Scoped integration required")
    if not transaction.get_connection().in_atomic_block:
        raise transaction.TransactionManagementError("Caller-owned Inventory-first transaction required")
    lock_inventory()
    order = Order.objects.select_for_update(of=("self",)).select_related("quote", "external_payment_terms").filter(
        pk=principal.order_id, actor_id=principal.owner_actor_id,
        channel="ISOLATED_STOREFRONT", guest_owner__isnull=False).first()
    if order is None or not hasattr(order, "external_payment_terms"):
        raise OrderConflictError("External order subject unavailable")
    terms = ExternalPaymentTerms(**order.external_payment_terms.context)
    actor = require_payment_integration(principal=principal, binding_id=principal.binding_id,
        order_id=order.pk, owner_actor_id=order.actor_id, provider=terms.provider,
        mode=terms.mode, receiver=terms.receiver, application=terms.application)
    creation = order.events.filter(version=1, action="orders.created").first()
    if (creation is None or not requires_full_payment(creation.details, order.method, order.reservation_id)
            or creation.details.get("provider_terms") != terms.snapshot()):
        raise OrderConflictError("External terms are not backed by the immutable creation event")
    return order, terms, actor


@isolated_orders
def subject(*, principal):
    order, terms, _ = _subject(principal)
    reservation = paid.inspect_order(principal=principal, reservation_id=order.reservation_id)
    return {"order_id": str(order.pk), "owner_actor_id": order.actor_id,
        "amount_ars": format(order.total_ars, ".2f"), "currency": order.currency,
        "snapshot": order.quote.snapshot, "terms": terms.snapshot(), "version": str(order.version),
        "deadline": order.reservation_expires_at, "reservation_id": str(order.reservation_id),
        "eligible": order.state not in TERMINAL and reservation["effective_state"] == "ACTIVE",
        "state": order.state}


@isolated_orders
def attach_pending(*, principal, intent_id, event_id):
    order, _, actor = _subject(principal)
    if not isinstance(intent_id, UUID) or not isinstance(event_id, UUID):
        raise OrderConflictError("Typed pending funding identity required")
    current = OrderFunding.objects.select_for_update().filter(order=order).first()
    if current:
        if current.intent_id != intent_id or current.provider_binding_id != principal.binding_id:
            raise OrderConflictError("Order already has a different funding identity")
        return
    if order.state in TERMINAL or order.version >= MAX_INTEGER:
        raise OrderConflictError("Cannot attach a new pending identity to this order")
    OrderFunding.objects.create(order=order, intent_id=intent_id, provider_binding_id=principal.binding_id,
                               state="PENDING", secured_ars=Decimal(0))
    order.version += 1
    order.save(update_fields=["version", "updated_at"])
    application._event(actor, uuid5(event_id, "orders.external.pending"), order.quote,
        "orders.funding_required", order=order, details={"intent_id": str(intent_id),
        "provider_binding_id": str(principal.binding_id), "state": "PENDING", "secured_ars": "0.00",
        "provenance": "FICTIONAL_REST_V1", "initiator_actor_id": order.actor_id})
