from datetime import timedelta
from decimal import Decimal
from queue import Queue
from threading import Barrier, Thread
from unittest.mock import patch
from uuid import UUID, uuid4

from django.db import IntegrityError, close_old_connections, transaction
from django.conf import settings
from django.db.backends.base.base import BaseDatabaseWrapper
from django.test import TransactionTestCase, override_settings
from django.utils import timezone

from audit.models import PaymentAuditEntry
from identity.contracts import AccessDenied
from inventory.models import StockMovement, StockPosition
from orders import application as orders
from orders.contracts import OrderConflictError
from orders.models import OrderFunding
from orders.tests.fixtures import operator, prepare, transition
from payments import application, simulator
from payments.contracts import PaymentConflictError, PaymentNotFoundError
from payments.models import PaymentCommand, PaymentEvent, PaymentIntent, PaymentOperation, InboxEvidence, Reconciliation, SimulatorResource
from pos.models import FinancialOperation
from .fixtures import prepare_payment, command, intent, attempt, read


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class PaymentApplicationTests(TransactionTestCase):
    def setUp(self):
        self.user, self.actor, self.order, self.variants = prepare_payment()

    def create_intent(self):
        return intent(self.actor, self.order)

    def charge(self, scenario="APPROVE"):
        payment = self.create_intent()
        row = attempt(self.actor, payment, scenario)
        command(self.actor, "dispatch", {"command_id": row})
        return payment, row

    def test_acceptance_is_not_capture_and_no_inventory_or_pos_effect(self):
        before = StockMovement.objects.count()
        payment = self.create_intent()
        row = attempt(self.actor, payment)
        observed = read(self.actor, payment)
        self.assertEqual(observed["captured_ars"], "0.00")
        self.assertEqual(observed["commands"][0]["state"], "QUEUED")
        self.assertFalse(SimulatorResource.objects.exists())
        receipt = command(self.actor, "dispatch", {"command_id": row})
        self.assertEqual(receipt["result"]["financial_result"], "NOT_ESTABLISHED_BY_ACCEPTANCE")
        observed = read(self.actor, payment)
        self.assertEqual(observed["captured_ars"], "100.00")
        self.assertEqual(observed["funding"]["state"], "COVERED")
        self.assertEqual(StockMovement.objects.count(), before)
        self.assertEqual(StockPosition.objects.get(variant_id=self.variants[0].pk).on_hand, 10)
        self.assertFalse(FinancialOperation.objects.exists())
        self.assertEqual(PaymentEvent.objects.count(), PaymentAuditEntry.objects.count())

    def test_receipts_replay_without_dispatch_and_changed_content_conflicts(self):
        payment = self.create_intent()
        op = uuid4()
        value = {"intent_id": payment, "scenario": "APPROVE"}
        first = command(self.actor, "attempt", value, op)
        self.assertEqual(command(self.actor, "attempt", value, op), first)
        with self.assertRaises(PaymentConflictError):
            command(self.actor, "attempt", {**value, "scenario": "REJECT"}, op)
        dispatched = uuid4()
        payload = {"command_id": first["result"]["command_id"]}
        receipt = command(self.actor, "dispatch", payload, dispatched)
        with patch.object(simulator, "submit", side_effect=AssertionError("No second dispatch")):
            self.assertEqual(command(self.actor, "dispatch", payload, dispatched), receipt)
        self.assertEqual(application.lookup_operation(principal=self.actor, operation_id=op), first)

    def test_lost_and_interrupted_dispatch_block_new_charge_and_recover_by_query(self):
        for scenario in ("LOST", "INTERRUPTED"):
            with self.subTest(scenario=scenario):
                if scenario == "INTERRUPTED":
                    _, actor, order, _ = prepare_payment("fictional-interrupted")
                else:
                    actor, order = self.actor, self.order
                payment = intent(actor, order)
                row = attempt(actor, payment, scenario)
                command(actor, "dispatch", {"command_id": row})
                self.assertEqual(read(actor, payment)["commands"][0]["state"], "UNKNOWN")
                with self.assertRaises(PaymentConflictError):
                    attempt(actor, payment)
                with patch.object(simulator, "submit", side_effect=AssertionError("Recovery must not dispatch")):
                    command(actor, "recover", {"command_id": row})
                self.assertEqual(read(actor, payment)["captured_ars"], "100.00")
        self.assertEqual(SimulatorResource.objects.count(), 2)

    def test_crash_before_dispatch_absence_does_not_authorize_resend(self):
        payment = self.create_intent()
        row = attempt(self.actor, payment)
        now = timezone.now()
        with patch.object(simulator, "submit", side_effect=RuntimeError("Fictional process interruption")):
            with self.assertRaises(RuntimeError):
                command(self.actor, "dispatch", {"command_id": row})
        self.assertEqual(read(self.actor, payment)["commands"][0]["state"], "DISPATCHING")
        with self.assertRaises(PaymentConflictError):
            command(self.actor, "recover", {"command_id": row})
        with patch("django.utils.timezone.now", return_value=now + timedelta(seconds=31)):
            command(self.actor, "recover", {"command_id": row})
        self.assertEqual(read(self.actor, payment)["commands"][0]["state"], "UNKNOWN")
        with self.assertRaises(PaymentConflictError):
            command(self.actor, "dispatch", {"command_id": row})
        with self.assertRaises(PaymentConflictError):
            attempt(self.actor, payment)
        self.assertFalse(SimulatorResource.objects.exists())
        with self.assertRaises(PaymentNotFoundError):
            application.lookup_operation(principal=self.actor, operation_id=uuid4())

    def test_effect_before_publication_and_inbox_before_application_are_recoverable(self):
        payment = self.create_intent()
        row = attempt(self.actor, payment)
        with patch.object(application, "_publish", side_effect=RuntimeError("Fictional publication crash")):
            with self.assertRaises(RuntimeError):
                command(self.actor, "dispatch", {"command_id": row})
        self.assertEqual(SimulatorResource.objects.get(pk=row).state, "CAPTURED")
        with patch("django.utils.timezone.now", return_value=timezone.now() + timedelta(seconds=31)):
            with patch.object(application, "_apply", side_effect=RuntimeError("Fictional application crash")):
                with self.assertRaises(RuntimeError):
                    command(self.actor, "recover", {"command_id": row})
            self.assertTrue(InboxEvidence.objects.filter(applied=False).exists())
            command(self.actor, "recover", {"command_id": row})
        self.assertEqual(read(self.actor, payment)["captured_ars"], "100.00")
        self.assertEqual(SimulatorResource.objects.count(), 1)

    def test_failed_attempt_then_explicit_new_attempt(self):
        payment, _ = self.charge("REJECT")
        self.assertEqual(read(self.actor, payment)["captured_ars"], "0.00")
        row = attempt(self.actor, payment)
        command(self.actor, "dispatch", {"command_id": row})
        self.assertEqual(read(self.actor, payment)["captured_ars"], "100.00")

    def test_duplicate_and_out_of_order_notifications_preserve_current_state(self):
        payment, row = self.charge("PENDING")
        old = simulator.read(UUID(row))
        command(self.actor, "advance", {"command_id": row, "state": "CAPTURED"})
        event_id = uuid4()
        value = {"command_id": row, "event_id": str(event_id), "revision": "1"}
        command(self.actor, "notify", value)
        count = PaymentEvent.objects.count()
        command(self.actor, "notify", value)
        self.assertEqual(PaymentEvent.objects.count(), count)
        actor = application.require_capability(principal=self.actor, capability=application.Capability.PAY_SIMULATE)
        stale_id = uuid4()
        application._publish(actor, PaymentCommand.objects.get(pk=row), old, stale_id, 1)
        application._apply(self.actor, stale_id)
        current = read(self.actor, payment)
        self.assertEqual(current["commands"][0]["revision"], "2")
        self.assertEqual(current["captured_ars"], "100.00")
        self.assertTrue(PaymentEvent.objects.filter(details__stale=True).exists())

    def test_malformed_or_wrong_economic_evidence_does_not_confirm(self):
        payment, row = self.charge("PENDING")
        actor = application.require_capability(principal=self.actor, capability=application.Capability.PAY_SIMULATE)
        for field, wrong in (("amount_ars", "999.00"), ("currency", "USD"), ("account", "OTHER"), ("economic_id", str(uuid4())), ("mode", "REAL")):
            with self.subTest(field=field):
                evidence = {**simulator.read(UUID(row)), field: wrong}
                event_id = uuid4()
                application._publish(actor, PaymentCommand.objects.get(pk=row), evidence, event_id, 1)
                with self.assertRaises(PaymentConflictError):
                    application._apply(self.actor, event_id)
        self.assertEqual(read(self.actor, payment)["captured_ars"], "0.00")
        self.assertFalse(InboxEvidence.objects.filter(applied=True, observation__currency="USD").exists())

    def test_late_capture_is_exception_without_reservation_or_stock_resurrection(self):
        payment, row = self.charge("PENDING")
        before = StockMovement.objects.count()
        with patch("django.utils.timezone.now", return_value=timezone.now() + timedelta(seconds=901)):
            command(self.actor, "advance", {"command_id": row, "state": "CAPTURED"})
            state = read(self.actor, payment)
        self.assertEqual(state["captured_ars"], "100.00")
        self.assertEqual(state["funding"]["state"], "EXCEPTION")
        self.assertEqual(StockMovement.objects.count(), before)
        self.assertEqual(state["commands"][0]["state"], "CAPTURED")

    def test_refund_unknown_reserves_capacity_and_reconciliation_is_append_only(self):
        payment, _ = self.charge()
        row = command(self.actor, "refund", {"intent_id": payment, "amount_ars": "60.00", "reason": "Fictional refund", "scenario": "LOST"})["result"]["command_id"]
        command(self.actor, "dispatch", {"command_id": row})
        self.assertEqual(read(self.actor, payment)["refund_held_ars"], "60.00")
        with self.assertRaises(PaymentConflictError):
            command(self.actor, "refund", {"intent_id": payment, "amount_ars": "50.00", "reason": "Fictional excess", "scenario": "APPROVE"})
        command(self.actor, "recover", {"command_id": row})
        self.assertEqual(read(self.actor, payment)["refunded_ars"], "60.00")
        command(self.actor, "reconcile", {"intent_id": payment})
        self.assertTrue(Reconciliation.objects.get().snapshot["matched"])
        self.assertEqual(Reconciliation.objects.get().snapshot["settlement"], "NOT_OBSERVED")
        self.assertEqual(read(self.actor, payment)["funding"]["state"], "BLOCKED")

    def test_payment_policy_blocks_fulfillment_without_changing_legacy_flow(self):
        payment = self.create_intent()
        order = orders.read_order(principal=self.actor, order_id=UUID(self.order["id"]))
        ready = transition(self.actor, prepare(self.actor, order), "ready")
        with self.assertRaises(OrderConflictError):
            transition(self.actor, ready, "fulfill")
        row = attempt(self.actor, payment)
        command(self.actor, "dispatch", {"command_id": row})
        ready = orders.read_order(principal=self.actor, order_id=UUID(self.order["id"]))
        self.assertEqual(transition(self.actor, ready, "fulfill")["state"], "FULFILLED")
        self.assertEqual(StockMovement.objects.filter(kind="CONSUMPTION").count(), 1)
        command(self.actor, "notify", {"command_id": row, "event_id": str(uuid4()), "revision": "1"})
        command(self.actor, "reconcile", {"intent_id": payment})
        self.assertEqual(read(self.actor, payment)["funding"]["state"], "COVERED")

    def test_authorization_ownership_and_audit_rollback(self):
        payment = self.create_intent()
        user, other = operator("fictional-pay-outsider")
        user.user_permissions.add(*self.user.user_permissions.all())
        with self.assertRaises(PaymentNotFoundError):
            read(other, payment)
        _, denied = operator("fictional-pay-denied", permissions=[])
        with self.assertRaises(AccessDenied):
            command(denied, "attempt", {})
        before = PaymentCommand.objects.count()
        with patch("audit.application.record_payment_event", side_effect=RuntimeError("Fictional Audit outage")):
            with self.assertRaises(RuntimeError):
                attempt(self.actor, payment)
        self.assertEqual(PaymentCommand.objects.count(), before)
        self.assertEqual(PaymentEvent.objects.count(), PaymentAuditEntry.objects.count())

    def race(self, left, right):
        barrier, results = Barrier(2, timeout=10), Queue()
        def work(call):
            close_old_connections()
            try:
                barrier.wait()
                results.put(("ok", call()))
            except (PaymentConflictError, OrderConflictError):
                results.put(("conflict", None))
            except BaseException as error:
                results.put(("error", type(error).__name__))
            finally:
                close_old_connections()
        threads = [Thread(target=work, args=(fn,)) for fn in (left, right)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=20)
            self.assertFalse(thread.is_alive())
        rows = [results.get_nowait() for _ in threads]
        self.assertFalse(any(k == "error" for k, _ in rows), rows)
        return rows

    def test_concurrent_charges_and_refunds_cannot_duplicate_or_exceed_capture(self):
        payment = self.create_intent()
        rows = self.race(lambda: attempt(self.actor, payment), lambda: attempt(self.actor, payment))
        self.assertCountEqual([k for k, _ in rows], ["ok", "conflict"])
        row = PaymentCommand.objects.get().pk
        command(self.actor, "dispatch", {"command_id": str(row)})
        value = {"intent_id": payment, "amount_ars": "60.00", "reason": "Fictional race", "scenario": "APPROVE"}
        rows = self.race(lambda: command(self.actor, "refund", value), lambda: command(self.actor, "refund", value))
        self.assertCountEqual([k for k, _ in rows], ["ok", "conflict"])
        self.assertEqual(read(self.actor, payment)["refund_held_ars"], "60.00")

    def test_concurrent_duplicate_dispatch_and_notification_are_idempotent(self):
        payment = self.create_intent()
        row = attempt(self.actor, payment, "PENDING")
        operation = uuid4()
        results = self.race(lambda: command(self.actor, "dispatch", {"command_id": row}, operation), lambda: command(self.actor, "dispatch", {"command_id": row}, operation))
        self.assertEqual([kind for kind, _ in results], ["ok", "ok"])
        self.assertEqual(SimulatorResource.objects.count(), 1)
        event_id = str(uuid4())
        value = {"command_id": row, "event_id": event_id, "revision": "1"}
        results = self.race(lambda: command(self.actor, "notify", value), lambda: command(self.actor, "notify", value))
        self.assertEqual([kind for kind, _ in results], ["ok", "ok"])
        self.assertEqual(InboxEvidence.objects.filter(pk=event_id, applied=True).count(), 1)
        self.assertEqual(PaymentEvent.objects.filter(details__inbox_id=event_id).count(), 2)
        self.assertEqual(read(self.actor, payment)["captured_ars"], "0.00")

    def test_history_and_economic_bindings_are_database_protected(self):
        payment, row = self.charge()
        command(self.actor, "reconcile", {"intent_id": payment})
        for model, update in ((PaymentIntent, {"amount_ars": Decimal("1.00")}), (PaymentOperation, {"result": {}}), (PaymentEvent, {"details": {}}), (PaymentAuditEntry, {"action": "refund.requested"}), (Reconciliation, {"snapshot": {}}), (PaymentCommand, {"amount_ars": Decimal("1.00")}), (SimulatorResource, {"amount_ars": Decimal("1.00")}), (OrderFunding, {"intent_id": uuid4()})):
            with self.subTest(model=model.__name__), self.assertRaises(IntegrityError), transaction.atomic():
                model.objects.all().update(**update)

    def test_funding_audit_failure_rolls_back_local_application_but_preserves_external_fact(self):
        payment = self.create_intent()
        row = attempt(self.actor, payment)
        with patch("audit.application.record_order_event", side_effect=RuntimeError("Fictional funding Audit outage")):
            with self.assertRaises(RuntimeError):
                command(self.actor, "dispatch", {"command_id": row})
        self.assertEqual(SimulatorResource.objects.get(pk=row).state, "CAPTURED")
        self.assertEqual(read(self.actor, payment)["captured_ars"], "0.00")
        self.assertTrue(InboxEvidence.objects.filter(applied=False).exists())
        with patch("django.utils.timezone.now", return_value=timezone.now() + timedelta(seconds=31)):
            command(self.actor, "recover", {"command_id": row})
        self.assertEqual(read(self.actor, payment)["captured_ars"], "100.00")
        self.assertEqual(PaymentEvent.objects.count(), PaymentAuditEntry.objects.count())

    def test_cancel_then_capture_preserves_financial_fact_and_terminal_order(self):
        payment, row = self.charge("PENDING")
        current = orders.read_order(principal=self.actor, order_id=UUID(self.order["id"]))
        transition(self.actor, current, "cancel", reason="Fictional cancellation")
        command(self.actor, "advance", {"command_id": row, "state": "CAPTURED"})
        self.assertEqual(read(self.actor, payment)["funding"]["state"], "EXCEPTION")
        self.assertEqual(orders.read_order(principal=self.actor, order_id=UUID(self.order["id"]))["state"], "CANCELLED")
        self.assertFalse(StockMovement.objects.filter(kind="CONSUMPTION").exists())

    def test_refund_request_and_fulfillment_share_the_existing_order_gate(self):
        payment, _ = self.charge()
        current = orders.read_order(principal=self.actor, order_id=UUID(self.order["id"]))
        ready = transition(self.actor, prepare(self.actor, current), "ready")
        self.race(lambda: command(self.actor, "refund", {"intent_id": payment, "amount_ars": "100.00", "reason": "Fictional race", "scenario": "APPROVE"}), lambda: transition(self.actor, ready, "fulfill"))
        actual = orders.read_order(principal=self.actor, order_id=UUID(self.order["id"]))
        self.assertEqual(read(self.actor, payment)["refund_held_ars"], "100.00")
        self.assertEqual(StockMovement.objects.filter(kind="CONSUMPTION").count(), int(actual["state"] == "FULFILLED"))

    def test_direct_simulator_calls_refuse_non_test_destination_without_connecting(self):
        unsafe = {**settings.DATABASES["default"], "NAME": "mira"}
        with self.assertNumQueries(0), patch.dict(settings.DATABASES, {"default": unsafe}), \
                patch.object(BaseDatabaseWrapper, "ensure_connection", side_effect=AssertionError("Unsafe connection refused")) as connect:
            with self.assertRaises(AccessDenied):
                simulator.read(uuid4())
            connect.assert_not_called()
