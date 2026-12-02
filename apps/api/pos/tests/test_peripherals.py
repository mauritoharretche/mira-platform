"""PostgreSQL-backed simulated operational effects, independent financial invariants."""
from dataclasses import asdict
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch
from uuid import UUID,uuid4
from django.test import TestCase
from django.utils import timezone
from catalog.calculations import MassMeasurement
from catalog.contracts import MeasurementUnit as Unit
from catalog.models import Variant
from catalog.pos_lookup import register_lookup
from identity.contracts import AccessDenied
from inventory.models import StockMovement,StockPosition
from pos import application as sale_app,financial,peripherals as p,labels
from pos.contracts import CartLine,PosConflictError,PosValidationError,PosNotFoundError
from pos.peripheral_contracts import CapturedMeasurement,DeterministicSimulator
from pos.models import (MeasurementCapture,InternalReceipt,PeripheralDevice,PeripheralCommand,PeripheralJob,
    Sale,SaleSettlement,TenderAllocation,CashLedgerEntry)
from audit.models import PosOperationalAuditEntry
from .test_financial import FinancialFixture


class PeripheralTests(FinancialFixture,TestCase):
    def device(self,kind='PRINTER'):
        r=p.configure(principal=self.principal,operation_id=uuid4(),register_id=UUID(self.register['id']),code='FIC-'+kind,kind=kind,resolution_mg=1)['device']
        return p.connection(principal=self.principal,operation_id=uuid4(),device_id=UUID(r['id']),expected_version=1,connected=True)['device']

    def capture(self,device=None,**changes):
        data={'net':'250.000','unit':'G','source':'device' if device else 'manual','measured_at':timezone.now().isoformat(),'resolution':'0.001','gross':None,'tare':None};data.update(changes)
        result=p.capture(principal=self.principal,operation_id=uuid4(),variant_id=self.mass.pk,data=data,device_id=UUID(device['id']) if device else None,stable=True if device else None)['capture']
        m=CapturedMeasurement(net=Decimal(result['net']),unit=Unit(result['unit']),source=result['source'],measured_at=timezone.datetime.fromisoformat(result['measured_at']),resolution=Decimal(result['resolution']),gross=Decimal(result['gross']) if result['gross'] is not None else None,tare=Decimal(result['tare']) if result['tare'] is not None else None,capture_id=UUID(result['id']))
        return CartLine(self.mass.pk,result['net'],m.unit,m)

    def output(self,device,receipt=None,**kw):
        return p.submit_output(principal=self.principal,operation_id=kw.pop('operation_id',uuid4()),device_id=UUID(device['id']),kind='PRINT' if receipt else 'DRAWER',scenario=kw.pop('scenario','SUCCESS'),reason='Fictional authorized output',receipt_id=UUID(receipt['id']) if receipt else None,**kw)

    def financial_counts(self):return tuple(m.objects.count() for m in [Sale,SaleSettlement,TenderAllocation,CashLedgerEntry,StockMovement])

    def test_simulation_is_not_configuration_connection_or_physical_verification(self):
        d=self.device();self.assertEqual((d['configured'],d['connection'],d['provenance'],d['physically_verified']),(True,'CONNECTED','SIMULATED',False))
        self.assertEqual(DeterministicSimulator().submit(command='PRINT',scenario='UNKNOWN').state,'UNKNOWN')
        with self.assertRaises(ValueError):DeterministicSimulator().submit(command='shell',scenario='SUCCESS')

    def test_device_configuration_replay_and_changed_payload(self):
        op=uuid4();kw=dict(principal=self.principal,operation_id=op,register_id=UUID(self.register['id']),code='FIC-SCAN',kind='SCANNER',resolution_mg=1)
        a=p.configure(**kw);self.assertEqual(p.configure(**kw),a)
        with self.assertRaises(PosConflictError):p.configure(**{**kw,'code':'FIC-OTHER'})
        self.assertEqual(PeripheralDevice.objects.count(),1)

    def test_manual_and_stable_simulated_capture_quote_and_settlement(self):
        for device in [None,self.device('SCALE')]:
            line=self.capture(device);q=self.quote((line,));s=self.settle(q)['sale']
            self.assertEqual(s['lines'][0]['measurement']['capture_id'],str(line.measurement.capture_id));self.assertTrue(MeasurementCapture.objects.get(pk=line.measurement.capture_id).consumed)
        self.reconcile_financial()

    def test_stale_and_future_manual_observations_rejected(self):
        for age in [121,-6]:
            with self.assertRaises(PosValidationError):self.capture(measured_at=(timezone.now()-timedelta(seconds=age)).isoformat())
        self.assertFalse(MeasurementCapture.objects.exists())

    def test_resolution_precision_and_gross_tare(self):
        for data in [{'net':'0'},{'net':'-1'},{'net':'NaN'},{'resolution':'0.003'},{'resolution':'0.0001'},{'gross':'251.000','tare':'2.000'},{'gross':'250.000'}]:
            with self.assertRaises((PosValidationError,ValueError)):self.capture(**data)
        self.capture(gross='251.000',tare='1.000')

    def test_unstable_device_and_disconnected_capture(self):
        d=self.device('SCALE');data={'net':'1.000','unit':'G','source':'device','measured_at':timezone.now().isoformat(),'resolution':'0.001','gross':None,'tare':None}
        for stable in [False,None,1]:
            with self.assertRaises(PosValidationError):p.capture(principal=self.principal,operation_id=uuid4(),variant_id=self.mass.pk,data=data,device_id=UUID(d['id']),stable=stable)
        p.connection(principal=self.principal,operation_id=uuid4(),device_id=UUID(d['id']),expected_version=2,connected=False)
        with self.assertRaises(PosConflictError):self.capture(d)

    def test_disconnect_invalidates_prior_read_even_after_reconnect(self):
        d=self.device('SCALE');line=self.capture(d)
        p.connection(principal=self.principal,operation_id=uuid4(),device_id=UUID(d['id']),expected_version=2,connected=False)
        p.connection(principal=self.principal,operation_id=uuid4(),device_id=UUID(d['id']),expected_version=3,connected=True)
        with self.assertRaises(PosConflictError):self.quote((line,))
        self.assertFalse(Sale.objects.exists())

    def test_measurement_cannot_be_reused_as_a_new_quote(self):
        line=self.capture();self.quote((line,))
        with self.assertRaises(PosConflictError):self.quote((line,))
        self.quote((self.capture(),))

    def test_quote_confirmation_checks_capture_age_and_rolls_back(self):
        q=self.quote((self.capture(),));before=self.financial_counts();future=timezone.now()+timedelta(seconds=121)
        with patch('pos.peripherals.timezone.now',return_value=future):
            with self.assertRaises(PosConflictError):self.settle(q)
        self.assertEqual(self.financial_counts(),before);self.assertFalse(MeasurementCapture.objects.get().consumed)

    def test_disconnect_after_quote_prevents_commit(self):
        d=self.device('SCALE');q=self.quote((self.capture(d),));before=self.financial_counts()
        p.connection(principal=self.principal,operation_id=uuid4(),device_id=UUID(d['id']),expected_version=2,connected=False)
        with self.assertRaises(PosConflictError):self.settle(q)
        self.assertEqual(self.financial_counts(),before)

    def test_committed_measurement_replay_remains_recoverable_after_expiry(self):
        q=self.quote((self.capture(),));op=uuid4();sale=self.settle(q,operation_id=op)
        with patch('pos.peripherals.timezone.now',return_value=timezone.now()+timedelta(hours=1)):
            self.assertEqual(self.settle(q,operation_id=op),sale)
        self.assertEqual(Sale.objects.count(),1)

    def test_legacy_manual_payload_age_and_reuse_are_not_bypasses(self):
        old=MassMeasurement(Decimal('1'),Unit.G,'manual',timezone.now()-timedelta(seconds=121),Decimal('.001'))
        with self.assertRaises(ValueError):self.quote((CartLine(self.mass.pk,'1',Unit.G,old),))
        line=self.line(self.mass,'1',Unit.G);self.quote((line,))
        with self.assertRaises(PosConflictError):self.quote((line,))

    def test_receipt_is_snapshot_consistent_and_read_only_get_does_not_create(self):
        sale=self.settle()['sale']
        with self.assertRaises(PosNotFoundError):p.receipt(principal=self.principal,sale_id=UUID(sale['id']))
        before=self.financial_counts();r=p.receipt(principal=self.principal,sale_id=UUID(sale['id']),prepare=True)
        self.assertEqual(p.receipt(principal=self.principal,sale_id=UUID(sale['id'])),r);self.assertEqual(self.financial_counts(),before)
        self.assertEqual(r['snapshot']['sale']['total_ars'],sale['total_ars']);self.assertIn('NON-FISCAL',r['snapshot']['notice']);self.assertEqual(InternalReceipt.objects.count(),1)

    def test_print_unknown_explicit_resolution_reprint_no_financial_effects(self):
        sale=self.settle()['sale'];r=p.receipt(principal=self.principal,sale_id=UUID(sale['id']),prepare=True);d=self.device();before=self.financial_counts()
        job=self.output(d,r,scenario='UNKNOWN')['job'];self.assertEqual([e['state'] for e in job['events']],['REQUESTED','SUBMITTED','UNKNOWN'])
        with self.assertRaises(PosConflictError):self.output(d,r,previous_id=UUID(job['id']))
        resolved=p.resolve_output(principal=self.principal,operation_id=uuid4(),job_id=UUID(job['id']),observed='FAILED',reason='Fictional inspected simulator output')['job']
        self.assertEqual(resolved['state'],'FAILED');second=self.output(d,r,previous_id=UUID(job['id']))['job'];self.assertEqual(second['receipt_id'],r['id']);self.assertEqual(self.financial_counts(),before)
        self.assertEqual(PeripheralJob.objects.count(),2);self.assertEqual(InternalReceipt.objects.count(),1)

    def test_print_failure_never_rolls_back_a_committed_sale(self):
        sale=self.settle()['sale'];r=p.receipt(principal=self.principal,sale_id=UUID(sale['id']),prepare=True);d=self.device();before=self.financial_counts()
        self.assertEqual(self.output(d,r,scenario='FAILED')['job']['state'],'FAILED');self.assertEqual(self.financial_counts(),before)

    def test_output_uuid_lookup_replays_without_duplicate_job(self):
        d=self.device('DRAWER');op=uuid4();a=self.output(d,operation_id=op);self.assertEqual(self.output(d,operation_id=op),a);self.assertEqual(p.operation(principal=self.principal,operation_id=op),a);self.assertEqual(PeripheralJob.objects.count(),1)

    def test_manual_and_cash_sale_drawer_have_zero_cash_ledger_effect(self):
        d=self.device('DRAWER');before=self.financial_counts();self.output(d);self.assertEqual(self.financial_counts(),before)
        sale=self.settle()['sale'];before=self.financial_counts();self.output(d,sale_id=UUID(sale['id']));self.assertEqual(self.financial_counts(),before)
        self.assertEqual(PeripheralJob.objects.exclude(sale_id=None).get().sale_id,UUID(sale['id']))

    def test_audit_failure_rolls_back_output_only_not_prior_finances(self):
        sale=self.settle()['sale'];r=p.receipt(principal=self.principal,sale_id=UUID(sale['id']),prepare=True);d=self.device();before=self.financial_counts()
        with patch('pos.peripherals.record_pos_operational_event',side_effect=RuntimeError('fictional audit failure')):
            with self.assertRaises(RuntimeError):self.output(d,r)
        self.assertEqual(self.financial_counts(),before);self.assertFalse(PeripheralJob.objects.exists())

    def test_lookup_namespace_and_collision_guard(self):
        op=uuid4();a=register_lookup(principal=self.preparer,operation_id=op,variant_id=self.mass.pk,namespace='FIC',code='00123');self.assertEqual(register_lookup(principal=self.preparer,operation_id=op,variant_id=self.mass.pk,namespace='FIC',code='00123'),a)
        self.assertEqual(labels.scan(principal=self.principal,code='PLU:FIC:00123')['items'][0]['variant_id'],str(self.mass.pk))
        Variant.objects.create(product=self.each.product,label='Fictional collision',sku='PLU:FIC:00123')
        with self.assertRaises(ValueError):labels.scan(principal=self.principal,code='PLU:FIC:00123')

    def test_configured_label_uses_catalog_price_and_explicit_mass(self):
        register_lookup(principal=self.preparer,operation_id=uuid4(),variant_id=self.mass.pk,namespace='FIC',code='123')
        labels.configure_label(principal=self.principal,operation_id=uuid4(),namespace='FIC',prefix='299',plu_digits=3,measure_digits=6,decimal_places=3,unit='G',check_digit='NONE')
        r=labels.scan(principal=self.principal,code='299123250000');self.assertEqual(r['label']['quantity'],'250.000');self.assertFalse(r['embedded_price_used']);self.assertEqual(r['items'][0]['price_amount'],'100.00')
        for code in ['299123000000','29912325','29912325000x']:
            with self.assertRaises(ValueError):labels.scan(principal=self.principal,code=code)
        with self.assertRaises(PosConflictError):labels.configure_label(principal=self.principal,operation_id=uuid4(),namespace='FIC',prefix='2991',plu_digits=3,measure_digits=6,decimal_places=3,unit='G',check_digit='NONE')

    def test_unknown_inactive_and_repeated_scans_do_not_write_or_settle(self):
        before=self.financial_counts();self.assertFalse(labels.scan(principal=self.principal,code='fictional-unknown')['items'])
        for _ in range(3):self.assertEqual(labels.scan(principal=self.principal,code=self.each.barcode)['items'][0]['variant_id'],str(self.each.pk))
        Variant.objects.filter(pk=self.each.pk).update(is_active=False);self.assertFalse(labels.scan(principal=self.principal,code=self.each.barcode)['items'][0]['eligible']);self.assertEqual(self.financial_counts(),before)

    def test_operational_attribution_is_complete(self):
        d=self.device('DRAWER');result=self.output(d);self.assertEqual(PosOperationalAuditEntry.objects.get(event_id=UUID(result['operation_id'])).actor_id,str(self.user.pk))
        for c in PeripheralCommand.objects.all():self.assertTrue(PosOperationalAuditEntry.objects.filter(event_id=c.pk,actor_id=c.actor_id,action=c.action).exists())

    def test_receipt_retains_original_register_snapshot_after_rename(self):
        from pos.models import CashRegister
        sale=self.settle()['sale'];original=self.register['code']
        CashRegister.objects.filter(pk=UUID(self.register['id'])).update(code='FIC-RENAMED')
        receipt=p.receipt(principal=self.principal,sale_id=UUID(sale['id']),prepare=True)
        self.assertEqual(receipt['snapshot']['register']['code'],original)

    def test_unknown_output_history_survives_reload_without_resolving_it(self):
        d=self.device();sale=self.settle()['sale'];r=p.receipt(principal=self.principal,sale_id=UUID(sale['id']),prepare=True)
        job=self.output(d,r,scenario='UNKNOWN')['job'];before=self.financial_counts()
        history=p.output_history(principal=self.principal,device_id=UUID(d['id']))
        self.assertEqual(history['latest']['id'],job['id']);self.assertEqual(history['latest']['state'],'UNKNOWN')
        self.assertEqual(self.financial_counts(),before)
        with self.assertRaises(PosConflictError):self.output(d,r,previous_id=UUID(job['id']))

    def test_keyboard_adapter_requires_explicit_termination_not_timing(self):
        from pos.peripheral_contracts import KeyboardWedgeAdapter
        a=KeyboardWedgeAdapter();op=uuid4()
        self.assertEqual(a.terminate(event_id=op,buffer='123\r',terminator='\r').code,'123')
        for buffer,terminator in [('123','\r'),('123\r\n','\n'),('123\t','\t')]:
            with self.assertRaises(ValueError):a.terminate(event_id=op,buffer=buffer,terminator=terminator)
