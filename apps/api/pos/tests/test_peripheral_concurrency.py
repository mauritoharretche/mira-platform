from uuid import uuid4,UUID
from django.test import TransactionTestCase
from pos import peripherals as p
from pos.models import PeripheralDevice,PeripheralJob,MeasurementCapture
from . import test_peripherals as peripheral_helpers
from .test_financial import FinancialFixture
from . import test_concurrency as concurrent_helpers

class OperationalConcurrencyTests(FinancialFixture,TransactionTestCase):
    race=concurrent_helpers.PosConcurrencyTests.race
    device=peripheral_helpers.PeripheralTests.device
    capture=peripheral_helpers.PeripheralTests.capture
    output=peripheral_helpers.PeripheralTests.output

    def test_concurrent_same_output_identity_submits_once(self):
        d=self.device('DRAWER');op=uuid4();rows=self.race(lambda:self.output(d,operation_id=op),lambda:self.output(d,operation_id=op))
        self.assertEqual([r[0] for r in rows],['ok','ok']);self.assertEqual(rows[0][1],rows[1][1]);self.assertEqual(PeripheralJob.objects.count(),1);self.reconcile_financial()

    def test_two_quotes_cannot_claim_the_same_reading(self):
        line=self.capture();rows=self.race(lambda:self.quote((line,)),lambda:self.quote((line,)))
        self.assertCountEqual([r[0] for r in rows],['ok','conflict']);self.assertEqual(MeasurementCapture.objects.exclude(quote=None).count(),1)

    def test_concurrent_reprint_requires_latest_attributed_predecessor(self):
        s=self.settle()['sale'];receipt=p.receipt(principal=self.principal,sale_id=UUID(s['id']),prepare=True);d=self.device();first=self.output(d,receipt)['job'];old=UUID(first['id'])
        rows=self.race(lambda:self.output(d,receipt,previous_id=old),lambda:self.output(d,receipt,previous_id=old))
        self.assertCountEqual([r[0] for r in rows],['ok','conflict']);self.assertEqual(PeripheralJob.objects.count(),2);self.reconcile_financial()

    def test_simulated_output_does_not_lock_financial_register_session_or_sale(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event
        from unittest.mock import patch
        from django.db import close_old_connections,connection,transaction
        from pos.models import CashRegister,CashSession,Sale
        from pos.peripheral_contracts import DeterministicSimulator
        sale=self.settle()['sale'];receipt=p.receipt(principal=self.principal,sale_id=UUID(sale['id']),prepare=True)
        for kind in ['DRAWER','PRINTER']:
            device=self.device(kind);started,release=Event(),Event()
            def simulated(**kwargs):
                started.set()
                if not release.wait(10):raise AssertionError('Bounded output observation expired')
                return DeterministicSimulator().submit(command='PRINT' if kind=='PRINTER' else kind,**kwargs)
            def output():
                close_old_connections()
                try:return self.output(device,receipt if kind=='PRINTER' else None)
                finally:connection.close()
            target='pos.peripherals.SimulatedPrinter.submit' if kind=='PRINTER' else 'pos.peripherals.SimulatedDrawer.submit'
            with patch(target,side_effect=simulated),ThreadPoolExecutor(max_workers=1) as pool:
                result=pool.submit(output)
                try:
                    self.assertTrue(started.wait(10),'Output never reached simulator')
                    with transaction.atomic():
                        CashRegister.objects.select_for_update(nowait=True).get(pk=UUID(self.register['id']))
                        CashSession.objects.select_for_update(nowait=True).get(pk=UUID(self.session['id']))
                        Sale.objects.select_for_update(nowait=True).get(pk=UUID(sale['id']))
                finally:release.set();result.result(timeout=10)
        self.reconcile_financial()
