from decimal import Decimal
from uuid import uuid4
from django.db import connection, transaction, IntegrityError
from django.db.migrations.executor import MigrationExecutor
from django.db.migrations.state import ProjectState
from django.db.migrations.autodetector import MigrationAutodetector
from django.apps import apps
from django.test import TransactionTestCase, TestCase
from inventory.tests.test_application import assert_test_database
from pos.models import CashSession, CashLedgerEntry, FinancialOperation, SaleSettlement, Sale, SaleLine
from .test_financial import FinancialFixture


class CashDatabaseConstraintsTests(FinancialFixture, TestCase):
    def test_one_active_register_and_one_opening_entry_enforced_by_database(self):
        session = CashSession.objects.get()
        with self.assertRaises(IntegrityError), transaction.atomic():
            CashSession.objects.create(register_id=session.register_id, operation_id=uuid4(), responsible_actor_id=session.responsible_actor_id, opening_ars=Decimal('0.00'), opened_by=session.opened_by)
        with self.assertRaises(IntegrityError), transaction.atomic():
            CashLedgerEntry.objects.create(session=session, operation_id=uuid4(), kind='OPENING', direction='IN', amount_ars=Decimal('0.00'), actor_id=session.opened_by)
        self.assertEqual(CashLedgerEntry.objects.count(), 1)


class FinancialMigrationTests(TransactionTestCase):
    def test_additive_upgrade_preserves_unsettled_snapshots_without_financial_backfill(self):
        assert_test_database(self)
        executor = MigrationExecutor(connection)
        latest = executor.loader.graph.leaf_nodes()
        quote_id, sale_id, operation_id, reservation_id, line_id = [uuid4() for _ in range(5)]
        snapshot = {'product_name': 'Fictional historical snapshot', 'quantity': '1', 'unit': 'EACH', 'amount_ars': '1.00'}
        try:
            executor.migrate([('pos', '0001_initial')])
            old = executor.loader.project_state([('pos', '0001_initial')]).apps
            Quote, OldSale, Line = [old.get_model('pos', name) for name in ('SaleQuote', 'Sale', 'SaleLine')]
            from django.utils import timezone
            from datetime import timedelta
            q = Quote.objects.create(id=quote_id, actor_id='fictional-history', state='COMMITTED', snapshot={'lines': [snapshot], 'total_ars': '1.00', 'currency': 'ARS'}, expires_at=timezone.now()+timedelta(minutes=1))
            OldSale.objects.create(id=sale_id, quote=q, operation_id=operation_id, request_sha256='a'*64, actor_id='fictional-history', total_ars='1.00', reservation_id=reservation_id, inventory_trace={'fixture': 'fictional historical migration row'})
            Line.objects.create(id=line_id, sale_id=sale_id, ordinal=1, variant_id=uuid4(), snapshot=snapshot)
            before = OldSale.objects.filter(pk=sale_id).values().get()
            executor = MigrationExecutor(connection)
            executor.migrate(latest)
            self.assertEqual(Sale.objects.filter(pk=sale_id).values().get(), before)
            self.assertEqual(SaleLine.objects.get(pk=line_id).snapshot, snapshot)
            self.assertEqual(Sale.objects.get(pk=sale_id).settlement, 'UNSETTLED')
            self.assertFalse(FinancialOperation.objects.exists())
            self.assertFalse(CashSession.objects.exists())
            self.assertFalse(CashLedgerEntry.objects.exists())
            self.assertFalse(SaleSettlement.objects.exists())
            self.assertFalse(MigrationAutodetector(executor.loader.project_state(), ProjectState.from_apps(apps)).changes(graph=executor.loader.graph))
        finally:
            MigrationExecutor(connection).migrate(latest)
