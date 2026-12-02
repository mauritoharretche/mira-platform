"""Opt-in fictional recovery fixtures owned by the native Django runner."""
import hashlib
import json
import os
import re
import select
from pathlib import Path
from unittest import skipUnless

from django.apps import apps
from django.core.serializers.json import DjangoJSONEncoder
from django.db import connection
from django.test import TransactionTestCase
from uuid import UUID

from catalog.contracts import MeasurementUnit
from pos import financial
from pos import returns as sale_returns
from pos.financial_contracts import Tender, ReturnedLine, Refund
from pos.tests.test_application import PosFixture
from pos.tests.test_financial import FinancialFixture

CONTROL = Path("/control")


def verify_destination():
    token = os.environ.get("MIRA_OPS_DRILL_ID", "")
    if not re.fullmatch(r"[a-f0-9]{32}", token):
        raise AssertionError("Disposable native fixture token required")
    with connection.cursor() as cursor:
        cursor.execute("SELECT current_database(), current_setting('mira.ops01_drill_id', true)")
        if cursor.fetchone() != ("test_mira", token):
            raise AssertionError("Disposable native fixture destination mismatch")


def snapshot():
    verify_destination()
    tables = {}
    for model in apps.get_models(include_auto_created=True):
        rows = list(model.objects.order_by(model._meta.pk.name).values())
        canonical = json.dumps(rows, cls=DjangoJSONEncoder, sort_keys=True, separators=(",", ":"))
        tables[model._meta.db_table] = {"count": len(rows), "sha256": hashlib.sha256(canonical.encode()).hexdigest()}
    with connection.cursor() as cursor:
        cursor.execute("SELECT app, name, applied FROM django_migrations ORDER BY app, name")
        migrations = json.dumps(cursor.fetchall(), cls=DjangoJSONEncoder, separators=(",", ":"))
        cursor.execute("SELECT table_name, column_name, data_type, is_nullable FROM information_schema.columns WHERE table_schema='public' ORDER BY table_name, ordinal_position")
        columns = json.dumps(cursor.fetchall(), separators=(",", ":"))
        cursor.execute("SELECT count(*) FROM pg_constraint WHERE connamespace = 'public'::regnamespace AND NOT convalidated")
        if cursor.fetchone() != (0,):
            raise AssertionError("Unvalidated restored constraints")
    connection.check_constraints()
    return {"database": "test_mira", "tables": tables, "migrations_sha256": hashlib.sha256(migrations.encode()).hexdigest(),
            "columns_sha256": hashlib.sha256(columns.encode()).hexdigest(), "foreign_keys": "checked"}


def private_json(name, value):
    fd = os.open(CONTROL / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as file:
        json.dump(value, file, sort_keys=True, indent=2)
        file.write("\n")


@skipUnless(os.environ.get("MIRA_OPS_DRILL_PHASE") == "source", "Disposable recovery source opt-in only")
class SourceRecoveryTests(FinancialFixture, TransactionTestCase):
    def test_fictional_dataset_committed_until_backup_and_restore_complete(self):
        verify_destination()
        q = self.quote((self.line(quantity="2"), self.line(self.mass, "250.001", MeasurementUnit.G)))
        sale = self.settle(q, tenders=(Tender("CARD", "125.00", "125.00"), Tender("CASH", "100.00", "150.00")))
        self.assertEqual(sale["settlement"]["amount_ars"], "225.00")
        # An attributed return goes to quarantine, never straight to sellable stock.
        # QUARANTINE is the Inventory outcome, not an accepted return command.
        # Choose the original EACH line explicitly, independent of DTO ordering.
        line = next(row for row in sale["sale"]["lines"] if row["variant_id"] == str(self.each.pk))
        lines = (ReturnedLine(UUID(line["line_id"]), 1, "PENDING_INSPECTION", "EACH", self.location.pk),)
        preview = sale_returns.preview_return(principal=self.principal, sale_id=UUID(sale["sale"]["id"]), lines=lines)
        tender = next(row for row in sale["settlement"]["tenders"] if row["kind"] == "CARD")
        sale_returns.return_sale(principal=self.principal, operation_id=__import__("uuid").uuid4(), session_id=UUID(self.session["id"]),
            sale_id=UUID(sale["sale"]["id"]), lines=lines, refunds=(Refund(UUID(tender["id"]), "100.00"),),
            expected_return_state=preview["expected_return_state"], reason="Fictional recovery drill return")
        self.reconcile_financial()
        private_json("source-snapshot.json", snapshot())
        os.mkfifo(CONTROL / "release", 0o600)
        descriptor = os.open(CONTROL / "release", os.O_RDWR | os.O_NONBLOCK)
        try:
            readable, _, _ = select.select([descriptor], [], [], 300)
            self.assertTrue(readable, "Bounded restore handoff deadline exceeded")
            self.assertEqual(os.read(descriptor, 16), b"release")
        finally:
            os.close(descriptor)
        self.reconcile_financial()
        print("OPS01_SOURCE_RECONCILED=PASS", flush=True)


@skipUnless(os.environ.get("MIRA_OPS_DRILL_PHASE") == "restored", "Disposable restored verification opt-in only")
class RestoredRecoveryTests(TransactionTestCase):
    reconcile = PosFixture.reconcile
    reconcile_financial = FinancialFixture.reconcile_financial

    def test_restored_schema_records_attribution_and_ledgers_match_exactly(self):
        verify_destination()
        expected = json.loads((CONTROL / "expected-snapshot.json").read_text())
        self.assertEqual(snapshot(), expected)
        self.reconcile_financial()
        from pos.models import FinancialOperation, SaleSettlement, SaleReturn
        self.assertEqual(SaleSettlement.objects.count(), 1)
        self.assertEqual(SaleReturn.objects.count(), 1)
        self.assertGreater(FinancialOperation.objects.count(), 0)
        print("OPS01_RESTORED_RECONCILED=" + json.dumps({"schema": True, "record_hashes": True, "foreign_keys": True,
            "financial": True, "inventory": True, "audit": True, "settlements": 1, "returns": 1}), flush=True)
