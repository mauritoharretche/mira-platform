"""Local financial commands. All writers share Inventory's existing pilot gate.

Lock order: inventory gate -> register/session -> sale/quote -> ordered Catalog
rows -> Inventory rows. No reverse dependency or external call is introduced.
"""
import hashlib
import json
from decimal import Decimal
from uuid import UUID

from django.db.models import Sum, Q
from django.utils import timezone
from audit import application as audit_application
from identity.application import require_capability, validate_register_operator
from identity.contracts import Capability, AccessDenied
from inventory.locking import inventory_transaction
from inventory.pos_safety import isolated_sale
from . import application
from .contracts import PosConflictError, PosNotFoundError, PosValidationError, MAX_MONEY
from .financial_contracts import money, cents, text, version, normalize_tenders
from .models import (CashRegister, CashSession, FinancialOperation, CashLedgerEntry,
    SaleSettlement, TenderAllocation, CashCount, SessionClosing, Sale, SaleReturn, RefundAllocation)


def _uuid(value):
    return application._uuid(value)


def _previous(actor, operation_id, action, payload):
    _uuid(operation_id)
    digest=hashlib.sha256(json.dumps({'actor':actor.actor_id,'action':action,'payload':payload},sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()).hexdigest()
    prior=FinancialOperation.objects.filter(pk=operation_id).first()
    if prior:
        if prior.actor_id!=actor.actor_id or prior.action!=action or prior.request_sha256!=digest:
            raise PosConflictError('Operation identity reused with changed actor/action/payload')
    elif Sale.objects.filter(operation_id=operation_id).exists():
        raise PosConflictError('Operation identity already used by a sale')
    return digest,prior


def _finish(actor, operation_id, action, digest, subject_id, result):
    result={'operation_id':str(operation_id),'action':action,**result}
    FinancialOperation.objects.create(operation_id=operation_id,action=action,actor_id=actor.actor_id,request_sha256=digest,result=result)
    audit_application.record_pos_financial_event(actor=actor,operation_id=operation_id,subject_id=subject_id,action=action)
    return result


def _supervisor(principal):
    try:require_capability(principal=principal,capability=Capability.POS_SUPERVISE)
    except AccessDenied:return False
    return True


def _session(principal,actor,session_id,*,states=None):
    query=CashSession.objects.select_for_update().filter(pk=_uuid(session_id))
    if not _supervisor(principal):query=query.filter(responsible_actor_id=actor.actor_id)
    found=query.first()
    if found is None:raise PosNotFoundError('Cash session not found')
    if states and found.state not in states:raise PosConflictError('Cash session is not open for this operation')
    return found


def _bump(session):
    if session.version==2**63-1:raise PosValidationError('Session version exhausted')
    for query,field in [(session.settlements,'amount_ars'),(session.returns,'amount_ars')]:
        if (query.aggregate(n=Sum(field))['n'] or Decimal(0))>Decimal(MAX_MONEY):raise PosConflictError('Session monetary summary bound exceeded')
    if any(r['amount']>Decimal(MAX_MONEY) for r in session.ledger.values('kind').annotate(amount=Sum('amount_ars'))):raise PosConflictError('Session ledger summary bound exceeded')
    session.version+=1
    session.save(update_fields=['version','state','closed_at','closed_by'])


def _expected(session):
    rows=session.ledger.values('direction').annotate(amount=Sum('amount_ars'))
    total=sum((row['amount'] if row['direction']=='IN' else -row['amount'] for row in rows),Decimal(0))
    if not 0<=total<=Decimal(MAX_MONEY):raise PosConflictError('Cash balance outside bounds')
    return total


def _cash(actor,session,operation_id,kind,amount,*,reason=None,sale_id=None,return_id=None):
    CashLedgerEntry.objects.create(session=session,operation_id=operation_id,kind=kind,
        direction='OUT' if kind in {'CASH_REFUND','WITHDRAWAL'} else 'IN',amount_ars=amount,actor_id=actor.actor_id,reason=reason,sale_id=sale_id,return_id=return_id)
    _expected(session)


def _register_snapshot(r):
    return {'id':str(r.pk),'code':r.code,'name':r.name,'assigned_actor_id':r.assigned_actor_id,'active':r.active,'version':str(r.version)}


def _session_snapshot(session):
    return {'id':str(session.pk),'register_id':str(session.register_id),'register_code':session.register.code,'register_name':session.register.name,'responsible_actor_id':session.responsible_actor_id,
        'state':session.state,'version':str(session.version),'opening_ars':cents(session.opening_ars),'opened_at':session.opened_at.isoformat(),
        'opened_by':session.opened_by,'closed_at':session.closed_at.isoformat() if session.closed_at else None,'closed_by':session.closed_by}


def _settlement_snapshot(settlement):
    return {'id':str(settlement.pk),'sale_id':str(settlement.sale_id),'session_id':str(settlement.session_id),
        'amount_ars':cents(settlement.amount_ars),'currency':'ARS','provenance':settlement.provenance,'created_at':settlement.created_at.isoformat(),
        'tenders':[{'id':str(t.pk),'kind':t.kind,'applied_ars':cents(t.applied_ars),'received_ars':cents(t.received_ars),'change_ars':cents(t.change_ars),'provenance':t.provenance} for t in settlement.tenders.order_by('kind')]}


@isolated_sale
@inventory_transaction
def save_register(*,principal,operation_id,code,name,assigned_actor_id,active,register_id=None,expected_version=None):
    actor=require_capability(principal=principal,capability=Capability.POS_REGISTER_ADMIN)
    code,name=text(code,40).upper(),text(name,120)
    assigned_actor_id=validate_register_operator(principal=principal,actor_id=assigned_actor_id)
    if type(active) is not bool:raise PosValidationError('Explicit register active state required')
    if register_id is not None:_uuid(register_id);version(expected_version)
    elif expected_version is not None:raise PosValidationError('New register expects no version')
    payload={'code':code,'name':name,'assigned_actor_id':assigned_actor_id,'active':active,'register_id':str(register_id) if register_id else None,'expected_version':expected_version}
    digest,prior=_previous(actor,operation_id,'register.saved',payload)
    if prior:return prior.result
    if CashRegister.objects.filter(code=code).exclude(pk=register_id).exists():raise PosConflictError('Register code already exists')
    if register_id:
        r=CashRegister.objects.select_for_update().filter(pk=register_id).first()
        if r is None:raise PosNotFoundError('Register not found')
        if r.version!=expected_version:raise PosConflictError('Register changed')
        if r.sessions.filter(state__in=['OPEN','COUNTED']).exists():raise PosConflictError('Close active session before changing register')
        if r.version==2**63-1:raise PosValidationError('Register version exhausted')
        r.code,r.name,r.assigned_actor_id,r.active,r.version=code,name,assigned_actor_id,active,r.version+1
        r.save()
    else:r=CashRegister.objects.create(code=code,name=name,assigned_actor_id=assigned_actor_id,active=active)
    return _finish(actor,operation_id,'register.saved',digest,r.pk,{'register':_register_snapshot(r)})


@isolated_sale
@inventory_transaction
def open_session(*,principal,operation_id,register_id,opening_ars):
    actor=require_capability(principal=principal,capability=Capability.POS_SESSION_OPEN)
    _uuid(register_id);amount=money(opening_ars)
    digest,prior=_previous(actor,operation_id,'session.opened',{'register_id':str(register_id),'opening_ars':cents(amount)})
    if prior:return prior.result
    query=CashRegister.objects.select_for_update().filter(pk=register_id)
    if not _supervisor(principal):query=query.filter(assigned_actor_id=actor.actor_id)
    r=query.first()
    if r is None:raise PosNotFoundError('Register not found')
    if not r.active or r.sessions.filter(state__in=['OPEN','COUNTED']).exists():raise PosConflictError('Register inactive or already open')
    s=CashSession.objects.create(register=r,operation_id=operation_id,responsible_actor_id=r.assigned_actor_id,opening_ars=amount,opened_by=actor.actor_id)
    _cash(actor,s,operation_id,'OPENING',amount)
    return _finish(actor,operation_id,'session.opened',digest,s.pk,{'session':_session_snapshot(s)})


@isolated_sale
@inventory_transaction
def settle_sale(*,principal,operation_id,session_id,quote_id,tenders):
    actor=require_capability(principal=principal,capability=Capability.POS_SETTLE)
    _uuid(session_id);_uuid(quote_id);normalized=normalize_tenders(tenders)
    payload={'session_id':str(session_id),'quote_id':str(quote_id),'tenders':normalized}
    digest,prior=_previous(actor,operation_id,'sale.settled',payload)
    if prior:return prior.result
    session=_session(principal,actor,session_id,states={'OPEN'})
    q=application._quote(actor,quote_id,lock=True)
    total=money(q.snapshot['total_ars'],positive=True)
    if sum((Decimal(t['applied_ars']) for t in normalized),Decimal(0))!=total:raise PosValidationError('Tender allocations must equal authoritative total')
    sale=application._commit_quote(principal=principal,actor=actor,operation_id=operation_id,quote_id=quote_id,settled=True)
    settlement=SaleSettlement.objects.create(sale_id=UUID(sale['id']),session=session,operation_id=operation_id,actor_id=actor.actor_id,amount_ars=total)
    for t in normalized:
        TenderAllocation.objects.create(settlement=settlement,**t)
        if t['kind']=='CASH':_cash(actor,session,operation_id,'CASH_SALE',Decimal(t['applied_ars']),sale_id=settlement.sale_id)
    _bump(session)
    return _finish(actor,operation_id,'sale.settled',digest,settlement.pk,{'sale':sale,'settlement':_settlement_snapshot(settlement),'session':_session_snapshot(session)})


@isolated_sale
@inventory_transaction
def move_cash(*,principal,operation_id,session_id,kind,amount_ars,reason,expected_version):
    actor=require_capability(principal=principal,capability=Capability.POS_CASH_MOVE)
    _uuid(session_id);version(expected_version);amount=money(amount_ars,positive=True);reason=text(reason)
    if kind not in {'DEPOSIT','WITHDRAWAL'}:raise PosValidationError('Explicit deposit/withdrawal required')
    action='cash.deposited' if kind=='DEPOSIT' else 'cash.withdrawn'
    payload={'session_id':str(session_id),'kind':kind,'amount_ars':cents(amount),'reason':reason,'expected_version':expected_version}
    digest,prior=_previous(actor,operation_id,action,payload)
    if prior:return prior.result
    session=_session(principal,actor,session_id,states={'OPEN'})
    if session.version!=expected_version:raise PosConflictError('Session changed')
    _cash(actor,session,operation_id,kind,amount,reason=reason);_bump(session)
    return _finish(actor,operation_id,action,digest,session.pk,{'session':_session_snapshot(session)})


@isolated_sale
@inventory_transaction
def count_cash(*,principal,operation_id,session_id,counted_ars,expected_version):
    actor=require_capability(principal=principal,capability=Capability.POS_COUNT)
    _uuid(session_id);version(expected_version);amount=money(counted_ars)
    payload={'session_id':str(session_id),'counted_ars':cents(amount),'expected_version':expected_version}
    digest,prior=_previous(actor,operation_id,'session.counted',payload)
    if prior:return prior.result
    session=_session(principal,actor,session_id,states={'OPEN','COUNTED'})
    if session.version!=expected_version:raise PosConflictError('Session changed')
    session.state='COUNTED';_bump(session)
    count=CashCount.objects.create(session=session,operation_id=operation_id,actor_id=actor.actor_id,session_version=session.version,counted_ars=amount)
    return _finish(actor,operation_id,'session.counted',digest,count.pk,{'session':_session_snapshot(session),'count':{'id':str(count.pk),'counted_ars':cents(amount),'session_version':str(session.version)}})


def _reconciliation(session,count):
    expected=_expected(session);variance=count.counted_ars-expected
    entries={r['kind']:cents(r['amount']) for r in session.ledger.values('kind').annotate(amount=Sum('amount_ars'))}
    sales=list(session.settlements.values('tenders__kind').annotate(amount=Sum('tenders__applied_ars')))
    refunds=list(RefundAllocation.objects.filter(sale_return__session=session).values('original_tender__kind').annotate(amount=Sum('amount_ars')))
    return {'opening_ars':cents(session.opening_ars),'ledger_by_kind':entries,'expected_ars':cents(expected),'counted_ars':cents(count.counted_ars),'variance_ars':cents(variance),
        'sales_count':session.settlements.count(),'sales_ars':cents(session.settlements.aggregate(n=Sum('amount_ars'))['n'] or Decimal(0)),
        'returns_count':session.returns.count(),'returns_ars':cents(session.returns.aggregate(n=Sum('amount_ars'))['n'] or Decimal(0)),
        'tender_sales':{r['tenders__kind']:cents(r['amount']) for r in sales if r['tenders__kind']},
        'tender_refunds':{r['original_tender__kind']:cents(r['amount']) for r in refunds},'currency':'ARS','provenance':'LOCAL_SIMULATED'}


@isolated_sale
@inventory_transaction
def close_session(*,principal,operation_id,session_id,count_id,expected_version,reason):
    actor=require_capability(principal=principal,capability=Capability.POS_CLOSE)
    _uuid(session_id);_uuid(count_id);version(expected_version)
    if reason:reason=text(reason)
    elif reason!='':raise PosValidationError('Explicit discrepancy explanation required')
    payload={'session_id':str(session_id),'count_id':str(count_id),'expected_version':expected_version,'reason':reason}
    digest,prior=_previous(actor,operation_id,'session.closed',payload)
    if prior:return prior.result
    session=_session(principal,actor,session_id,states={'COUNTED'})
    if session.version!=expected_version:raise PosConflictError('Session changed')
    count=session.counts.filter(pk=count_id,session_version=session.version).first()
    if count is None:raise PosConflictError('Review the latest blind count before closing')
    snapshot=_reconciliation(session,count)
    if snapshot['variance_ars']!='0.00' and not reason:raise PosValidationError('Explain and explicitly review the cash discrepancy')
    session.state='CLOSED';session.closed_at=timezone.now();session.closed_by=actor.actor_id;_bump(session)
    snapshot.update({'register_id':str(session.register_id),'register_code':session.register.code,'register_name':session.register.name,'reason':reason,'count_id':str(count.pk),'counted_by':count.actor_id,'counted_at':count.created_at.isoformat(),
        'opening_operator':session.opened_by,'responsible_operator':session.responsible_actor_id,'opened_at':session.opened_at.isoformat(),'closed_by':actor.actor_id,'closed_at':session.closed_at.isoformat()})
    closing=SessionClosing.objects.create(session=session,count=count,operation_id=operation_id,actor_id=actor.actor_id,snapshot=snapshot)
    return _finish(actor,operation_id,'session.closed',digest,closing.pk,{'session':_session_snapshot(session),'closing':snapshot})


@isolated_sale
def list_registers(*,principal):
    actor=require_capability(principal=principal,capability=Capability.POS_SESSION_READ)
    q=CashRegister.objects.order_by('code')
    try:require_capability(principal=principal,capability=Capability.POS_SUPERVISE)
    except AccessDenied:q=q.filter(assigned_actor_id=actor.actor_id)
    return {'items':[_register_snapshot(r) for r in q[:100]],'limit':100}


@isolated_sale
def list_sessions(*,principal):
    actor=require_capability(principal=principal,capability=Capability.POS_SESSION_READ)
    q=CashSession.objects.select_related('register').order_by('-opened_at','-id')
    try:require_capability(principal=principal,capability=Capability.POS_SUPERVISE)
    except AccessDenied:q=q.filter(responsible_actor_id=actor.actor_id)
    return {'items':[_session_snapshot(s) for s in q[:100]],'limit':100}


@isolated_sale
@inventory_transaction
def read_session(*,principal,session_id):
    actor=require_capability(principal=principal,capability=Capability.POS_SESSION_READ)
    session=_session(principal,actor,session_id)
    result={'session':_session_snapshot(session)}
    count=session.counts.order_by('-session_version').first()
    if count:result['count']={'id':str(count.pk),'counted_ars':cents(count.counted_ars),'session_version':str(count.session_version)}
    if session.state=='CLOSED':
        try:require_capability(principal=principal,capability=Capability.POS_CLOSE)
        except AccessDenied:
            try:require_capability(principal=principal,capability=Capability.POS_FINANCIAL_HISTORY)
            except AccessDenied:pass
            else:result['closing']=session.closing.snapshot
        else:result['closing']=session.closing.snapshot
    elif count:
        try:require_capability(principal=principal,capability=Capability.POS_CLOSE)
        except AccessDenied:pass
        else:result['review']=_reconciliation(session,count)
    try:require_capability(principal=principal,capability=Capability.POS_FINANCIAL_HISTORY)
    except AccessDenied:pass
    else:
        result['expected_ars']=cents(_expected(session))
        result['ledger']=[{'id':str(e.pk),'operation_id':str(e.operation_id),'kind':e.kind,'direction':e.direction,'amount_ars':cents(e.amount_ars),'actor_id':e.actor_id,'reason':e.reason,'created_at':e.created_at.isoformat()} for e in session.ledger.order_by('-created_at','-id')[:100]]
    return result


@isolated_sale
def lookup_financial_operation(*,principal,operation_id):
    actor=require_capability(principal=principal,capability=Capability.POS_RECOVER)
    row=FinancialOperation.objects.filter(pk=_uuid(operation_id),actor_id=actor.actor_id).first()
    if row is None:raise PosNotFoundError('Not observed; absence does not prove failure')
    return row.result


@isolated_sale
def sale_financials(*,principal,sale_id):
    require_capability(principal=principal,capability=Capability.POS_FINANCIAL_HISTORY)
    sale=Sale.objects.filter(pk=_uuid(sale_id)).first()
    if sale is None:raise PosNotFoundError('Sale not found')
    settlement=SaleSettlement.objects.filter(sale=sale).first()
    from .returns import _return_snapshot
    return {'sale':application._sale_snapshot(sale),'settlement':_settlement_snapshot(settlement) if settlement else None,
        'returns':[_return_snapshot(r) for r in sale.returns.order_by('created_at','id')[:100]]}


@isolated_sale
def financial_history(*,principal,after=None):
    require_capability(principal=principal,capability=Capability.POS_FINANCIAL_HISTORY)
    rows=SaleSettlement.objects.order_by('-created_at','-id')
    if after:
        anchor=SaleSettlement.objects.filter(pk=_uuid(after)).first()
        if anchor is None:raise PosValidationError('Invalid financial history cursor')
        rows=rows.filter(Q(created_at__lt=anchor.created_at)|Q(created_at=anchor.created_at,id__lt=anchor.pk))
    page=list(rows[:51])
    return {'items':[{'id':str(s.pk),'sale_id':str(s.sale_id),'session_id':str(s.session_id),'actor_id':s.actor_id,'amount_ars':cents(s.amount_ars),'created_at':s.created_at.isoformat(),'provenance':'LOCAL_SIMULATED'} for s in page[:50]],'next_cursor':str(page[49].pk) if len(page)>50 else None}
