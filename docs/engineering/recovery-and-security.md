# Recovery, security and future release gates

This is an operational design/runbook for a test-only platform. No deployment,
production access, migration, real hardware or provider account is authorized.
See ADR-033 and [OPS-01 verification](operational-foundation.md).

## Backup strategy and objectives

Initial proposed RPO 15 minutes / RTO 4 hours are design targets, not achieved
production guarantees. A logical custom `pg_dump` is portable and useful for a
bounded independently reconciled restore, but has no WAL/PITR capability. A future
15-minute recovery-point objective needs monitored backup/WAL shipping lag,
verified base backups, uninterrupted WAL chains/timeline handling, retention and
successful restore exercises. An archive command success must mean durable
independent storage; monitor gaps, failures and storage exhaustion.

Before deployment, approve encrypted off-site copies, separate backup-role access,
TLS transport, storage/key separation, least-privilege restore roles, immutable
retention and deletion policy. Proposed initial planning envelope: daily base
backup, continuous WAL, 14 days recoverable history and monthly restore exercises;
size/retention/legal requirements and provider mechanisms require human review.
Do not implement schedules or claim coverage until operated and measured.
Keep independent access to recovery keys/runbooks if the main host is lost.

Recovery duration must include acquisition, instance provisioning, archive/WAL
retrieval, restore, schema/FK/domain/Audit validation and authorized traffic return.
The local logical drill measures only its stated phases and fictional dataset.
Never restore over an existing/unknown database. Preserve a suspected corrupt
source, transaction evidence and original operation IDs; escalate before any write.

## Future deployment/migration checklist

1. Separate written deployment, activation and migration approval; identify exact
   application commit, image digest/provenance/SBOM, schema and allowed environment.
2. Verify CI exact revision, all three remote jobs and local macOS ARM64 verification under ADR-038; scan dependencies and container OS;
   validate no private artifacts, default-disabled business surface, non-root UID,
   resource limits and signal behavior. A build success is not a security scan.
3. Validate runtime secrets without printing values; separate roles/DB destinations,
   hosts/origins, TLS cert trust/expiry, exact edge trust, network policy and logs.
4. Prove recoverable backup/WAL chain and recent independent restore; identify owner,
   communication channel and abort criteria. Do not infer from dump exit code alone.
5. Review every schema migration for locks/duration/backfill/compatibility. Use a
   separately approved migrator identity/window; application startup never migrates.
   This milestone permits only native test-runner migrations on disposable test DB.
6. Smoke liveness/readiness/configuration/schema and security boundaries; business
   smoke requires separate activation and controlled fictional staging fixtures.
7. Observe error/latency/DB/lock indicators and resource pressure against baseline.
   If unsafe, stop traffic/disable activation; preserve uncertain IDs and receipts.
8. Prior binaries may be incompatible with a forward schema/data change. Prefer a
   reviewed forward fix. Never automate destructive downgrade/restore or erase Audit.
9. Verify post-change schema/domain reconciliation, backup health, staff access and
   incident closure. A Git squash/integration is not a deployment authorization.

## Incident procedures

| Symptom | Safe first actions | Stop/escalation boundary |
| --- | --- | --- |
| Application unavailable | Check process liveness, exact artifact/config, owned supervisor/container state; compare error/latency signals | No blind restarts of unknown services; preserve pending operation IDs |
| PostgreSQL unavailable | Separate liveness from readiness; inspect known host/network/TLS/resource/storage health using authorized access | No reset/drop, volume recreation, fail-open writes or dev DB substitution |
| Suspected corruption | Stop affected write admission through authorized control; preserve source/evidence, consult qualified DB operator | Restore only to separately verified empty destination, never overwrite suspect original |
| Unexpected shutdown | Identify last acknowledged and uncertain operations; inspect durable lookup/Audit and ledger consistency | Absence from lookup is not proof of failure; no automatic financial replay |
| Backup failure | Alert owner, preserve last valid chain, investigate lag/gaps/space/permission/key access | No deletion of last known good copy or false RPO claim |
| Restore verification | Validate exact destination/source provenance, schema/migrations/FK, counts and financial/stock/Audit digests | Do not return traffic until independently authorized validation passes |
| Secret exposure | Contain access, preserve sanitized incident evidence, rotate affected secrets under approved plan, invalidate compromised sessions | Never paste secret into ticket/log; Django fallback key cannot justify retaining compromised key |
| Dependency vulnerability | Verify advisory/provenance/affected graph, use scoped compatible locked remediation and actual regression gates | No advisory suppression, threshold increase or unreviewed global override |
| Elevated errors | Correlate generated request IDs/status classes with exact artifact/time window; check DB availability | Logs are not financial truth; do not disclose raw payloads or debug pages |
| Slow settlement | Inspect unchanged Inventory gate call timing, DB blockers, workload and resources through authorized diagnostics | No lock-protocol change, cache or retry introduced during incident |
| Unresolved financial operation | Preserve immutable UUID, actor/session context privately; use authorized lookup/reconcile and accountable escalation | No clearing browser storage, new UUID, duplicate POST or editing immutable ledger |
| Peripheral uncertainty | Preserve job/receipt identity, distinguish simulated/submitted/observed/physical outcomes, explicit authorized resolution | Reprinting has no financial effect; never resettle to print again |

## Threat model and evidence classification

Reference OWASP ASVS 5.0 (applicable authentication/session, authorization, request
validation, configuration, cryptography, data protection, logging/error handling
and operational controls). This is not ASVS certification or a penetration test.

| Trust boundary / threat | Implemented or preserved control | Evidence needed |
| --- | --- | --- |
| Untrusted browser / forged capability | Server reauthorization, deny-default grants, exact decimals, optimistic revisions | Existing Django HTTP/security/native E2E plus frontend regressions |
| CSRF / session theft / account change | Existing CSRF/session lifetime and actor-bound uncertain identity; secure future cookies/HTTPS | Native security tests; actual external TLS/session acceptance NOT VERIFIED |
| Host / forwarded-header spoof | Exact hosts/HTTPS origin; single proto from exact peer; no forwarded Host; server trust disabled | Negative configuration/proxy/Host tests; physical edge/network NOT VERIFIED |
| Unintended DB / commerce activation | Explicit expected DB/TLS; deployed operator disabled; existing test_mira/financial guards unchanged | Pure rejection tests, native identity SQL, disabled HTTP check; future certificate chain NOT VERIFIED |
| Secret leakage in builds/logs | Closed contexts, layer canaries, bounded field-only formatter, runtime injection | Actual layer/formatting tests; host/container-admin compromise out of this control |
| Operational endpoint disclosure/DoS | Small fixed status bodies, bounded probes, no metrics/debug, private topology | Outage/recovery tests; edge rate limits/Internet threat testing NOT VERIFIED |
| Corrupt or malicious backup | Owned fictional source only, guarded separate restore, schema/record/domain/Audit checks, 0600 | Actual local drill; real encryption/off-site/PITR/retention NOT VERIFIED |
| Supply-chain compromise | Immutable base refs, pinned lock graph, reviewed Gunicorn license/upstream, both audits | Actual frozen builds; OS CVE/SBOM/signature policy NOT VERIFIED |
| Financial duplicate / uncertain delivery | Immutable IDs, actor authorization, lookup not failure proof, exact ledger/Audit, unchanged gate | Full backend/concurrency/native browser tests; no real payments/device acceptance |

Record actual PASS/FAIL/SKIP/NOT VERIFIED per invocation in external evidence.
No debug traceback, body, token, private email or real business record belongs in
public logs/PRs. Audit retention is a business/legal decision distinct from
technical-log retention; do not delete Audit during rotation or incident recovery.

## Staff access and go-live decisions pending

Name accountable owners for onboarding, least-privilege role approval, separation
of cash supervision, periodic access review and immediate offboarding/session
revocation. Design MFA, lost-factor recovery and time-limited audited emergency
access before real operator activation; no provider or new capability grant is
implemented here. Emergency access must not bypass financial/Audit integrity.
Separately validate staging infrastructure, tested backups/restore, security review,
physical stock and returned-stock inspection/release, real hardware POC, fiscal
and metrological requirements. Original private requirement documents are not
published; unavailable references are recorded privately and remain open inputs.
