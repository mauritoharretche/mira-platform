# ADR-033: fail-closed operational foundations and fictional restore verification

- Status: Accepted
- Date: 2026-12-02
- Human owner: Mauro Harretche
- Scope: OPS-01 local implementation; no operational activation or deployment

Accepted under the maintainer's explicit ORDERS-01 mandate after comparison with
merged OPS-01 (PR #35, tree `22a16e6af73341326126653ca2ddee8e738d472c`)
and post-merge run `46994435253`, attempt 1, with all four required jobs successful.
Acceptance covers the existing local foundation only. It does not activate
production or establish compliance with production recovery objectives.

## Context and alternatives

MIRA is a modular monolith with an isolated fictional operator. Packaging is not
permission to operate commercial transactions. Existing local PostgreSQL and
historical private evidence must survive this increment unchanged. Considered:
provider-specific orchestration (deferred), development servers in containers
(rejected), and small portable WSGI/Next images with explicit runtime contracts
(selected for local evaluation). No Redis, Celery, Kubernetes or external collector.

## Decision

Use existing locked Python/Node runtimes, Gunicorn 27.0.1 (MIT, upstream PyPI
release, necessary WSGI host) and Next standalone output. Pin reviewed official
Python/Node/PostgreSQL and Astral uv image indexes by digest. Build with closed
source contexts and frozen dependency graphs; run application UID/GID 10001,
read-only root, bounded resources, temporary scratch storage and SIGTERM grace.
There is no startup migration. No image is published by local verification.

Development and native `config.settings.test` retain their existing boundaries.
Staging/production validate explicit environment identity, non-placeholder secrets,
exact hosts, HTTPS origin, exact trusted proxy peers, explicit DB identity and
verify-full DB TLS/CA, HSTS and safe log level before startup. No wildcard host or
network trust. Gunicorn does not trust forwarded headers; Django consumes only a
single `https` protocol value from a configured exact peer, ignores forwarded
host/client identity and validates Host separately. HTTPS edge configuration and
network authentication of proxy peers remain independently reviewed work.

Deployment operator HTTP is always disabled. The deployment frontend is built
without operator rewrites. Next and Django share a private network namespace so
Next's existing loopback-only API origin restriction is preserved. PostgreSQL is
private; the Compose example provisions no DB or TLS edge and is not executable
deployment approval. Remote commercial use requires a separate design/activation.

Liveness means process request handling, never database health. Readiness probes
the configured database independently, checking actual database identity, using
bounded asynchronous connection/query cancellation and sanitized status only.
The frontend uses a bounded loopback-only readiness fetch, rejects redirects and
requires the actual readiness DTO. Neither endpoint proves schema compatibility,
backup currency, dependencies not implemented, capacity or commercial readiness.

Generated request IDs and bounded structured events describe duration, status
class, database availability, Inventory gate call duration, delivery uncertainty
and operation lookup outcomes. No payloads, raw paths/SQL, actor IDs, exception
messages or untrusted correlation headers enter these logs. A 404 operation lookup
is expressly not command-failure evidence. Audit remains owner-module transaction
history, never replaced by telemetry. Gate timing wraps the unchanged SQL call;
no lock protocol or financial behavior changes. OpenTelemetry can consume these
signals later; no exporter/service is selected or enabled.

A new labelled PostgreSQL pair uses tmpfs and private loopback namespaces, with
no host DB port, existing container/volume or business data. The exact native
Django test runner and existing connection guard prepare source `test_mira`.
`current_database()` plus a random server-side drill identity are checked before
native work and each dump/restore. Restore into the separately verified new
instance only; run native reconciliation without pending migrations. Source
fixtures remain committed during backup, and native teardown removes fictional
fixtures. Schema/migration hashes, record counts/digests, FK validity, exact
financial totals, stock ledger and Audit attribution are compared. Backup and
runtime artifacts are owner-only. Remove only labelled resources owned by this
invocation. Never reset an existing database or delete a shared volume.

`operational_test` is a deliberately disabled-operator health/package profile,
restricted to explicit loopback `test_mira` plus the drill's server identity. It
cannot pass POS financial guards requiring exact `config.settings.test`; it is
not a staging substitute. Its HTTP service stays inside the disposable namespace.

## Recovery objectives and consequences

RPO 15 minutes and RTO 4 hours are proposed design targets. A local logical restore
only measures its observed workload. PITR requires verified base backups and a
continuous gap-free WAL archive, off-site encrypted storage, separately controlled
keys, retention, monitoring and repeated restore exercises. Logical dumps cannot
be replayed with WAL. No provider, external account, encryption KMS, remote backup
schedule, production recovery SLA or staff identity provider is authorized here.

TLS termination/DB certificates, host hardening, staff MFA, access lifecycle,
backup confidentiality/retention, incident duty coverage, physical inventory,
returned-stock release policy, hardware POC and fiscal/metrological validation
remain launch gates. Container digest pinning does not prove absence of CVEs.
No ASVS certification, penetration-test completion or production readiness claim.

## Verification and rollback

See the OPS-01 plan and operational runbooks. Exercise fail-closed settings,
proxy/Host boundaries, log canaries, image/context provenance, non-root startup,
health outage/recovery, native fictional restore/reconciliation, existing full
backend/frontend/engineering/E2E gates and both dependency audits. Record actual
results externally. Disabling image consumption is safe rollback here; future
application rollback must account for schema/data compatibility and preserve all
immutable operation identities. Publication requires a separately approved
canonical manifest; merge, deployment and non-test migrations remain separate.

## Official references

- [Django 6.1 deployment checklist](https://docs.djangoproject.com/en/6.1/howto/deployment/checklist/).
- Next 16.4.5 bundled `output` and deployment guides; [self-hosting](https://nextjs.org/docs/app/guides/self-hosting).
- [PostgreSQL 18 backup](https://www.postgresql.org/docs/18/backup.html) and [PITR](https://www.postgresql.org/docs/18/continuous-archiving.html).
- [Docker reproducible builds](https://docs.docker.com/build/building/reproducible-builds/).
- [Gunicorn releases](https://gunicorn.org/news/), upstream PyPI metadata and license.
- [OWASP ASVS 5.0](https://asvs.owasp.org/).

## Explicit orphaned-drill lease recovery

Normal acquisition never recovers an incomplete lease. An explicit, private
request binds the existing inode/device/UID/content SHA, original retained
artifact digests and the maintainer's actual recovery decision. Recovery opens
that same regular owner0600 single-link file without creation/replacement, and
holds the same nonblocking exclusive flock used by demo/native acquisition.
Revalidate identity, exact purpose, expected test_mira/disposable destination,
process/resource/child absence and evidence integrity under the lock. Reject
active/reused/ambiguous owners, conflicting locks and unknown scope; age is not
proof. No process is signalled, container removed or SQL connection opened by
recovery. The existing demo recovery path remains unchanged.

The narrowly scoped legacy OPS-01 record lacks process birth and original exit
status. These remain unknown. Recovery may use independently rechecked evidence
of the exact archived reviewed controller, its finite Docker-only command scope,
all three closed resource IDs, original source integrity and current PID/child/
label-resource absence. This is positive bounded-scope evidence in addition to
PID absence; arbitrary legacy records, changed code/journals or missing evidence
are refused. No process ownership timestamp, native cleanup success or original
runner cause is fabricated. Future drills record purpose, nonce, process identity,
destination and artifact location at startup for stronger attribution.

Before any transition, preserve the exact original bytes and verification/
authorization artifacts with exclusive owner0600 creation and fsync. A closed
record carries a receipt reference; acquisition additionally requires its matching
owner-only receipt, original digest, full new-record SHA and same inode/device/UID.
Write/fsync the prepared closed record without truncating to zero; commit by
atomic rename of a prewritten/fsynced receipt in the private evidence directory.
A partial state write or interruption before receipt commit cannot enable
acquisition. The receipt-rename is the linearization point: loss of the response
after that point requires read-back, not a retry. Directory fsync makes the
committed entry durable on the local filesystem; underlying storage failure is
an escalation condition, never a force-unlock. No lease/evidence deletion or
replacement lease is used. Failed runs remain failed after recovery.

## Public COPY and pre-lease runtime self-tests

Public code COPY operations explicitly keep root ownership and readable0644 files,
traversable0755 directories and executable dependencies. Symbolic scoped COPY
permissions preserve required executable bits; explicit new helper directories
are created0755 before0644 file COPY. This does not chmod host files, the whole
image, private build contexts, runtime secrets or recovery evidence. Restrictive
0600 source origins are intentional regression inputs and remain0600 on the host.

Actual newly built backend/frontend images run self-tests with their configured
UID/GID10001, no user override, network none, no existing mounts, read-only source
and owned tmpfs scratch. The runner executes --runtime-preflight, imports its
required modules with socket/SQL connection attempts forbidden, verifies disabled
operator HTTP, exact locked versions and executable/traversal/read/write contracts.
The frontend entrypoint validates its environment and standalone artifacts without
starting a server. Layer canaries remain required. Build and self-tests occur
before normal lease acquisition; a failed preflight cannot acquire/recover a lease
or execute database work. Recovery itself remains a separate explicit action.

The existing recovery mechanism's evidence adapter now accepts the specific richer
operation record from the permission-failed drill. It binds recorded PID/UID/
process birth, nonce, isolated destination, original candidate/controller bytes,
complete cleanup and early-exit handoff evidence, then reuses the same live
process/resource absence checks and atomic core. This is not a second unlock path.
