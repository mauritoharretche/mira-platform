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
        cursor.execute("SELECT c.relname, t.tgname, pg_get_triggerdef(t.oid) FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND NOT t.tgisinternal ORDER BY c.relname,t.tgname")
        triggers = json.dumps(cursor.fetchall(), separators=(",", ":"))
        cursor.execute("SELECT p.proname, pg_get_functiondef(p.oid) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='public' AND p.prokind='f' ORDER BY p.proname,pg_get_function_identity_arguments(p.oid)")
        functions = json.dumps(cursor.fetchall(), separators=(",", ":"))
    connection.check_constraints()
    return {"database": "test_mira", "tables": tables, "migrations_sha256": hashlib.sha256(migrations.encode()).hexdigest(),
            "columns_sha256": hashlib.sha256(columns.encode()).hexdigest(), "triggers_sha256": hashlib.sha256(triggers.encode()).hexdigest(),
            "functions_sha256": hashlib.sha256(functions.encode()).hexdigest(), "foreign_keys": "checked"}


def private_json(name, value):
    fd = os.open(CONTROL / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as file:
        json.dump(value, file, sort_keys=True, indent=2)
        file.write("\n")


def reconcile_orders(test):
    """Domain reads/recovery remain valid after exact restore, without new writes."""
    from django.contrib.auth import authenticate
    from orders import application
    from orders.models import Order, OrderEvent, OrderOperation
    from orders.tests.fixtures import PASSWORD
    from audit.models import OrderAuditEntry
    from inventory.models import StockReservation
    principal = authenticate(username="fictional-recovery-orders", password=PASSWORD)
    test.assertIsNotNone(principal)
    test.assertEqual(Order.objects.filter(channel='INTERNAL_OPERATOR').count(), 2)
    test.assertCountEqual(Order.objects.filter(channel="INTERNAL_OPERATOR").values_list("state", flat=True), ["RESERVED", "FULFILLED"])
    for order in Order.objects.filter(channel="INTERNAL_OPERATOR"):
        result = application.read_order(principal=principal, order_id=order.pk)
        test.assertEqual((result["id"], result["state"]), (str(order.pk), order.state))
        reservation = StockReservation.objects.get(pk=order.reservation_id)
        test.assertEqual((reservation.source, reservation.reference), ("ORDERS-01", str(order.pk)))
        test.assertEqual(reservation.state, "ACTIVE" if order.state == "RESERVED" else "CONSUMED")
    test.assertEqual(OrderEvent.objects.count(), OrderAuditEntry.objects.count())
    test.assertEqual(OrderOperation.objects.filter(channel="INTERNAL_OPERATOR").count(), OrderEvent.objects.filter(quote__channel="INTERNAL_OPERATOR", operation_id__in=OrderOperation.objects.filter(channel="INTERNAL_OPERATOR").values("pk")).count())
    for operation in OrderOperation.objects.filter(channel="INTERNAL_OPERATOR"):
        recovered = application.lookup_operation(principal=principal, operation_id=operation.pk)
        test.assertEqual((recovered["result"], recovered["request_sha256"]), (operation.result, operation.request_sha256))
        event = OrderEvent.objects.get(operation_id=operation.pk)
        audit = OrderAuditEntry.objects.get(event_id=event.pk)
        test.assertEqual((audit.actor_id, audit.action), (operation.actor_id, event.action))


def build_storefront_recovery(test):
    from storefront.tests.fixtures import prepare_storefront, customer_staff, guest, quote, create, command
    from orders import customer
    from inventory.quantities import format_quantity
    from django.utils import timezone
    from uuid import uuid4
    _, _, _, variants, _ = prepare_storefront(prefix='FIC-WEB-RESTORE')
    principal = guest()
    staff = customer_staff('fictional-recovery-storefront-staff')
    reserved = create(principal, quote(principal, variants[0]))['result']
    quoted = quote(principal, variants[1], '100.000', 'G')
    fulfilled = create(principal, quoted)['result']
    test.assertEqual(create(principal, quoted)['outcome'], 'REJECTED')
    from payments.storefront import pay
    from payments import simulator
    from unittest.mock import patch
    original = simulator.submit
    def interrupted(**kwargs): return original(**{**kwargs, 'scenario': 'INTERRUPTED'})
    with patch.object(simulator, 'submit', side_effect=interrupted):
        pay(principal=principal, order_id=UUID(reserved['id']), operation_id=uuid4(), expected_version=reserved['version'])
    pay(principal=principal, order_id=UUID(fulfilled['id']), operation_id=uuid4(), expected_version=fulfilled['version'])
    detail = customer.read_order(principal=staff, order_id=UUID(fulfilled['id']))
    for allocation in detail['reservation']['allocations']:
        line = next(row for row in detail['lines'] if row['variant_id'] == allocation['variant_id'])
        amount = format_quantity(int(allocation['base_quantity']), 'G')
        evidence = {'id': str(uuid4()), 'net': amount, 'unit': 'G', 'resolution': '0.001',
            'observed_at': timezone.now().isoformat(), 'provenance': 'FICTIONAL_MANUAL', 'verified': True, 'stable': True}
        result = command(staff, 'prepare', {'order_id': detail['id'], 'expected_version': detail['version'],
            'line_id': line['id'], 'allocation_id': allocation['id'], 'quantity': amount, 'unit': 'G', 'measurement': evidence})
        test.assertEqual(result['outcome'], 'COMMITTED'); detail = result['result']
    for action in ('ready', 'fulfill'):
        result = command(staff, action, {'order_id': detail['id'], 'expected_version': detail['version']})
        test.assertEqual(result['outcome'], 'COMMITTED'); detail = result['result']
    test.assertEqual(reserved['state'], 'RESERVED')
    test.assertEqual(customer.read_order(principal=principal, order_id=UUID(detail['id']))['state'], 'FULFILLED')


def reconcile_storefront(test):
    from django.contrib.auth import authenticate
    from storefront.tests.fixtures import PASSWORD
    from catalog.models import StorefrontPublication, StorefrontPublicationRevision
    from identity.models import GuestIdentity, GuestSession
    from orders import customer
    from orders.models import Order, OrderOperation, OrderEvent
    from audit.models import CatalogStorefrontAuditEntry, OrderAuditEntry
    from inventory.models import StockReservation
    staff = authenticate(username='fictional-recovery-storefront-staff', password=PASSWORD)
    test.assertIsNotNone(staff)
    test.assertEqual(GuestIdentity.objects.count(), 1)
    test.assertEqual(GuestSession.objects.count(), 1)
    guest_session = GuestSession.objects.select_related('owner').get()
    test.assertRegex(guest_session.token_sha256, r'^[a-f0-9]{64}$')
    test.assertEqual(guest_session.expires_at, guest_session.owner.expires_at)
    test.assertIsNone(guest_session.invalidated_at)
    test.assertEqual(StorefrontPublication.objects.count(), 2)
    test.assertEqual(StorefrontPublicationRevision.objects.count(), 2)
    for revision in StorefrontPublicationRevision.objects.all():
        audit = CatalogStorefrontAuditEntry.objects.get(revision_id=revision.pk)
        test.assertEqual((audit.actor_id, audit.version, audit.product_id), (revision.actor_id, revision.version, revision.publication_id))
    orders = Order.objects.filter(channel=customer.CHANNEL)
    test.assertCountEqual(orders.values_list('state', flat=True), ['RESERVED', 'FULFILLED'])
    from payments.models import PaymentIntent, PaymentEvent, SimulatorResource, InboxEvidence
    from orders.models import OrderFunding
    from audit.models import PaymentAuditEntry
    test.assertEqual(PaymentIntent.objects.filter(order_id__in=orders.values('pk')).count(),
                     orders.count())
    for order in orders:
        if order.state == 'FULFILLED':
            intent = PaymentIntent.objects.get(order_id=order.pk, actor_id=order.actor_id)
            charge = intent.commands.get(kind='CHARGE')
            test.assertEqual((charge.state, charge.amount_ars), ('CAPTURED', order.total_ars))
            test.assertTrue(OrderFunding.objects.filter(order=order, intent_id=intent.pk,
                state='COVERED', secured_ars=order.total_ars).exists())
            test.assertTrue(SimulatorResource.objects.filter(pk=charge.pk, kind='CHARGE',
                amount_ars=order.total_ars, state='CAPTURED').exists())
            test.assertEqual(InboxEvidence.objects.filter(command=charge, applied=True).count(), 1)
            events = PaymentEvent.objects.filter(intent=intent)
            test.assertEqual(events.count(), 5)
            for event in events:
                test.assertTrue(PaymentAuditEntry.objects.filter(event_id=event.pk,
                    intent_id=intent.pk, actor_id=order.actor_id, action=event.action).exists())
        else:
            intent = PaymentIntent.objects.get(order_id=order.pk, actor_id=order.actor_id)
            charge = intent.commands.get(kind='CHARGE')
            test.assertEqual(charge.state, 'UNKNOWN')
            test.assertEqual(OrderFunding.objects.get(order=order).state, 'PENDING')
            test.assertEqual(InboxEvidence.objects.filter(command=charge).count(), 0)
            # Querying the fictional external store is evidence, not an automatic
            # financial projection update, and never causes another charge.
            from payments import simulator
            test.assertEqual(simulator.read(charge.pk)['state'], 'CAPTURED')
            test.assertEqual(PaymentEvent.objects.filter(intent=intent).count(), 4)
            test.assertEqual(PaymentEvent.objects.filter(intent=intent).count(), PaymentAuditEntry.objects.filter(intent_id=intent.pk).count())
        test.assertEqual(order.guest_owner_id, guest_session.owner_id)
        test.assertEqual(order.actor_id, 'guest:' + str(guest_session.owner_id))
        restored = customer.read_order(principal=staff, order_id=order.pk)
        test.assertEqual((restored['id'], restored['state']), (str(order.pk), order.state))
        reservation = StockReservation.objects.get(pk=order.reservation_id)
        test.assertEqual((reservation.actor_id, reservation.source, reservation.reference), (order.actor_id, 'ORDERS-WEB', str(order.pk)))
    operations = OrderOperation.objects.filter(channel=customer.CHANNEL)
    test.assertEqual(operations.count(), 8)
    test.assertEqual(operations.filter(outcome='REJECTED').count(), 1)
    for operation in operations:
        test.assertEqual(operation.guest_owner_id, guest_session.owner_id)
        digest = hashlib.sha256(json.dumps({'actor_id': operation.actor_id, 'channel': customer.CHANNEL,
            'action': operation.action, 'payload': operation.request}, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode()).hexdigest()
        test.assertEqual(operation.request_sha256, digest)
        events = OrderEvent.objects.filter(operation_id=operation.pk)
        test.assertEqual(events.count(), int(operation.outcome == 'COMMITTED'))
        if operation.outcome == 'COMMITTED':
            event = events.get(); audit = OrderAuditEntry.objects.get(event_id=event.pk)
            test.assertEqual((audit.actor_id, audit.action), (operation.actor_id, event.action))
        if operation.actor_id == str(staff.pk):
            test.assertEqual(customer.lookup_operation(principal=staff, operation_id=operation.pk)['result'], operation.result)
    test.assertEqual(OrderEvent.objects.count(), OrderAuditEntry.objects.count())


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
        from orders.tests.fixtures import operator, quote, create, prepare, transition
        _, order_actor = operator("fictional-recovery-orders")
        reserved = create(order_actor, quote(order_actor, (self.each,)))
        fulfilled = create(order_actor, quote(order_actor, (self.mass,), "100.000", "G"), "DELIVERY")
        fulfilled = transition(order_actor, prepare(order_actor, fulfilled), "ready")
        transition(order_actor, fulfilled, "fulfill")
        self.assertEqual(reserved["state"], "RESERVED")
        # Preserve PAY-01 internal capture with a pending refund across restore.
        from django.contrib.auth.models import Permission
        from payments.tests.fixtures import command as payment_command, intent, attempt
        from payments.models import PaymentCommand
        order_actor.user_permissions.add(*Permission.objects.filter(content_type__app_label='payments'))
        # Reauthenticate so permission caches cannot conceal or invent a grant.
        from django.contrib.auth import authenticate
        from orders.tests.fixtures import PASSWORD
        order_actor = authenticate(username='fictional-recovery-orders', password=PASSWORD)
        internal = intent(order_actor, reserved)
        charge = attempt(order_actor, internal)
        payment_command(order_actor, 'dispatch', {'command_id': charge})
        refund = payment_command(order_actor, 'refund', {'intent_id': internal, 'amount_ars': '25.00', 'scenario': 'PENDING', 'reason': 'Fictional restore pending refund'})['result']['command_id']
        payment_command(order_actor, 'dispatch', {'command_id': refund})
        self.assertEqual(PaymentCommand.objects.get(pk=refund).state, 'PENDING')
        build_storefront_recovery(self)
        reconcile_orders(self)
        reconcile_storefront(self)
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
        reconcile_orders(self)
        reconcile_storefront(self)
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
        reconcile_orders(self)
        reconcile_storefront(self)
        from payments.models import PaymentCommand, PaymentEvent
        from audit.models import PaymentAuditEntry
        from orders.models import Order
        from orders.payments import require_coverage
        from orders.contracts import OrderConflictError
        from django.db import transaction
        internal = Order.objects.get(channel='INTERNAL_OPERATOR', state='RESERVED')
        from payments.models import PaymentIntent
        intent = PaymentIntent.objects.get(order_id=internal.pk)
        self.assertEqual(intent.commands.get(kind='REFUND').state, 'PENDING')
        self.assertEqual(intent.commands.get(kind='CHARGE').state, 'CAPTURED')
        self.assertEqual(PaymentEvent.objects.count(), PaymentAuditEntry.objects.count())
        from inventory.locking import lock_inventory
        with transaction.atomic(), self.assertRaises(OrderConflictError):
            lock_inventory(); require_coverage(internal)
        from pos.models import FinancialOperation, SaleSettlement, SaleReturn
        self.assertEqual(SaleSettlement.objects.count(), 1)
        self.assertEqual(SaleReturn.objects.count(), 1)
        self.assertGreater(FinancialOperation.objects.count(), 0)
        print("OPS01_RESTORED_RECONCILED=" + json.dumps({"schema": True, "record_hashes": True, "foreign_keys": True,
            "financial": True, "inventory": True, "audit": True, "settlements": 1, "returns": 1}), flush=True)
