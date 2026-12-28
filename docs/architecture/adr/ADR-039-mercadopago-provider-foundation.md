# ADR-039: Isolated Mercado Pago provider foundation

- Status: Accepted
- Date: 2026-12-27
- Accepted by: Mauro Harretche on 2026-12-28, through the explicit PAY-03B final ADR acceptance decision.
- Human owner: Mauro Harretche
- Scope: PAY-03B local contracts and fictional REST transport only

## Context and authorization

The maintainer approved local implementation of decisions D01–D11: reuse Payments,
Checkout Pro Orders, exact ARS, persistent external identity, explicit environment
isolation, safe uncertain outcomes and the original paid allocation commitment.
This approval does not settle commercial pickup/no-show, privacy, real provider
account/method/TTL validation, publication, integration or operational activation.
ADR-038 already owns CI policy; its three remote checks and separate native
Apple Silicon review supersede historical four-job references. ADR-035/036/037
retain their recorded Proposed statuses.

The maintainer accepted this ADR and corrections PAY03B-R01/PAY03B-R02 after
favorable independent review. Acceptance covers local provider contracts,
exclusively fictional REST transport, persistent economic identities, idempotency,
uncertain-operation recovery, immutable economic evidence and protection of the
original reservation. It does not authorize PAY-03C, real financial operations,
public exposure, publication, deployment or non-test migrations. The residual
local-validation/remote-action race documented below remains explicit.

## Decision

Keep PaymentIntent, PaymentOperation, PaymentCommand and PaymentEvent/Audit.
Condition command shape by provider: old SIMULATOR commands retain their scenario
and state restrictions; external commands have no fictional simulator scenario.
In B, external commands cannot become CAPTURED or REFUNDED. No second balance,
cash ledger, SDK, service, dependency or lock protocol is introduced.

Freeze fake external terms at creation of a new guest order, before its intent.
The internal typed argument is not accepted from any HTTP payload. An additive
INSERT guard admits the exact new event shape and its immutable Orders-owned
terms; old creation facts and simulator behavior are not backfilled or relabelled.
ProviderBinding copies those terms and the existing intent's economic snapshot.
ProviderAttempt binds the existing command to its immutable key, reference, body
and deadline. ProviderResource gives scoped unique opaque order/payment IDs.
ProviderObservation stores normalized, non-authoritative knowledge, not raw PII.

The only executable provider transport is the deterministic in-memory fake.
No socket implementation, tokens, real accounts, callback, tunnel, public route
or customer checkout is present. SIMULATOR has no external binding; SANDBOX fake
contexts are explicit; PRODUCTION and arbitrary transports are rejected.
The original simulator cannot dispatch or attach to an external intent.

Preparation commits before a single-use dispatch claim. I/O follows that commit,
outside database transactions and Inventory locks. Idempotency key and body do
not change. Timeout, malformed success, request rejection or an empty/paginated
search cannot prove an economic operation closed. Only a validated canceled,
unpaid provider order permits a separately requested successor attempt. A failed
payment inside an open order does not. No POST retries or fallback exist.

Lookup generations are local, not invented provider revisions. An older query
cannot replace newer knowledge. Capture observations cannot regress to pending;
contradictions remain reviewable. A duplicate normalized generation cannot
rewrite its fact. Account, application, reference, amount, currency, resource IDs
and transaction sums must agree. Responses are bounded and stripped of contact,
client tokens, checkout links and other unnecessary fields before persistence.

REVIEW caused by contradictory paid observations is protected in B. Any persisted
positive paid amount, including a stale observation, blocks successor preparation even
if a later projection says CLOSED_UNPAID. A zero-paid response cannot erase that
history or establish that no charge occurred. Resolving such contradictions
requires the separately reviewed reconciliation authority of C.
Without positive paid history, a verified terminal unpaid closure still permits
a separately requested successor; an earlier failed transaction alone does not.
Dispatch repeats the prior-attempt/history check before claiming and immediately
before I/O, so preparation is not a permanent authorization to send. An arrival
after the claim blocks I/O and retains the unresolved command identity, without
rewinding or resending it. No database lock is held across provider I/O.

Identity's integration scope is limited to binding/order/owner/provider/account.
It is an internal authority object, not authentication proof or a user credential.
The trusted Payments boundary authorizes the independently denied-by-default
manage_provider capability before constructing a scope from persistent records.
No guest is impersonated; audit distinguishes original initiator, requesting
staff and integration executor. General POS, refund and Inventory capabilities
reject that scope. PAY-03C must supply its reviewed authenticated boundary.

Inventory alone can seal a paid commitment on an existing active reservation and
its exact allocations. It neither changes the initial 900-second expiry nor
creates stock/reservations or consumes goods. Availability and expiry respect
the commitment. Food-safety invalidation and explicit release/consumption remain
Inventory operations. An expired or released allocation cannot be resurrected.
The contract is tested independently and is NOT wired to provider observations
in B. Pickup/no-show deadlines remain undecided; this is not an active commercial
retention policy or permission to hold real goods indefinitely.

## Boundary with C–F

External funding is pending with zero secured ARS. Both application and database
guards deny authoritative external coverage and external fulfillment in B.
CAPTURE_OBSERVED is deliberately not CAPTURED/COVERED. C owns durable ingress,
receipt-before-ACK, authentication, authoritative reconciliation, worker leases
and financial application. D owns customer/contact/redirect UX; E owns explicit
refund/dispute resolution; F owns separately authorized real sandbox contracts.
None is silently activated by this increment.

## Alternatives and consequences

Reusing POS settlement, turning simulator rows into provider payments, extending
reservation TTL, accepting browser redirects as proof or sending under a lock
would violate module and financial ownership. They are rejected. Implementing
webhooks/workers here would expand B into C and is deferred. New tables are
binding/outbox metadata and normalized observations around the existing engine,
not independent financial totals. A narrow direct REST profile avoids unreviewed
SDK retries and additional dependencies.

## Verification and rollback

Use exact-decimal, strict-response, key/content replay, receiver/mode, duplicate
resource, stale-generation, crash/Audit, migration/legacy and concurrent-claim
tests. Exercise the original shared Inventory gate and paid-v-expiry behavior on
test_mira. Preserve existing backend, frontend, native E2E and engineering gates.
Fake outcomes do not establish provider account, legal, accessibility or real
payment compatibility.

Migrations are additive and leave historical files/facts untouched. Stop creating
new fake terms/commands before an application rollback. Keep unresolved keys,
observations and paid commitments; do not run an older binary that ignores their
meaning or delete facts to reverse money. Schema reversal is tested only in the
authorized isolated runner; it is not an operational rollback approval.

Technical ADR acceptance, publication, SHA-bound squash and deployment remain
separate maintainer decisions.

## Independent review remediation (2026-12-28)

PAY03B-R01: a resource identity collision quarantines the sanitized normalized
observation without discarding its original amount, resource IDs, outcome or
input reason. A separate immutable conflict annotation records association
failure. Resources remain bound to their original attempt; no conflicting
ownership is reassigned. Exact generation replay compares the original input,
not the annotation, and creates no duplicate observation, event or Audit.
An unresolved conflict blocks successor preparation and dispatch even if it
contains zero paid money or arrives in a stale read. Subsequent unpaid reads
cannot resolve that conflict. B provides no conflict-resolution authority.

PAY03B-R02: dispatch validates the current Orders subject and original Inventory
allocation before claim and again before I/O, using the existing Inventory-first
gate before row locks. The frozen snapshot, amount and original deadline must
still match. Cancellation, release, invalidation or expiry known at that check
blocks submission; a rejected post-claim check retains its immutable command
identity and claim rather than resetting it for another POST. Lookup remains
available for recovery. No transaction or Inventory lock spans provider I/O.

There is an unavoidable boundary after the final local validation commits and
before a future remote action. Cancellation can commit in that interval. These
checks are not distributed atomicity or cancellation of a real provider order.
Durable external cancellation, financial reconciliation and any explicit refund
remain PAY-03C/PAY-03E work under separate approval. A deterministic fake-only
regression exposes that residual race while asserting no external funding,
delivery, stock resurrection or automatic retry.
