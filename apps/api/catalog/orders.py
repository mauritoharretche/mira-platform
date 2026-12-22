"""Catalog-owned Orders commercial contracts; no POS principal or price copy."""
from uuid import UUID

from django.db.models import Q

from identity.application import require_capability
from identity.contracts import AccessDenied, Capability
from .sales import _snapshots
from .models import Variant, VariantMeasurementSpec
from .contracts import MeasurementUnit
from .calculations import calculate_price

_READERS = frozenset((Capability.WEB_PAY, Capability.PAY_READ, Capability.PAY_MANAGE, Capability.PAY_SIMULATE, Capability.PAY_REFUND, Capability.PAY_RECONCILE, Capability.ORDERS_QUOTE, Capability.ORDERS_CREATE, Capability.ORDERS_PREPARE,
                     Capability.ORDERS_READY, Capability.ORDERS_FULFILL, Capability.ORDERS_RECONCILE,
                     Capability.WEB_QUOTE, Capability.WEB_CREATE, Capability.CUSTOMER_PREPARE,
                     Capability.CUSTOMER_READY, Capability.CUSTOMER_FULFILL, Capability.CUSTOMER_RECONCILE))


def _rows(ids, *, lock):
    values = _snapshots(ids, lock=lock)
    specs = {s.variant_id: s for s in VariantMeasurementSpec.objects.filter(variant_id__in=ids)}
    result = []
    for value in values:
        spec = specs.get(value.variant_id)
        price = value.price
        result.append({"variant_id": str(value.variant_id), "product_id": str(value.product_id),
            "product_name": value.product_name, "variant_label": value.label, "sku": value.sku,
            "category_id": str(value.category_id) if value.category_id else None,
            "product_active": value.product_active, "variant_active": value.variant_active,
            "measurement": {"version": str(spec.version), "sale_unit": spec.sale_unit,
                "net_content_amount": format(spec.net_content_amount, "f") if spec.net_content_amount is not None else None,
                "net_content_unit": spec.net_content_unit} if spec else None,
            "price": {"id": str(price.revision_id), "amount_ars": format(price.amount, ".2f"),
                "basis": price.price_basis.value, "currency": price.currency} if price else None})
    return tuple(result)


def order_variants(*, principal, variant_ids: tuple[UUID, ...], capability: Capability):
    if capability not in _READERS:
        raise AccessDenied("Orders commercial contract denied")
    require_capability(principal=principal, capability=capability)
    return _rows(variant_ids, lock=True)


def discover_order_variants(*, principal, search: str = "", after: UUID | None = None):
    require_capability(principal=principal, capability=Capability.ORDERS_DISCOVER)
    if not isinstance(search, str) or len(search) > 120 or search and not search.isprintable():
        raise ValueError("Bounded printable discovery required")
    if after is not None and not isinstance(after, UUID):
        raise ValueError("UUID cursor required")
    rows = Variant.objects.order_by("id")
    if search:
        rows = rows.filter(Q(sku__istartswith=search) | Q(label__istartswith=search) | Q(product__name__istartswith=search))
    if after:
        rows = rows.filter(id__gt=after)
    ids = tuple(rows.values_list("id", flat=True)[:51])
    return tuple(item for start in range(0, len(ids), 30) for item in _rows(ids[start:start + 30], lock=False))


def order_amount(*, principal, variant_id: UUID, quantity, unit: MeasurementUnit, capability: Capability):
    """Exact current-price calculation stays within Catalog ownership."""
    if capability not in _READERS:
        raise AccessDenied("Orders calculation denied")
    require_capability(principal=principal, capability=capability)
    value = _snapshots((variant_id,), lock=True)[0]
    return calculate_price(price=value.price, quantity=quantity, unit=unit).amount_ars
