"""OPS-01 fictional Docker recovery drill. Never targets existing infrastructure.

Only ops_runner.py/native Django prepares schema. No host PostgreSQL socket,
existing volume, Docker socket mount, published database port or real .env input.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import secrets
import shutil
import stat
import subprocess
import tarfile
import tempfile
import time
import sys
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[2]
PG_IMAGE = "postgres:18.6@sha256:e3d24f6906d0760bf4da0dae872415391ededefad23fd471c47dc53b0ddf3c42"
LABEL = "mira.ops01.drill"


class DrillError(RuntimeError):
    pass


def require(value, message):
    if not value:
        raise DrillError(message)


def private_file(path, data):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as file:
        file.write(data if isinstance(data, bytes) else (json.dumps(data, sort_keys=True, indent=2) + "\n").encode())


def require_owned(record, token):
    require(bool(re.fullmatch(r"[a-f0-9]{32}", token)), "Invalid drill identity")
    require(record.get("Config", {}).get("Labels", {}).get(LABEL) == token, "Resource ownership mismatch")
    require(all(mount.get("Type") == "tmpfs" for mount in record.get("Mounts", [])), "Persistent or host-mounted database storage refused")
    require(record.get("HostConfig", {}).get("NetworkMode") == "none", "Database must use its own loopback namespace")
    require(not record.get("HostConfig", {}).get("PortBindings"), "Published database ports refused")


def source_snapshot():
    rows = subprocess.check_output(["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"], cwd=ROOT).split(b"\0")
    return {p.decode(): hashlib.sha256((ROOT / p.decode()).read_bytes()).hexdigest() for p in rows if p and (ROOT / p.decode()).is_file()}


class Drill:
    def __init__(self, directory):
        self.directory = directory
        self.token = secrets.token_hex(16)
        self.resources = []
        self.counter = 0
        self.canary = ("OPS01_FAKE_BUILD_CANARY_" + self.token).encode()
        self.commands = []
        self.redactions = []
        self.diagnostic_counter = 0

    def sanitized(self, data):
        text = data[:131072].decode("utf-8", errors="replace")
        for value in self.redactions:
            text = text.replace(value, "[REDACTED]")
        return text

    def capture(self, container, stage):
        self.diagnostic_counter += 1
        index = self.diagnostic_counter
        record = self.inspect(container)
        state = record["State"]
        result = subprocess.run(["docker", "logs", "--tail", "300", container], capture_output=True, timeout=10)
        private_file(self.directory / f"runner-{index}-stdout.log", self.sanitized(result.stdout).encode())
        private_file(self.directory / f"runner-{index}-stderr.log", self.sanitized(result.stderr).encode())
        private_file(self.directory / f"runner-{index}.json", {"container": record["Id"], "stage": stage,
            "timestamp": datetime.now(timezone.utc).isoformat(), "running": state["Running"],
            "exit_code": state.get("ExitCode"), "oom_killed": state.get("OOMKilled", False),
            "runtime_error_present": bool(state.get("Error")), "started_at": state.get("StartedAt"),
            "finished_at": state.get("FinishedAt"), "log_exit_code": result.returncode,
            "termination_signal": None, "signal_note": "No inference from exit code alone",
            "ownership_verified": True})


    def run(self, arguments, *, input=None, timeout=60, log=False):
        self.commands.append(arguments)
        self.counter += 1
        try:
            result = subprocess.run(arguments, input=input, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout, cwd=ROOT)
        except subprocess.TimeoutExpired as error:
            private_file(self.directory / f"command-{self.counter}-timeout.json", {"timeout_seconds": timeout, "timestamp": datetime.now(timezone.utc).isoformat(), "stdout": self.sanitized(error.stdout or b""), "stderr": self.sanitized(error.stderr or b"")})
            raise
        if result.returncode:
            private_file(self.directory / f"command-{self.counter}-failure.json", {"exit_code": result.returncode, "stdout": self.sanitized(result.stdout), "stderr": self.sanitized(result.stderr)})
        if log:
            private_file(self.directory / f"command-{self.counter}.log", self.sanitized(result.stdout + result.stderr).encode())
        require(result.returncode == 0, f"Command {self.counter} failed; inspect private evidence, no automatic retry")
        return result.stdout

    def inspect(self, container):
        record = json.loads(self.run(["docker", "inspect", container]))[0]
        require(record.get("Config", {}).get("Labels", {}).get(LABEL) == self.token, "Container ownership changed")
        return record

    def db_identity(self, container):
        record = self.inspect(container)
        require_owned(record, self.token)
        result = self.run(["docker", "exec", container, "sh", "-c",
            'exec env "PGPASSWORD=$POSTGRES_PASSWORD" psql -XAt -v ON_ERROR_STOP=1 -h 127.0.0.1 -p 55432 -U ops_drill -d test_mira -c "SELECT current_database(), current_setting(\'mira.ops01_drill_id\', true)"'])
        require(result.decode().strip() == "test_mira|" + self.token, "SQL database/instance identity mismatch")

    def wait(self, condition, timeout, message):
        deadline = time.monotonic() + timeout
        while not condition():
            require(time.monotonic() < deadline, message)
            time.sleep(0.2)  # Bounded infrastructure state observation, never a test synchronization sleep.

    def start_pg(self, role, env_file):
        name = "mira-ops01-" + self.token[:12] + "-" + role
        cid = self.run(["docker", "run", "-d", "--name", name, "--label", LABEL + "=" + self.token,
                       "--network", "none", "--user", "999:999", "--read-only", "--cap-drop", "ALL",
                       "--security-opt", "no-new-privileges", "--memory", "512m", "--cpus", "1", "--pids-limit", "128",
                       "--tmpfs", "/var/lib/postgresql:rw,size=256m,uid=999,gid=999,mode=0700",
                       "--tmpfs", "/var/run/postgresql:rw,size=8m,uid=999,gid=999,mode=0700", "--tmpfs", "/tmp:rw,size=32m,mode=1777",
                       "--env-file", str(env_file), PG_IMAGE, "postgres", "-p", "55432", "-c", "listen_addresses=127.0.0.1",
                       "-c", "mira.ops01_drill_id=" + self.token], timeout=60).decode().strip()
        self.resources.append(cid)
        require_owned(self.inspect(cid), self.token)
        def ready():
            return subprocess.run(["docker", "exec", cid, "pg_isready", "-h", "127.0.0.1", "-p", "55432", "-U", "ops_drill", "-d", "test_mira"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5).returncode == 0
        self.wait(ready, 40, "Disposable PostgreSQL startup deadline")
        self.db_identity(cid)
        return cid

    def start_app(self, image, pg, env_file, role, *, command=None, phase=None):
        args = ["docker", "run", "-d", "--name", "mira-ops01-" + self.token[:12] + "-" + role,
                "--label", LABEL + "=" + self.token, "--network", "container:" + pg, "--read-only", "--user", "10001:10001",
                "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--memory", "768m", "--cpus", "1", "--pids-limit", "128",
                "--tmpfs", "/tmp:rw,size=64m,mode=1777", "--tmpfs", "/control:rw,size=8m,uid=10001,gid=10001,mode=0700",
                "--env-file", str(env_file)]
        if phase:
            args += ["--env", "DJANGO_SETTINGS_MODULE=config.settings.test", "--env", "MIRA_OPS_DRILL_PHASE=" + phase]
        if command:
            args += ["--entrypoint", command[0]]
        args += [image] + (command[1:] if command else [])
        cid = self.run(args).decode().strip()
        self.resources.append(cid)
        return cid

    def read_control(self, container, name):
        return json.loads(self.run(["docker", "exec", "--user", "10001:10001", container, "python", "-B", "-c",
            "from pathlib import Path; print(Path('/control/" + name + "').read_text())"]))

    def wait_control(self, container, name):
        def ready():
            state = self.inspect(container)["State"]
            if not state["Running"]:
                self.capture(container, "exited-before-handoff")
                raise DrillError("Native fixture runner exited before handoff; bounded diagnostics retained")
            return subprocess.run(["docker", "exec", "--user", "10001:10001", container, "test", "-e", "/control/" + name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5).returncode == 0
        self.wait(ready, 120, "Native fixture handoff deadline")

    def wait_native(self, container):
        self.wait(lambda: not self.inspect(container)["State"]["Running"], 60, "Native runner teardown deadline")
        self.capture(container, "native-completion")
        record = self.inspect(container)
        require(record["State"]["ExitCode"] == 0, "Native Django fixture/reconciliation failed")

    def probe(self, container, path, expected, timeout=10):
        code = """import json,time,urllib.request,urllib.error
start=time.perf_counter()
try:
 response=urllib.request.urlopen('http://127.0.0.1:8000%s',timeout=9)
except urllib.error.HTTPError as error: response=error
body=response.read(512)
print(json.dumps({'status':response.status,'body':json.loads(body),'duration_ms':(time.perf_counter()-start)*1000}))
""" % path
        result = json.loads(self.run(["docker", "exec", container, "python", "-B", "-c", code], timeout=timeout))
        require(result["status"] == expected, "Unexpected health HTTP status")
        require(result["body"] == {"status": "ok" if expected == 200 else "unavailable"}, "Unexpected health response")
        return result

    def build(self):
        context = self.directory / "build-context"
        context.mkdir(mode=0o700)
        for name in source_snapshot():
            target = context / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, target)
        for name in (".env", "private/credential", ".git/credential", "apps/api/.venv/credential", "apps/web/.env.local"):
            target = context / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(self.canary)
        images = {}
        for name in ("backend", "frontend"):
            iid = self.directory / (name + ".iid")
            self.run(["docker", "build", "--iidfile", str(iid), "--file", str(context / "infra" / (name + ".Dockerfile")), str(context)], timeout=900, log=True)
            image = iid.read_text().strip()
            require(re.fullmatch(r"sha256:[a-f0-9]{64}", image), "Invalid built image identity")
            record = json.loads(self.run(["docker", "image", "inspect", image]))[0]
            require(record["Config"]["User"] == "10001:10001", "Runtime image is not non-root")
            images[name] = image
            archive = self.directory / (name + "-image.tar")
            self.run(["docker", "image", "save", "--output", str(archive), image], timeout=90)
            os.chmod(archive, 0o600)
            # Inspect every layer, including removed files, for fictional canaries.
            with tarfile.open(archive) as outer:
                manifest = json.load(outer.extractfile("manifest.json"))
                for layer in manifest[0]["Layers"]:
                    with tarfile.open(fileobj=outer.extractfile(layer), mode="r|*") as inner:
                        for member in inner:
                            if not member.isfile():
                                continue
                            stream = inner.extractfile(member)
                            tail = b""
                            while chunk := stream.read(1_048_576):
                                require(self.canary not in tail + chunk, "Build-context canary leaked into an image layer")
                                tail = chunk[-len(self.canary):]
            archive.unlink()  # Own regenerable export only; images remain local for review.
        return images

    def preflight_images(self, images):
        """Real configured users, no network or DB mounts, before any lease."""
        reports = {}
        for kind in ("backend", "frontend"):
            image = images[kind]
            metadata = json.loads(self.run(["docker", "image", "inspect", image]))[0]
            require(metadata["Config"]["User"] == "10001:10001", "Configured runtime user changed")
            name = "mira-ops01-" + self.token[:12] + "-preflight-" + kind
            args = ["docker", "run", "--rm", "--name", name,
                    "--label", "mira.ops01.preflight=" + self.token, "--network", "none", "--read-only",
                    "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--memory", "768m", "--cpus", "1", "--pids-limit", "128",
                    "--tmpfs", "/tmp:rw,size=64m,mode=1777", "--tmpfs", "/control:rw,size=8m,uid=10001,gid=10001,mode=0700"]
            if kind == "backend":
                args += ["--entrypoint", "python", image, "-B", "/app/scripts/engineering/ops_runner.py", "--runtime-preflight"]
            else:
                args += ["--env", "MIRA_RUNTIME_PROFILE=operational_test", "--env", "MIRA_OPERATOR_ENABLED=0",
                         "--env", "MIRA_API_BASE_URL=http://127.0.0.1:8000", "--env", "HOSTNAME=0.0.0.0", "--env", "PORT=3000",
                         "--entrypoint", "node", image, "/app/infra/runtime/web-start.mjs", "--runtime-preflight"]
            primary = None
            try:
                output = self.run(args, timeout=40, log=True).decode()
                record = json.loads(next(line.split("=", 1)[1] for line in output.splitlines() if line.startswith("OPS01_RUNTIME_PREFLIGHT=")))
                require(record.get("runtime") == kind and record.get("uid") == 10001 and record.get("gid") == 10001
                        and record.get("database_connections") == 0 and record.get("leases_acquired") == 0, "Runtime self-test evidence invalid")
                reports[kind] = {"image": image, "exit_code": 0, **record}
            except BaseException as error:
                primary = error
                raise
            finally:
                try:
                    result = subprocess.run(["docker", "container", "inspect", name], capture_output=True, timeout=10)
                    observations = [{"exit_code": result.returncode, "stderr": self.sanitized(result.stderr)}]
                    if result.returncode == 0:
                        owned = json.loads(result.stdout)[0]
                        require(owned["Config"].get("Labels", {}).get("mira.ops01.preflight") == self.token, "Preflight ownership changed")
                        if owned["State"]["Running"]:
                            self.run(["docker", "stop", "--time", "10", name], timeout=15)
                        check = subprocess.run(["docker", "container", "inspect", name], capture_output=True, timeout=10)
                        observations.append({"exit_code": check.returncode, "stderr": self.sanitized(check.stderr)})
                        if check.returncode == 0:
                            self.run(["docker", "rm", name])
                    else:
                        require(result.returncode == 1 and b"no such" in result.stderr.lower(), "Preflight closure ambiguous")
                    private_file(self.directory / ("preflight-" + kind + "-closure.json"), {"name": name, "observations": observations})
                except BaseException as error:
                    private_file(self.directory / ("preflight-" + kind + "-cleanup-error.json"), {"type": type(error).__name__, "message": "Preflight closure requires inspection"})
                    if primary is None:
                        raise
                    primary.add_note("Secondary preflight cleanup error preserved separately")
        require(not self.run(["docker", "ps", "-aq", "--filter", "label=mira.ops01.preflight=" + self.token]).strip(), "Preflight containers remain")
        private_file(self.directory / "runtime-preflight.json", {"reports": reports, "network": "none", "existing_mounts": 0,
            "configured_user_override": False, "leases_acquired": 0, "containers_closed": True})
        return reports

    def execute(self, *, images):
        before = source_snapshot()
        existing = self.run(["docker", "ps", "-aq"]).splitlines()
        require(set(images) == {"backend", "frontend"}, "Prepared runtime images required")
        password = secrets.token_urlsafe(40)
        django_secret = secrets.token_urlsafe(64)
        self.redactions = [password, django_secret]
        db_env = self.directory / "fictional-db.env"
        app_env = self.directory / "fictional-app.env"
        common = {"POSTGRES_DB": "test_mira", "POSTGRES_USER": "ops_drill", "POSTGRES_PASSWORD": password}
        def environment_bytes(values):
            require(all("\n" not in value and "\r" not in value for value in values.values()), "Invalid runtime environment value")
            return "".join(f"{key}={value}\n" for key, value in values.items()).encode()
        private_file(db_env, environment_bytes(common))
        private_file(app_env, environment_bytes({**common, "POSTGRES_HOST": "127.0.0.1", "POSTGRES_PORT": "55432",
            "DJANGO_SECRET_KEY": django_secret, "DJANGO_SETTINGS_MODULE": "config.settings.operational_test",
            "MIRA_OPS_DRILL_ID": self.token, "MIRA_OPERATOR_ENABLED": "0", "MIRA_RUNTIME_PROFILE": "operational_test",
            "MIRA_API_BASE_URL": "http://127.0.0.1:8000"}))
        primary_failure = None
        try:
            source = self.start_pg("source", db_env)
            target = self.start_pg("restored", db_env)
            runner = self.start_app(images["backend"], source, app_env, "source-runner", command=["python", "-B", "/app/scripts/engineering/ops_runner.py"], phase="source")
            self.wait_control(runner, "release")
            expected = self.read_control(runner, "source-snapshot.json")
            private_file(self.directory / "source-snapshot.json", expected)
            backup = self.directory / "fictional-test_mira.dump"
            self.db_identity(source)
            private_file(backup, self.run(["docker", "exec", source, "sh", "-c",
                'exec env "PGPASSWORD=$POSTGRES_PASSWORD" pg_dump -h 127.0.0.1 -p 55432 -U ops_drill -d test_mira --format=custom --no-owner --no-acl'], timeout=60))
            start = time.perf_counter()
            self.db_identity(target)
            self.run(["docker", "exec", "-i", target, "sh", "-c",
                'exec env "PGPASSWORD=$POSTGRES_PASSWORD" pg_restore -h 127.0.0.1 -p 55432 -U ops_drill -d test_mira --exit-on-error --single-transaction --no-owner --no-acl'], input=backup.read_bytes(), timeout=60, log=True)
            # The restored native owner receives the finite expected snapshot on
            # stdin; no host mount or source password is included in that JSON.
            code = "import os,sys,runpy; fd=os.open('/control/expected-snapshot.json',os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600); os.write(fd,sys.stdin.buffer.read()); os.close(fd); runpy.run_path('/app/scripts/engineering/ops_runner.py',run_name='__main__')"
            # An attached stdin is kept open explicitly and closed after the finite JSON.
            args = ["docker", "run", "-i", "--name", "mira-ops01-" + self.token[:12] + "-verify",
                "--label", LABEL + "=" + self.token, "--network", "container:" + target, "--read-only", "--user", "10001:10001",
                "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--memory", "768m", "--cpus", "1", "--pids-limit", "128",
                "--tmpfs", "/tmp:rw,size=64m,mode=1777", "--tmpfs", "/control:rw,size=8m,uid=10001,gid=10001,mode=0700",
                "--env-file", str(app_env), "--env", "DJANGO_SETTINGS_MODULE=config.settings.test", "--env", "MIRA_OPS_DRILL_PHASE=restored",
                "--entrypoint", "python", images["backend"], "-B", "-c", code]
            # Register by explicit unique name before invocation so partial creation is inspectable.
            name = "mira-ops01-" + self.token[:12] + "-verify"
            self.resources.append(name)
            self.run(args, input=json.dumps(expected).encode(), timeout=120, log=True)
            receipt_log = self.run(["docker", "logs", name]).decode()
            restored_receipt = json.loads(next(line.split("=", 1)[1] for line in receipt_log.splitlines() if line.startswith("OPS01_RESTORED_RECONCILED=")))
            require("OPS01_NATIVE_CLEANUP=PASS" in receipt_log, "Restored fixture cleanup unverified")
            recovery_seconds = time.perf_counter() - start
            private_file(self.directory / "restored-reconciled.json", restored_receipt)
            self.run(["docker", "exec", runner, "python", "-B", "-c", "from pathlib import Path; Path('/control/release').write_bytes(b'release')"])
            self.wait_native(runner)
            source_log = self.run(["docker", "logs", runner]).decode()
            require("OPS01_SOURCE_RECONCILED=PASS" in source_log and "OPS01_NATIVE_CLEANUP=PASS" in source_log, "Source fixture cleanup unverified")
            api = self.start_app(images["backend"], source, app_env, "api")
            self.wait(lambda: self.inspect(api)["State"].get("Health", {}).get("Status") == "healthy", 40, "API startup health deadline")
            live = self.probe(api, "/api/v1/health/live/", 200)
            ready_samples = [self.probe(api, "/api/v1/health/ready/", 200) for _ in range(10)]
            self.db_identity(source)
            self.run(["docker", "pause", source])
            try:
                paused_live = self.probe(api, "/api/v1/health/live/", 200)
                unavailable = self.probe(api, "/api/v1/health/ready/", 503)
            finally:
                self.run(["docker", "unpause", source])
            recovered = self.probe(api, "/api/v1/health/ready/", 200)
            web = self.start_app(images["frontend"], source, app_env, "web")
            self.wait(lambda: self.inspect(web)["State"].get("Health", {}).get("Status") == "healthy", 40, "Frontend startup health deadline")
            web_probe = self.run(["docker", "exec", web, "node", "-e", "fetch('http://127.0.0.1:3000/api/technical/health').then(async r=>{if(r.status!==200)process.exit(1);const j=await r.json();if(j.status!=='healthy')process.exit(2);console.log('sanitized_frontend_readiness=PASS')})"])
            require(self.run(["docker", "exec", api, "id", "-u"]).strip() == b"10001", "Backend UID mismatch")
            require(self.run(["docker", "exec", web, "node", "-p", "process.getuid()"]).strip() == b"10001", "Frontend UID mismatch")
            report = {"database": "test_mira", "disposable_namespace": True, "images": images,
                "backup_sha256": hashlib.sha256(backup.read_bytes()).hexdigest(), "backup_mode": "0600",
                "observed_restore_and_native_reconciliation_seconds": recovery_seconds, "restored": restored_receipt,
                "health": {"liveness": live, "ready_samples": ready_samples, "paused_liveness": paused_live, "paused_readiness": unavailable, "recovered": recovered},
                "frontend_readiness": "PASS", "non_root_uid": 10001, "limitations": "Local fictional logical restore, not PITR, off-site recovery, production capacity or RPO/RTO compliance"}
            require(source_snapshot() == before, "Source changed during drill")
            private_file(self.directory / "drill-result.json", report)
            return report
        except BaseException as error:
            primary_failure = error
            private_file(self.directory / "primary-failure.json", {"type": type(error).__name__, "stage": "isolated-drill", "timestamp": datetime.now(timezone.utc).isoformat(), "message": str(error) if isinstance(error, DrillError) else "Unexpected execution failure; inspect bounded runner diagnostics"})
            raise
        finally:
            cleanup = []
            errors = []
            for container in reversed(self.resources):
                try:
                    self.capture(container, "before-owned-cleanup")
                    record = self.inspect(container)
                    if record["State"].get("Paused"):
                        self.run(["docker", "unpause", container])
                    if record["State"].get("Running"):
                        self.run(["docker", "stop", "--time", "30", container], timeout=40)
                    self.run(["docker", "rm", container])
                    cleanup.append(container)
                except BaseException as error:
                    errors.append({"resource": container, "type": type(error).__name__, "detail": "Owned cleanup requires inspection"})
            try:
                require(self.run(["docker", "ps", "-aq", "--filter", "label=" + LABEL + "=" + self.token]).strip() == b"", "Owned containers remain")
                for cid in existing:
                    self.run(["docker", "inspect", cid.decode()])
                require(source_snapshot() == before, "Source changed during cleanup")
            except BaseException as error:
                errors.append({"type": type(error).__name__, "detail": "Post-cleanup verification requires inspection"})
            private_file(self.directory / "cleanup.json", {"removed_owned_containers": cleanup, "existing_containers_preserved": len(existing), "source_unchanged": source_snapshot() == before, "volumes_created": 0, "errors": errors, "complete": not errors})
            db_env.unlink(missing_ok=True)
            app_env.unlink(missing_ok=True)
            private_file(self.directory / "commands.json", self.commands)
            if errors and primary_failure is None:
                raise DrillError("Owned cleanup incomplete")
            if errors and primary_failure is not None:
                primary_failure.add_note("Secondary cleanup failure preserved separately in cleanup.json")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", required=True)
    actions = parser.add_mutually_exclusive_group(required=True)
    actions.add_argument("--execute-isolated-drill", action="store_true")
    actions.add_argument("--prepare-runtime-only", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    directory = Path(args.out_dir).resolve()
    require(not directory.exists(), "A new external output directory is required")
    require(ROOT not in directory.parents, "Evidence must be outside the checkout")
    directory.mkdir(mode=0o700)
    drill = Drill(directory)
    before = source_snapshot()
    try:
        images = drill.build()
        drill.preflight_images(images)
    finally:
        private_file(directory / "preparation-commands.json", drill.commands)
    require(source_snapshot() == before, "Source changed during runtime preparation")
    private_file(directory / "prepared-images.json", {"images": images, "source_snapshot_sha256": hashlib.sha256(json.dumps(before, sort_keys=True).encode()).hexdigest()})
    if args.prepare_runtime_only:
        print("OPS01_RUNTIME_PREFLIGHT=PASS; no lease or database used")
        return
    supervisor = runpy.run_path(str(ROOT / "scripts/engineering/run_interactive_demo.py"))
    with supervisor["Lease"]() as lease:
        ownership = {"purpose": "ops01-infrastructure-drill", "operation_id": drill.token,
                     "pid": os.getpid(), "owner": supervisor["process_identity"](os.getpid()),
                     "evidence": str(directory), "destination": {"database": "test_mira", "host": "127.0.0.1", "port": 55432, "namespace": "disposable"}}
        private_file(directory / "operation.json", ownership)
        lease.state({**ownership, "state": "active", "phase": "OPS-01 disposable drill"})
        try:
            drill.execute(images=images)
            lease.state({"state": "closed", "phase": "OPS-01 owned fixtures/resources closed"})
        except BaseException:
            lease.state({**ownership, "state": "blocked", "phase": "OPS-01 requires receipt/cleanup inspection"})
            raise
    print("OPS01_ISOLATED_DRILL=PASS")


if __name__ == "__main__":
    main()
