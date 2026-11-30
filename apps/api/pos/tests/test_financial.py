from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from uuid import UUID,uuid4
from unittest.mock import patch
from django.contrib.auth.models import Permission
from django.test import TestCase,override_settings
from django.db import connection
from django.db.backends.base.base import BaseDatabaseWrapper
from django.utils import timezone
from audit.models import PosFinancialAuditEntry
from catalog import application as catalog
from catalog.contracts import MeasurementUnit,PriceBasis
from catalog.models import VariantPriceRevision
from identity.contracts import AccessDenied
from inventory.models import StockPosition,StockMovement,StockReservation,StockLot,ReturnedStockAllocation
from inventory.reservations import query_availability
from inventory.contracts import StockConflictError
from pos import application as app,financial as f,returns as ret
from pos.contracts import PosConflictError,PosValidationError,PosNotFoundError
from pos.financial_contracts import Tender,ReturnedLine,Refund,money,cumulative_refund
from pos.models import (CashSession,FinancialOperation,CashLedgerEntry,SaleSettlement,TenderAllocation,SaleReturn,Sale,ReturnLine,SessionClosing)
from .fixtures import cashier
from .test_application import PosFixture


class FinancialFixture(PosFixture):
    def setUp(self):
        super().setUp()
        self.register=f.save_register(principal=self.principal,operation_id=uuid4(),code='FIC-TILL',name='Fictional register',assigned_actor_id=str(self.user.pk),active=True)['register']
        self.session=f.open_session(principal=self.principal,operation_id=uuid4(),register_id=UUID(self.register['id']),opening_ars='1000.00')['session']

    def settle(self,q=None,*,operation_id=None,tenders=None,session_id=None):
        q=q or self.quote()
        return f.settle_sale(principal=self.principal,operation_id=operation_id or uuid4(),session_id=UUID(session_id or self.session['id']),quote_id=UUID(q['id']),tenders=tenders or (Tender('CASH',q['total_ars'],q['total_ars']),))

    def current(self):
        return f.read_session(principal=self.principal,session_id=UUID(self.session['id']))

    def return_one(self,sale,*,quantity=1,amount='100.00',disposition='NONE',operation_id=None):
        line=sale['sale']['lines'][0];tender=sale['settlement']['tenders'][0]
        pending_lines=(ReturnedLine(UUID(line['line_id']),quantity,disposition,line['accounting_unit'],None if disposition=='NONE' else self.location.pk),)
        if operation_id and FinancialOperation.objects.filter(pk=operation_id).exists():
            # Exact replay uses its original immutable request state, never a fresh preview.
            expected_state=self._last_return_preview
        else:
            expected_state=ret.preview_return(principal=self.principal,sale_id=UUID(sale['sale']['id']),lines=pending_lines)['expected_return_state']
            self._last_return_preview=expected_state
        return ret.return_sale(principal=self.principal,expected_return_state=expected_state,operation_id=operation_id or uuid4(),session_id=UUID(self.session['id']),sale_id=UUID(sale['sale']['id']),
            lines=(ReturnedLine(UUID(line['line_id']),quantity,disposition,line['accounting_unit'],None if disposition=='NONE' else self.location.pk),),
            refunds=() if amount=='0.00' else (Refund(UUID(tender['id']),amount),),reason='Fictional explicitly authorized return')

    def reconcile_financial(self):
        self.reconcile()
        self.assertEqual(FinancialOperation.objects.count(),PosFinancialAuditEntry.objects.count())
        for op in FinancialOperation.objects.all():
            audit=PosFinancialAuditEntry.objects.get(operation_id=op.pk);self.assertEqual((audit.actor_id,audit.action),(op.actor_id,op.action))
        for s in SaleSettlement.objects.all():
            self.assertEqual(s.amount_ars,sum(t.applied_ars for t in s.tenders.all()))
            self.assertEqual(s.amount_ars,s.sale.total_ars)
            for t in s.tenders.all():self.assertLessEqual(sum(r.amount_ars for r in t.refunds.all()),t.applied_ars)
        for line in ReturnLine.objects.select_related('original_line'):
            self.assertLessEqual(sum(r.quantity_base for r in line.original_line.returns.all()),int(line.original_line.snapshot['base_quantity']))


class FinancialApplicationTests(FinancialFixture,TestCase):
    def test_opening_cash_recorded_once_and_replay_is_immutable(self):
        s=CashSession.objects.get();op=s.operation_id
        result=f.open_session(principal=self.principal,operation_id=op,register_id=UUID(self.register['id']),opening_ars='1000.00')
        self.assertEqual(result['session']['id'],self.session['id']);self.assertEqual(CashSession.objects.count(),1)
        self.assertEqual(CashLedgerEntry.objects.count(),1);self.assertEqual(self.current()['expected_ars'],'1000.00')
        with self.assertRaises(PosConflictError):f.open_session(principal=self.principal,operation_id=op,register_id=UUID(self.register['id']),opening_ars='1001.00')
        with self.assertRaises(PosConflictError):f.open_session(principal=self.principal,operation_id=uuid4(),register_id=UUID(self.register['id']),opening_ars='1000.00')
        self.reconcile_financial()

    def test_independent_register_assignment_and_session_scope(self):
        other,principal=cashier('fictional-other-cashier')
        other.user_permissions.remove(Permission.objects.get(content_type__app_label='pos',codename='supervise_cash'))
        with self.assertRaises(PosNotFoundError):f.read_session(principal=principal,session_id=UUID(self.session['id']))
        with self.assertRaises(PosNotFoundError):f.open_session(principal=principal,operation_id=uuid4(),register_id=UUID(self.register['id']),opening_ars='0.00')
        self.assertEqual(f.list_sessions(principal=principal)['items'],[])
        self.assertEqual(f.list_registers(principal=principal)['items'],[])

    def test_cash_sale_change_only_applied_enters_cash_ledger(self):
        result=self.settle(tenders=(Tender('CASH','100.00','200.00'),))
        tender=result['settlement']['tenders'][0]
        self.assertEqual((tender['applied_ars'],tender['received_ars'],tender['change_ars']),('100.00','200.00','100.00'))
        self.assertEqual(result['sale']['state'],'COMMITTED_LOCALLY_SETTLED');self.assertEqual(result['sale']['settlement'],'LOCAL_SIMULATED')
        self.assertEqual(self.current()['expected_ars'],'1100.00');self.reconcile_financial()

    def test_non_cash_and_mixed_tenders_are_simulated_and_do_not_inflate_cash(self):
        for kind in ['CARD','TRANSFER','QR']:
            r=self.settle(tenders=(Tender(kind,'100.00','100.00'),))
            self.assertEqual(r['settlement']['provenance'],'LOCAL_SIMULATED')
        r=self.settle(tenders=(Tender('CARD','70.00','70.00'),Tender('CASH','30.00','50.00')))
        self.assertEqual(len(r['settlement']['tenders']),2);self.assertEqual(self.current()['expected_ars'],'1030.00');self.reconcile_financial()

    def test_bad_tenders_money_and_zero_total_do_not_consume_stock(self):
        q=self.quote()
        for rows in [(Tender('CASH','99.99','100.00'),),(Tender('CARD','100.00','101.00'),),(Tender('CASH','100.00','99.00'),),
                     (Tender('CASH','50.00','50.00'),Tender('CASH','50.00','50.00')),(Tender('FAKE','100.00','100.00'),)]:
            with self.subTest(rows=rows),self.assertRaises(PosValidationError):self.settle(q,tenders=rows)
        for value in ['1','1.001','1e2','NaN','-1.00','1000000000000.00',1,True,1.25]:
            with self.subTest(value=value),self.assertRaises(PosValidationError):money(value)
        current=VariantPriceRevision.objects.filter(variant_id=self.mass.pk).first()
        catalog.set_variant_price(principal=self.preparer,variant_id=self.mass.pk,amount=Decimal('1.00'),currency='ARS',expected_revision_id=current.pk,price_basis=PriceBasis.PER_KG)
        zero_quote=self.quote((self.line(self.mass,'5',MeasurementUnit.G),))
        self.assertEqual(zero_quote['total_ars'],'0.00')
        with self.assertRaises(PosValidationError):self.settle(zero_quote)
        self.assertFalse(Sale.objects.exists());self.assertFalse(StockReservation.objects.exists());self.reconcile_financial()

    def test_mixed_each_mass_settlement_preserves_snapshots(self):
        q=self.quote((self.line(quantity='2'),self.line(self.mass,'250.001',MeasurementUnit.G)))
        r=self.settle(q);self.assertEqual(r['settlement']['amount_ars'],'225.00')
        self.assertEqual(StockPosition.objects.get(variant_id=self.mass.pk).on_hand,749999);self.reconcile_financial()

    def test_missing_inactive_and_counted_sessions_cannot_settle(self):
        with self.assertRaises(PosNotFoundError):self.settle(session_id=str(uuid4()))
        v=self.current()['session']['version']
        f.count_cash(principal=self.principal,operation_id=uuid4(),session_id=UUID(self.session['id']),counted_ars='1000.00',expected_version=int(v))
        with self.assertRaises(PosConflictError):self.settle()
        with self.assertRaises(PosConflictError):f.save_register(principal=self.principal,operation_id=uuid4(),code='FIC-TILL',name='Changed',assigned_actor_id=str(self.user.pk),active=False,register_id=UUID(self.register['id']),expected_version=1)
        self.assertFalse(Sale.objects.exists())

    def test_stale_quote_and_price_are_not_retried(self):
        q=self.quote();from pos.models import SaleQuote
        SaleQuote.objects.filter(pk=q['id']).update(expires_at=timezone.now()-timedelta(seconds=1))
        with self.assertRaises(PosConflictError):self.settle(q)
        q=self.quote();p=VariantPriceRevision.objects.filter(variant_id=self.each.pk).first()
        catalog.set_variant_price(principal=self.preparer,variant_id=self.each.pk,amount=Decimal('101.00'),currency='ARS',expected_revision_id=p.pk)
        with self.assertRaises(PosConflictError):self.settle(q)
        self.assertFalse(Sale.objects.exists());self.reconcile_financial()

    def test_global_idempotency_payload_actor_action_and_lookup(self):
        q=self.quote();op=uuid4();r=self.settle(q,operation_id=op)
        self.assertEqual(self.settle(q,operation_id=op),r)
        self.assertEqual(f.lookup_financial_operation(principal=self.principal,operation_id=op),r)
        with self.assertRaises(PosNotFoundError):app.lookup_operation(principal=self.principal,operation_id=op)
        with self.assertRaises(PosConflictError):self.settle(q,operation_id=op,tenders=(Tender('CARD','100.00','100.00'),))
        with self.assertRaises(PosConflictError):f.move_cash(principal=self.principal,operation_id=op,session_id=UUID(self.session['id']),kind='DEPOSIT',amount_ars='1.00',reason='Different action',expected_version=2)
        with self.assertRaises(PosConflictError):app.confirm_sale(principal=self.principal,operation_id=op,quote_id=UUID(q['id']))
        other,principal=cashier('fictional-other-operation')
        with self.assertRaises(PosConflictError):f.settle_sale(principal=principal,operation_id=op,session_id=UUID(self.session['id']),quote_id=UUID(q['id']),tenders=(Tender('CASH','100.00','100.00'),))
        with self.assertRaises(PosNotFoundError):f.lookup_financial_operation(principal=principal,operation_id=op)
        with self.assertRaises(PosNotFoundError):f.lookup_financial_operation(principal=self.principal,operation_id=uuid4())
        self.assertEqual(Sale.objects.count(),1);self.reconcile_financial()

    def test_rollback_after_consumption_ledger_and_financial_audit(self):
        q=self.quote()
        for target in ['pos.financial.SaleSettlement.objects.create','pos.financial._bump','audit.application.record_pos_financial_event']:
            with self.subTest(target=target),patch(target,side_effect=RuntimeError('Fictional injected failure')):
                with self.assertRaises(RuntimeError):self.settle(q)
            self.assertFalse(Sale.objects.exists());self.assertFalse(SaleSettlement.objects.exists());self.assertFalse(StockReservation.objects.exists())
            self.assertEqual(CashLedgerEntry.objects.count(),1);self.assertEqual(StockPosition.objects.get(variant_id=self.each.pk).on_hand,10)
        self.reconcile_financial()

    def test_no_ordinary_cashier_legacy_bypass_and_historical_immutability(self):
        q=self.quote();old=self.confirm(q)
        self.user.user_permissions.remove(Permission.objects.get(content_type__app_label='pos',codename='confirm_legacy_unsettled'))
        with self.assertRaises(AccessDenied):self.confirm(self.quote())
        snapshot=Sale.objects.get(pk=old['id']);self.assertEqual(snapshot.state,'COMMITTED_UNSETTLED');self.assertFalse(SaleSettlement.objects.filter(sale=snapshot).exists())
        with self.assertRaises(PosConflictError):ret.return_sale(principal=self.principal,operation_id=uuid4(),session_id=UUID(self.session['id']),sale_id=UUID(old['id']),lines=(ReturnedLine(UUID(old['lines'][0]['line_id']),1,'NONE','EACH'),),refunds=(),reason='No fabricated historical payment',expected_return_state='0'*64)
        self.assertEqual(app.read_sale(principal=self.principal,sale_id=UUID(old['id'])),old)

    def test_partial_full_returns_use_original_prices_and_tender_limits(self):
        r=self.settle(self.quote((self.line(quantity='2'),)))
        p=VariantPriceRevision.objects.filter(variant_id=self.each.pk).first();catalog.set_variant_price(principal=self.preparer,variant_id=self.each.pk,amount=Decimal('500.00'),currency='ARS',expected_revision_id=p.pk)
        op=uuid4();a=self.return_one(r,operation_id=op);self.assertEqual(self.return_one(r,operation_id=op),a)
        b=self.return_one(r);self.assertEqual((a['return']['amount_ars'],b['return']['amount_ars']),('100.00','100.00'))
        with self.assertRaises(PosConflictError):self.return_one(r)
        self.assertEqual(Sale.objects.get().total_ars,Decimal('200.00'));self.assertEqual(self.current()['expected_ars'],'1000.00');self.reconcile_financial()

    def test_measured_partial_refunds_cumulate_to_original_rounded_cents(self):
        p=VariantPriceRevision.objects.filter(variant_id=self.mass.pk).first();catalog.set_variant_price(principal=self.preparer,variant_id=self.mass.pk,amount=Decimal('1.00'),currency='ARS',expected_revision_id=p.pk,price_basis=PriceBasis.PER_KG)
        r=self.settle(self.quote((self.line(self.mass,'15',MeasurementUnit.G),)))
        self.assertEqual(r['sale']['total_ars'],'0.02')
        first=self.return_one(r,quantity=5000,amount='0.01');middle=self.return_one(r,quantity=5000,amount='0.00');last=self.return_one(r,quantity=5000,amount='0.01')
        self.assertEqual(sum(Decimal(x['return']['amount_ars']) for x in [first,middle,last]),Decimal('0.02'));self.assertEqual(RefundAllocationCount(),2);self.reconcile_financial()

    def test_explicit_physical_dispositions_quarantine_and_block(self):
        r=self.settle(self.quote((self.line(quantity='3'),)))
        before=StockPosition.objects.get(variant_id=self.each.pk).on_hand
        for disposition in ['PENDING_INSPECTION','UNSUITABLE','NONE']:
            self.return_one(r,disposition=disposition)
        self.assertEqual(StockPosition.objects.get(variant_id=self.each.pk).on_hand,before+2)
        self.assertEqual(set(StockLot.objects.filter(code__startswith='RETURN-').values_list('status',flat=True)),{'QUARANTINE','BLOCKED'})
        self.assertEqual(ReturnedStockAllocation.objects.count(),2)
        from inventory.lot_application import set_lot_status
        from inventory.contracts import InventoryValidationError
        for lot in StockLot.objects.filter(code__startswith='RETURN-'):
            with self.assertRaises(InventoryValidationError):set_lot_status(principal=self.preparer,lot_id=lot.pk,status='ACTIVE',expected_version=lot.version,reason='Generic status is not food-safety verification')
        self.assertEqual(query_availability(principal=self.preparer,variant_id=self.each.pk).available,before)
        self.reconcile_financial()

    def test_refund_wrong_tender_over_refund_and_atomic_return_failure(self):
        r=self.settle(tenders=(Tender('CASH','20.00','20.00'),Tender('CARD','80.00','80.00')))
        # A full return cannot be refunded entirely to cash when only 20 was applied.
        cash=next(t for t in r['settlement']['tenders'] if t['kind']=='CASH')
        r2={**r,'settlement':{**r['settlement'],'tenders':[cash]}}
        with self.assertRaises(PosConflictError):self.return_one(r2)
        r=self.settle()
        with patch('audit.application.record_pos_financial_event',side_effect=RuntimeError('Fictional rollback')):
            with self.assertRaises(RuntimeError):self.return_one(r,disposition='PENDING_INSPECTION')
        self.assertFalse(SaleReturn.objects.exists());self.assertFalse(ReturnedStockAllocation.objects.exists());self.reconcile_financial()

    def test_cash_deposit_withdrawal_count_variance_explicit_close(self):
        sid=UUID(self.session['id'])
        a=f.move_cash(principal=self.principal,operation_id=uuid4(),session_id=sid,kind='DEPOSIT',amount_ars='10.00',reason='Fictional cash float',expected_version=1)
        f.move_cash(principal=self.principal,operation_id=uuid4(),session_id=sid,kind='WITHDRAWAL',amount_ars='5.00',reason='Fictional safe transfer',expected_version=int(a['session']['version']))
        count=f.count_cash(principal=self.principal,operation_id=uuid4(),session_id=sid,counted_ars='1004.00',expected_version=3)
        self.assertEqual(self.current()['review']['variance_ars'],'-1.00')
        kwargs=dict(principal=self.principal,operation_id=uuid4(),session_id=sid,count_id=UUID(count['count']['id']),expected_version=4)
        with self.assertRaises(PosValidationError):f.close_session(**kwargs,reason='')
        result=f.close_session(**kwargs,reason='Fictional counted shortage explicitly reviewed')
        self.assertEqual(result['closing']['expected_ars'],'1005.00');self.assertEqual(result['closing']['variance_ars'],'-1.00')
        self.assertEqual(f.close_session(**kwargs,reason='Fictional counted shortage explicitly reviewed'),result)
        with self.assertRaises(PosConflictError):f.move_cash(principal=self.principal,operation_id=uuid4(),session_id=sid,kind='DEPOSIT',amount_ars='1.00',reason='Closed',expected_version=5)
        with self.assertRaises(PosConflictError):self.settle()
        self.assertEqual(SessionClosing.objects.count(),1);self.reconcile_financial()

    def test_later_return_uses_current_session_without_rewriting_closed_original(self):
        original=self.settle();sid=UUID(self.session['id'])
        count=f.count_cash(principal=self.principal,operation_id=uuid4(),session_id=sid,counted_ars='1100.00',expected_version=2)
        closed=f.close_session(principal=self.principal,operation_id=uuid4(),session_id=sid,count_id=UUID(count['count']['id']),expected_version=3,reason='')
        before=list(CashLedgerEntry.objects.filter(session_id=sid).values())
        self.session=f.open_session(principal=self.principal,operation_id=uuid4(),register_id=UUID(self.register['id']),opening_ars='200.00')['session']
        self.return_one(original)
        self.assertEqual(self.current()['expected_ars'],'100.00')
        self.assertEqual(list(CashLedgerEntry.objects.filter(session_id=sid).values()),before)
        self.assertEqual(CashSession.objects.get(pk=sid).closing.snapshot,closed['closing'])
        self.reconcile_financial()

    def test_preview_is_read_only_and_stale_return_state_conflicts(self):
        sale=self.settle(self.quote((self.line(quantity='2'),)))
        lines=(ReturnedLine(UUID(sale['sale']['lines'][0]['line_id']),1,'NONE','EACH'),)
        preview=ret.preview_return(principal=self.principal,sale_id=UUID(sale['sale']['id']),lines=lines)
        operations=FinancialOperation.objects.count()
        self.assertEqual(ret.preview_return(principal=self.principal,sale_id=UUID(sale['sale']['id']),lines=lines),preview)
        self.assertEqual(FinancialOperation.objects.count(),operations)
        self.return_one(sale)
        with self.assertRaises(PosConflictError):ret.return_sale(principal=self.principal,operation_id=uuid4(),session_id=UUID(self.session['id']),sale_id=UUID(sale['sale']['id']),lines=lines,refunds=(Refund(UUID(sale['settlement']['tenders'][0]['id']),'100.00'),),reason='Stale explicit preview',expected_return_state=preview['expected_return_state'])
        self.assertEqual(SaleReturn.objects.count(),1)

    def test_return_preview_binds_exact_quantity_disposition_and_location(self):
        sale=self.settle()
        original=ReturnedLine(UUID(sale['sale']['lines'][0]['line_id']),1,'NONE','EACH')
        state=ret.preview_return(principal=self.principal,sale_id=UUID(sale['sale']['id']),lines=(original,))['expected_return_state']
        physical=replace(original,disposition='PENDING_INSPECTION',location_id=self.location.pk)
        with self.assertRaises(PosConflictError):ret.return_sale(principal=self.principal,operation_id=uuid4(),session_id=UUID(self.session['id']),sale_id=UUID(sale['sale']['id']),lines=(physical,),refunds=(Refund(UUID(sale['settlement']['tenders'][0]['id']),'100.00'),),reason='Changed physical intent needs explicit new preview',expected_return_state=state)
        self.assertFalse(SaleReturn.objects.exists());self.assertFalse(ReturnedStockAllocation.objects.exists())

    def test_blind_count_does_not_expose_expected_to_entry_only_operator(self):
        for codename in ['read_financial_history','close_cash_session']:
            self.user.user_permissions.remove(Permission.objects.get(content_type__app_label='pos',codename=codename))
        f.count_cash(principal=self.principal,operation_id=uuid4(),session_id=UUID(self.session['id']),counted_ars='999.00',expected_version=1)
        self.assertNotIn('expected_ars',self.current());self.assertNotIn('review',self.current());self.assertNotIn('ledger',self.current())

    def test_ledger_bounds_cannot_withdraw_missing_cash_or_overflow(self):
        for kind,amount in [('WITHDRAWAL','1000.01'),('DEPOSIT','999999999999.99')]:
            with self.assertRaises(PosConflictError):f.move_cash(principal=self.principal,operation_id=uuid4(),session_id=UUID(self.session['id']),kind=kind,amount_ars=amount,reason='Fictional bounded movement',expected_version=1)
        self.assertEqual(CashLedgerEntry.objects.count(),1)

    def test_non_test_source_rejected_without_connection(self):
        original=dict(connection.settings_dict)
        with patch.dict(connection.settings_dict,{'NAME':'mira'}),patch.object(BaseDatabaseWrapper,'ensure_connection',side_effect=AssertionError('Must not connect')) as connect:
            with self.assertRaises(AccessDenied):f.open_session(principal=self.principal,operation_id=uuid4(),register_id=UUID(self.register['id']),opening_ars='0.00')
            connect.assert_not_called()
        self.assertEqual(connection.settings_dict,original)


def RefundAllocationCount():
    from pos.models import RefundAllocation
    return RefundAllocation.objects.count()
