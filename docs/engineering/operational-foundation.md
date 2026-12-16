# OPS-01 operational foundation: local verification, no commercial activation

## Boundaries and environments

The primary worktree stays on verified main. Use `mira-development` for one
milestone branch. This foundation does not deploy MIRA or authorize migrations on
an existing/non-test database. ADR-033 is Accepted for the merged local foundation under the ORDERS-01 mandate; this does not approve production activation. Existing fictional operator
HTTP remains loopback-only and exclusively `test_mira`; POS financial contracts
also require exact native test settings. Do not enable it for a staging demo.

| Profile | Purpose | Database / access | Operator |
| --- | --- | --- | --- |
| `development` | Existing local technical development | Explicit local configuration | Default disabled, existing guards still mandatory |
| `test` | Native Django-owned fictional fixtures | Guarded loopback port 55432, SQL `test_mira`, exclusive lease | Isolated test capability only |
| `staging` | Future configuration contract, not a deployed environment | Explicit non-business/non-test destination, verify-full TLS and CA | Always disabled |
| `production` | Future configuration contract, not operational approval | Explicit expected destination, separate role/secrets, verify-full TLS | Always disabled |
| `operational_test` | Private disposable image/health verification | Loopback `test_mira`, random server-side drill identity | Always disabled; cannot pass POS activation guard |

`infra/deployment.example` intentionally fails with placeholders. Inject unique
secrets at runtime using a separately approved secret manager or protected
external environment file; never build arguments, image ENV, tracked files,
terminal transcripts or CI logs. Restrict files to owner 0600 and directories
0700. Docker administrators can inspect environment values: this is a trusted
local boundary, not a secret store. Future production secret file/KMS integration,
rotation and host controls require review. Never reuse dev/test secrets remotely.
Deployment checks require all explicit values; no implicit `mira` destination,
DEBUG, service-file/PGOPTIONS override, permissive host/proxy, insecure DB TLS,
untrusted origin or operator enablement is accepted. Configuration validation
checks the CA file exists; trust chain/expiry/DB hostname need live TLS evidence.

## Packaging and intended network

Backend uses reviewed Gunicorn 27.0.1 (MIT) and the exact existing Python graph.
Frontend uses locked Next standalone output and Node 26.13.0 / pnpm 10.19.0.
Official Python/Node/PostgreSQL and Astral uv base indexes are pinned by digest in
build/drill definitions. Version pins and layer canaries do not replace registry
provenance, SBOM review, container CVE scanning or timely digest refresh.

```
Browser -- HTTPS --> trusted edge -- private HTTP --> Next :3000
                            Next -- loopback --> Django :8000
                            Django -- private verify-full TLS --> PostgreSQL
```

Next and Django share a private network namespace (Compose `network_mode:
service:api`) to preserve the existing loopback API boundary. The future edge must
remove incoming forwarded headers and provide a single `X-Forwarded-Proto:
https`; only explicitly configured exact peer IPs are trusted. There is no trust
in forwarded Host/client IP. Gunicorn's own forwarded-header trust is disabled.
An IP list is meaningful only with network access controls preventing peer
spoofing. Do not trust a whole subnet, wildcard proxy or public direct API.
TLS certificates, ingress limits, header sanitation, network policy, upstream
timeouts and same-origin routing require separately tested infrastructure.

`infra/compose.runtime.yaml` is a topology/resource example: no PostgreSQL volume,
TLS edge or deployment command. Its internal network requires a separately
approved private DB attachment. Only frontend loopback port 13000 is proposed;
backend/DB have no public ports. Do not run it with existing business credentials.
The existing root `compose.yaml` and persistent database remain unchanged.

Application images run UID/GID 10001, read-only roots, no capabilities, bounded
memory/CPU/PIDs and temporary scratch. Native test fixtures do not belong in a
future public image distribution; the current local backend image includes tests
solely for reproducible isolated verification. Review packaging exclusions before
any separately approved registry publication. No startup collects static assets,
creates users, grants permissions or runs migrations. The operator/admin surface
remains non-operational; static admin serving and commercial activation are not
provided. Graceful SIGTERM precedes resource disposal.

## Health and observability contract

- API `/api/v1/health/live/`: request-serving process only, no DB query.
- API `/api/v1/health/ready/`: exact configured DB identity and query availability;
  sanitized `{status: ok|unavailable}`, no-store, 200/503.
- Web `/api/technical/live`: Next process only, no DB.
- Web `/api/technical/health`: bounded 3s loopback-only fetch; no redirects; actual
  readiness status DTO required; 200/503, no-store.

The DB probe has a 1.5s asynchronous operation deadline; driver cancellation and
connection cleanup may extend elapsed time (Psycopg cancellation is separately
bounded). The isolated outage measurement records the observed total, rather
than claiming the operation deadline is a strict end-to-end HTTP guarantee.
Gunicorn's 15s worker timeout is an outer bound. Probe traffic is low-volume,
internal-only; public edge routing/rate limits must explicitly fence health paths.
Liveness may be healthy while DB is unavailable. Readiness is not proof of schema,
external dependencies, backup recency, capacity or business activation. No public
metrics/debug endpoint is introduced.

Deployment JSON logs use server-generated request IDs, finite bounded duration,
HTTP status class, fixed surface/outcome vocabularies and sanitized events only.
Headers/bodies/raw URL/SQL/identities/exception text do not enter this formatter.
Inventory gate duration wraps the unchanged advisory-lock execution, including
client/ORM/server cost; it is not pure database scheduler time. Financial 5xx
means delivery uncertain, never proof of rollback; 404 lookup is explicitly
`absent_not_failure`. Process/network loss before a response may leave no server
completion event: preserve the browser's immutable operation identity and use
authorized lookup/escalation. Logs never confirm a write or replace Audit.
Retention, access controls, quotas and host log rotation need deployment approval;
no unbounded per-user/operation metric labels. OpenTelemetry W3C tracing/exporters
can be evaluated later; none are installed or sent externally.

## Reproducible isolated drill

Run only after local authorization and exclusive native lease availability:

```bash
mise exec -- python -I -B scripts/engineering/verify_ops.py \
  --execute-isolated-drill --out-dir /absolute/new/private/external/drill
```

This command builds local images from a private source snapshot, with fictional
`.env`/private/Git canaries to verify exclusion from every image layer. It creates
two uniquely labelled PostgreSQL 18.6 containers with tmpfs, no host port, no
persistent/bind mounts and independent loopback network namespaces. It never
uses a host DB socket or `.env`. Before dump, restore and native fixture work it
checks container ownership plus `current_database() = test_mira` and an exact
random server-side instance marker. A mismatched/unknown destination is rejected.

The native Django runner/unchanged connection guard alone prepares source schema.
It seeds exact EACH/mass stock, a mixed-tender fictional sale and quarantined
return through existing owner-module commands; source fixtures remain committed
while dumped. Custom logical archive restores only into the verified new target.
Native target verification refuses pending migrations and compares all model
record counts/digests, migration/column hashes, constraints, financial totals,
Inventory movements and Audit attribution. Native teardown flushes its own
fictional fixtures. Only this invocation's labelled containers/tmpfs are removed;
existing containers/volumes survive. Backup and receipts remain external 0600.
On partial failure, preserve receipts; inspect actual resources before any
separately approved continuation. Never remove another lease, volume or database.

The same drill verifies UID, startup/shutdown, database pause/unpause, independent
liveness, readiness failure/recovery and frontend readiness in its private
namespace. Pausing only the uniquely owned DB simulates an outage; no existing
MIRA service is paused. Frozen installs and all required suites/audits are separate
evidence. Local image exports are regenerable and removed after layer inspection;
local images remain for review, no registry push.

## Performance and evidence limits

Reuse POS-03 discovery/quote/settlement/contended Inventory gate/concurrent cashier
results only for unchanged business inputs; record their historical identity.
Fresh health samples record sample size, wall latency, environment and percentiles.
Never infer production throughput, user counts, availability or SLA from this
small fictional workload. Keep the existing lock hierarchy; investigate measured
bottlenecks before any caching/parallelism change. Full backend/browser gates
continue to verify financial idempotency and reconciliation.


## WEB-01 candidate restore extension

The existing isolated drill additionally reconciles explicit Catalog publication
and its immutable revision/Audit, guest owner/session hash lifetime and relationships,
customer-owned order snapshots and operation fingerprints, committed/rejected receipt
counts and actual staff attribution. It reuses the existing disposable tmpfs
PostgreSQL/source/restore ownership and cleanup; it does not touch a host business
volume. No raw guest token is persisted in restore evidence. See
[storefront contracts](storefront.md) for native-only activation and migration limits.
Deployment preflights check storefront disabled markers, closed commerce rewrites
and backend denial alongside the existing operator/security requirements.
