"""Pure deployment rejection and HTTP trust tests; no database required."""
import io
import json
import logging
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.core.exceptions import ImproperlyConfigured
from django.http import HttpResponse
from django.test import SimpleTestCase, RequestFactory, override_settings

from config.settings.deployment import configuration
from system.observability import SafeJSONFormatter, TrustedProxyMiddleware, RequestTelemetryMiddleware


class RejectedTestRouter:
    """Importable fixture; readiness must reject routing before consulting it."""
    def __init__(self):
        self.initialized = True

    def db_for_read(self, model, **hints):
        raise AssertionError("Readiness must not route a database query")


class DeploymentContractTests(SimpleTestCase):
    def setUp(self):
        self.ca = tempfile.NamedTemporaryFile()
        self.env = {"MIRA_ENVIRONMENT": "production", "DJANGO_SECRET_KEY": "fictional-configuration-only-0123456789abcdef-ABCDEF-9876543210",
                    "POSTGRES_PASSWORD": "fictional-unit-only-0123456789abcdef-ABCDEF", "MIRA_ALLOWED_HOSTS": "ops.invalid,127.0.0.1",
                    "MIRA_PUBLIC_ORIGIN": "https://ops.invalid", "MIRA_PROXY_MODE": "exact-ip", "MIRA_TRUSTED_PROXY_IPS": "127.0.0.1",
                    "POSTGRES_DB": "mira_future", "MIRA_EXPECTED_DATABASE": "mira_future", "POSTGRES_USER": "mira_app",
                    "POSTGRES_HOST": "db.internal", "POSTGRES_PORT": "5432", "MIRA_DATABASE_SSLMODE": "verify-full",
                    "MIRA_DATABASE_CA": self.ca.name, "MIRA_HSTS_SECONDS": "31536000", "MIRA_LOG_LEVEL": "INFO"}
        self.addCleanup(self.ca.close)

    def test_explicit_staging_and_production_contracts(self):
        for profile in ("production", "staging"):
            self.assertEqual(configuration(profile, {**self.env, "MIRA_ENVIRONMENT": profile})["database"], "mira_future")

    def test_missing_required_values_fail_without_reflecting_values(self):
        for key in self.env:
            if key == "MIRA_TRUSTED_PROXY_IPS":
                continue
            with self.subTest(key=key), self.assertRaises(ImproperlyConfigured) as error:
                configuration("production", {k: v for k, v in self.env.items() if k != key})
            self.assertNotIn(self.env["POSTGRES_PASSWORD"], str(error.exception))

    def test_unsafe_or_contradictory_configuration_rejected(self):
        cases = {"MIRA_ENVIRONMENT": "test", "DEBUG": "1", "MIRA_OPERATOR_ENABLED": "1",
                 "DJANGO_SECRET_KEY": "change-me", "POSTGRES_PASSWORD": "".join(["x"] * 64),
                 "MIRA_ALLOWED_HOSTS": "*", "MIRA_PUBLIC_ORIGIN": "http://ops.invalid",
                 "MIRA_PROXY_MODE": "automatic", "MIRA_TRUSTED_PROXY_IPS": "0.0.0.0/0",
                 "POSTGRES_DB": "test_mira", "MIRA_EXPECTED_DATABASE": "other",
                 "POSTGRES_HOST": "db/secret", "POSTGRES_PORT": "70000", "MIRA_DATABASE_SSLMODE": "prefer",
                 "MIRA_DATABASE_CA": "/missing/ca", "MIRA_HSTS_SECONDS": "0", "MIRA_LOG_LEVEL": "DEBUG",
                 "PGSERVICE": "unreviewed", "PGOPTIONS": "-c search_path=other"}
        for key, value in cases.items():
            with self.subTest(key=key), self.assertRaises(ImproperlyConfigured):
                configuration("production", {**self.env, key: value})

    @override_settings(MIRA_TRUSTED_PROXY_IPS=["127.0.0.1"])
    def test_proxy_requires_exact_peer_and_single_https_value(self):
        for peer, proto, secure in [("127.0.0.1", "https", True), ("192.0.2.1", "https", False), ("127.0.0.1", "https,http", False)]:
            request = RequestFactory().get("/", REMOTE_ADDR=peer, HTTP_X_FORWARDED_PROTO=proto, HTTP_X_FORWARDED_HOST="attacker.invalid")
            middleware = TrustedProxyMiddleware(lambda req: HttpResponse(str(req.is_secure())))
            self.assertEqual(middleware(request).content, str(secure).encode())
            self.assertNotIn("HTTP_X_FORWARDED_HOST", request.META)

    def test_private_messages_exceptions_and_arbitrary_fields_never_formatted(self):
        record = logging.LogRecord("django", logging.ERROR, "private", 1, "secret %s", ("credential",), (ValueError, ValueError("sensitive"), None))
        record.mira_fields = {"path": "/secret", "body": "credential", "outcome": "sensitive", "duration_ms": float("nan")}
        result = json.loads(SafeJSONFormatter().format(record))
        self.assertEqual(set(result), {"time", "level", "event"})
        self.assertEqual(result["event"], "unclassified_log")

    def test_request_correlation_ignores_supplied_id_and_raw_path(self):
        request = RequestFactory().get("/private/customer?token=secret", HTTP_X_REQUEST_ID="secret")
        with patch("system.observability.event") as log:
            response = RequestTelemetryMiddleware(lambda req: HttpResponse())(request)
        self.assertRegex(response["X-Request-ID"], r"^[a-f0-9]{32}$")
        self.assertNotIn("secret", str(log.call_args_list))
        self.assertNotIn("customer", str(log.call_args_list))

    def test_missing_recovery_is_not_logged_as_financial_failure(self):
        request = RequestFactory().get("/api/v1/operator/pos/financial-operations/fictional")
        with patch("system.observability.event") as log:
            RequestTelemetryMiddleware(lambda req: HttpResponse(status=404))(request)
        self.assertIn("absent_not_failure", str(log.call_args_list))

    def test_host_and_operator_denial_in_future_deployment(self):
        from system.http import OperatorResponseMiddleware
        with override_settings(OPERATOR_HTTP_ENABLED=False):
            downstream = __import__("unittest.mock", fromlist=["Mock"]).Mock()
            response = OperatorResponseMiddleware(downstream)(RequestFactory().post("/api/v1/operator/pos/settlements"))
            self.assertEqual(response.status_code, 404)
            downstream.assert_not_called()
        with override_settings(ALLOWED_HOSTS=["approved.invalid"]):
            with self.assertRaises(__import__("django.core.exceptions", fromlist=["DisallowedHost"]).DisallowedHost):
                RequestFactory().get("/", HTTP_HOST="unapproved.invalid").get_host()

    def test_readiness_timeout_and_destination_rejection_without_database(self):
        import asyncio
        from system import health
        async def pending(*args):
            await asyncio.Event().wait()
        with patch.object(health, "connection_parameters", return_value={"dbname": "test_mira"}), patch.object(health, "_probe", pending), patch.object(health, "TIMEOUT_SECONDS", 0.01):
            self.assertFalse(health.database_ready())
        with override_settings(DATABASE_ROUTERS=["system.tests.test_operational_config.RejectedTestRouter"]), patch.object(health.psycopg.AsyncConnection, "connect") as connect:
            from django.db import router
            self.assertIsInstance(router.routers[0], RejectedTestRouter)
            self.assertTrue(router.routers[0].initialized)
            with self.assertRaisesRegex(ValueError, "Unsupported health routing"):
                health.connection_parameters()
            self.assertFalse(health.database_ready())
            connect.assert_not_called()

    def test_native_settings_override_keeps_strict_readiness_source_identity(self):
        from django.conf import settings
        from system import health
        with override_settings(DEBUG=False), patch.object(health.psycopg.AsyncConnection, "connect") as connect:
            self.assertIsNone(settings.SETTINGS_MODULE)
            parameters = health.connection_parameters()
            self.assertEqual(parameters["dbname"], "test_mira")
            self.assertEqual(parameters["host"], "127.0.0.1")
            self.assertEqual(str(parameters["port"]), "55432")
            connect.assert_not_called()
