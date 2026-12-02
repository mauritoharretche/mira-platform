"""Drill safety checks use only mocked Docker metadata, never a live database."""
import importlib.util
import os
from pathlib import Path
import stat
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("verify_ops", ROOT / "scripts/engineering/verify_ops.py")
ops = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ops)


class OpsDrillSafetyTests(unittest.TestCase):
    def setUp(self):
        self.operation_id = "a" * 32
        self.record = {"Config": {"Labels": {ops.LABEL: self.operation_id}}, "Mounts": [], "HostConfig": {"NetworkMode": "none", "PortBindings": {}}}

    def test_only_owned_loopback_namespace_without_mounts_or_ports_is_accepted(self):
        ops.require_owned(self.record, self.operation_id)
        for key, value in [("Mounts", [{"Name": "mira_postgres_data"}]), ("Config", {"Labels": {}}), ("HostConfig", {"NetworkMode": "bridge"}), ("HostConfig", {"NetworkMode": "none", "PortBindings": {"55432": "127.0.0.1"}})]:
            with self.subTest(key=key), self.assertRaises(ops.DrillError):
                ops.require_owned({**self.record, key: value}, self.operation_id)

    def test_private_artifact_exclusive_owner_only_creation(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "fictional.json"
            ops.private_file(target, {"fictional": True})
            self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)
            with self.assertRaises(FileExistsError):
                ops.private_file(target, b"overwrite")
            link = Path(directory) / "link"
            link.symlink_to(target)
            with self.assertRaises(OSError):
                ops.private_file(link, b"overwrite")

    def test_runtime_definitions_have_no_automatic_migration_or_root_application(self):
        for name in ("backend", "frontend"):
            text = (ROOT / "infra" / (name + ".Dockerfile")).read_text()
            self.assertIn("USER 10001:10001", text)
            self.assertIn("@sha256:", text)
            self.assertNotIn("manage.py migrate", text)
            self.assertNotIn("runserver", text)
        self.assertIn('forwarded_allow_ips = ""', (ROOT / "infra/runtime/gunicorn.conf.py").read_text())

    def test_early_exit_captures_state_and_logs_before_raising(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as directory:
            drill = ops.Drill(Path(directory))
            with patch.object(drill, "inspect", return_value={"State": {"Running": False}}), patch.object(drill, "capture") as capture:
                with self.assertRaisesRegex(ops.DrillError, "before handoff"):
                    drill.wait_control("fictional-container", "release")
                capture.assert_called_once_with("fictional-container", "exited-before-handoff")

    def test_diagnostics_redact_secrets_capture_both_streams_and_exit_status(self):
        import subprocess
        import json
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as directory:
            drill = ops.Drill(Path(directory)); drill.redactions = ["fictional-private-value"]
            record = {"Id": "a" * 64, "State": {"Running": False, "ExitCode": 17, "OOMKilled": False}}
            with patch.object(drill, "inspect", return_value=record), patch.object(ops.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, b"fictional-private-value stdout", b"fictional-private-value stderr")):
                drill.capture("fictional-container", "test-exit")
            for name in ("runner-1-stdout.log", "runner-1-stderr.log"):
                path = Path(directory) / name
                self.assertNotIn("fictional-private-value", path.read_text())
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(json.loads((Path(directory) / "runner-1.json").read_text())["exit_code"], 17)

    def test_cleanup_error_does_not_replace_the_primary_failure(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as directory:
            drill = ops.Drill(Path(directory))
            def command(args, **kwargs):
                if args == ["docker", "ps", "-aq"]: return b"fictional-existing\n"
                raise ops.DrillError("fictional-secondary-cleanup-failure")
            with patch.object(ops, "source_snapshot", return_value={}), patch.object(drill, "build", return_value={}), patch.object(drill, "run", side_effect=command), patch.object(drill, "start_pg", side_effect=ops.DrillError("fictional-primary-start-failure")):
                with self.assertRaisesRegex(ops.DrillError, "fictional-primary-start-failure"):
                    drill.execute(images={"backend": "fictional", "frontend": "fictional"})
            self.assertTrue((Path(directory) / "primary-failure.json").is_file())
            self.assertIn('"complete": false', (Path(directory) / "cleanup.json").read_text())

    def test_public_copy_contracts_do_not_change_host_or_private_modes(self):
        for name in ("backend", "frontend"):
            source = (ROOT / "infra" / (name + ".Dockerfile")).read_text()
            self.assertIn("--chmod=u=rwX,go=rX", source)
            self.assertIn("--chown=0:0 --chmod=0644", source)
            self.assertNotIn("chmod -R", source)
        with tempfile.TemporaryDirectory() as directory:
            public = Path(directory) / "fictional.py"; private = Path(directory) / "evidence.json"
            ops.private_file(public, b"# restrictive source fixture\n")
            ops.private_file(private, b"{}")
            before = {p: (p.stat().st_mode & 0o777, p.read_bytes()) for p in (public, private)}
            # Contracts act only in COPY; no host chmod is performed.
            self.assertEqual(before[public][0], 0o600)
            self.assertEqual(before[private][0], 0o600)
            self.assertEqual(before, {p: (p.stat().st_mode & 0o777, p.read_bytes()) for p in (public, private)})

    def test_missing_runtime_runner_fails_before_any_lease_acquisition(self):
        from unittest.mock import patch
        import sys
        with tempfile.TemporaryDirectory() as directory:
            output = str(Path(directory) / "new-output")
            with patch.object(sys, "argv", ["verify_ops.py", "--execute-isolated-drill", "--out-dir", output]), \
                 patch.object(ops.Drill, "build", return_value={"backend": "fictional", "frontend": "fictional"}), \
                 patch.object(ops.Drill, "preflight_images", side_effect=ops.DrillError("fictional-inaccessible-runner")), \
                 patch.object(ops.runpy, "run_path") as lease_module, \
                 patch.object(ops, "source_snapshot", return_value={}):
                previous = os.umask(0o077)
                try:
                    with self.assertRaisesRegex(ops.DrillError, "inaccessible-runner"): ops.main()
                finally: os.umask(previous)
                lease_module.assert_not_called()

    def test_runtime_preflight_uses_configured_user_no_network_and_no_existing_mount(self):
        import subprocess,json
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as directory:
            drill = ops.Drill(Path(directory)); calls = []
            def run(args, **kwargs):
                calls.append(args)
                if args[:3] == ["docker", "image", "inspect"]: return json.dumps([{"Config": {"User": "10001:10001"}}]).encode()
                if args[:2] == ["docker", "run"]: raise ops.DrillError("fictional-missing-runner")
                raise AssertionError("Unexpected command")
            with patch.object(drill, "run", side_effect=run), patch.object(ops.subprocess, "run", return_value=subprocess.CompletedProcess([], 1, b"", b"No such container")):
                with self.assertRaisesRegex(ops.DrillError, "missing-runner"): drill.preflight_images({"backend": "fictional", "frontend": "fictional"})
            args = calls[1]
            self.assertNotIn("--user", args)
            self.assertEqual(args[args.index("--network")+1], "none")
            self.assertFalse({"--volume", "-v", "--mount"}.intersection(args))
            self.assertIn("--runtime-preflight", args)

    def test_quoted_environment_assignment_preserves_runtime_value_without_logging_it(self):
        import hashlib,shlex,subprocess,sys
        value = "fictional-only value with spaces * $literal"
        expression = "import os,hashlib; print(hashlib.sha256(os.environ['PGPASSWORD'].encode()).hexdigest())"
        command = 'exec env "PGPASSWORD=$POSTGRES_PASSWORD" ' + shlex.quote(sys.executable) + ' -c ' + shlex.quote(expression)
        result = subprocess.run(["/bin/sh", "-c", command], env={**os.environ, "POSTGRES_PASSWORD": value}, capture_output=True, check=True)
        self.assertEqual(result.stdout.decode().strip(), hashlib.sha256(value.encode()).hexdigest())
        self.assertNotIn(value.encode(), result.stdout + result.stderr)
