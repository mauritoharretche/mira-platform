"""Real local flock/receipt tests on synthetic files; no Docker or SQL."""
import copy
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result
recovery = module("ops_recovery", ROOT / "scripts/engineering/recover_ops_drill.py")
demo = module("ops_demo", ROOT / "scripts/engineering/run_interactive_demo.py")


class OrphanedDrillRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.lease = self.root / "lease"
        self.original = {"state": "blocked", "phase": recovery.LEGACY_PHASE, "pid": 98765}
        recovery.durable_new(self.lease, recovery.canonical(self.original))
        st = self.lease.stat()
        self.expected = {"inode": st.st_ino, "device": st.st_dev, "uid": st.st_uid, "sha256": recovery.digest(self.lease.read_bytes())}
        self.authorization = {"action": "recover_ops01_drill", "actor": "fictional-test-operator", "reference": "fictional-synthetic-approval", "lease_sha256": self.expected["sha256"]}
        self.proof = {"purpose": recovery.PURPOSE, "operation_id": "e" * 32,
            "destination": {"database": "test_mira", "host": "127.0.0.1", "port": 55432, "namespace": "disposable"},
            "owner": {"pid": 98765, "uid": os.getuid(), "state": "absent", "birth": None},
            "ownership_basis": "verified-legacy-bounded-scope", "evidence_integrity": True, "bounded_original_scope": True,
            "children_absent": True, "resources_absent": True, "no_conflicting_activity": True,
            "resources": [c * 64 for c in "abc"], "evidence_sha256": {"fictional_receipt": "d" * 64}}
        self.patch_path = patch.object(demo, "lease_path", return_value=self.lease)
        self.patch_path.start()
        self.addCleanup(self.patch_path.stop)

    def output(self, name="recovery"):
        path = self.root / name
        path.mkdir(mode=0o700)
        return path

    def recover(self, proof=None, authorization=None, directory=None, observe=None):
        return recovery.recover(self.lease, self.expected, authorization or self.authorization,
            directory or self.output(), observe or (lambda original: copy.deepcopy(proof or self.proof)))

    def unavailable(self):
        with self.assertRaises(Exception):
            with demo.Lease():
                self.fail("Unavailable lease was acquired")

    def test_valid_orphan_preserves_inode_original_and_durable_receipt_then_acquires(self):
        out = self.output()
        receipt = self.recover(directory=out)
        self.assertEqual(receipt["result"], "closed")
        self.assertEqual(self.lease.stat().st_ino, self.expected["inode"])
        self.assertEqual((out / "lease-before.json").read_bytes(), recovery.canonical(self.original))
        self.assertEqual((out / "receipt.json").stat().st_mode & 0o777, 0o600)
        with demo.Lease():
            pass

    def test_active_owner_rejected(self):
        proof = copy.deepcopy(self.proof); proof["owner"]["state"] = "active"
        with self.assertRaises(recovery.RecoveryRefused): self.recover(proof)
        self.unavailable()

    def test_ambiguous_owner_rejected(self):
        proof = copy.deepcopy(self.proof); proof["owner"]["state"] = "unknown"
        with self.assertRaises(recovery.RecoveryRefused): self.recover(proof)

    def test_pid_reuse_rejected(self):
        proof = copy.deepcopy(self.proof); proof["owner"]["state"] = "reused"
        with self.assertRaises(recovery.RecoveryRefused): self.recover(proof)

    def test_active_child_rejected(self):
        with self.assertRaises(recovery.RecoveryRefused): self.recover({**self.proof, "children_absent": False})

    def test_active_or_detached_resource_rejected(self):
        with self.assertRaises(recovery.RecoveryRefused): self.recover({**self.proof, "resources_absent": False})

    def test_wrong_destination_rejected(self):
        with self.assertRaises(recovery.RecoveryRefused): self.recover({**self.proof, "destination": {"database": "mira"}})

    def test_missing_ownership_and_bounded_scope_rejected(self):
        for key in ("owner", "bounded_original_scope", "evidence_integrity", "evidence_sha256", "resources"):
            with self.subTest(key=key):
                proof = copy.deepcopy(self.proof); proof.pop(key)
                with self.assertRaises(recovery.RecoveryRefused): self.recover(proof, directory=self.output(key))

    def test_malformed_and_duplicate_key_records_rejected(self):
        for i, data in enumerate((b"not-json", b'{"state":"blocked","state":"closed"}')):
            self.lease.write_bytes(data); self.expected["sha256"] = recovery.digest(data); self.authorization["lease_sha256"] = self.expected["sha256"]
            with self.assertRaises(recovery.RecoveryRefused): self.recover(directory=self.output(str(i)))

    def test_changed_inode_or_contents_rejected(self):
        for key in ("inode", "sha256"):
            expected = {**self.expected, key: 0 if key == "inode" else "0" * 64}
            authorization = {**self.authorization, "lease_sha256": expected["sha256"]}
            with self.assertRaises(recovery.RecoveryRefused):
                recovery.recover(self.lease, expected, authorization, self.output(key), lambda original: self.proof)

    def test_unsupported_purpose_rejected(self):
        with self.assertRaises(recovery.RecoveryRefused): self.recover({**self.proof, "purpose": "demo-session"})

    def test_concurrent_recoveries_use_the_existing_lock(self):
        entered = threading.Event(); release = threading.Event(); errors = []
        def observe(original):
            entered.set(); self.assertTrue(release.wait(3)); return copy.deepcopy(self.proof)
        def first():
            try: self.recover(directory=self.output("first"), observe=observe)
            except BaseException as error: errors.append(error)
        thread = threading.Thread(target=first)
        thread.start()
        try:
            self.assertTrue(entered.wait(3))
            with self.assertRaises(recovery.RecoveryRefused): self.recover(directory=self.output("second"))
            self.unavailable()  # Normal acquisition cannot race the recovery either.
        finally:
            release.set(); thread.join(3)
        self.assertFalse(thread.is_alive()); self.assertEqual(errors, [])

    def test_recovery_refuses_an_existing_acquisition_lock(self):
        self.lease.write_bytes(b'{"state":"closed"}')
        self.expected["sha256"] = recovery.digest(self.lease.read_bytes())
        with demo.Lease(), self.assertRaises(recovery.RecoveryRefused): self.recover()

    def test_evidence_persistence_failure_keeps_original_blocked(self):
        original = self.lease.read_bytes()
        with patch.object(recovery, "durable_new", side_effect=OSError("fictional-write-failure")), self.assertRaises(OSError): self.recover()
        self.assertEqual(self.lease.read_bytes(), original); self.unavailable()

    def test_interrupted_recovery_after_state_write_is_unavailable_without_receipt(self):
        with patch.object(recovery.os, "rename", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt): self.recover()
        self.assertEqual(json.loads(self.lease.read_text())["state"], "closed")
        self.unavailable()

    def test_missing_or_mismatched_committed_receipt_is_rejected(self):
        out = self.output(); self.recover(directory=out)
        receipt = json.loads((out / "receipt.json").read_text()); receipt["lease_inode"] = 0
        (out / "receipt.json").write_bytes(recovery.canonical(receipt))
        self.unavailable()

    def test_unauthorized_recovery_rejected(self):
        for action in ("publish", ""):
            with self.assertRaises(recovery.RecoveryRefused): self.recover(authorization={**self.authorization, "action": action}, directory=self.output(action or "empty"))

    def test_changed_evidence_during_held_lock_is_rejected(self):
        values = iter([self.proof, {**self.proof, "resources_absent": False}])
        with self.assertRaises(recovery.RecoveryRefused): self.recover(observe=lambda original: next(values))
        self.unavailable()

    def test_original_demo_closed_and_incomplete_behaviour_is_preserved(self):
        self.lease.write_bytes(b'{"state":"closed"}')
        with demo.Lease() as lease: lease.state({"state": "incomplete"})
        self.unavailable()


class LegacyScopeEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        operation_id = "e" * 32; self.operation_id = operation_id
        self.ids = [c * 64 for c in "abc"]
        patch_bytes = b"fictional-original-patch"
        controller = b"fictional-bounded-controller"
        runs = [["docker", "run", "--name", "mira-ops01-" + operation_id[:12] + "-" + role,
                 "--label", "mira.ops01.drill=" + operation_id, "--network", network, "postgres:18.6@sha256:" + "1" * 64, "postgres", "-p", "55432"]
                for role, network in [("source", "none"), ("restored", "none"), ("source-runner", "container:" + self.ids[0])]]
        files = {"partial-review.patch": patch_bytes,
            "partial-inventory-and-tree.json": json.dumps({"baseline": "79b43353a86d0ac09e148a187e1a2aeb3b310fd7", "patch_sha256": recovery.digest(patch_bytes), "files": [{"path": "scripts/engineering/verify_ops.py", "sha256": recovery.digest(controller)}]}).encode(),
            "isolated-drill/commands.json": json.dumps(runs + [["docker", "rm", cid] for cid in self.ids]).encode(),
            "isolated-drill/cleanup.json": json.dumps({"removed_owned_containers": self.ids, "source_unchanged": True, "volumes_created": 0}).encode(),
            "isolated-drill/build-context/scripts/engineering/verify_ops.py": controller}
        self.bindings = {}
        for name, data in files.items():
            path = self.root / name; path.parent.mkdir(parents=True, exist_ok=True); recovery.durable_new(path, data)
            if "build-context" not in name: self.bindings[name] = recovery.digest(data)
        self.controller_patch = patch.object(recovery, "LEGACY_CONTROLLER_SHA256", recovery.digest(controller)); self.controller_patch.start(); self.addCleanup(self.controller_patch.stop)
        self.owner_status = 1; self.active_resource = False
        self.mock_run = patch.object(recovery.subprocess, "run", side_effect=self.run_command); self.mock_run.start(); self.addCleanup(self.mock_run.stop)
        self.mock_ps = patch.object(recovery.subprocess, "check_output", return_value=b""); self.ps = self.mock_ps.start(); self.addCleanup(self.mock_ps.stop)
        self.original = {"state": "blocked", "phase": recovery.LEGACY_PHASE, "pid": 98765}

    def run_command(self, args, **kwargs):
        import subprocess
        if args[0] == "ps": return subprocess.CompletedProcess(args, self.owner_status, b"" if self.owner_status else b"98765", b"")
        if args[:3] == ["docker", "container", "inspect"]:
            return subprocess.CompletedProcess(args, 0 if self.active_resource else 1, b"[]", b"No such container")
        if args[:2] == ["docker", "ps"]: return subprocess.CompletedProcess(args, 0, b"", b"")
        if args == ["docker", "inspect", "mira-db-1"]:
            return subprocess.CompletedProcess(args, 0, json.dumps([{"Id": "d" * 64, "State": {"Status": "running", "Health": {"Status": "healthy"}}, "Mounts": [{"Type": "volume", "Name": "mira_mira_postgres_data"}]}]).encode(), b"")
        raise AssertionError("Unexpected or mutating observation")

    def observe(self):
        return recovery.legacy_observer(self.root, self.bindings)(self.original)

    def test_positive_resource_scope_and_absence_proof_keeps_birth_unknown(self):
        proof = self.observe()
        recovery.validate_proof(proof, self.original, os.getuid())
        self.assertIsNone(proof["owner"]["birth"])
        self.assertIsNone(proof["owner"]["historical_exit_status"])

    def test_active_reused_and_ambiguous_pid_refused(self):
        for status in (0, 2):
            self.owner_status = status
            with self.subTest(status=status), self.assertRaises(recovery.RecoveryRefused): self.observe()

    def test_retained_child_or_detached_command_refused(self):
        self.ps.return_value = f"98766 1 docker exec {self.operation_id}\n".encode()
        with self.assertRaises(recovery.RecoveryRefused): self.observe()

    def test_remaining_owned_resource_refused(self):
        self.active_resource = True
        with self.assertRaises(recovery.RecoveryRefused): self.observe()

    def test_changed_or_missing_historical_evidence_refused(self):
        self.bindings["isolated-drill/cleanup.json"] = "0" * 64
        with self.assertRaises(recovery.RecoveryRefused): self.observe()
        self.bindings.pop("isolated-drill/cleanup.json")
        with self.assertRaises(recovery.RecoveryRefused): self.observe()

    def test_unreviewed_legacy_controller_is_refused(self):
        with patch.object(recovery, "LEGACY_CONTROLLER_SHA256", "0" * 64), self.assertRaises(recovery.RecoveryRefused): self.observe()

    def test_database_port_argument_is_not_a_docker_published_port(self):
        self.observe()  # Synthetic journal includes postgres -p55432 after the immutable image.
        journal_path = self.root / "isolated-drill/commands.json"
        journal = json.loads(journal_path.read_text())
        journal[0][2:2] = ["-p", "55432:55432"]
        journal_path.write_text(json.dumps(journal))
        self.bindings["isolated-drill/commands.json"] = recovery.digest(journal_path.read_bytes())
        with self.assertRaises(recovery.RecoveryRefused): self.observe()


class StructuredScopeEvidenceTests(unittest.TestCase):
    run_command = LegacyScopeEvidenceTests.run_command

    def setUp(self):
        LegacyScopeEvidenceTests.setUp(self)
        (self.root / "isolated-drill").rename(self.root / "controlled-drill-1")
        (self.root / "partial-review.patch").rename(self.root / "updated-partial-review.patch")
        inventory = json.loads((self.root / "partial-inventory-and-tree.json").read_text())
        inventory["candidate_git_tree"] = "7c017ad03252b341b88baaf9d98610d2cb12fd14"
        recovery.durable_new(self.root / "updated-inventory-and-tree.json", recovery.canonical(inventory))
        context = self.root / "controlled-drill-1"
        owner = {"pid": 98765, "pgid": 98765, "uid": os.getuid(), "birth": "fictional-start-record"}
        self.operation = {"purpose": recovery.PURPOSE, "operation_id": self.operation_id, "pid": owner["pid"], "owner": owner,
            "evidence": str(context.resolve()), "destination": {"database": "test_mira", "host": "127.0.0.1", "port": 55432, "namespace": "disposable"}}
        recovery.durable_new(context / "operation.json", recovery.canonical(self.operation))
        recovery.durable_new(context / "runner-1.json", recovery.canonical({"container": self.ids[2], "running": False, "exit_code": 2, "stage": "exited-before-handoff", "ownership_verified": True}))
        cleanup = json.loads((context / "cleanup.json").read_text()); cleanup.update({"complete": True, "errors": []})
        (context / "cleanup.json").write_bytes(recovery.canonical(cleanup))
        names = ["updated-inventory-and-tree.json", "updated-partial-review.patch", "controlled-drill-1/operation.json", "controlled-drill-1/commands.json", "controlled-drill-1/cleanup.json", "controlled-drill-1/runner-1.json"]
        self.bindings = {name: recovery.digest((self.root / name).read_bytes()) for name in names}
        self.original = {**self.operation, "state": "blocked", "phase": recovery.LEGACY_PHASE}

    def observe(self):
        return recovery.evidence_observer(self.root, self.bindings)(self.original)

    def update(self, name, value):
        path = self.root / name; path.write_bytes(recovery.canonical(value)); self.bindings[name] = recovery.digest(path.read_bytes())

    def test_recorded_owner_destination_and_handoff_are_bound(self):
        proof = self.observe()
        recovery.validate_proof(proof, self.original, os.getuid())
        self.assertEqual(proof["original_owner"], self.operation["owner"])
        self.assertEqual(proof["owner"]["birth"], "fictional-start-record")

    def test_contradictory_original_process_record_is_rejected(self):
        self.original = {**self.original, "pid": 12345}
        with self.assertRaises(recovery.RecoveryRefused): self.observe()

    def test_missing_process_birth_is_rejected(self):
        self.operation["owner"]["birth"] = ""
        self.update("controlled-drill-1/operation.json", self.operation)
        with self.assertRaises(recovery.RecoveryRefused): self.observe()

    def test_incomplete_or_changed_handoff_rejected(self):
        self.update("controlled-drill-1/runner-1.json", {"container": self.ids[2], "running": True})
        with self.assertRaises(recovery.RecoveryRefused): self.observe()

    def test_incomplete_cleanup_rejected(self):
        self.update("controlled-drill-1/cleanup.json", {"complete": False})
        with self.assertRaises(recovery.RecoveryRefused): self.observe()

    def test_active_reused_or_ambiguous_process_rejected(self):
        for status in (0, 2):
            self.owner_status = status
            with self.subTest(status=status), self.assertRaises(recovery.RecoveryRefused): self.observe()

    def test_active_child_and_owned_resource_rejected(self):
        self.ps.return_value = f"98766 1 docker exec {self.operation_id}\n".encode()
        with self.assertRaises(recovery.RecoveryRefused): self.observe()
        self.ps.return_value = b""; self.active_resource = True
        with self.assertRaises(recovery.RecoveryRefused): self.observe()

    def test_wrong_destination_rejected(self):
        self.operation["destination"]["database"] = "mira"
        self.update("controlled-drill-1/operation.json", self.operation)
        with self.assertRaises(recovery.RecoveryRefused): self.observe()
