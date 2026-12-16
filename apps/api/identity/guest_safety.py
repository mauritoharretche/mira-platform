"""Shared native-only guest boundary; inspect destination before any SQL."""
import os
from functools import wraps
from django.conf import settings
from django.db import connection
from .contracts import AccessDenied


def metadata_safe():
    configured = settings.DATABASES.get("default", {})
    effective = connection.settings_dict
    return (os.environ.get("DJANGO_SETTINGS_MODULE") == "config.settings.test"
        and getattr(settings, "STOREFRONT_TEST_ENABLED", False) is True
        and set(settings.DATABASES) == {"default"} and not settings.DATABASE_ROUTERS
        and not any(os.environ.get(k) for k in ("PGSERVICE", "PGSERVICEFILE", "PGDATABASE", "PGHOST", "PGPORT", "PGOPTIONS"))
        and all(d.get("ENGINE") == "django.db.backends.postgresql" and d.get("NAME") == "test_mira"
            and d.get("TEST", {}).get("NAME") == "test_mira" and not d.get("TEST", {}).get("MIRROR")
            and d.get("HOST") in {"localhost", "127.0.0.1", "::1"} and str(d.get("PORT")) in {"5432", "55432"}
            and not set(d.get("OPTIONS", {})) - {"connect_timeout"} for d in (configured, effective))
        and (connection.connection is None or connection.connection.info.dbname == "test_mira"))


def require_storefront_context():
    if not metadata_safe():
        raise AccessDenied("Storefront is isolated-test-only")
    with connection.cursor() as cursor:
        cursor.execute("SELECT current_database()")
        if cursor.fetchone() != ("test_mira",):
            raise AccessDenied("Unexpected storefront destination")


def isolated_storefront(function):
    @wraps(function)
    def guarded(*args, **kwargs):
        require_storefront_context()
        return function(*args, **kwargs)
    return guarded
