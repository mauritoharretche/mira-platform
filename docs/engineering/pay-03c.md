# PAY-03C — fictional durable notifications and reconciliation

See [ADR-040](../architecture/adr/ADR-040-durable-fictional-provider-reconciliation.md)
(Accepted). ADR-039 remains Accepted and unchanged. This is local/test-only code,
not an enabled provider integration, public ingress or operational payment flow.

## Boundary and configuration

The dedicated POST `/api/v1/payments/provider/notifications` returns404 by default.
Its test-only enable flag requires an explicit `WebhookContext` with frozen
fictional Orders terms and a fictional-prefixed secret. Effective settings and
SQL identity must both target test_mira; host/remote address must be loopback.
No environment flag can enable a network transport. No actual secret is requested
or stored, and all existing operator/guest CSRF and capability controls remain.
Only this HMAC-authenticated route has a CSRF exemption.

The strict local signature manifest uses raw-case data.id, request-ID and ts.
Standard-library HMAC-SHA256/constant-time comparison is used; no SDK is installed.
Seconds/milliseconds have explicit10/13-digit forms and a300-second freshness
window. Exact previously committed signed deliveries may be acknowledged again
after that window without another job. Unknown old deliveries are rejected for
review. The provider's documented long redelivery schedule and real timestamp/
request-ID behavior require a separately authorized POC; compatibility is NOT
VERIFIED. Do not weaken the profile silently or use an access token as its key.

The body event ID/action is not wholly signed. The intake key is derived from
authenticated delivery fields; changing unsigned metadata cannot amplify one
signed request into additional jobs. The first incompatible payload fingerprint
is retained as an exception, with bounded duplicate Audit. Re-signed copies can
produce another GET job but never another economic capture. No causal remote
version is inferred from data.version, timestamp or notification order.

## Durable flow

```mermaid
sequenceDiagram
  participant H as Local HMAC boundary
  participant DB as PostgreSQL test_mira
  participant W as Bounded executor
  participant P as Existing fake Orders adapter
  H->>DB: receipt + job + intake Audit / COMMIT
  H-->>H: ACK only after successful commit
  W->>DB: claim / token / fence / lease / COMMIT
  W->>P: GET fixed resource path without locks
  P-->>W: bounded normalized observation
  W->>DB: immutable fetched journal / COMMIT
  W->>DB: Inventory-first: validate claim, binding and evidence
  W->>DB: existing command + original paid allocation + Orders coverage + Audit / COMMIT
```

The fetched journal is evidence, not a financial balance or completed application.
Business Audit failure leaves the durable fetched result available for retry.
Complete database unavailability cannot preserve an uncommitted response: an
interrupted unjournaled GET is conservatively quarantined after lease recovery,
never treated as proof that no charge occurred. Immutable receipt/fetch/proof
identities remain available; no POST, command/key replacement or refund is sent.

Claims use `select_for_update(skip_locked)` and a fresh UUID token plus monotonic
fence. The lease lasts60 seconds. At most5 claim/GET attempts are made, with
10/30/90/180/300-second backoff and terminal review on exhaustion. Unknown
correlation is bounded too. Duplicate ingress does not reset this budget.
New events during a GET remain separate jobs. Result ordering uses local
generations and durable facts, never provider delivery order. Stale workers can
retain evidence but cannot authorize forward economic application.

Receipt attribution is independent of a guest/session. The executor derives the
existing `PaymentIntegration` from persistent binding and authenticated intake
Audit; the original initiator is preserved separately in business events.
Unknown notifications and unmatched resources remain reviewable without inventing
a payment intent, resource owner or capability grant.

## Application and exceptions

Only a complete coherent GET from the exact fictional adapter can create the
unique capture proof for the existing command/intent. SQL guards bind proof,
claim, observation, exact amount, PaymentEvent/Audit, original paid allocation
and Orders coverage. Partial commit or direct external CAPTURED/COVERED writes
without proof are rejected. Duplicate captures do not duplicate financial Audit,
funding, stock commitment or stock movement.

Canceled, expired, released, unsafe or reassigned allocations keep their positive
economic evidence in a durable exception. Never recreate the reservation, consume
or fabricate stock, reassign another buyer's stock, fulfill or automatically
refund. The original900-second reservation and existing Inventory-first protocol
remain unchanged. The accepted paid commitment contract is reused only on the
original eligible allocation; pickup/no-show/retention policy is not introduced.

Immutable fetched/observed money is checked across every attempt of the binding,
including journals not yet projected by Audit. A late obsolete positive result
from another attempt quarantines existing coverage without erasing captured
money; later reads cannot restore it.

Contradiction review may block a derived coverage projection while preserving
the original captured command and secured amount. Neither a zero/unpaid answer
nor a generic retry clears historical conflicts. R01/R02 remain covered. A paid
financial observation is not a bank settlement, fee reconciliation or delivered
order. External fulfillment remains denied even after fictional COVERED status.
The residual final-local-check/remote-action race and real cancellation/refunds
remain PAY-03E/F gates.

## Execution, verification and rollback

The bounded `reconcile_provider --limit N` command accepts1..20 iterations and
requires explicit fictional context/adapter settings. It is exercised only inside
the authorized native test runner and does not instantiate a new fake remote
peer, scheduler or service. There is no guaranteed eventual progress without an
executor. Production scheduling, real credentials, public webhooks and a new
PostgreSQL environment are outside scope.

Tests use the existing Django-owned runner, its exclusive lease, current_database
guard and fictional fixtures. Cover signature ambiguity/replay, durable ACK and
commit faults, duplicate receivers, competing workers, lease recovery, delayed
GETs, Audit rollback, guest expiry/browser closure, late money and original-stock
protection. Preserve simulator, POS, full backend and native browser assertions.
Native ARM64 engineering must test the exact final candidate tree. Private
reports record observed exits, durations, omissions and reuse scope; this runbook
does not assert unexecuted tests passed.

Additive migrations leave historical migrations and simulator facts intact.
Logical restart tests preserve receipts, jobs, tokens and fetched facts; a real
backup/restore drill is not claimed. Restore procedures must quiesce old executors
and replace expired claims with new tokens before processing restored records.
Do not delete leases, histories or economic identities to force progress.

Rollback disables intake and bounded execution, retains every receipt/fetch/proof
and unresolved operation, and escalates durable exceptions. No database reset,
automatic refund, replacement financial POST, non-test migration or deployment is
authorized. Public delivery still requires reviewed canonical artifacts, exact
manifest approval, three remote checks, separate SHA-bound squash approval and
post-merge verification under ADR-018/038.


## R01/R02: one negative authority and resource-only discovery

`provider_service.lookup` now shares C's journal and protective quarantine; it
keeps its original capability check and observation-only positive contract. A
job-less ProviderFetch/fence0 records the normalized authorized GET before any
fallible business Audit. Such a journal cannot satisfy job-backed capture proof.
Orders commits protective BLOCKED coverage with its own Event/Audit before
Payment observation projection. Historical captured amount, command and original
Inventory commitment remain intact. If Orders Audit itself fails, the query
fails, evidence persists, and external fulfillment remains unconditionally denied;
recovery uses the preserved journal instead of inventing an unaudited success.

Recovery replays retained negative journals before opening a new GET generation
or applying a fetched result. A later valid CAPTURE_OBSERVED cannot obsolete a
post-capture contradiction whose Orders Audit projection failed. The capture
proof's original generation distinguishes an older pending read from a later
contradiction; positive evidence from another attempt is independently negative
authority. Orders quarantine is idempotent and retains captured money and the
original paid allocation. Audit failure still aborts recovery; no new GET is
started when a known pending quarantine cannot be committed. Explicit resolution
of historical contradictions remains outside PAY-03C.

A lost-create notification need not carry external_reference. With no known
resource binding, the fake adapter makes one fixed-path GET in the configured
account, validates its envelope and obtains a bounded reference hint. Resolve one
exact persistent scoped attempt and validate every existing monetary/context rule
against the same response before applying anything. No arbitrary URL, approximate
matching, additional GET per claim, new POST or guest session. Bad/unknown/missing
or ambiguous references remain reviewable; transient GET failure retains the same
bounded retry budget. Replays cannot reset it. A body reference is not authority.

An incompatible resource owner discovered during that GET does not discard a
fully normalized answer for one exact persistent attempt. Retain the sanitized
fetch and a linked DISCOVERY_OWNER_CONFLICT exception, without applying positive
funding or reassigning the resource. The fact commits before exception Audit, so
an Audit outage cannot erase verified paid money. An unverifiable answer retains
only bounded review; no raw response is stored. This does not create a new
reservation, capture, financial POST or remote cancellation authority.

Original B/C regressions are retained. The unknown-resource test now asserts one
safe404 probe followed by terminal review rather than no GET. The Audit recovery
test asserts both distinct persisted GET generations are audited once, including
the formerly lost one. The pending-journal test distinguishes worker and manual
facts rather than assuming only one GET journal exists. These explicit contract
updates do not weaken owner, money, concurrency, Audit or unsafe-write assertions.

Migration0006 is additive; do not reverse its nullability over retained manual
journals. Disable intake/execution and preserve records for review, without reset,
automatic refund, destructive backfill or production migration.
