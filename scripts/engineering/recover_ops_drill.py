"""Explicit, fail-closed recovery of a proven orphaned OPS-01 drill lease.

No unlock-on-acquire, process termination, Docker mutation, database access,
lease replacement or force option. Original inode and common flock are retained.
"""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import stat
import subprocess
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[2]
PURPOSE = "ops01-infrastructure-drill"
LEGACY_CONTROLLER_SHA256 = "0f3be42f7d2e2d255fa209ed42069536fb8f65d3735552d8067e46b8328bdeea"
LEGACY_PHASE = "OPS-01 requires receipt/cleanup inspection"


class RecoveryRefused(RuntimeError):
    pass


def require(value, message):
    if not value:
        raise RecoveryRefused(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def canonical(value):
    return (json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode()


def decode(data):
    def pairs(items):
        result = {}
        for key, value in items:
            require(key not in result, "Duplicate evidence key")
            result[key] = value
        return result
    try:
        value = json.loads(data, object_pairs_hook=pairs)
    except (ValueError, UnicodeError):
        raise RecoveryRefused("Malformed evidence") from None
    require(isinstance(value, dict), "Object evidence required")
    return value


def private_directory(path):
    path = Path(path)
    require(not path.is_symlink(), "Symlink evidence directory refused")
    metadata = path.stat()
    require(stat.S_ISDIR(metadata.st_mode) and metadata.st_uid == os.getuid() and stat.S_IMODE(metadata.st_mode) == 0o700, "Private evidence directory required")
    require(not path.resolve().is_relative_to(ROOT), "External evidence required")
    return path.resolve()


def private_read(path, *, source=False):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        metadata = os.fstat(fd)
        require(stat.S_ISREG(metadata.st_mode) and metadata.st_uid == os.getuid() and metadata.st_nlink == 1, "Unsafe evidence file")
        require(stat.S_IMODE(metadata.st_mode) == 0o600 or source and not metadata.st_mode & 0o022, "Unsafe evidence mode")
        data = os.read(fd, 16_000_001)
        require(len(data) <= 16_000_000, "Evidence size limit")
        return data
    finally:
        os.close(fd)


def durable_new(path, data):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as file:
        file.write(data)
        file.flush()
        os.fsync(file.fileno())


def sync_directory(directory):
    fd = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def validate_proof(proof, original, uid):
    require(proof.get("purpose") == PURPOSE, "Unsupported recovery purpose")
    require(proof.get("destination") == {"database": "test_mira", "host": "127.0.0.1", "port": 55432, "namespace": "disposable"}, "Wrong recovery destination")
    owner = proof.get("owner", {})
    require(type(owner.get("pid")) is int and owner["pid"] == original.get("pid") and owner.get("uid") == uid, "Missing or contradictory ownership evidence")
    require(owner.get("state") == "absent", "Active, reused or ambiguous owner refused")
    for key in ("evidence_integrity", "bounded_original_scope", "children_absent", "resources_absent", "no_conflicting_activity"):
        require(proof.get(key) is True, "Recovery prerequisite unproven: " + key)
    require(re.fullmatch(r"[a-f0-9]{32}", proof.get("operation_id", "")) is not None, "Missing operation identity")
    require(isinstance(proof.get("resources"), list) and len(proof["resources"]) == 3 and len(set(proof["resources"])) == 3, "Missing resource inventory")
    require(isinstance(proof.get("evidence_sha256"), dict) and bool(proof["evidence_sha256"]), "Missing retained evidence binding")
    require(original.get("state") == "blocked", "Only blocked drills may recover")
    if set(original) == {"state", "phase", "pid"}:
        require(original["phase"] == LEGACY_PHASE and proof.get("ownership_basis") == "verified-legacy-bounded-scope", "Legacy owner evidence insufficient")
    else:
        require(original.get("purpose") == PURPOSE and original.get("operation_id") == proof["operation_id"], "Unsupported lease purpose or operation")
        require(original.get("owner") == proof.get("original_owner"), "Original process identity changed")


def recover(path, expected, authorization, directory, observe):
    """Commit point: atomic appearance of the durable receipt, under the same flock.

    A prepared closed record without its matching receipt is rejected by Lease.
    Interrupted evidence/state writes cannot make acquisition available. An
    interruption after receipt commit is a committed recovery with read-back
    evidence, never grounds for automatic retry.
    """
    directory = private_directory(directory)
    require(not list(directory.iterdir()), "New empty recovery output directory required")
    require(authorization.get("action") == "recover_ops01_drill" and authorization.get("lease_sha256") == expected.get("sha256")
            and bool(authorization.get("actor")) and bool(authorization.get("reference")), "Explicit matching recovery authorization required")
    fd = os.open(path, os.O_RDWR | os.O_NOFOLLOW)  # Never create, unlink or replace this inode.
    try:
        metadata = os.fstat(fd)
        require(stat.S_ISREG(metadata.st_mode) and metadata.st_uid == os.getuid() and stat.S_IMODE(metadata.st_mode) == 0o600 and metadata.st_nlink == 1, "Unsafe lease metadata")
        require(all(getattr(metadata, key) == expected[name] for name, key in (("inode", "st_ino"), ("device", "st_dev"), ("uid", "st_uid"))), "Changed lease identity")
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RecoveryRefused("Lease is held by another acquisition or recovery") from None
        original_bytes = os.pread(fd, 65537, 0)
        require(len(original_bytes) <= 65536 and digest(original_bytes) == expected["sha256"], "Changed lease contents")
        original = decode(original_bytes)
        proof = observe(original)
        validate_proof(proof, original, metadata.st_uid)
        durable_new(directory / "lease-before.json", original_bytes)
        durable_new(directory / "authorization.json", canonical(authorization))
        durable_new(directory / "verification.json", canonical(proof))
        sync_directory(directory)
        # Reobserve while holding the common lock, immediately before transition.
        second = observe(original)
        validate_proof(second, original, metadata.st_uid)
        require(second == proof, "Recovery evidence changed during verification")
        require(os.lstat(path).st_ino == metadata.st_ino and os.pread(fd, 65537, 0) == original_bytes, "Lease changed under recovery")
        record = {"state": "closed", "purpose": PURPOSE, "operation_id": proof["operation_id"],
                  "ops01_recovery": {"receipt": str(directory / "receipt.json"), "original_sha256": expected["sha256"]}}
        closed = canonical(record)
        receipt = {"action": "recover_ops01_drill", "result": "closed", "purpose": PURPOSE,
                   "timestamp": datetime.now(timezone.utc).isoformat(), "actor": authorization["actor"],
                   "reason": "Verified orphaned bounded infrastructure drill; original execution did not pass",
                   "original": original, "original_sha256": expected["sha256"], "lease_inode": metadata.st_ino,
                   "lease_device": metadata.st_dev, "lease_uid": metadata.st_uid, "record_sha256": digest(closed), "verification": proof}
        durable_new(directory / "receipt.prepared", canonical(receipt))
        sync_directory(directory)
        # Partial/incomplete JSON or a missing final receipt always blocks acquisition.
        require(os.pwrite(fd, closed, 0) == len(closed), "Incomplete lease write")
        os.ftruncate(fd, len(closed))
        os.fsync(fd)
        os.rename(directory / "receipt.prepared", directory / "receipt.json")
        sync_directory(directory)
        return receipt
    finally:
        os.close(fd)


def observe_absence(pid, token, removed, context):
    """Shared read-only absence checks; no signalling, lease mutation or SQL."""
    label = "mira.ops01.drill=" + token
    owner = subprocess.run(["ps", "-p", str(pid), "-o", "pid=,uid=,lstart="], capture_output=True, timeout=5)
    require(owner.returncode == 1 and not owner.stdout.strip(), "Original owner active, PID reused or state ambiguous")
    processes = subprocess.check_output(["ps", "-axo", "pid=,ppid=,command="], timeout=5).decode()
    ancestors = {os.getpid(), os.getppid()}
    for line in processes.splitlines():
        parts = line.strip().split(None, 2)
        if len(parts) != 3 or int(parts[0]) in ancestors:
            continue
        require(str(context) not in parts[2] and token not in parts[2], "Associated child or detached command active")
    def docker(args, allowed=(0,)):
        result = subprocess.run(["docker", *args], capture_output=True, timeout=15)
        require(result.returncode in allowed, "Docker ownership observation failed")
        return result
    for cid in removed:
        result = docker(["container", "inspect", cid], (0, 1))
        require(result.returncode == 1 and b"No such" in result.stderr, "Associated resource remains or absence ambiguous")
    require(not docker(["ps", "-aq", "--filter", "label=" + label]).stdout.strip(), "Associated labelled resource active")
    # Existing business service is observed only as metadata, never queried.
    existing = json.loads(docker(["inspect", "mira-db-1"]).stdout)[0]
    require(existing["Id"] not in removed and existing["State"]["Status"] == "running" and existing["State"].get("Health", {}).get("Status") == "healthy", "Existing service preservation unverified")
    require(any(m.get("Type") == "volume" and m.get("Name") == "mira_mira_postgres_data" for m in existing["Mounts"]), "Existing volume identity changed")


def legacy_observer(evidence, expected_evidence):
    """Independently read-back the narrowly bounded original command scope.

    Historical process birth and exit status are UNKNOWN, never fabricated.
    Positive resource-closure evidence and exact archived controller bytes are
    required in addition to current PID absence and the held acquisition lock.
    """
    evidence = private_directory(evidence)
    require({"partial-inventory-and-tree.json", "partial-review.patch", "isolated-drill/commands.json", "isolated-drill/cleanup.json"} <= set(expected_evidence), "Required historical evidence digests missing")
    def observe(original):
        bindings = {}
        for relative, sha in expected_evidence.items():
            data = private_read(evidence / relative, source=relative.startswith("isolated-drill/build-context/"))
            require(digest(data) == sha, "Retained evidence changed")
            bindings[relative] = sha
        inventory = json.loads(private_read(evidence / "partial-inventory-and-tree.json"))
        require(inventory.get("baseline") == "79b43353a86d0ac09e148a187e1a2aeb3b310fd7" and inventory.get("patch_sha256") == digest(private_read(evidence / "partial-review.patch")), "Original candidate binding mismatch")
        archived = evidence / "isolated-drill/build-context"
        require(digest(private_read(archived / "scripts/engineering/verify_ops.py", source=True)) == LEGACY_CONTROLLER_SHA256, "Unsupported legacy controller footprint")
        # Exact reviewed controller, fixtures and immutable build definitions.
        for row in inventory["files"]:
            require(digest(private_read(archived / row["path"], source=True)) == row["sha256"], "Archived original source differs")
        journal = json.loads(private_read(evidence / "isolated-drill/commands.json"))
        cleanup = decode(private_read(evidence / "isolated-drill/cleanup.json"))
        require(all(c and c[0] == "docker" and c[1] in {"build", "exec", "image", "inspect", "ps", "rm", "run", "stop"} for c in journal), "Unbounded or unexpected original command scope")
        runs = [c for c in journal if c[:2] == ["docker", "run"]]
        require(len(runs) == 3, "Original resource scope unknown")
        labels = {c[c.index("--label") + 1] for c in runs}
        require(len(labels) == 1, "Contradictory resource labels")
        label = labels.pop()
        require(re.fullmatch(r"mira.ops01.drill=[a-f0-9]{32}", label) is not None, "Unknown resource purpose")
        token = label.split("=", 1)[1]
        names = {c[c.index("--name") + 1] for c in runs}
        require(names == {"mira-ops01-" + token[:12] + "-" + role for role in ("source", "restored", "source-runner")}, "Unexpected handoff resource")
        removed = cleanup.get("removed_owned_containers", [])
        require(len(removed) == 3 and all(re.fullmatch(r"[a-f0-9]{64}", cid) for cid in removed), "Missing original resource IDs")
        require({c[2] for c in journal if c[:2] == ["docker", "rm"] and len(c) == 3} == set(removed), "Cleanup journal mismatch")
        require(cleanup.get("source_unchanged") is True and cleanup.get("volumes_created") == 0, "Original closure unproven")
        for c in runs:
            image_positions = [i for i, value in enumerate(c) if re.fullmatch(r"(?:postgres:18\.6@sha256:|sha256:)[a-f0-9]{64}", value)]
            require(len(image_positions) == 1, "Original immutable image boundary unproven")
            docker_options = c[:image_positions[0]]
            require(not any(x in {"--volume", "-v", "--mount", "--publish", "-p", "--privileged"}
                            or x.startswith(("--volume=", "--mount=", "--publish=", "-p", "-v")) for x in docker_options), "Original external storage/network scope unproven")
            network = c[c.index("--network") + 1]
            require(network == "none" or network.startswith("container:") and network[10:] in removed, "Unapproved namespace")
        require(original.get("phase") == LEGACY_PHASE and type(original.get("pid")) is int and original["pid"] > 1, "Ambiguous legacy owner")
        observe_absence(original["pid"], token, removed, evidence / "isolated-drill")
        return {"purpose": PURPOSE, "operation_id": token,
            "destination": {"database": "test_mira", "host": "127.0.0.1", "port": 55432, "namespace": "disposable"},
            "owner": {"pid": original["pid"], "uid": os.getuid(), "state": "absent", "birth": None, "historical_exit_status": None},
            "ownership_basis": "verified-legacy-bounded-scope", "evidence_integrity": True, "bounded_original_scope": True,
            "children_absent": True, "resources_absent": True, "no_conflicting_activity": True, "resources": sorted(removed), "evidence_sha256": bindings}
    return observe


def structured_observer(evidence, expected_evidence):
    """Read the richer recorded operation of the specific permission-failed drill.

    Extends only the evidence adapter. The existing atomic recovery and shared
    process/resource validators remain authoritative.
    """
    evidence = private_directory(evidence)
    required = {"updated-inventory-and-tree.json", "updated-partial-review.patch", "controlled-drill-1/operation.json",
                "controlled-drill-1/commands.json", "controlled-drill-1/cleanup.json", "controlled-drill-1/runner-1.json"}
    require(required <= set(expected_evidence), "Structured evidence digests missing")
    def observe(original):
        require(original.get("purpose") == PURPOSE and original.get("state") == "blocked" and original.get("phase") == LEGACY_PHASE, "Unsupported structured lease")
        bindings = {}
        for relative, sha in expected_evidence.items():
            require(digest(private_read(evidence / relative)) == sha, "Structured evidence changed")
            bindings[relative] = sha
        inventory = decode(private_read(evidence / "updated-inventory-and-tree.json"))
        require(inventory.get("baseline") == "79b43353a86d0ac09e148a187e1a2aeb3b310fd7"
                and inventory.get("candidate_git_tree") == "7c017ad03252b341b88baaf9d98610d2cb12fd14"
                and inventory.get("patch_sha256") == digest(private_read(evidence / "updated-partial-review.patch")), "Structured candidate binding mismatch")
        context = evidence / "controlled-drill-1"
        operation = decode(private_read(context / "operation.json"))
        require({k: v for k, v in original.items() if k not in {"state", "phase"}} == operation, "Original operation record mismatch")
        require(operation.get("purpose") == PURPOSE and operation.get("evidence") == str(context), "Wrong structured evidence location")
        destination = {"database": "test_mira", "host": "127.0.0.1", "port": 55432, "namespace": "disposable"}
        require(operation.get("destination") == destination, "Wrong structured destination")
        owner = operation.get("owner", {})
        require(set(owner) == {"pid", "pgid", "uid", "birth"} and owner.get("pid") == operation.get("pid")
                and type(owner.get("pid")) is int and owner["pid"] > 1 and owner.get("uid") == os.getuid()
                and isinstance(owner.get("birth"), str) and 0 < len(owner["birth"]) <= 128, "Structured owner identity incomplete")
        token = operation.get("operation_id", "")
        require(re.fullmatch(r"[a-f0-9]{32}", token) is not None, "Unknown structured operation")
        for row in inventory["files"]:
            require(digest(private_read(context / "build-context" / row["path"], source=True)) == row["sha256"], "Archived structured source changed")
        journal = json.loads(private_read(context / "commands.json"))
        require(all(c and c[0] == "docker" and c[1] in {"build", "exec", "image", "inspect", "ps", "rm", "run", "stop", "logs"} for c in journal), "Unbounded structured command scope")
        cleanup = decode(private_read(context / "cleanup.json"))
        require(cleanup.get("complete") is True and cleanup.get("errors") == [] and cleanup.get("source_unchanged") is True
                and cleanup.get("volumes_created") == 0, "Structured cleanup incomplete")
        removed = cleanup.get("removed_owned_containers", [])
        require(len(removed) == 3 and len(set(removed)) == 3 and all(re.fullmatch(r"[a-f0-9]{64}", cid) for cid in removed), "Structured resource inventory incomplete")
        require({c[2] for c in journal if c[:2] == ["docker", "rm"] and len(c) == 3} == set(removed), "Structured cleanup journal mismatch")
        runs = [c for c in journal if c[:2] == ["docker", "run"]]
        require(len(runs) == 3 and {c[c.index("--name") + 1] for c in runs} == {"mira-ops01-" + token[:12] + "-" + role for role in ("source", "restored", "source-runner")}, "Unexpected structured resource/handoff scope")
        for command in runs:
            require(command[command.index("--label") + 1] == "mira.ops01.drill=" + token, "Structured resource ownership mismatch")
            positions = [i for i, value in enumerate(command) if re.fullmatch(r"(?:postgres:18\.6@sha256:|sha256:)[a-f0-9]{64}", value)]
            require(len(positions) == 1, "Structured image boundary unproven")
            require(not any(x in {"--volume", "-v", "--mount", "--publish", "-p", "--privileged"} or x.startswith(("--volume=", "--mount=", "--publish=", "-p", "-v")) for x in command[:positions[0]]), "External structured resource scope refused")
            network = command[command.index("--network") + 1]
            require(network == "none" or network.startswith("container:") and network[10:] in removed, "Wrong structured namespace")
        handoff = decode(private_read(context / "runner-1.json"))
        require(handoff.get("container") in removed and handoff.get("running") is False and handoff.get("exit_code") == 2
                and handoff.get("stage") == "exited-before-handoff" and handoff.get("ownership_verified") is True, "Structured child/handoff state unproven")
        observe_absence(owner["pid"], token, removed, context)
        return {"purpose": PURPOSE, "operation_id": token, "destination": destination,
                "owner": {**owner, "state": "absent"}, "original_owner": owner,
                "ownership_basis": "recorded-operation-and-complete-resource-closure", "evidence_integrity": True,
                "bounded_original_scope": True, "children_absent": True, "resources_absent": True,
                "no_conflicting_activity": True, "resources": sorted(removed), "evidence_sha256": bindings}
    return observe


def evidence_observer(evidence, expected_evidence):
    def observe(original):
        factory = structured_observer if original.get("purpose") == PURPOSE else legacy_observer
        return factory(evidence, expected_evidence)(original)
    return observe


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--request", required=True, help="Private explicit SHA/inode/evidence-bound recovery request")
    args = parser.parse_args()
    request = decode(private_read(args.request))
    require(set(request) == {"expected", "authorization", "evidence", "evidence_sha256", "out_dir"}, "Unsupported request schema")
    demo = runpy.run_path(str(ROOT / "scripts/engineering/run_interactive_demo.py"))
    output = Path(request["out_dir"])
    output.mkdir(mode=0o700)  # One new record directory; never overwrite a receipt.
    recover(demo["lease_path"](), request["expected"], request["authorization"], output,
            evidence_observer(request["evidence"], request["evidence_sha256"]))
    print("OPS01_ORPHANED_LEASE_RECOVERED: failed drill remains failed")


if __name__ == "__main__":
    main()
