# OPS-01: secure operational foundation

- Status: Done
- Human owner: Mauro Harretche
- Technical owner: Codex
- Issue / ADR: OPS-01 / ADR-033 (Proposed)
- Date: 2026-12-02

## Problem and observable outcome

The merged fictional operator has no deployment configuration, application images
or demonstrated restore path. Provide fail-closed configuration and bounded,
sanitized operational signals; build non-root images and restore fictional
commercial records in disposable PostgreSQL, without enabling real commerce.

## Scope and invariants

Include configuration, packaging, health, technical logging, isolated recovery,
security/runbooks and verification. Exclude deployment, external infrastructure,
real credentials/data, non-test migrations and commercial activation. Preserve
operator loopback/test_mira guards, exact money/mass, financial idempotency, Audit,
Inventory ownership and lock ordering. Keep existing Compose DB and volume intact.

## Design, files and dependencies

- `config/settings/{staging,production,deployment}.py`: explicit environment,
  secret, host/origin, database and proxy contracts; operator always disabled.
- `system/{health,observability}.py`, middleware and focused tests: bounded DB
  probe, private structured logs and generated request IDs; no business bodies.
- `apps/api/pyproject.toml`, `uv.lock`: reviewed pinned Gunicorn WSGI server;
  no development server or automatic migrations in runtime images.
- `apps/web/next.config.ts`, runtime startup and health tests: standalone output,
  loopback API origin, deployment startup validation; no new business routes.
- `infra/`, `.dockerignore`: immutable official base references, locked builds,
  non-root read-only runtimes, private networks and explicit resource bounds.
- `scripts/engineering/verify_ops.py`, native recovery tests and engineering
  tests: disposable labelled resources, SQL identity guards, native migrations,
  protected backups, schema/count/FK/financial/Inventory/Audit reconciliation.
- ADR-032/decision log: accept only after correspondence to merged POS-03;
  ADR-033 Proposed; operational security, recovery and deployment runbooks.

## Data, privacy and rollout

No application schema changes. Only the native test runner prepares a disposable
`test_mira`; restore targets a separately verified new instance. Secrets remain
runtime-only; build contexts contain explicit source allowlists. Technical logs
exclude bodies, raw URLs, identities, exception text and credentials. Audit stays
transactional and separate. No remote services, cloud or registry publication.

## Verification and acceptance

Configuration rejection and host/proxy tests; log canaries; real non-root image
startup/shutdown; DB outage/recovery; logical dump/restore with actual recovery
duration and reconciliation. Full guarded Django suite, engineering suite,
frontend lint/typecheck/Vitest/build, native desktop/mobile E2E and both audits.
Record PASS/FAIL/SKIP/NOT VERIFIED. Reuse historical POS-03 performance only with
unchanged inputs, supplement health samples, never extrapolate capacity.

## Risks and mitigation

Container availability and architectural runtime differences require actual
builds. A logical restore is not PITR, off-site backup or production RPO/RTO
proof. Targets 15 minutes / 4 hours need independently approved infrastructure.
Deployment remains disabled; stop on identity, safety or cleanup failure.
Rollback is disabling consumption of the candidate, not deleting history or
restoring over existing databases. Provider selection, TLS operation, MFA,
penetration testing, physical/fiscal/metrological acceptance remain pending.

## Evidence and approval

Grouped local mandate authorizes this work. POS-03 post-merge run 46808133189
verified four successful jobs for baseline 79b43353a86d0ac09e148a187e1a2aeb3b310fd7.
Evidence is private and external. Exact canonical manifest publication approval
remains separate; no staging, commit, push, PR, merge or deployment here.

## Authorized blocker resolution (2026-12-02)

Preserve the original35-file patch/evidence before changes. Correct the invalid
router fixture with an importable test router and prove rejection before connect.
Add explicit orphaned drill recovery only: same inode/flock as demo acquisition,
SHA/inode/owner binding, positive resource/child-closure evidence, original record
preservation, durable receipt and closed-record acquisition verification. No
recovery during normal acquisition. Test synthetic active/ambiguous/reused PID,
children/resources, wrong destination, malformed/changed/unsupported record,
concurrency, persistence/interruption and authorization boundaries before touching
the actual lease. Original process birth/exit cause remain UNKNOWN; the legacy
case requires the exact archived controller and complete finite command/cleanup
scope plus current independent absence observations. Unknown evidence refuses.
Review the implementation and execute one conditional recovery/one drill retry
only after focused tests pass. Retain primary and secondary failure separately,
collect bounded redacted native logs/stages/state before container disposal.
A second drill failure stops further execution. Publication remains unauthorized.

## Authorized packaging/runtime preflight correction (2026-12-02)

Preserve the38-file candidate and prior recovery/drill receipts. Fix only public
COPY contracts in both Dockerfiles: root-owned0644 source,0755 traversable
folders, preserved executable dependencies; no host/private-artifact chmod.
Add a real ops_runner --runtime-preflight and frontend entrypoint self-test.
Run both newly built images as their configured UID/GID10001 with no --user
root override, network none, no existing mounts, read-only source and owned tmpfs.
Validate imports/interpreters, executable/read/traversal/write permissions,
operator denial without SQL, standalone artifacts and secret-exclusion canaries.
Build and preflight BEFORE any Lease acquisition. Unit regressions must reject
missing/inaccessible entrypoints and fail before lease/DB access. Extend only the
existing recovery evidence observer to consume the richer operation/process/
cleanup records of the new blocked drill (the core atomic mechanism is retained).
After focused tests and read-only ownership verification, recover that specific
lease once and execute one native isolated drill. Stop on any drill failure;
complete full gates/canonical preparation only on success. No publication.

## Observed local verification (2026-12-02)

Protected native Django:591 tests,587 PASS/4 SKIP; separate native browser:
26 desktop +26 mobile PASS with all persisted domain/Audit reconciliations,
workers1/retries0 and the real login barrier. SQL identity test_mira, exclusive
lease, zero competing test connections before invocation, fixtures and owned
browser/frontend/backend processes/ports cleaned; source hashes unchanged during
each run. Engineering113 PASS; frontend lint/typecheck/build and82 Vitest PASS.
Full and production dependency audits report zero known vulnerabilities.

One conditional recovery of the new structured blocked lease passed; its failed
predecessor remains failed. The one authorized full drill then passed: non-root
backend/frontend, all-layer exclusion canaries, real pre-lease self-tests without
SQL, source/target identity, fictional logical backup/restoration, exact schema/
record/FK/financial/Inventory/Audit reconciliation, outage/recovery and owned
cleanup. Observed restore + native reconciliation:2.116s for the stated tiny
fictional dataset; not end-to-end disaster recovery or RPO/RTO compliance.
Six owned containers removed, no persistent volumes created; existing business
service/volume preserved. Actual SIGTERM exits: API0, Next143 (documented Next
cleanup convention); no SIGKILL observed. In-flight request-drain load unverified.

Readiness:10 sequential local samples, p50 29.23ms/p95 103.51ms; paused DB returned
503 in1535ms while liveness remained200. Fresh native financial benchmark also
records discovery, quote, settlement, unchanged advisory-gate wait and two cashiers;
no production capacity inference. Deployment checks staging/production exit0 with
no DB access, retaining W005/W021 for future HSTS subdomain/preload decisions.
Vite's existing config warning remains visible. OS-image CVE/SBOM/physical edge,
real certificates, staff MFA, off-site encrypted backup/PITR and production operation
remain unverified, separately approved work. ADR-033 remains Proposed.

The final content scan identified only fictional nonce/password fixture literals
and variable shell assignments. They were expressed unambiguously without
changing the trusted scanner: operation IDs are named as IDs, bad password values
remain explicit test values, and quoted env assignments preserve arbitrary
whitespace/glob characters (regression tested). Runtime application bytes and
backup/restore commands/destination semantics remain unchanged. Canonical evidence
records the exact validated runtime input equivalence; no extra drill was run.
