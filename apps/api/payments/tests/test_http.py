from uuid import uuid4
from unittest.mock import patch
from copy import deepcopy
from django.conf import settings
from django.db.backends.base.base import BaseDatabaseWrapper

from django.contrib.auth.models import Group, Permission
from django.test import TransactionTestCase, override_settings

from identity.tests.test_http_authentication import operator_client, sign_in
from orders.tests.fixtures import PASSWORD
from payments.models import PaymentIntent, PaymentOperation
from payments.contracts import PaymentConflictError
from .fixtures import prepare_payment


PREFIX = "/api/v1/operator/payments"


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class PaymentHTTPTests(TransactionTestCase):
    def setUp(self):
        self.user, self.actor, self.order, _ = prepare_payment("fictional-pay-http")
        self.client = operator_client()
        self.token = sign_in(self.client, username=self.user.username, password=PASSWORD).json()["csrf_token"]

    def post(self, action, value):
        return self.client.post(PREFIX + "/commands", {"action": action, "operation_id": str(uuid4()), "payload": value},
            content_type="application/json", secure=True, HTTP_X_CSRFTOKEN=self.token)

    def test_real_http_acceptance_query_and_simulated_capture(self):
        response = self.post("intent", {"order_id": self.order["id"], "expected_version": self.order["version"]})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["command_outcome"], "ACCEPTED")
        payment = response.json()["result"]["intent_id"]
        command = self.post("attempt", {"intent_id": payment, "scenario": "APPROVE"})
        row = command.json()["result"]["command_id"]
        self.assertEqual(self.post("dispatch", {"command_id": row}).status_code, 200)
        read = self.client.get(PREFIX + "/orders/" + self.order["id"], secure=True)
        self.assertEqual(read.json()["intent"]["captured_ars"], "100.00")
        receipt = self.client.get(PREFIX + "/operations/" + response.json()["operation_id"], secure=True)
        self.assertEqual(receipt.json(), response.json())

    def test_csrf_method_and_server_gate_remain_enforced(self):
        self.assertEqual(self.client.post(PREFIX + "/commands", {}, content_type="application/json", secure=True).status_code, 403)
        self.assertEqual(self.client.patch(PREFIX + "/commands", {}, content_type="application/json", secure=True, HTTP_X_CSRFTOKEN=self.token).status_code, 405)
        self.assertEqual(self.client.get(PREFIX + "/orders/invalid", secure=True).status_code, 400)
        self.user.user_permissions.clear()
        self.assertEqual(self.client.get(PREFIX + "/orders/invalid", secure=True).status_code, 403)
        self.assertEqual(self.post("refund", {}).status_code, 403)
        self.assertFalse(PaymentIntent.objects.exists())

    def test_granular_group_capabilities_and_revocation(self):
        self.user.user_permissions.clear()
        group = Group.objects.create(name="fictional-payment-reader")
        group.permissions.add(Permission.objects.get(content_type__app_label="payments", codename="read_payment"))
        self.user.groups.add(group)
        session = self.client.get("/api/v1/operator/auth/session", secure=True).json()
        self.assertIn("payments.read_payment", session["capabilities"])
        self.assertNotIn("payments.refund_payment", session["capabilities"])
        self.assertEqual(self.client.get(PREFIX + "/orders/" + self.order["id"], secure=True).status_code, 200)
        self.assertEqual(self.post("intent", {}).status_code, 403)
        self.user.groups.clear()
        self.assertEqual(self.client.get(PREFIX + "/orders/" + self.order["id"], secure=True).status_code, 403)

    def test_all_six_payment_capabilities_are_exposed_independently(self):
        for name in ("read", "manage", "simulate", "refund", "reconcile", "recover"):
            with self.subTest(capability=name):
                self.user.user_permissions.clear()
                self.user.user_permissions.add(Permission.objects.get(content_type__app_label="payments", codename=name + "_payment"))
                session = self.client.get("/api/v1/operator/auth/session", secure=True).json()
                signals = [value for value in session["capabilities"] if value.startswith("payments.")]
                self.assertEqual(signals, ["payments." + name + "_payment"])

    def test_manage_does_not_require_read_or_simulate_and_no_guest_surface(self):
        self.user.user_permissions.clear()
        self.user.user_permissions.add(Permission.objects.get(content_type__app_label="payments", codename="manage_payment"))
        created = self.post("intent", {"order_id": self.order["id"], "expected_version": self.order["version"]})
        self.assertEqual(created.status_code, 200)
        self.assertEqual(self.client.get(PREFIX + "/orders/" + self.order["id"], secure=True).status_code, 403)
        self.assertEqual(self.post("dispatch", {"command_id": str(uuid4())}).status_code, 403)
        self.assertEqual(self.client.get("/api/v1/storefront/payments", secure=True).status_code, 404)

    def test_conflict_has_bound_rejection_only_before_acceptance(self):
        value = {"order_id": self.order["id"], "expected_version": self.order["version"]}
        first = self.post("intent", value)
        self.assertEqual(first.status_code, 200)
        conflict = self.post("intent", value)
        self.assertEqual(conflict.status_code, 409)
        rejected = conflict.json()["rejection"]
        self.assertEqual(rejected["actor_id"], str(self.user.pk))
        self.assertEqual(rejected["request"], value)
        self.assertEqual(rejected["status"], "REJECTED")
        payment = first.json()["result"]["intent_id"]
        row = self.post("attempt", {"intent_id": payment, "scenario": "APPROVE"}).json()["result"]["command_id"]
        with patch("payments.application._publish", side_effect=PaymentConflictError("Fictional publication failure")):
            response = self.post("dispatch", {"command_id": row})
        self.assertEqual(response.status_code, 409)
        self.assertIsNone(response.json()["rejection"])
        accepted = PaymentOperation.objects.get(action="dispatch")
        lookup = self.client.get(PREFIX + "/operations/" + str(accepted.pk), secure=True)
        self.assertEqual(lookup.status_code, 200)
        self.assertEqual(lookup.json()["command_outcome"], "ACCEPTED")

    def test_unsafe_payment_destination_is_refused_before_sessions_or_connections(self):
        unsafe = dict(deepcopy(settings.DATABASES["default"]), HOST="db.invalid")
        with self.assertNumQueries(0), patch.dict(settings.DATABASES, {"default": unsafe}), \
                patch.object(BaseDatabaseWrapper, "ensure_connection", side_effect=AssertionError("Unsafe connection refused")) as connect, \
                patch("django.contrib.sessions.middleware.SessionMiddleware.process_request", side_effect=AssertionError("Session must not run")) as session:
            self.assertEqual(self.client.get(PREFIX + "/orders/invalid", secure=True).status_code, 503)
            connect.assert_not_called()
            session.assert_not_called()
