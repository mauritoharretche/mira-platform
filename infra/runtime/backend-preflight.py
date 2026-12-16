"""Executed by ops_runner --runtime-preflight: no lease, socket or database work."""
import importlib
from importlib.metadata import version
import json
import os
from pathlib import Path
import platform
import runpy
import socket
import stat
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "apps/api"))


def require(value, message):
    if not value:
        raise RuntimeError(message)


def inspect_public(path):
    path = Path(path)
    metadata = path.stat()
    expected = 0o755 if path.is_dir() else 0o644
    require(metadata.st_uid == 0 and metadata.st_gid == 0 and stat.S_IMODE(metadata.st_mode) == expected, "Public runtime permission contract failed")
    require(os.access(path, os.X_OK if path.is_dir() else os.R_OK) and not os.access(path, os.W_OK), "Non-root source access contract failed")
    return {"mode": oct(expected), "owner_uid": metadata.st_uid, "readable_or_traversable": True, "writable": False}


def main():
    require(os.getuid() == 10001 and os.getgid() == 10001, "Configured non-root runtime identity required")
    require(platform.python_version() == "3.14.10", "Locked Python required")
    for package, expected in (("Django", "6.1.3"), ("psycopg", "3.3.8"), ("gunicorn", "27.0.1")):
        require(version(package) == expected, "Locked Python dependency mismatch")
    paths = [ROOT / "scripts", ROOT / "scripts/engineering", ROOT / "scripts/engineering/ops_runner.py",
             ROOT / "apps/api/config", ROOT / "apps/api/config/settings", ROOT / "apps/api/config/settings/base.py",
             ROOT / "infra/runtime/gunicorn.conf.py"]
    public = {str(p.relative_to(ROOT)): inspect_public(p) for p in paths}
    require(os.access(sys.executable, os.X_OK) and os.access(ROOT / "apps/api/.venv/bin/gunicorn", os.X_OK), "Runtime interpreter/server not executable")
    for directory in ("/tmp", "/control"):
        with tempfile.TemporaryFile(dir=directory) as file:
            file.write(b"fictional-preflight"); file.flush()
    require(not any(p.name in {".env", ".env.local", "private", ".git"} for p in ROOT.rglob("*")), "Private source material in runtime image")
    # Process-local fictional configuration only. No real environment file input.
    os.environ.update({"DJANGO_SETTINGS_MODULE": "config.settings.operational_test",
        "DJANGO_SECRET_KEY": "fictional-preflight-only-no-credential-0123456789abcdef",
        "POSTGRES_DB": "test_mira", "POSTGRES_USER": "fictional_preflight", "POSTGRES_PASSWORD": "fictional-preflight-only",
        "POSTGRES_HOST": "127.0.0.1", "POSTGRES_PORT": "55432", "MIRA_OPS_DRILL_ID": "f" * 32,
        "MIRA_OPERATOR_ENABLED": "0"})
    import django
    import psycopg
    from django.db.backends.base.base import BaseDatabaseWrapper
    with patch.object(BaseDatabaseWrapper, "ensure_connection", side_effect=RuntimeError("Preflight database access forbidden")) as database, \
         patch.object(psycopg.Connection, "connect", side_effect=RuntimeError("Preflight SQL forbidden")) as direct, \
         patch.object(psycopg.AsyncConnection, "connect", side_effect=RuntimeError("Preflight async SQL forbidden")) as asynchronous, \
         patch.object(socket, "socket", side_effect=RuntimeError("Preflight networking forbidden")) as network:
        django.setup()
        for module in ("config.wsgi", "system.health", "system.observability", "system.tests.test_operational_recovery", "orders.http", "storefront.http", "gunicorn.app.wsgiapp"):
            importlib.import_module(module)
        runpy.run_path(str(ROOT / "infra/runtime/gunicorn.conf.py"))
        from django.test import Client
        response = Client().post("/api/v1/operator/pos/settlements", HTTP_HOST="localhost")
        require(response.status_code == 404, "Deployment-oriented operator denial failed")
        response = Client().post("/api/v1/operator/orders", HTTP_HOST="localhost")
        require(response.status_code == 404, "Deployment-oriented Orders denial failed")
        for path in ('/api/v1/storefront/catalog', '/api/v1/storefront/session', '/api/v1/storefront/orders', '/api/v1/operator/customer-orders'):
            response = Client().get(path, HTTP_HOST='localhost')
            require(response.status_code == 404, 'Deployment-oriented storefront denial failed')
        for guard in (database, direct, asynchronous, network):
            guard.assert_not_called()
    print("OPS01_RUNTIME_PREFLIGHT=" + json.dumps({"runtime": "backend", "uid": os.getuid(), "gid": os.getgid(),
        "python": platform.python_version(), "runner_executed": True, "modules_imported": True,
        "operator_denied": True, "storefront_denied": True, "database_connections": 0, "sockets_opened": 0, "leases_acquired": 0,
        "migrations": 0, "writable_scratch": ["/tmp", "/control"], "public_paths": public}), flush=True)


if __name__ == "__main__":
    main()
