"""Attributed returns against immutable original sale/tender/allocation identities."""
import hashlib
import json
import re
from decimal import Decimal
from uuid import UUID, uuid5
from django.db.models import Sum
from identity.application import require_capability
from identity.contracts import Capability
from inventory.locking import inventory_transaction
from inventory.pos_safety import isolated_sale
from inventory import sale_returns
from .contracts import PosValidationError, PosConflictError, PosNotFoundError
from .financial_contracts import ReturnedLine, Refund, DISPOSITIONS, money, cents, text, cumulative_refund
from .financial import _uuid, _previous, _finish, _session, _bump, _cash, _session_snapshot
from .models import Sale, SaleSettlement, SaleReturn, ReturnLine, RefundAllocation


def _return_snapshot(r):
    return {'id':str(r.pk),'sale_id':str(r.sale_id),'session_id':str(r.session_id),'operation_id':str(r.operation_id),
        'amount_ars':cents(r.amount_ars),'actor_id':r.actor_id,'reason':r.reason,'created_at':r.created_at.isoformat(),'provenance':'LOCAL_SIMULATED',
        'lines':[{'original_line_id':str(l.original_line_id),'quantity_base':str(l.quantity_base),'unit':l.original_line.snapshot['accounting_unit'],
                  'amount_ars':cents(l.amount_ars),'disposition':l.disposition,'stock_trace':l.stock_trace} for l in r.lines.select_related('original_line').order_by('original_line_id')],
        'refunds':[{'tender_id':str(a.original_tender_id),'amount_ars':cents(a.amount_ars),'kind':a.original_tender.kind,'provenance':a.provenance} for a in r.refunds.select_related('original_tender').order_by('original_tender_id')]}


def _calculate(sale,lines):
    if not isinstance(lines,tuple) or not 1<=len(lines)<=30 or any(not isinstance(l,ReturnedLine) for l in lines) or len({l.line_id for l in lines})!=len(lines):
        raise PosValidationError('Distinct typed return lines required')
    computed=[];total=Decimal(0)
    for line in lines:
        _uuid(line.line_id)
        if type(line.quantity_base) is not int or not 1<=line.quantity_base<=2**63-1 or line.unit not in {'EACH','G'} or line.disposition not in DISPOSITIONS:
            raise PosValidationError('Exact quantity, unit and disposition required')
        if (line.disposition=='NONE')!=(line.location_id is None):raise PosValidationError('Explicit physical return location required only for physical returns')
        if line.location_id is not None:_uuid(line.location_id)
        original=sale.lines.filter(pk=line.line_id).first()
        if original is None:raise PosValidationError('Return line must belong to original sale')
        if original.snapshot['accounting_unit']!=line.unit:raise PosValidationError('Return accounting unit differs from original sale')
        prior=original.returns.aggregate(q=Sum('quantity_base'),amount=Sum('amount_ars'))
        cumulative=(prior['q'] or 0)+line.quantity_base;original_quantity=int(original.snapshot['base_quantity'])
        if cumulative>original_quantity:raise PosConflictError('Cumulative return exceeds sold quantity')
        amount=cumulative_refund(Decimal(original.snapshot['amount_ars']),original_quantity,cumulative,prior['amount'] or Decimal(0))
        total+=amount;computed.append((line,original,amount))
    return computed,total


def _return_state(sale,lines):
    rows=[]
    for line in sale.lines.order_by('id'):
        values=line.returns.aggregate(q=Sum('quantity_base'),amount=Sum('amount_ars'))
        rows.append([str(line.pk),str(values['q'] or 0),cents(values['amount'] or Decimal(0))])
    requested=[[str(l.line_id),str(l.quantity_base),l.unit,l.disposition,str(l.location_id) if l.location_id else None] for l in sorted(lines,key=lambda l:str(l.line_id))]
    return hashlib.sha256(json.dumps({'history':rows,'lines':requested},sort_keys=True,separators=(',',':')).encode()).hexdigest()


@isolated_sale
@inventory_transaction
def preview_return(*,principal,sale_id,lines):
    require_capability(principal=principal,capability=Capability.POS_RETURN)
    sale=Sale.objects.select_for_update().filter(pk=_uuid(sale_id)).first()
    if sale is None:raise PosNotFoundError('Original sale not found')
    settlement=SaleSettlement.objects.filter(sale=sale).first()
    if settlement is None:raise PosConflictError('Historical unsettled sale has no refundable local tender')
    computed,total=_calculate(sale,lines)
    return {'sale_id':str(sale.pk),'amount_ars':cents(total),'expected_return_state':_return_state(sale,lines),
        'lines':[{'line_id':str(original.pk),'amount_ars':cents(amount),'quantity_base':str(line.quantity_base),'unit':line.unit,'disposition':line.disposition,'location_id':str(line.location_id) if line.location_id else None} for line,original,amount in computed],
        'tenders':[{'tender_id':str(t.pk),'kind':t.kind,'remaining_ars':cents(t.applied_ars-(t.refunds.aggregate(n=Sum('amount_ars'))['n'] or Decimal(0)))} for t in settlement.tenders.order_by('kind')],
        'currency':'ARS','provenance':'LOCAL_SIMULATED'}


@isolated_sale
@inventory_transaction
def return_sale(*,principal,operation_id,session_id,sale_id,lines,refunds,reason,expected_return_state):
    actor=require_capability(principal=principal,capability=Capability.POS_RETURN)
    _uuid(session_id);_uuid(sale_id);reason=text(reason)
    if not isinstance(lines,tuple) or not 1<=len(lines)<=30 or any(not isinstance(l,ReturnedLine) for l in lines):raise PosValidationError('One to thirty typed return lines required')
    if len({l.line_id for l in lines})!=len(lines):raise PosValidationError('Duplicate returned line')
    normalized=[]
    for line in sorted(lines,key=lambda l:str(l.line_id)):
        _uuid(line.line_id)
        if type(line.quantity_base) is not int or not 1<=line.quantity_base<=2**63-1 or line.unit not in {'EACH','G'} or line.disposition not in DISPOSITIONS:raise PosValidationError('Explicit exact quantity, unit and disposition required')
        if line.disposition=='NONE':
            if line.location_id is not None:raise PosValidationError('No physical return cannot assert a location')
        else:_uuid(line.location_id)
        normalized.append({'line_id':str(line.line_id),'quantity_base':str(line.quantity_base),'unit':line.unit,'disposition':line.disposition,'location_id':str(line.location_id) if line.location_id else None})
    if not isinstance(refunds,tuple) or len(refunds)>4 or any(not isinstance(r,Refund) for r in refunds) or len({r.tender_id for r in refunds})!=len(refunds):raise PosValidationError('Distinct explicit original tender refunds required')
    refund_rows=[{'tender_id':str(_uuid(r.tender_id)),'amount_ars':cents(money(r.amount_ars,positive=True))} for r in sorted(refunds,key=lambda r:str(r.tender_id))]
    if not isinstance(expected_return_state,str) or not re.fullmatch('[0-9a-f]{64}',expected_return_state):raise PosValidationError('Explicit return preview state required')
    payload={'session_id':str(session_id),'sale_id':str(sale_id),'lines':normalized,'refunds':refund_rows,'reason':reason,'expected_return_state':expected_return_state}
    digest,prior=_previous(actor,operation_id,'sale.returned',payload)
    if prior:return prior.result
    session=_session(principal,actor,session_id,states={'OPEN'})
    sale=Sale.objects.select_for_update().filter(pk=sale_id).first()
    if sale is None:raise PosNotFoundError('Original sale not found')
    settlement=SaleSettlement.objects.filter(sale=sale).first()
    if settlement is None:raise PosConflictError('Historical unsettled sales have no simulated payment to refund')
    if _return_state(sale,lines)!=expected_return_state:raise PosConflictError('Return history changed; explicitly review a new preview')
    computed,total=_calculate(sale,lines)
    if sum((Decimal(r['amount_ars']) for r in refund_rows),Decimal(0))!=total:raise PosValidationError('Explicit refund allocations must equal calculated return amount')
    allocations=[]
    for row in refund_rows:
        tender=settlement.tenders.select_for_update().filter(pk=UUID(row['tender_id'])).first()
        if tender is None:raise PosValidationError('Refund must reference an original tender')
        previous=tender.refunds.aggregate(n=Sum('amount_ars'))['n'] or Decimal(0)
        amount=Decimal(row['amount_ars'])
        if previous+amount>tender.applied_ars:raise PosConflictError('Cumulative refund exceeds original tender allocation')
        allocations.append((tender,amount))
    r=SaleReturn.objects.create(id=uuid5(operation_id,'sale-return'),sale=sale,session=session,operation_id=operation_id,actor_id=actor.actor_id,amount_ars=total,reason=reason)
    for line,original,amount in computed:
        line_id=uuid5(operation_id,str(original.pk))
        trace=[]
        if line.disposition!='NONE':
            trace=sale_returns.receive_sale_return(principal=principal,operation_id=uuid5(line_id,'inventory-return'),return_line_id=line_id,
                reservation_id=sale.reservation_id,variant_id=original.variant_id,quantity_base=line.quantity_base,disposition=line.disposition,location_id=line.location_id)
        ReturnLine.objects.create(id=line_id,sale_return=r,original_line=original,quantity_base=line.quantity_base,amount_ars=amount,disposition=line.disposition,stock_trace=trace)
    cash=Decimal(0)
    for tender,amount in allocations:
        RefundAllocation.objects.create(sale_return=r,original_tender=tender,amount_ars=amount)
        if tender.kind=='CASH':cash+=amount
    if cash:_cash(actor,session,operation_id,'CASH_REFUND',cash,reason=reason,sale_id=sale.pk,return_id=r.pk)
    _bump(session)
    return _finish(actor,operation_id,'sale.returned',digest,r.pk,{'return':_return_snapshot(r),'session':_session_snapshot(session)})
