"""Bounded independent health probe. No business queries or error reflection."""
import asyncio
import os

import psycopg
from django.conf import settings
from django.db import connections

TIMEOUT_SECONDS = 1.5


def connection_parameters():
    if set(settings.DATABASES) != {"default"} or settings.DATABASE_ROUTERS:
        raise ValueError("Unsupported health routing")
    db = connections["default"].settings_dict
    options = db.get("OPTIONS", {})
    if db.get("ENGINE") != "django.db.backends.postgresql" or db.get("TEST", {}).get("MIRROR"):
        raise ValueError("Unsupported health destination")
    if set(options) - {"sslmode", "sslrootcert", "connect_timeout"}:
        raise ValueError("Health destination override refused")
    if any(os.environ.get(k) for k in ("PGSERVICE", "PGSERVICEFILE", "PGDATABASE", "PGHOST", "PGPORT", "PGOPTIONS")):
        raise ValueError("Ambient health routing refused")
    # Django 6.1 override_settings holders report SETTINGS_MODULE=None. Match
    # the existing native/financial guard source identity, retaining all metadata checks.
    module = os.environ.get("DJANGO_SETTINGS_MODULE")
    if module == "config.settings.test":
        if db["NAME"] != "test_mira" or db.get("TEST", {}).get("NAME") != "test_mira" or db["HOST"] not in {"localhost", "127.0.0.1", "::1"} or str(db["PORT"]) not in {"5432", "55432"}:
            raise ValueError("Unsafe test health destination")
    elif module in {"config.settings.staging", "config.settings.production"}:
        if db["NAME"] != settings.MIRA_EXPECTED_DATABASE or options.get("sslmode") != "verify-full":
            raise ValueError("Deployment health identity mismatch")
    elif module == "config.settings.operational_test":
        if db["NAME"] != "test_mira" or db["HOST"] != "127.0.0.1" or str(db["PORT"]) != "55432":
            raise ValueError("Unsafe drill health destination")
    elif module != "config.settings.development":
        raise ValueError("Unknown health environment")
    return {"dbname": db["NAME"], "user": db["USER"], "password": db["PASSWORD"],
            "host": db["HOST"], "port": db["PORT"], "connect_timeout": 2,
            **options, "application_name": "mira-readiness"}


async def _probe(parameters, expected_database, drill_id):
    async with await psycopg.AsyncConnection.connect(**parameters, autocommit=True) as connection:
        async with connection.cursor() as cursor:
            await cursor.execute("SELECT current_database(), current_setting('mira.ops01_drill_id', true)")
            row = await cursor.fetchone()
            return row[0] == expected_database and (drill_id is None or row[1] == drill_id)


def database_ready():
    try:
        parameters = connection_parameters()
        return asyncio.run(asyncio.wait_for(_probe(parameters, parameters["dbname"], getattr(settings, "MIRA_OPS_DRILL_ID", None)), timeout=TIMEOUT_SECONDS))
    except (psycopg.Error, OSError, ValueError, TimeoutError):
        return False
