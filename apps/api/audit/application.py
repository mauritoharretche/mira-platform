from decimal import Context, Decimal, Inexact, InvalidOperation, ROUND_HALF_EVEN, localcontext
from uuid import UUID

from django.db import transaction
from django.db.transaction import TransactionManagementError

from identity.contracts import ActorContext

from .contracts import (CatalogAuditAction, CatalogChangeAuditAction, CatalogMeasurementAuditAction,
                        CatalogPriceAuditAction, InventoryMovementAuditAction, ProcurementAuditAction)
from .models import (CatalogAuditEntry, CatalogChangeAuditEntry, CatalogMeasurementAuditEntry,
                     CatalogPriceAuditEntry, InventoryMovementAuditEntry, ProcurementAuditEntry,
                     InventoryLotAuditEntry, ReservationAuditEntry, PhysicalInventoryAuditEntry)


def record_physical_inventory_event(*, actor: ActorContext, event_id: UUID, count_id: UUID | None, loss_id: UUID | None, action: str) -> UUID:
    if not transaction.get_connection("default").in_atomic_block:
        raise TransactionManagementError("Audit requires caller transaction")
    if not isinstance(actor, ActorContext) or not isinstance(actor.actor_id, str) or not actor.actor_id.strip() or len(actor.actor_id) > 128:
        raise ValueError("Trusted actor required")
    if not isinstance(event_id, UUID) or any(x is not None and not isinstance(x, UUID) for x in (count_id, loss_id)):
        raise ValueError("UUID references required")
    if action not in {"count.created", "count.observed", "count.reviewed", "count.completed", "loss.recorded"}:
        raise ValueError("Unknown physical event")
    return PhysicalInventoryAuditEntry.objects.using("default").create(actor_id=actor.actor_id, event_id=event_id,
        count_id=count_id, loss_id=loss_id, action=action).pk


def record_reservation_event(*, actor: ActorContext, event_id: UUID, reservation_id: UUID | None, action: str) -> UUID:
    if not transaction.get_connection("default").in_atomic_block:
        raise TransactionManagementError("Audit requires an active transaction")
    if not isinstance(actor, ActorContext) or not isinstance(actor.actor_id, str) or not actor.actor_id.strip() or len(actor.actor_id) > 128:
        raise ValueError("Trusted actor required")
    if not isinstance(event_id, UUID) or (reservation_id is not None and not isinstance(reservation_id, UUID)) or action not in {
        "reservation.created", "reservation.allocated", "reservation.released", "reservation.expired",
        "reservation.consumed", "reservation.invalidated", "reservation.paid_committed", "stock.classified", "location.eligibility",
    }:
        raise ValueError("Invalid reservation attribution")
    return ReservationAuditEntry.objects.using("default").create(
        actor_id=actor.actor_id, event_id=event_id, reservation_id=reservation_id, action=action).pk


def record_inventory_lot_event(*, actor: ActorContext, event_id: UUID, action: str) -> UUID:
    if not transaction.get_connection("default").in_atomic_block:
        raise TransactionManagementError("Audit requires an active transaction")
    if not isinstance(actor, ActorContext) or not actor.actor_id or len(actor.actor_id) > 128:
        raise ValueError("Trusted actor required")
    if not isinstance(event_id, UUID) or action not in {
        "location.created", "lot.created", "lot.status", "lot.received",
        "lot.transferred", "lot.corrected",
    }:
        raise ValueError("Unknown Inventory lot event")
    entry = InventoryLotAuditEntry.objects.using("default").create(
        actor_id=actor.actor_id, event_id=event_id, action=action)
    return entry.pk


def record_procurement_event(*, actor: ActorContext, action: ProcurementAuditAction,
                             event_id: UUID, supplier_id: UUID | None,
                             order_id: UUID | None, receipt_id: UUID | None,
                             version: int) -> UUID:
    """Attribute a Procurement event in its caller-owned default transaction."""
    if not transaction.get_connection("default").in_atomic_block:
        raise TransactionManagementError("Audit requires an active transaction")
    if not isinstance(actor, ActorContext) or not isinstance(actor.actor_id, str) or not actor.actor_id.strip() or len(actor.actor_id) > 128:
        raise ValueError("Trusted actor required")
    if not isinstance(action, ProcurementAuditAction) or not isinstance(event_id, UUID):
        raise ValueError("Procurement action and event required")
    if (type(version) is not int or not 1 <= version <= 2**63 - 1
            or not isinstance(supplier_id, UUID)
            or (order_id is not None and not isinstance(order_id, UUID))
            or (receipt_id is not None and not isinstance(receipt_id, UUID))):
        raise ValueError("Invalid Procurement reference")
    entry = ProcurementAuditEntry.objects.using("default").create(
        actor_id=actor.actor_id, action=action.value, event_id=event_id,
        supplier_id=supplier_id, order_id=order_id, receipt_id=receipt_id,
        version=version,
    )
    return entry.pk


def record_catalog_success(
    *,
    actor: ActorContext,
    action: CatalogAuditAction,
    product_id: UUID,
    variant_id: UUID,
) -> UUID:
    """Append to the caller's default transaction, without authenticating the actor.

    Only a trusted, already authorized Catalog operation may supply this context.
    ActorContext is attribution, not a credential. The caller owns commit/rollback;
    this interface does not make the underlying table tamper-proof.
    """
    if not transaction.get_connection("default").in_atomic_block:
        raise TransactionManagementError("Audit requires an active transaction")
    if not isinstance(actor, ActorContext):
        raise TypeError("ActorContext required")
    if not isinstance(actor.actor_id, str) or not actor.actor_id.strip():
        raise ValueError("Invalid actor identifier")
    if not isinstance(action, CatalogAuditAction):
        raise ValueError("Unknown audit action")

    entry = CatalogAuditEntry.objects.using("default").create(
        actor_id=actor.actor_id,
        action=action.value,
        product_id=product_id,
        variant_id=variant_id,
        result="success",
    )
    return entry.id


def record_inventory_movement(
    *, actor: ActorContext, action: InventoryMovementAuditAction,
    variant_id: UUID, position_id: UUID, movement_id: UUID,
    sequence: int, unit: str, quantity_before: int, delta: int, quantity_after: int,
) -> UUID:
    """Attribute a controlled Inventory mutation in the caller's transaction.

    Audit neither authenticates the actor nor proves cross-table correspondence.
    Reason stays in the immutable movement rather than duplicating free text.
    """
    if not transaction.get_connection("default").in_atomic_block:
        raise TransactionManagementError("Audit requires an active transaction")
    if not isinstance(actor, ActorContext):
        raise TypeError("ActorContext required")
    if not isinstance(actor.actor_id, str) or not actor.actor_id.strip() or len(actor.actor_id) > 128:
        raise ValueError("Invalid actor identifier")
    if not isinstance(action, InventoryMovementAuditAction):
        raise ValueError("Unknown inventory audit action")
    if not all(isinstance(value, UUID) for value in (variant_id, position_id, movement_id)):
        raise ValueError("UUID references required")
    maximum = 2**63 - 1
    if type(sequence) is not int or not 1 <= sequence <= maximum or type(unit) is not str or unit not in ("EACH", "G"):
        raise ValueError("Invalid inventory sequence or unit")
    if any(type(value) is not int or not 0 <= value <= maximum for value in (quantity_before, quantity_after)):
        raise ValueError("Invalid inventory quantity")
    if type(delta) is not int or not -maximum <= delta <= maximum or delta == 0:
        raise ValueError("Invalid inventory delta")
    if quantity_after - quantity_before != delta:
        raise ValueError("Inventory quantities do not reconcile")
    if action in (InventoryMovementAuditAction.STOCK_RECEIVED, InventoryMovementAuditAction.STOCK_RETURNED) and delta <= 0:
        raise ValueError("A receipt must be positive")
    if action in (InventoryMovementAuditAction.STOCK_CONSUMED, InventoryMovementAuditAction.STOCK_WRITTEN_OFF) and delta >= 0:
        raise ValueError("A consumption must be negative")
    if sequence == 1 and (quantity_before != 0 or action is not InventoryMovementAuditAction.STOCK_RECEIVED):
        raise ValueError("Initial inventory attribution requires a receipt from zero")
    entry = InventoryMovementAuditEntry.objects.using("default").create(
        actor_id=actor.actor_id, action=action.value, variant_id=variant_id,
        position_id=position_id, movement_id=movement_id, sequence=sequence,
        unit=unit, quantity_before=quantity_before, delta=delta,
        quantity_after=quantity_after, result="success",
    )
    return entry.pk


def _normalize_measurement_state(
    sale_unit: str | None, amount: Decimal | None, unit: str | None,
) -> tuple[str | None, Decimal | None, str | None]:
    if sale_unit is not None and (type(sale_unit) is not str or sale_unit not in ("EACH", "G", "KG")):
        raise ValueError("Invalid audit sale unit")
    if amount is None and unit is None:
        return sale_unit, None, None
    if type(unit) is not str or unit not in ("G", "KG"):
        raise ValueError("Audit net content requires a mass unit and an amount")
    if (
        not isinstance(amount, Decimal) or not amount.is_finite()
        or not Decimal("0") < amount <= Decimal("999999999999.999999")
    ):
        raise ValueError("Invalid audit net content")
    try:
        with localcontext(Context(prec=18, rounding=ROUND_HALF_EVEN, traps=[Inexact, InvalidOperation])):
            normalized = amount.quantize(Decimal("0.000001"))
    except (Inexact, InvalidOperation) as error:
        raise ValueError("Audit net content must be exactly representable at six decimal places") from error
    return sale_unit, normalized, unit


def record_variant_measurement_spec_changed(
    *, actor: ActorContext, variant_id: UUID, spec_id: UUID,
    previous_version: int | None, new_version: int,
    previous_sale_unit: str | None, new_sale_unit: str | None,
    previous_net_content_amount: Decimal | None, new_net_content_amount: Decimal | None,
    previous_net_content_unit: str | None, new_net_content_unit: str | None,
) -> UUID:
    """Append typed before/after attribution to the caller's default transaction.

    Catalog supplies the authorized state transition. This contract does not
    authenticate actors or independently prove correspondence with Catalog rows.
    """
    if not transaction.get_connection("default").in_atomic_block:
        raise TransactionManagementError("Audit requires an active transaction")
    if not isinstance(actor, ActorContext):
        raise TypeError("ActorContext required")
    if not isinstance(actor.actor_id, str) or not actor.actor_id.strip() or len(actor.actor_id) > 128:
        raise ValueError("Invalid actor identifier")
    if not isinstance(variant_id, UUID) or not isinstance(spec_id, UUID):
        raise ValueError("UUID references required")
    if type(new_version) is not int or new_version <= 0:
        raise ValueError("A positive integer version is required")
    if previous_version is not None and (type(previous_version) is not int or previous_version <= 0):
        raise ValueError("Invalid previous version")
    if new_version != (1 if previous_version is None else previous_version + 1):
        raise ValueError("Audit versions must advance by one")
    previous = _normalize_measurement_state(
        previous_sale_unit, previous_net_content_amount, previous_net_content_unit,
    )
    new = _normalize_measurement_state(new_sale_unit, new_net_content_amount, new_net_content_unit)
    if previous_version is None and previous != (None, None, None):
        raise ValueError("Initial attribution has no previous state")
    if previous == new:
        raise ValueError("Measurement attribution requires an actual change")
    entry = CatalogMeasurementAuditEntry.objects.using("default").create(
        actor_id=actor.actor_id, action=CatalogMeasurementAuditAction.SPEC_CHANGED.value,
        variant_id=variant_id, spec_id=spec_id, previous_version=previous_version, new_version=new_version,
        previous_sale_unit=previous[0], new_sale_unit=new[0],
        previous_net_content_amount=previous[1], new_net_content_amount=new[1],
        previous_net_content_unit=previous[2], new_net_content_unit=new[2], result="success",
    )
    return entry.id


def _record_change(
    *, actor: ActorContext, action: CatalogChangeAuditAction, target_id: UUID,
    previous_category_id: UUID | None = None, new_category_id: UUID | None = None,
    previous_is_active: bool | None = None, new_is_active: bool | None = None,
) -> UUID:
    """Append typed attribution to the caller's transaction, not proof of authority."""
    if not transaction.get_connection("default").in_atomic_block:
        raise TransactionManagementError("Audit requires an active transaction")
    if not isinstance(actor, ActorContext):
        raise TypeError("ActorContext required")
    if not isinstance(actor.actor_id, str) or not actor.actor_id.strip():
        raise ValueError("Invalid actor identifier")
    entry = CatalogChangeAuditEntry.objects.using("default").create(
        actor_id=actor.actor_id, action=action.value, target_id=target_id,
        previous_category_id=previous_category_id, new_category_id=new_category_id,
        previous_is_active=previous_is_active, new_is_active=new_is_active,
        result="success",
    )
    return entry.id


def record_category_created(*, actor: ActorContext, category_id: UUID) -> UUID:
    return _record_change(
        actor=actor, action=CatalogChangeAuditAction.CATEGORY_CREATED, target_id=category_id,
    )


def record_product_category_changed(
    *, actor: ActorContext, product_id: UUID,
    previous_category_id: UUID | None, new_category_id: UUID | None,
) -> UUID:
    if previous_category_id == new_category_id:
        raise ValueError("A category change requires distinct states")
    return _record_change(
        actor=actor, action=CatalogChangeAuditAction.PRODUCT_CATEGORY_CHANGED,
        target_id=product_id,
        previous_category_id=previous_category_id, new_category_id=new_category_id,
    )


def record_product_active_changed(
    *, actor: ActorContext, product_id: UUID,
    previous_is_active: bool, new_is_active: bool,
) -> UUID:
    if type(previous_is_active) is not bool or type(new_is_active) is not bool:
        raise ValueError("An active state change requires booleans")
    if previous_is_active == new_is_active:
        raise ValueError("An active state change requires distinct states")
    return _record_change(
        actor=actor, action=CatalogChangeAuditAction.PRODUCT_ACTIVE_CHANGED,
        target_id=product_id,
        previous_is_active=previous_is_active, new_is_active=new_is_active,
    )


def _normalize_audit_price(amount: Decimal) -> Decimal:
    if (
        not isinstance(amount, Decimal) or not amount.is_finite()
        or not Decimal("0") < amount <= Decimal("999999999999.99")
    ):
        raise ValueError("Invalid audit price")
    try:
        with localcontext(Context(prec=14, rounding=ROUND_HALF_EVEN, traps=[Inexact, InvalidOperation])):
            return amount.quantize(Decimal("0.01"))
    except (Inexact, InvalidOperation) as error:
        raise ValueError("Audit price must be exactly representable at two decimal places") from error


def record_variant_price_set(
    *, actor: ActorContext, variant_id: UUID,
    previous_revision_id: UUID | None, new_revision_id: UUID,
    previous_amount: Decimal | None, new_amount: Decimal,
    currency: str, price_basis: str, previous_price_basis: str | None = None,
) -> UUID:
    """Append attribution to the caller's transaction, without authenticating it.

    The controlled Catalog writer supplies before/after values. SQL constraints
    do not independently verify correspondence with another module's revision.
    """
    if not transaction.get_connection("default").in_atomic_block:
        raise TransactionManagementError("Audit requires an active transaction")
    if not isinstance(actor, ActorContext):
        raise TypeError("ActorContext required")
    if not isinstance(actor.actor_id, str) or not actor.actor_id.strip() or len(actor.actor_id) > 128:
        raise ValueError("Invalid actor identifier")
    if not isinstance(variant_id, UUID) or not isinstance(new_revision_id, UUID):
        raise ValueError("UUID references required")
    if currency != "ARS" or price_basis not in ("PER_VARIANT", "PER_KG") or previous_price_basis not in (None, "PER_VARIANT", "PER_KG"):
        raise ValueError("Unsupported audit currency or price basis")
    normalized_new = _normalize_audit_price(new_amount)
    normalized_previous = None
    if previous_revision_id is None:
        if previous_amount is not None or previous_price_basis is not None:
            raise ValueError("Previous revision, amount and basis must all be absent")
    else:
        if not isinstance(previous_revision_id, UUID) or previous_revision_id == new_revision_id:
            raise ValueError("Distinct UUID revision references required")
        normalized_previous = _normalize_audit_price(previous_amount)
        if previous_price_basis is None: previous_price_basis = "PER_VARIANT"
        if normalized_previous == normalized_new and previous_price_basis == price_basis:
            raise ValueError("A price change requires distinct amounts")

    entry = CatalogPriceAuditEntry.objects.using("default").create(
        actor_id=actor.actor_id, action=CatalogPriceAuditAction.VARIANT_PRICE_SET.value,
        variant_id=variant_id, previous_revision_id=previous_revision_id,
        new_revision_id=new_revision_id, previous_amount=normalized_previous,
        new_amount=normalized_new, currency=currency, price_basis=price_basis, previous_price_basis=previous_price_basis, result="success",
    )
    return entry.id


def record_variant_active_changed(*, actor: ActorContext, variant_id: UUID, previous_is_active: bool, new_is_active: bool) -> UUID:
    if type(previous_is_active) is not bool or type(new_is_active) is not bool or previous_is_active == new_is_active:
        raise ValueError("Effective boolean activation change required")
    return _record_change(actor=actor, action=CatalogChangeAuditAction.VARIANT_ACTIVE_CHANGED,
                         target_id=variant_id, previous_is_active=previous_is_active, new_is_active=new_is_active)


def record_pos_event(*, actor: ActorContext, event_id: UUID, quote_id: UUID, sale_id: UUID | None, action: str) -> UUID:
    from .models import PosAuditEntry
    if not transaction.get_connection("default").in_atomic_block:
        raise TransactionManagementError("Audit requires caller transaction")
    if not isinstance(actor, ActorContext) or not isinstance(actor.actor_id, str) or not actor.actor_id.strip() or len(actor.actor_id) > 128:
        raise ValueError("Trusted actor required")
    if not isinstance(event_id, UUID) or not isinstance(quote_id, UUID) or (sale_id is not None and not isinstance(sale_id, UUID)):
        raise ValueError("Typed references required")
    if action not in {"pos.quoted", "pos.cancelled", "pos.committed"} or (sale_id is not None) != (action == "pos.committed"):
        raise ValueError("Invalid POS event")
    return PosAuditEntry.objects.create(actor_id=actor.actor_id,event_id=event_id,quote_id=quote_id,sale_id=sale_id,action=action).pk


def record_pos_financial_event(*, actor: ActorContext, operation_id: UUID, subject_id: UUID, action: str) -> UUID:
    from .models import PosFinancialAuditEntry
    if not transaction.get_connection("default").in_atomic_block:
        raise TransactionManagementError("Financial Audit requires caller transaction")
    if not isinstance(actor, ActorContext) or not actor.actor_id.strip() or len(actor.actor_id)>128:
        raise ValueError("Trusted financial actor required")
    if not isinstance(operation_id, UUID) or not isinstance(subject_id, UUID) or action not in {
            "register.saved", "session.opened", "sale.settled", "cash.deposited", "cash.withdrawn", "sale.returned", "session.counted", "session.closed"}:
        raise ValueError("Typed financial attribution required")
    return PosFinancialAuditEntry.objects.create(operation_id=operation_id,subject_id=subject_id,actor_id=actor.actor_id,action=action).pk


def record_pos_operational_event(*, actor, event_id, subject_id, action):
    from .models import PosOperationalAuditEntry
    if not transaction.get_connection('default').in_atomic_block:
        raise TransactionManagementError('Operational attribution requires caller transaction')
    if not isinstance(actor, ActorContext) or not actor.actor_id or any(not isinstance(v, UUID) for v in (event_id,subject_id)):
        raise ValueError('Trusted actor and UUID references required')
    if action not in {'catalog.plu_registered','peripheral.configured','peripheral.connection','measurement.captured','receipt.created','output.requested','output.resolved','label.configured'}:
        raise ValueError('Unknown operational action')
    return PosOperationalAuditEntry.objects.create(actor_id=actor.actor_id,event_id=event_id,subject_id=subject_id,action=action).pk


def record_order_event(*, actor: ActorContext, event_id: UUID, subject_id: UUID, action: str):
    from .models import OrderAuditEntry
    if not transaction.get_connection("default").in_atomic_block:
        raise TransactionManagementError("Orders Audit requires caller transaction")
    if not isinstance(actor, ActorContext) or not actor.actor_id or len(actor.actor_id) > 128 or any(not isinstance(v, UUID) for v in (event_id, subject_id)):
        raise ValueError("Trusted Orders attribution required")
    if action not in {"orders.quoted", "orders.created", "orders.prepared", "orders.ready", "orders.fulfilled", "orders.cancelled", "orders.expired", "orders.invalidated", "orders.reconciled", "orders.funding_required", "orders.funding_updated"}:
        raise ValueError("Unknown Orders Audit action")
    return OrderAuditEntry.objects.create(actor_id=actor.actor_id, event_id=event_id, subject_id=subject_id, action=action).pk


def record_storefront_revision(*, actor, revision_id, product_id, version):
    from .models import CatalogStorefrontAuditEntry
    if not transaction.get_connection("default").in_atomic_block or not isinstance(actor, ActorContext):
        raise TransactionManagementError("Storefront metadata Audit requires caller transaction")
    if any(not isinstance(value, UUID) for value in (revision_id, product_id)) or type(version) is not int or not 1 <= version <= 2**63-1:
        raise ValueError("Typed storefront attribution required")
    return CatalogStorefrontAuditEntry.objects.create(revision_id=revision_id, product_id=product_id, actor_id=actor.actor_id, version=version).pk


def record_payment_event(*, actor, event_id, intent_id, action):
    from .models import PaymentAuditEntry
    allowed = {"intent.created", "attempt.created", "dispatch.claimed", "dispatch.unknown", "evidence.received", "evidence.applied", "refund.requested", "reconciliation.recorded", "provider.bound", "provider.prepared", "provider.result", "provider.observed"}
    if not transaction.get_connection("default").in_atomic_block:
        raise TransactionManagementError("Payment Audit requires caller transaction")
    if not isinstance(actor, ActorContext) or not actor.actor_id or len(actor.actor_id)>128 or any(not isinstance(v,UUID) for v in (event_id,intent_id)) or action not in allowed:
        raise ValueError("Trusted typed payment attribution required")
    return PaymentAuditEntry.objects.create(actor_id=actor.actor_id,event_id=event_id,intent_id=intent_id,action=action).pk


def record_provider_intake(*, actor, event_id, receipt_id, action, evidence_sha256):
    from .models import ProviderIntakeAuditEntry
    import re
    if (not transaction.get_connection("default").in_atomic_block or not isinstance(actor, ActorContext)
            or any(not isinstance(value, UUID) for value in (event_id, receipt_id))
            or action not in {"provider.received", "provider.conflict", "provider.fetched", "provider.exception"}
            or not isinstance(evidence_sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", evidence_sha256)):
        raise ValueError("Typed provider intake attribution required")
    return ProviderIntakeAuditEntry.objects.create(actor_id=actor.actor_id, event_id=event_id,
        receipt_id=receipt_id, action=action, evidence_sha256=evidence_sha256).pk


def provider_receipt_authenticated(*,receipt_id,actor,evidence_sha256):
    from .models import ProviderIntakeAuditEntry
    if not isinstance(receipt_id,UUID) or not isinstance(actor,ActorContext):
        raise ValueError("Typed internal receipt attribution required")
    return ProviderIntakeAuditEntry.objects.filter(receipt_id=receipt_id,event_id=receipt_id,
        actor_id=actor.actor_id,action="provider.received",evidence_sha256=evidence_sha256).exists()
