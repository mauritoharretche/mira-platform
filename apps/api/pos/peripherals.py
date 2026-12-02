"""Isolated simulated operational commands; never acquire financial/Inventory locks."""
import hashlib
import json
import re
from uuid import UUID, uuid4, uuid5
from datetime import datetime
from decimal import Decimal
from django.db import transaction
from django.utils import timezone
from identity.application import require_capability
from identity.contracts import Capability, AccessDenied
from inventory.pos_safety import isolated_sale
from audit.application import record_pos_operational_event
from catalog.calculations import MassMeasurement
from catalog.contracts import MeasurementUnit
from catalog import pos_lookup
from .contracts import PosConflictError, PosValidationError, PosNotFoundError
from .financial_contracts import text
from .peripheral_contracts import SimulatedPrinter, SimulatedDrawer, SimulatedScale, validate_fresh, SUPPORTED_RESOLUTION_MG
from .models import (PeripheralDevice, PeripheralCommand, MeasurementCapture, InternalReceipt,
    PeripheralJob, PeripheralJobEvent, VariableLabelProfile, CashRegister, Sale, FinancialOperation)


def _uuid(v):
    if not isinstance(v,UUID):raise PosValidationError('Typed UUID required')
    return v


def _hash(v):return hashlib.sha256(json.dumps(v,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()).hexdigest()


def _prior(actor,operation_id,action,payload):
    _uuid(operation_id);digest=_hash({'actor':actor.actor_id,'action':action,'payload':payload})
    if FinancialOperation.objects.filter(pk=operation_id).exists() or Sale.objects.filter(operation_id=operation_id).exists():raise PosConflictError('Identity belongs to financial work')
    row,created=PeripheralCommand.objects.get_or_create(pk=operation_id,defaults={'actor_id':actor.actor_id,'action':action,'request_sha256':digest,'result':{}})
    if row.actor_id!=actor.actor_id or row.action!=action or row.request_sha256!=digest:raise PosConflictError('Operational identity reused')
    if not created and not row.result:raise PosConflictError('Incomplete operational record; escalate without resend')
    return digest,row.result if not created else None


def _finish(actor,operation_id,action,digest,subject_id,result):
    result={'operation_id':str(operation_id),'action':action,**result}
    if PeripheralCommand.objects.filter(pk=operation_id,actor_id=actor.actor_id,request_sha256=digest).update(result=result)!=1:raise PosConflictError('Operational identity changed')
    record_pos_operational_event(actor=actor,event_id=operation_id,subject_id=subject_id,action=action)
    return result


def _supervisor(principal):
    try:require_capability(principal=principal,capability=Capability.POS_SUPERVISE)
    except AccessDenied:return False
    return True


def _device(principal,actor,id,kind=None):
    q=PeripheralDevice.objects.select_for_update(of=('self',)).select_related('register').filter(pk=_uuid(id))
    if not _supervisor(principal):q=q.filter(register__assigned_actor_id=actor.actor_id)
    d=q.first()
    if d is None:raise PosNotFoundError('Device not found')
    if kind and d.kind!=kind:raise PosValidationError('Peripheral kind mismatch')
    return d


def _device_json(d):
    return {'id':str(d.pk),'register_id':str(d.register_id),'code':d.code,'kind':d.kind,'provenance':'SIMULATED','configured':True,'connection':d.connection,'version':str(d.version),'resolution_mg':str(d.resolution_mg),'physically_verified':False}


@isolated_sale
@transaction.atomic
def configure(*,principal,operation_id,register_id,code,kind,resolution_mg):
    actor=require_capability(principal=principal,capability=Capability.POS_PERIPHERAL_MANAGE)
    _uuid(register_id);code=text(code,40)
    if not re.fullmatch(r'[A-Z0-9_-]{1,40}',code) or kind not in {'SCANNER','SCALE','PRINTER','DRAWER'} or type(resolution_mg) is not int or resolution_mg not in SUPPORTED_RESOLUTION_MG:raise PosValidationError('Bounded fictional configuration required')
    payload={'register':str(register_id),'code':code,'kind':kind,'resolution_mg':resolution_mg};digest,prior=_prior(actor,operation_id,'peripheral.configured',payload)
    if prior:return prior
    if not CashRegister.objects.filter(pk=register_id,active=True).exists():raise PosNotFoundError('Active register not found')
    if PeripheralDevice.objects.filter(code=code).exists():raise PosConflictError('Device code exists')
    d=PeripheralDevice.objects.create(id=operation_id,register_id=register_id,code=code,kind=kind,resolution_mg=resolution_mg)
    return _finish(actor,operation_id,'peripheral.configured',digest,d.pk,{'device':_device_json(d)})


@isolated_sale
@transaction.atomic
def connection(*,principal,operation_id,device_id,expected_version,connected):
    actor=require_capability(principal=principal,capability=Capability.POS_PERIPHERAL_MANAGE)
    if type(connected) is not bool or type(expected_version) is not int or not 1<=expected_version<2**63-1:raise PosValidationError('Explicit state/version required')
    digest,prior=_prior(actor,operation_id,'peripheral.connection',{'device':str(_uuid(device_id)),'version':expected_version,'connected':connected})
    if prior:return prior
    d=_device(principal,actor,device_id)
    if d.version!=expected_version:raise PosConflictError('Device changed')
    d.connection='CONNECTED' if connected else 'DISCONNECTED';d.version+=1;d.save(update_fields=['connection','version'])
    return _finish(actor,operation_id,'peripheral.connection',digest,d.pk,{'device':_device_json(d)})


@isolated_sale
def diagnostics(*,principal):
    actor=require_capability(principal=principal,capability=Capability.POS_PERIPHERAL_READ)
    q=PeripheralDevice.objects.order_by('code')
    if not _supervisor(principal):q=q.filter(register__assigned_actor_id=actor.actor_id)
    return {'devices':[_device_json(d) for d in q[:100]],'backend':'AVAILABLE','physical_compatibility':'NOT_VERIFIED'}


def _measurement(data):
    try:
        return validate_fresh(MassMeasurement(Decimal(data['net']),MeasurementUnit(data['unit']),data['source'],datetime.fromisoformat(data['measured_at']),Decimal(data['resolution']),Decimal(data['gross']) if data.get('gross') is not None else None,Decimal(data['tare']) if data.get('tare') is not None else None),timezone.now())
    except (KeyError,TypeError,ValueError,ArithmeticError):raise PosValidationError('Invalid or expired capture; explicitly measure again') from None


@isolated_sale
@transaction.atomic
def capture(*,principal,operation_id,variant_id,data,device_id=None,stable=None):
    actor=require_capability(principal=principal,capability=Capability.POS_CAPTURE)
    _uuid(variant_id)
    if not isinstance(data,dict) or set(data)!={'net','unit','source','measured_at','resolution','gross','tare'}:raise PosValidationError('Exact measurement fields required')
    if any(not isinstance(data[k],str) or len(data[k])>40 for k in ['net','unit','source','measured_at','resolution']) or any(data[k] is not None and (not isinstance(data[k],str) or len(data[k])>30) for k in ['gross','tare']):raise PosValidationError('Bounded exact strings required')
    for k in ['net','resolution','gross','tare']:
        if data[k] is not None and not re.fullmatch(r'(?:0|[1-9][0-9]*)(?:\.[0-9]+)?',data[k]):raise PosValidationError('Canonical exact decimal required')
    digest,prior=_prior(actor,operation_id,'measurement.captured',{'variant':str(variant_id),'data':data,'device':str(device_id) if device_id else None,'stable':stable})
    if prior:return prior
    from catalog.sales import capture_variant
    capture_variant(principal=principal,variant_id=variant_id)
    m=_measurement(data);device=None
    if data['source']=='device':
        if stable is not True or device_id is None:raise PosValidationError('Stable explicit device reading required')
        device=_device(principal,actor,device_id,'SCALE')
        if device.connection!='CONNECTED':raise PosConflictError('Simulated scale disconnected')
        SimulatedScale().capture(measurement=m,device_id=device.pk,generation=device.version,stable=stable,now=timezone.now())
        if m.resolution*(1000 if m.unit is MeasurementUnit.G else 1_000_000)!=device.resolution_mg:raise PosValidationError('Configured resolution mismatch')
    elif data['source']!='manual' or device_id is not None or stable is not None:raise PosValidationError('Manual/device provenance mismatch')
    snapshot={**data,'validity':'VALID','stable':stable,'provenance':'SIMULATED' if device else 'MANUAL','device_id':str(device.pk) if device else None,'device_version':str(device.version) if device else None}
    c=MeasurementCapture.objects.create(id=operation_id,actor_id=actor.actor_id,variant_id=variant_id,device=device,device_version=device.version if device else None,data=snapshot,request_sha256=_hash(snapshot))
    return _finish(actor,operation_id,'measurement.captured',digest,c.pk,{'capture':{'id':str(c.pk),'variant_id':str(variant_id),**snapshot}})


def claim_measurement(*,actor,variant_id,measurement,quote_id):
    """Called after the unchanged Inventory gate/Catalog locks, in the quote transaction."""
    validate_fresh(measurement,timezone.now())
    capture_id=getattr(measurement,'capture_id',None)
    if capture_id is None:
        if measurement.source!='manual':raise PosValidationError('Device capture identity required')
        # Legacy explicit manual payloads remain accepted; their exact timestamp/data
        # identifies one observation and cannot be reused as a new quotation.
        data={'net':str(measurement.net),'unit':measurement.unit.value,'source':'manual','measured_at':measurement.measured_at.isoformat(),'resolution':str(measurement.resolution),'gross':str(measurement.gross) if measurement.gross is not None else None,'tare':str(measurement.tare) if measurement.tare is not None else None}
        capture_id=uuid5(UUID('5f790aec-6694-4503-937e-3183ac3ea34f'),_hash({'actor':actor.actor_id,'variant':str(variant_id),'data':data}))
        row,created=MeasurementCapture.objects.get_or_create(pk=capture_id,defaults={'actor_id':actor.actor_id,'variant_id':variant_id,'data':{**data,'validity':'VALID','provenance':'MANUAL','device_id':None,'device_version':None,'stable':None},'request_sha256':_hash(data)})
        if created:record_pos_operational_event(actor=actor,event_id=capture_id,subject_id=capture_id,action='measurement.captured')
    row=MeasurementCapture.objects.select_for_update().filter(pk=_uuid(capture_id),actor_id=actor.actor_id,variant_id=variant_id).first()
    if row is None or row.consumed or (row.quote_id is not None and row.quote_id!=quote_id):raise PosConflictError('Capture already used or unavailable; explicitly recapture')
    _check_capture(row)
    for key,value in {'net':measurement.net,'resolution':measurement.resolution,'gross':measurement.gross,'tare':measurement.tare}.items():
        actual=Decimal(row.data[key]) if row.data.get(key) is not None else None
        if actual!=value:raise PosValidationError('Capture values changed')
    if row.data['unit']!=measurement.unit.value or row.data['source']!=measurement.source or datetime.fromisoformat(row.data['measured_at'])!=measurement.measured_at:raise PosValidationError('Capture provenance changed')
    return row


def _check_capture(row):
    _measurement(row.data)
    if row.data.get('validity')!='VALID':raise PosConflictError('Capture invalid')
    if row.device_id:
        d=PeripheralDevice.objects.select_for_update().get(pk=row.device_id)
        if d.connection!='CONNECTED' or d.version!=row.device_version:raise PosConflictError('Capture invalidated by device connection change')


def validate_quote_measurements(quote,*,consume):
    for row in MeasurementCapture.objects.select_for_update().filter(quote=quote).order_by('id'):
        if row.consumed:raise PosConflictError('Capture consumed')
        try:_check_capture(row)
        except PosValidationError:raise PosConflictError('Measurement expired; explicitly recapture and re-quote') from None
        if consume:row.consumed=True;row.save(update_fields=['consumed'])
    expected=sum(line.get('measurement') is not None for line in quote.snapshot['lines'])
    if MeasurementCapture.objects.filter(quote=quote).count()!=expected:raise PosConflictError('Quote measurement linkage unavailable')


@isolated_sale
@transaction.atomic
def receipt(*,principal,sale_id,prepare=False):
    actor=require_capability(principal=principal,capability=Capability.POS_PRINT)
    q=Sale.objects.select_for_update().filter(pk=_uuid(sale_id))
    if not _supervisor(principal):q=q.filter(actor_id=actor.actor_id)
    s=q.first()
    if s is None:raise PosNotFoundError('Sale not found')
    r=InternalReceipt.objects.filter(sale=s).first()
    if r is None:
        if not prepare:raise PosNotFoundError('Receipt not prepared')
        from .application import _sale_snapshot
        from .financial import _settlement_snapshot
        settled=getattr(s,'local_settlement',None)
        snapshot={'sale':_sale_snapshot(s),'settlement':_settlement_snapshot(settled) if settled else None,'register':{'id':FinancialOperation.objects.get(operation_id=s.operation_id).result['session']['register_id'],'code':FinancialOperation.objects.get(operation_id=s.operation_id).result['session']['register_code']} if settled else None,'notice':'NON-FISCAL · TEST OPERATION · NOT PROOF OF REAL PAYMENT','time_zone':'UTC'}
        # Use the immutable settlement operation snapshot, never a renamed register label.
        rid=uuid5(s.pk,'internal-non-fiscal-receipt')
        r=InternalReceipt.objects.create(id=rid,sale=s,snapshot=snapshot,sha256=_hash(snapshot))
        record_pos_operational_event(actor=actor,event_id=rid,subject_id=rid,action='receipt.created')
    return {'id':str(r.pk),'sha256':r.sha256,'snapshot':r.snapshot}


def _job_json(job):
    return {'id':str(job.pk),'device_id':str(job.device_id),'register_id':str(job.device.register_id),'receipt_id':str(job.receipt_id) if job.receipt_id else None,'actor_id':job.actor_id,'sale_id':str(job.receipt.sale_id) if job.receipt_id else str(job.sale_id) if job.sale_id else None,'kind':job.kind,'state':job.state,'reason':job.reason,'previous_id':str(job.previous_id) if job.previous_id else None,'provenance':'SIMULATED','physically_verified':False,'events':[{'state':e.state,'at':e.created_at.isoformat(),'actor_id':e.actor_id,'evidence':e.evidence} for e in job.events.order_by('sequence')]}


@isolated_sale
@transaction.atomic
def submit_output(*,principal,operation_id,device_id,kind,scenario,reason,receipt_id=None,previous_id=None,sale_id=None):
    actor=require_capability(principal=principal,capability=Capability.POS_PRINT if kind=='PRINT' else Capability.POS_DRAWER)
    if kind not in {'PRINT','DRAWER'}:raise PosValidationError('Allowlisted output required')
    reason=text(reason);digest,prior=_prior(actor,operation_id,'output.requested',{'device':str(_uuid(device_id)),'kind':kind,'scenario':scenario,'reason':reason,'receipt':str(receipt_id) if receipt_id else None,'previous':str(previous_id) if previous_id else None,'sale':str(sale_id) if sale_id else None})
    if prior:return prior
    r=None;previous=None
    if kind=='PRINT':
        r=InternalReceipt.objects.select_for_update(of=('self',)).select_related('sale').filter(pk=_uuid(receipt_id)).first()
        if r is None or (r.sale.actor_id!=actor.actor_id and not _supervisor(principal)):raise PosNotFoundError('Receipt not found')
        if PeripheralJob.objects.filter(receipt=r).count()>=1000:raise PosConflictError('Receipt print history bound reached')
        predecessors=PeripheralJob.objects.filter(receipt=r,previous__isnull=False).values('previous_id')
        last=PeripheralJob.objects.filter(receipt=r).exclude(pk__in=predecessors).first()
        if last:
            if last.state in {'UNKNOWN','REQUESTED','SUBMITTED'}:raise PosConflictError('Resolve unknown print before explicit reprint')
            if previous_id!=last.pk:raise PosConflictError('Reprint requires explicit last-job reference')
            previous=last
        elif previous_id is not None:raise PosValidationError('Previous print not found')
    elif receipt_id is not None or previous_id is not None:raise PosValidationError('Drawer has no print/reprint reference')
    d=_device(principal,actor,device_id,'PRINTER' if kind=='PRINT' else 'DRAWER')
    if d.connection!='CONNECTED':raise PosConflictError('Simulated device disconnected')
    if PeripheralJob.objects.filter(device=d,state__in=['UNKNOWN','REQUESTED','SUBMITTED']).exists():raise PosConflictError('Unresolved output; do not resend')
    if kind=='DRAWER' and sale_id is not None:
        from .models import SaleSettlement
        sale=SaleSettlement.objects.filter(sale_id=_uuid(sale_id),session__register_id=d.register_id,actor_id=actor.actor_id).first()
        if sale is None or not sale.tenders.filter(kind='CASH',applied_ars__gt=0).exists():raise PosValidationError('Cash-sale drawer requires this register cash settlement')
    job=PeripheralJob.objects.create(id=operation_id,device=d,receipt=r,actor_id=actor.actor_id,kind=kind,reason=reason,previous=previous,sale_id=sale_id)
    for sequence,state in enumerate(['REQUESTED','SUBMITTED',(SimulatedPrinter() if kind=='PRINT' else SimulatedDrawer()).submit(scenario=scenario).state],1):
        job.state=state;job.save(update_fields=['state']);PeripheralJobEvent.objects.create(job=job,command_id=operation_id,state=state,actor_id=actor.actor_id,sequence=sequence)
    return _finish(actor,operation_id,'output.requested',digest,job.pk,{'job':_job_json(job)})


@isolated_sale
@transaction.atomic
def resolve_output(*,principal,operation_id,job_id,observed,reason):
    actor=require_capability(principal=principal,capability=Capability.POS_OUTPUT_RESOLVE)
    reason=text(reason,200)
    if observed not in {'CONFIRMED','FAILED'}:raise PosValidationError('Explicit simulated observation required')
    digest,prior=_prior(actor,operation_id,'output.resolved',{'job':str(_uuid(job_id)),'observed':observed,'reason':reason})
    if prior:return prior
    job=PeripheralJob.objects.select_for_update().filter(pk=job_id,actor_id=actor.actor_id).first()
    if job is None:raise PosNotFoundError('Output not found')
    if job.state!='UNKNOWN':raise PosConflictError('Only unknown output can be resolved')
    job.state=observed;job.save(update_fields=['state']);PeripheralJobEvent.objects.create(job=job,command_id=operation_id,state=observed,actor_id=actor.actor_id,sequence=job.events.count()+1,evidence='SIMULATED operator observation: '+reason)
    return _finish(actor,operation_id,'output.resolved',digest,job.pk,{'job':_job_json(job)})


@isolated_sale
def operation(*,principal,operation_id):
    actor=require_capability(principal=principal,capability=Capability.POS_PERIPHERAL_READ)
    row=PeripheralCommand.objects.filter(pk=_uuid(operation_id),actor_id=actor.actor_id).first()
    if row is None:raise PosNotFoundError('Operation not observed; absence is not failure')
    return row.result


@isolated_sale
@transaction.atomic
def output_history(*,principal,device_id=None,receipt_id=None,after=None):
    actor=require_capability(principal=principal,capability=Capability.POS_PERIPHERAL_READ)
    if device_id is None and receipt_id is None:raise PosValidationError('Explicit device or receipt scope required')
    q=PeripheralJob.objects.filter(actor_id=actor.actor_id)
    if device_id is not None:
        d=_device(principal,actor,device_id);q=q.filter(device=d)
    if receipt_id is not None:q=q.filter(receipt_id=_uuid(receipt_id))
    latest=None
    if receipt_id is not None:
        predecessors=q.filter(previous__isnull=False).values('previous_id')
        latest=q.exclude(pk__in=predecessors).first()
    else:latest=q.filter(state__in=['UNKNOWN','REQUESTED','SUBMITTED']).first()
    if after is not None:q=q.filter(pk__lt=_uuid(after))
    rows=list(q.order_by('-id')[:51])
    return {'jobs':[_job_json(j) for j in rows[:50]],'latest':_job_json(latest) if latest else None,'next_cursor':str(rows[49].pk) if len(rows)>50 else None}
