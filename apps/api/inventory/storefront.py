"""Public-safe boolean requestability; no allocation or physical count DTO."""
from uuid import UUID
from identity.guest_safety import isolated_storefront
from .contracts import InventoryUnit, InventoryValidationError
from .locking import inventory_transaction
from .reservations import _availability
from django.utils import timezone


@isolated_storefront
@inventory_transaction
def requestability(*,variant_id,quantity,unit):
    if not isinstance(variant_id,UUID) or type(quantity) is not int or not 1<=quantity<=2**63-1 or unit not in ('EACH','G'):
        raise InventoryValidationError('Bounded typed requestability query required')
    value=_availability(variant_id,timezone.now())
    return value.unit==InventoryUnit(unit) and value.available>=quantity
