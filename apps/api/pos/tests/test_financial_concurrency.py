from uuid import uuid4,UUID
from django.test import TransactionTestCase
from pos import financial as f
from pos.financial_contracts import Tender
from pos.models import CashSession,Sale,SaleReturn,CashLedgerEntry
from .test_financial import FinancialFixture
from . import test_concurrency


class FinancialConcurrencyTests(FinancialFixture,TransactionTestCase):
    race=test_concurrency.PosConcurrencyTests.race

    def fresh_register(self):
        return UUID(f.save_register(principal=self.principal,operation_id=uuid4(),code='FIC-RACE',name='Fictional concurrent register',assigned_actor_id=str(self.user.pk),active=True)['register']['id'])

    def test_concurrent_opening_enforces_one_active_session(self):
        rid=self.fresh_register()
        call=lambda:f.open_session(principal=self.principal,operation_id=uuid4(),register_id=rid,opening_ars='100.00')
        rows=self.race(call,call);self.assertCountEqual([r[0] for r in rows],['ok','conflict']);self.assertEqual(CashSession.objects.filter(register_id=rid).count(),1)
        self.reconcile_financial()

    def test_concurrent_duplicate_open_returns_one_outcome(self):
        rid=self.fresh_register();op=uuid4()
        call=lambda:f.open_session(principal=self.principal,operation_id=op,register_id=rid,opening_ars='100.00')
        rows=self.race(call,call);self.assertEqual([r[0] for r in rows],['ok','ok']);self.assertEqual(rows[0][1],rows[1][1]);self.assertEqual(CashSession.objects.filter(register_id=rid).count(),1)
        self.reconcile_financial()

    def test_final_units_concurrent_settlement_one_financial_and_physical_exit(self):
        a=self.quote((self.line(quantity='10'),));b=self.quote((self.line(quantity='10'),))
        rows=self.race(lambda:self.settle(a),lambda:self.settle(b))
        self.assertCountEqual([r[0] for r in rows],['ok','conflict']);self.assertEqual(Sale.objects.count(),1);self.assertEqual(CashLedgerEntry.objects.filter(kind='CASH_SALE').count(),1);self.reconcile_financial()

    def test_concurrent_duplicate_settlement_returns_identical_outcome(self):
        q=self.quote();op=uuid4();call=lambda:self.settle(q,operation_id=op)
        rows=self.race(call,call);self.assertEqual([r[0] for r in rows],['ok','ok']);self.assertEqual(rows[0][1],rows[1][1]);self.assertEqual(Sale.objects.count(),1);self.reconcile_financial()

    def test_concurrent_excess_returns_one_refund(self):
        sale=self.settle();call=lambda:self.return_one(sale)
        rows=self.race(call,call);self.assertCountEqual([r[0] for r in rows],['ok','conflict']);self.assertEqual(SaleReturn.objects.count(),1);self.assertEqual(CashLedgerEntry.objects.filter(kind='CASH_REFUND').count(),1);self.reconcile_financial()

    def test_count_freeze_racing_with_sale_requires_consistent_version(self):
        q=self.quote();sid=UUID(self.session['id'])
        rows=self.race(lambda:self.settle(q),lambda:f.count_cash(principal=self.principal,operation_id=uuid4(),session_id=sid,counted_ars='1000.00',expected_version=1))
        self.assertCountEqual([r[0] for r in rows],['ok','conflict']);self.reconcile_financial()

    def test_closure_racing_with_sale_never_modifies_counted_session(self):
        q=self.quote();sid=UUID(self.session['id']);count=f.count_cash(principal=self.principal,operation_id=uuid4(),session_id=sid,counted_ars='1000.00',expected_version=1)
        rows=self.race(lambda:self.settle(q),lambda:f.close_session(principal=self.principal,operation_id=uuid4(),session_id=sid,count_id=UUID(count['count']['id']),expected_version=2,reason=''))
        self.assertCountEqual([r[0] for r in rows],['ok','conflict']);self.assertFalse(Sale.objects.exists());self.assertEqual(CashSession.objects.get().state,'CLOSED');self.reconcile_financial()

    def test_count_freeze_racing_with_refund_keeps_one_consistent_outcome(self):
        sale=self.settle();sid=UUID(self.session['id'])
        rows=self.race(lambda:self.return_one(sale),lambda:f.count_cash(principal=self.principal,operation_id=uuid4(),session_id=sid,counted_ars='1100.00',expected_version=2))
        self.assertCountEqual([r[0] for r in rows],['ok','conflict']);self.reconcile_financial()

    def test_closure_racing_with_refund_never_changes_closed_snapshot(self):
        sale=self.settle();sid=UUID(self.session['id']);count=f.count_cash(principal=self.principal,operation_id=uuid4(),session_id=sid,counted_ars='1100.00',expected_version=2)
        rows=self.race(lambda:self.return_one(sale),lambda:f.close_session(principal=self.principal,operation_id=uuid4(),session_id=sid,count_id=UUID(count['count']['id']),expected_version=3,reason=''))
        self.assertCountEqual([r[0] for r in rows],['ok','conflict']);self.assertFalse(SaleReturn.objects.exists());self.assertEqual(CashSession.objects.get().closing.snapshot['expected_ars'],'1100.00');self.reconcile_financial()
