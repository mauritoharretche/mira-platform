"""Native Django migration/fixture owner for the disposable OPS-01 drill only."""
import os
import re
import runpy
import sys
import json
from datetime import datetime, timezone
from pathlib import Path

def stage(name):
    print("OPS01_STAGE=" + json.dumps({"stage": name, "timestamp": datetime.now(timezone.utc).isoformat()}), flush=True)


if sys.argv[1:] == ["--runtime-preflight"]:
    runpy.run_path(str(Path(__file__).resolve().parents[2] / "infra/runtime/backend-preflight.py"), run_name="__main__")
    raise SystemExit(0)


stage("python_started")
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "apps/api"))
os.umask(0o077)
if not re.fullmatch(r"[a-f0-9]{32}", os.environ.get("MIRA_OPS_DRILL_ID", "")):
    raise SystemExit("Disposable drill identity missing")
phase = os.environ.get("MIRA_OPS_DRILL_PHASE")
if phase not in {"source", "restored"} or os.environ.get("DJANGO_SETTINGS_MODULE") != "config.settings.test":
    raise SystemExit("Exact native drill settings required")
supervisor = runpy.run_path(str(ROOT / "scripts/engineering/run_interactive_demo.py"))
supervisor["install_connection_guard"]()
stage("connection_guard_installed")
import django
django.setup()
stage("django_initialized")
from django.db import connection
from django.core.management import execute_from_command_line
supervisor["verify_runner_database"]()
stage("native_database_verified")
with connection.cursor() as cursor:
    cursor.execute("SELECT current_database(), current_setting('mira.ops01_drill_id', true)")
    if cursor.fetchone() != ("test_mira", os.environ["MIRA_OPS_DRILL_ID"]):
        raise SystemExit("Disposable SQL destination identity mismatch")
    cursor.execute("SELECT count(*) FROM pg_stat_activity WHERE datname=current_database() AND pid <> pg_backend_pid()")
    if cursor.fetchone() != (0,):
        raise SystemExit("Competing drill database connection")
stage("disposable_instance_and_exclusivity_verified")
if phase == "restored":
    from django.db.migrations.executor import MigrationExecutor
    executor = MigrationExecutor(connection)
    if executor.migration_plan(executor.loader.graph.leaf_nodes()):
        raise SystemExit("Restored schema differs; migration refused")
label = "SourceRecoveryTests" if phase == "source" else "RestoredRecoveryTests"
stage("native_test_runner_starting")
execute_from_command_line(["manage.py", "test", "system.tests.test_operational_recovery." + label,
                           "--keepdb", "--noinput", "--settings=config.settings.test"])

stage("native_test_runner_completed")
from django.apps import apps
for model in apps.get_models():
    if model._meta.label_lower not in {"auth.permission", "contenttypes.contenttype"} and model.objects.exists():
        raise SystemExit("Native fixture cleanup incomplete")
connection.close()
print("OPS01_NATIVE_CLEANUP=PASS", flush=True)
