"""Inventory-owned physical returns. Never reopen reservations or create sellable stock."""
from uuid import UUID, uuid5
from django.db import transaction
from django.db.models import Sum
from identity.application import require_capability
from identity.contracts import Capability
from .pos_safety import isolated_sale
from .locking import lock_inventory
from .contracts import InventoryValidationError, StockConflictError, StockMovementKind
from .application import _append, _quantity
from .lot_application import _event
from .models import (StockPosition, StockLot, StockLotBalance, StockLocation, ReservationAllocation, ReturnedStockAllocation)
from .reservations import _operation, _save_operation


@isolated_sale
def receive_sale_return(*, principal: object, operation_id: UUID, return_line_id: UUID,
                        reservation_id: UUID, variant_id: UUID, quantity_base: int, disposition: str, location_id: UUID) -> list:
    actor=require_capability(principal=principal,capability=Capability.POS_RETURN)
    if not transaction.get_connection("default").in_atomic_block:
        raise RuntimeError("Physical return requires caller transaction")
    lock_inventory()
    if any(not isinstance(v,UUID) for v in (operation_id,return_line_id,reservation_id,variant_id,location_id)):
        raise InventoryValidationError("Typed return references required")
    _quantity(quantity_base,positive=True)
    if disposition not in {"PENDING_INSPECTION","UNSUITABLE"}:raise InventoryValidationError("Physical disposition required")
    payload={"return_line_id":str(return_line_id),"reservation_id":str(reservation_id),"variant_id":str(variant_id),"quantity_base":str(quantity_base),"disposition":disposition,"location_id":str(location_id)}
    digest,prior=_operation(actor,operation_id,"pos.return",payload)
    if prior:return prior.result['allocations']
    allocations=list(ReservationAllocation.objects.filter(reservation_id=reservation_id,reservation__state="CONSUMED",balance__lot__variant_id=variant_id,stock_movement_id__isnull=False).select_related('balance__lot','balance__location').order_by('id'))
    if not allocations:raise InventoryValidationError("Consumed original allocations required")
    location=StockLocation.objects.filter(pk=location_id,active=True).first()
    if location is None:raise InventoryValidationError('Explicit active return location required')
    selected=[];remaining=quantity_base
    for a in allocations:
        returned=a.physical_returns.aggregate(q=Sum('quantity'))['q'] or 0
        count=min(remaining,a.quantity-returned)
        if count>0:selected.append((a,count));remaining-=count
        if not remaining:break
    if remaining:raise StockConflictError("Physical return exceeds consumed original allocations")
    position=StockPosition.objects.select_for_update().get(variant_id=variant_id)
    before=position.on_hand;_quantity(before+quantity_base)
    if position.version==2**63-1:raise InventoryValidationError("Stock version exhausted")
    position.on_hand+=quantity_base;position.version+=1;position.save(update_fields=['on_hand','version','updated_at'])
    movement=_append(actor=actor,position=position,before=before,delta=quantity_base,kind=StockMovementKind.RETURN,reason="POS physical return pending safety verification")
    # A distinct current observation keeps the original lot/reservation immutable.
    lot=StockLot.objects.create(id=uuid5(return_line_id,'physical-lot'),variant_id=variant_id,code='RETURN-'+str(return_line_id),status='QUARANTINE' if disposition=='PENDING_INSPECTION' else 'BLOCKED',expires_on=None)
    _event(actor,'lot.created',lot=lot,reason='Current return observation; source allocation is retained separately')
    result=[]
    for allocation,count in selected:
        balance,created=StockLotBalance.objects.get_or_create(lot=lot,location_id=location.pk,defaults={'quantity':0})
        balance.quantity=_quantity(balance.quantity+count);balance.save(update_fields=['quantity'])
        row=ReturnedStockAllocation.objects.create(operation_id=operation_id,return_line_id=return_line_id,original_allocation=allocation,returned_balance=balance,quantity=count,disposition=disposition,stock_movement_id=movement.pk)
        _event(actor,'lot.received',lot=lot,location=location,quantity=count,movement_id=movement.pk,reason='Physical return; not approved for commercial allocation')
        result.append({'id':str(row.pk),'original_allocation_id':str(allocation.pk),'original_lot_id':str(allocation.balance.lot_id),'returned_lot_id':str(lot.pk),'location_id':str(balance.location_id),'quantity_base':str(count),'unit':position.accounting_unit,'status':lot.status,'stock_movement_id':str(movement.pk)})
    _save_operation(actor,operation_id,'pos.return',digest,{'allocations':result})
    return result


@isolated_sale
def list_return_locations(*, principal: object) -> dict:
    require_capability(principal=principal,capability=Capability.POS_RETURN)
    return {'items':[{'id':str(l.pk),'code':l.code,'name':l.name} for l in StockLocation.objects.filter(active=True).order_by('code')[:100]],'limit':100}
