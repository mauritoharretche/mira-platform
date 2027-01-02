from django.apps import apps
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import connection
from django.db.migrations.loader import MigrationLoader
from django.test import SimpleTestCase, TestCase
from django.urls import URLResolver, get_resolver, resolve


class IdentitySurfaceTests(SimpleTestCase):
    def test_only_health_and_explicitly_approved_routes_are_exposed(self) -> None:
        def leaf_routes(resolver, prefix=""):
            routes = []
            for pattern in resolver.url_patterns:
                route = prefix + str(pattern.pattern)
                if isinstance(pattern, URLResolver):
                    routes.extend(leaf_routes(pattern, route))
                else:
                    routes.append(route)
            return routes

        self.assertCountEqual(
            leaf_routes(get_resolver()),
            ["api/v1/payments/provider/notifications", "api/v1/operator/payments/commands", "api/v1/operator/payments/orders/<str:order_id>", "api/v1/operator/payments/operations/<str:operation_id>", 'api/v1/storefront/csrf', 'api/v1/storefront/session', 'api/v1/storefront/session/rotate', 'api/v1/storefront/session/logout', 'api/v1/storefront/catalog', 'api/v1/storefront/categories', 'api/v1/storefront/products/<str:slug>', 'api/v1/storefront/estimate', 'api/v1/storefront/quotes', 'api/v1/storefront/quotes/<str:quote_id>', 'api/v1/storefront/checkout-orders', 'api/v1/storefront/orders/<str:order_id>/checkout', 'api/v1/storefront/checkout-operations/<str:operation_id>', 'api/v1/storefront/orders', 'api/v1/storefront/orders/<str:order_id>', 'api/v1/storefront/orders/<str:order_id>/payment', 'api/v1/storefront/operations/<str:operation_id>', 'api/v1/operator/catalog/products/<str:product_id>/storefront', 'api/v1/operator/customer-orders', 'api/v1/operator/customer-orders/<str:order_id>', 'api/v1/operator/customer-orders/operations/<str:operation_id>', 'api/v1/operator/customer-orders/<str:order_id>/prepare', 'api/v1/operator/customer-orders/<str:order_id>/ready', 'api/v1/operator/customer-orders/<str:order_id>/fulfill', 'api/v1/operator/customer-orders/<str:order_id>/cancel', 'api/v1/operator/customer-orders/<str:order_id>/reconcile',
             "api/v1/operator/orders/products", "api/v1/operator/orders/quotes", "api/v1/operator/orders/quotes/<str:quote_id>", "api/v1/operator/orders", "api/v1/operator/orders/<str:order_id>", "api/v1/operator/orders/<str:order_id>/prepare", "api/v1/operator/orders/<str:order_id>/ready", "api/v1/operator/orders/<str:order_id>/fulfill", "api/v1/operator/orders/<str:order_id>/cancel", "api/v1/operator/orders/<str:order_id>/reconcile", "api/v1/operator/orders/operations/<str:operation_id>", "api/v1/operator/pos/peripherals", "api/v1/operator/pos/peripherals/<str:device_id>/connection", "api/v1/operator/pos/measurements", "api/v1/operator/pos/sales/<str:sale_id>/receipt", "api/v1/operator/pos/outputs", "api/v1/operator/pos/outputs/<str:job_id>/resolve", "api/v1/operator/pos/peripheral-operations/<str:operation_id>", "api/v1/operator/catalog/pos-lookups", "api/v1/operator/pos/label-profiles", "api/v1/operator/pos/scans", "api/v1/operator/pos/registers", "api/v1/operator/pos/sessions",
             "api/v1/operator/pos/sessions/<str:session_id>", "api/v1/operator/pos/sessions/<str:session_id>/movements",
             "api/v1/operator/pos/sessions/<str:session_id>/counts", "api/v1/operator/pos/sessions/<str:session_id>/close",
             "api/v1/operator/pos/settlements", "api/v1/operator/pos/returns", "api/v1/operator/pos/financial-operations/<str:operation_id>",
             "api/v1/operator/pos/sales/<str:sale_id>/return-preview", "api/v1/operator/pos/sales/<str:sale_id>/financials", "api/v1/operator/pos/financial-history", "api/v1/operator/pos/return-locations",
             "api/v1/operator/pos/products", "api/v1/operator/pos/quotes",
             "api/v1/operator/pos/quotes/<str:quote_id>", "api/v1/operator/pos/sales",
             "api/v1/operator/pos/sales/<str:sale_id>", "api/v1/operator/pos/operations/<str:operation_id>",
             "api/v1/operator/catalog/variants/<str:variant_id>/active",
             "api/v1/health/live/", "api/v1/health/ready/",
             "api/v1/operator/auth/csrf", "api/v1/operator/auth/login",
             "api/v1/operator/auth/session", "api/v1/operator/auth/logout",
             "api/v1/operator/catalog/products", "api/v1/operator/catalog/products/<str:product_id>",
             "api/v1/operator/catalog/products/<str:product_id>/variants",
             "api/v1/operator/catalog/variants/<str:variant_id>/price",
             "api/v1/operator/catalog/variants/<str:variant_id>/price/revisions",
             "api/v1/operator/catalog/variants/<str:variant_id>/measurement-spec",
             "api/v1/operator/catalog/variants/search",
             "api/v1/operator/catalog/categories", "api/v1/operator/catalog/products/<str:product_id>/category",
             "api/v1/operator/catalog/products/<str:product_id>/active",
             "api/v1/operator/inventory/variants/<str:variant_id>/initial-receipt",
             "api/v1/operator/inventory/variants/<str:variant_id>/adjustments",
             "api/v1/operator/inventory/variants/<str:variant_id>/stock",
             "api/v1/operator/inventory/variants/<str:variant_id>/movements",
             "api/v1/operator/inventory/variants/<str:variant_id>/availability",
             "api/v1/operator/inventory/counts",
             "api/v1/operator/inventory/counts/<str:count_id>",
             "api/v1/operator/inventory/counts/<str:count_id>/lines/<str:line_id>",
             "api/v1/operator/inventory/counts/<str:count_id>/review",
             "api/v1/operator/inventory/counts/<str:count_id>/complete",
             "api/v1/operator/inventory/losses",
             "api/v1/operator/inventory/physical-operations/<str:operation_id>",
             "api/v1/operator/inventory/reservations",
             "api/v1/operator/inventory/reservations/<str:reservation_id>",
             "api/v1/operator/inventory/reservations/<str:reservation_id>/release",
             "api/v1/operator/inventory/reservations/<str:reservation_id>/expire",
             "api/v1/operator/inventory/reservations/<str:reservation_id>/consume",
             "api/v1/operator/inventory/operations/<str:operation_id>",
             "api/v1/operator/inventory/classifications",
             "api/v1/operator/inventory/locations/<str:location_id>/eligibility",
             "api/v1/operator/inventory/locations", "api/v1/operator/inventory/variants/<str:variant_id>/lots",
             "api/v1/operator/inventory/lots/<str:lot_id>/status",
             "api/v1/operator/inventory/lots/<str:lot_id>/transfer",
             "api/v1/operator/inventory/lots/<str:lot_id>/correction",
             "api/v1/operator/procurement/suppliers", "api/v1/operator/procurement/suppliers/<str:supplier_id>",
             "api/v1/operator/procurement/orders", "api/v1/operator/procurement/orders/<str:order_id>",
             "api/v1/operator/procurement/orders/<str:order_id>/confirm",
             "api/v1/operator/procurement/orders/<str:order_id>/receipts",
             "api/v1/operator/procurement/receipts/operations/<str:operation_id>"],
        )
        self.assertEqual(resolve("/api/v1/health/live/").url_name, "health-live")
        self.assertEqual(resolve("/api/v1/health/ready/").url_name, "health-ready")

    def test_keeps_native_user_and_authentication_backend(self) -> None:
        self.assertEqual(settings.AUTH_USER_MODEL, "auth.User")
        self.assertEqual(get_user_model()._meta.label, "auth.User")
        self.assertEqual(
            settings.AUTHENTICATION_BACKENDS, ["django.contrib.auth.backends.ModelBackend"]
        )

    def test_identity_owns_abuse_budget_and_separate_fictional_guest_not_a_staff_user_model(self) -> None:
        self.assertCountEqual([model.__name__ for model in apps.get_app_config("identity").get_models()], ["LoginAttemptWindow", "GuestIdentity", "GuestSession", "GuestAttemptWindow"])
        migrations = MigrationLoader(None).disk_migrations
        self.assertCountEqual([name for app_label, name in migrations if app_label == "identity"], ["0001_login_attempt_window", "0002_guestidentity_guestattemptwindow_guestsession", "0003_guest_session_guards"])


class IdentityDatabaseIsolationTests(TestCase):
    def test_uses_postgresql_and_the_isolated_test_database(self) -> None:
        self.assertEqual(settings.SETTINGS_MODULE, "config.settings.test")
        self.assertEqual(connection.vendor, "postgresql")
        self.assertEqual(connection.settings_dict["TEST"]["NAME"], "test_mira")
        self.assertFalse(connection.settings_dict["TEST"].get("MIRROR"))
        self.assertEqual(connection.settings_dict["NAME"], "test_mira")
        with connection.cursor() as cursor:
            cursor.execute("SELECT current_database()")
            self.assertEqual(cursor.fetchone(), ("test_mira",))
