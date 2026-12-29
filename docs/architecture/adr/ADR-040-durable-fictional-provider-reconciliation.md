# ADR-040: Durable fictional provider intake and reconciliation

- Status: Accepted
- Date: 2026-12-28
- Accepted by: Mauro Harretche on 2026-12-29, through the explicit PAY-03C final ADR acceptance decision.
- Human owner: Mauro Harretche
- Scope: PAY-03C local contracts, fictional notifications and fake GET only

## Context and authorization

PAY-03B and its R01/R02 corrections are integrated; ADR-039 is Accepted.
The maintainer explicitly authorized local C implementation, additive test-only
migrations and fictional tests. After favorable final independent review, Mauro
Harretche accepted this ADR, R01/R02 and their recovery edge-case corrections.
Acceptance covers durable fictional authenticated intake, persistence before ACK,
deduplication, PostgreSQL jobs/leases/fencing, fake GET recovery, local atomic
reconciliation, immutable evidence, contradiction quarantine, Audit recovery and
original-reservation protection. It does not authorize operational activation,
public exposure, publication, deployment, real financial operations, non-test
migrations or PAY-03D/E/F.
ADR-038 and all existing delivery/isolation gates remain unchanged.

## Decision

Retain the existing Payments intent, command, operation receipts, immutable Event
and Audit; reuse the frozen binding, attempt, resources, observations and scoped
Identity integration. No parallel balance, financial ledger, cash operation,
queue service, SDK or persistent scheduler is introduced.

Add four bounded PostgreSQL records: immutable ProviderReceipt, mutable fenced
ProviderJob, immutable normalized ProviderFetch journal and immutable
ProviderApplication proof/exception. Audit owns separate intake attribution when
an intent is not yet correlatable. Economic amounts remain in existing intent,
command and Orders coverage; application rows are proofs, not monetary totals.

### Intake and authenticity

The versioned notification endpoint is default-off and additionally requires
loopback, exact native test settings and effective test_mira identity. Only an
explicit fictional context/secret is accepted. This endpoint alone has a CSRF
exemption because its authority is the dedicated HMAC check; guest/operator CSRF
and session authorization remain intact. No public ingress or tunnel is enabled.

Use standard HMAC-SHA256 and constant-time comparison. The profile requires
unambiguous x-signature/x-request-id and data.id/type parameters, bounded JSON,
matching query/body resource and configured provider/mode/application/receiver.
The manifest preserves the exact resource case and request-ID bytes following
the reviewed current official SDK; there is no silent lowercase normalization.
The strict local profile accepts only v1 and explicit10-digit seconds or13-digit
milliseconds. These local bounds are not a claim that all real deliveries match.

New unknown receipts require an absolute clock drift within300 seconds. An
already committed exact scoped event/fingerprint may be ACKed outside that
window after HMAC verification, without rescheduling or changing economic state.
Unknown old deliveries are rejected for reviewed recovery. Official documentation
describes retries after15 minutes and longer; whether real retries refresh their
signature timestamp is NOT VERIFIED. This policy must be validated before any
external activation, not silently relaxed to accommodate an account.

Use a digest of the authenticated resource/request-ID/timestamp manifest as the
delivery identity, scoped by provider/mode/application/receiver. A body event ID
is not signed and cannot create additional jobs from one replay. Never use only
resource/topic or invent causal ordering from data.version, timestamps or event
IDs. An identical payload fingerprint is a duplicate; incompatible content under
the same signed identity preserves its first conflicting fingerprint and enters
review, without unbounded conflict rows. Re-signed deliveries may repeat the same
logical event and receive separate read work; economic application deduplicates
independently by persistent intent/attempt. Real delivery identity/re-signing
semantics remain NOT VERIFIED and must be validated before external activation.

The signature authenticates a change signal, not every body field. In particular
notification action/amount/reference are not financial authority. Persist minimal
IDs, scoped metadata and bounded fingerprints, never complete payloads, secrets,
signatures, contact fields or raw provider replies. Unknown authenticated types
remain in durable review. Identifiers cannot select a host or arbitrary URL.
WSGI cannot recover headers already discarded by an upstream server; duplicate
values visible to ASGI or comma-joined WSGI inputs are rejected. No real proxy or
public-server compatibility has been verified.

Receipt, work and intake Audit commit together in a durable transaction. The
caller cannot place ACK inside an outer transaction; HTTP acknowledgement follows
successful commit and does not wait for GET. Persistence/Audit/commit failure
never produces a successful ACK. Exact lost-ACK replays create no duplicate work.
Intake uses a separate scoped two-key advisory namespace, not Inventory's gate.

### Executor and durable evidence

An internal bounded command claims at most the requested number of jobs; tests
must configure its fake context/adapter explicitly. It commits a random lease
token and monotonic fence before GET. Expired claims are recoverable; retries
are GET-only, with at most5 attempts and backoff10/30/90/180/300 seconds followed
by explicit review. No scheduler/liveness guarantee is made without an executor.

Correlation uses frozen scope, known resources or reference hints verified by
the existing adapter. Uncorrelated receipts remain pending/review, never guessed.
No guest/session is borrowed. Persist normalized GET results before applying
business projections, so a business Audit rollback leaves the retrieved evidence
available. The journal itself is immutable attributed evidence; transactional
PaymentEvent/Audit is required when projecting it, not before persisting the GET.
The financial/receipt Audit gates are not weakened. An unjournaled interrupted GET is quarantined conservatively; a later
zero read does not prove its history empty. A total persistence outage cannot
magically preserve an uncommitted response: retain the command/job identity,
block unsafe successors and escalate instead of claiming exactly-once delivery.

Business application locks Inventory first, then the Orders subject, Payments
and job rows. No transaction/Inventory lock spans I/O. Lease/token/generation
checks fence forward financial application; obsolete results remain append-only
economic evidence and cannot authorize a new capture. Replay old persisted
generations before newer observations; never erase positive/conflicting history.

### Economic application and exceptions

Only a fully normalized, consistent complete GET capture can advance the existing
external command to CAPTURED. A unique proof ties that command/intent, fetched
evidence, current claim, PaymentEvent/Audit, Orders coverage and Inventory's
original paid-allocation commitment. Immediate and deferred SQL guards prevent
partial commits or direct unproven funding. Existing simulator behavior remains.

Orders alone updates its coverage through a narrow integration contract.
Inventory alone seals the original still-valid reservation through its accepted
paid contract. No new reservation, stock creation, consumption, commercial state
transition, banking settlement, fee total or financial POST is produced.
Evidence checks span all attempts, including unprojected GET journals. A late
obsolete positive result from another attempt can quarantine existing coverage
while retaining its captured command, original commitment and secured amount.
Funding quarantine retains secured-money history and cannot be cleared by a
later unpaid read. There is no generic historical-conflict resolution authority.

Canceled, expired, released, invalidated or reassigned allocations receive durable
exceptions without reactivation, stock theft, delivery or automatic refund. The
original900-second deadline is not changed. The previously accepted local paid
commitment is reused; pickup/no-show/retention operating policy remains a separate
decision before activation. External fulfillment remains blocked even when the
fictional funding projection is COVERED. PAY-03E owns explicit resolution.

R01's immutable economic history and resource ownership, and R02's revalidation
before dispatch, remain enforced. The final-local-check/remote-action cancellation
race is not solved by C and is not permission for real external cancellation.

## Alternatives, validation and rollback

ACK-before-commit, webhook-money authority, guest impersonation, stock writes by
Payments, financial POST retry, an in-memory queue or a second ledger are rejected.
The extra GET journal intentionally separates durable observation from business
application/Audit failure, without becoming another balance.

Use deterministic test_mira transactions and forced concurrency for receipts,
claims, stale workers, out-of-order responses, cancellation/expiry races,
Audit/commit faults, restart and immutable original IDs. Preserve all B, simulator,
POS, backend, native browser and exact-tree ARM64 engineering gates. Private
evidence distinguishes new executions from justified input-identical reuse.
No new E2E suite was executed for the recovery edge-case remediation or this
documentary acceptance; verified functional evidence is reused only where its
relevant source inputs remain identical.

Rollback disables intake/execution while preserving receipts, jobs, fetches,
economic identities, proofs and unresolved leases. Never reset a database, delete
economic history, create replacement charges or refund automatically. Logical
restore requires quiescent executors, preserved identifiers and lease recovery
with fresh tokens; real backup/restore and provider behavior remain separately
authorized verification. Additive migrations do not relabel historical simulator
orders. Publication, SHA-bound merge and operational activation remain separate.

## Sources and unverified boundaries

- [Checkout Pro Orders notifications](https://www.mercadopago.com.ar/developers/en/docs/checkout-pro-orders/notifications).
- [Official SDK processing guidance](https://github.com/mercadopago/sdk-nodejs/blob/master/docs/webhooks.md).
- [Official Python signature implementation](https://github.com/mercadopago/sdk-python/blob/60f79c7976179351c6ca09845ebf650adff733b9/mercadopago/webhook/validator.py).
- [Checkout Pro Orders resource lookup](https://www.mercadopago.com.ar/developers/en/reference/online-payments/checkout-pro/get-order/get).

Documentation/source inspection is read-only, not real account testing. Real
keys, account/method availability, resend normalization/identity guarantees,
terminal-state behavior, sandbox connectivity and legal/operational readiness
are NOT VERIFIED. No private foundational document is copied into this ADR.


## Independent-review remediation R01/R02 (local, Accepted)

All authorized GET paths now share immutable journaling and Orders-owned negative
quarantine. The historical lookup facade retains its existing capability check,
frozen integration attribution and observation-only positive semantics. A manual
read journal has no job and fence0; an additive constraint distinguishes it from
job-backed authority. It cannot satisfy the existing capture-proof SQL joins and
cannot create positive funding. No synthetic signed webhook receipt is created.

The journal commits before fallible business projection. Negative quarantine has
its own Inventory-first Orders/Event/Audit transaction before Payment Audit
projection; a Payment Audit rollback cannot roll that protection back. If Orders
Audit is also unavailable, the lookup fails, the journal remains durable and the
existing unconditional external-fulfillment guard still denies use. Recovery does
not pretend an unaudited projection committed, erase the captured command/secured
amount/original commitment, or automatically clear a quarantine.

For an authenticated resource ID without a stored resource binding, one bounded
configured-account fake GET probes its reference. The transient response is not
stored whole or treated as money authority. Resolve exactly one persistent scoped
attempt, then run the complete existing normalizer against its frozen terms and
amount before journaling/application. Unsigned body hints cannot choose an owner.
No match by amount, timestamp or approximate actor; unknown/ambiguous/incompatible
results remain durable review. Discovery consumes one GET of the existing claim
budget, not an extra GET followed by a financial POST. Late verified evidence is
retained but cannot evade fencing. Real provider behavior remains NOT VERIFIED.

Additive migration0006 allows job-less read journals and validates their shape.
Existing migrations remain byte-identical. Do not reverse nullability across
retained manual journals or destroy history to force rollback; disable execution
and preserve the additive schema for reviewed recovery. ADR-039 is unchanged;
acceptance remains limited to local fictional PAY-03C, not external activation.

### Durable recovery edge cases

Reprocess historical negative journals before a new generation or application.
The original capture proof generation separates earlier pending evidence from
later contradictory evidence. A newer successful read cannot resolve an older
post-capture contradiction awaiting Orders Audit, or positive evidence from
another attempt. Protective Orders projection remains independently transactional
and idempotent; Audit failure aborts progress rather than inventing a usable view.
Immutable facts are never rewritten. Explicit resolution remains out of scope.

If resource ownership changes during discovery GET, first validate the response
completely against the exact persistent attempt. Retain verified normalized
economic evidence and a linked negative exception without rebinding resources or
calling positive application. If exact validation fails, retain only bounded
review. No raw payload, new reservation, capture or financial POST is introduced.
Fencing and the final-local-check/future-remote-action residual race remain
unchanged. This is local fictional recovery, not real provider activation.
