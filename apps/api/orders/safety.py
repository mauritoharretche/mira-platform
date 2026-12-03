"""Orders execution is never activated by a deployment flag alone."""
import os
from functools import wraps

from django.conf import settings
from django.db import connection

from identity.contracts import AccessDenied


def destination_metadata_safe():
    configured = settings.DATABASES.get("default", {})
    effective = connection.settings_dict
    if (os.environ.get("DJANGO_SETTINGS_MODULE") != "config.settings.test" or not settings.OPERATOR_HTTP_ENABLED
        or set(settings.DATABASES) != {"default"} or settings.DATABASE_ROUTERS
        or any(os.environ.get(k) for k in ("PGSERVICE", "PGSERVICEFILE", "PGDATABASE", "PGHOST", "PGPORT", "PGOPTIONS"))
        or any(d.get("ENGINE") != "django.db.backends.postgresql" or d.get("NAME") != "test_mira"
               or d.get("TEST", {}).get("NAME") != "test_mira" or d.get("TEST", {}).get("MIRROR")
               or d.get("HOST") not in {"127.0.0.1", "localhost", "::1"} or str(d.get("PORT")) not in {"5432", "55432"}
               or set(d.get("OPTIONS", {})) - {"connect_timeout"} for d in (configured, effective))
        or (connection.connection is not None and connection.connection.info.dbname != "test_mira")):
        return False
    return True


def require_orders_test_context():
    if not destination_metadata_safe():
        raise AccessDenied("Orders is isolated-test-only")
    with connection.cursor() as cursor:
        cursor.execute("SELECT current_database()")
        if cursor.fetchone() != ("test_mira",):
            raise AccessDenied("Unexpected Orders database")


def isolated_orders(function):
    @wraps(function)
    def guarded(*args, **kwargs):
        require_orders_test_context()
        return function(*args, **kwargs)
    return guarded
