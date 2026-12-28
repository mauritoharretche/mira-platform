"""The migration boundary, not a missing payment attempt, defines legacy orders."""
from unittest.mock import patch
from uuid import UUID

from django.db import IntegrityError, transaction, connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase

from inventory.models import StockReservation, StockMovement
from orders import application, customer
from orders.models import Order, OrderEvent, OrderFunding, OrderQuote
from storefront.tests.fixtures import prepare_storefront, guest, customer_staff, quote, create, command


class WebPolicyPersistenceTests(TransactionTestCase):
    def setUp(self):
        _, _, _, variants, _ = prepare_storefront(prefix="FIC-POLICY")
        self.owner = guest()
        self.staff = customer_staff("fictional-policy-staff")
        self.quoted = quote(self.owner, variants[0])

    def test_new_web_creation_cannot_use_the_legacy_shape_or_unknown_policy(self):
        original = application._event
        for marker in (None, "UNKNOWN", 1):
            def invalid_event(*args, **kwargs):
                if args[3] == "orders.created":
                    details = dict(kwargs["details"])
                    if marker is None:
                        details.pop("payment_policy")
                    else:
                        details["payment_policy"] = marker
                    kwargs["details"] = details
                return original(*args, **kwargs)

            with self.subTest(marker=marker), patch.object(application, "_event", invalid_event):
                with self.assertRaises(IntegrityError):
                    create(self.owner, self.quoted)
            self.assertFalse(Order.objects.exists())
            self.assertFalse(StockReservation.objects.exists())
            self.assertFalse(OrderFunding.objects.exists())
            self.assertEqual(OrderQuote.objects.get(pk=self.quoted["id"]).state, "QUOTED")
            self.assertFalse(OrderEvent.objects.filter(action="orders.created").exists())
            self.assertFalse(StockMovement.objects.filter(kind="CONSUMPTION").exists())

    def test_missing_creation_fact_cannot_commit_a_new_order(self):
        original = application._event

        def missing_event(*args, **kwargs):
            if args[3] != "orders.created":
                return original(*args, **kwargs)

        with patch.object(application, "_event", missing_event):
            self.assertEqual(create(self.owner, self.quoted)["outcome"], "REJECTED")
        self.assertFalse(Order.objects.exists())
        self.assertFalse(StockReservation.objects.exists())

    def test_recorded_policy_cannot_be_changed_or_deleted(self):
        created = create(self.owner, self.quoted)["result"]
        event = OrderEvent.objects.get(order_id=created["id"], version=1)
        for mutation in (lambda: OrderEvent.objects.filter(pk=event.pk).update(details={}),
                         lambda: OrderEvent.objects.filter(pk=event.pk).delete()):
            with self.assertRaises(IntegrityError), transaction.atomic():
                mutation()
        event.refresh_from_db()
        self.assertEqual(event.details["payment_policy"], "SIMULATED_FULL_V1")
        self.assertEqual(customer.read_order(principal=self.owner,
            order_id=UUID(created["id"]))["web_payment"], "REQUIRED")


class WebPolicyMigrationTests(TransactionTestCase):
    def test_real_pre_migration_order_retains_its_original_unpaid_terms(self):
        previous = [("orders", "0006_funding_identity_guard")]
        executor = MigrationExecutor(connection)
        # Restore the whole pre-test graph, including additive provider terms.
        # A fixed old leaf leaves later tests running against a partial schema.
        current = executor.loader.graph.leaf_nodes()
        executor.migrate(previous)
        try:
            _, _, _, variants, _ = prepare_storefront(prefix="FIC-LEGACY-POLICY")
            owner, staff = guest(), customer_staff("fictional-legacy-policy-staff")
            original = application._event

            def historical_creation(*args, **kwargs):
                if args[3] == "orders.created":
                    kwargs["details"] = {k: v for k, v in kwargs["details"].items()
                                         if k != "payment_policy"}
                return original(*args, **kwargs)

            # Emulate the actual pre-migration binary shape, with the new INSERT
            # trigger absent. No trigger is disabled and no old event is edited.
            with patch.object(application, "_event", historical_creation):
                created = create(owner, quote(owner, variants[0]))["result"]
            creation = OrderEvent.objects.get(order_id=created["id"], version=1)
            old_details = creation.details
        finally:
            MigrationExecutor(connection).migrate(current)

        self.assertNotIn("payment_policy", old_details)
        creation.refresh_from_db()
        self.assertEqual(creation.details, old_details)
        order = customer.read_order(principal=staff, order_id=UUID(created["id"]))
        self.assertNotIn("web_payment", order)
        allocation, line = order["reservation"]["allocations"][0], order["lines"][0]
        prepared = command(staff, "prepare", {"order_id": order["id"],
            "expected_version": order["version"], "line_id": line["id"],
            "allocation_id": allocation["id"], "quantity": "1", "unit": "EACH", "measurement": None})
        self.assertEqual(prepared["outcome"], "COMMITTED")
        for action in ("ready", "fulfill"):
            order = prepared["result"]
            prepared = command(staff, action, {"order_id": order["id"], "expected_version": order["version"]})
            self.assertEqual(prepared["outcome"], "COMMITTED")
        self.assertEqual(prepared["result"]["state"], "FULFILLED")
        self.assertFalse(OrderFunding.objects.exists())
        self.assertEqual(StockMovement.objects.filter(kind="CONSUMPTION").count(), 1)
