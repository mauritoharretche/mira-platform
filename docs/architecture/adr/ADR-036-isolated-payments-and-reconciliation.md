# ADR-036: Isolated Payments, durable evidence and reconciliation

- Status: Proposed
- Date: 2026-12-16
- Human owner: Mauro Harretche
- Scope: PAY-01 local deterministic simulator and staff-owned internal Orders only

## Context

Orders owns commercial snapshots and reservations. Inventory alone writes stock.
POS owns its existing LOCAL_SIMULATED settlements and cash ledger. A reservation,
an accepted command and a captured payment are different facts. Neither a browser
redirect nor a missing lookup establishes a financial outcome. WEB-01 is merged;
its customer surface and approved accessibility debt are preserved, not extended
to payments. The foundational separation of commercial, physical and financial
facts is retained.

## Proposed decision

Payments is a module of the existing monolith. PaymentIntent freezes one positive
ARS amount and Orders snapshot hash per internal, actor-owned order. Commands
represent charge attempts or refunds and serve as the durable outbox. A command
UUID is its persistent economic identity; each operator request has a separate
operation UUID and actor/action/canonical-payload fingerprint. Accepted requests
are immutable receipts, not evidence of capture. Charges are full-amount; refunds
may be partial. Zero charges, foreign currencies, external split tenders, provider
credentials, public webhooks and real payments are outside this increment.

The explicit single-command dispatcher runs after acceptance commits. The local
simulator persists fictional effects in a separate transaction, without business
locks or external network calls. It declares account FICTIONAL_PILOT and mode
SIMULATOR; it does not impersonate a verified payment provider. Resource identity,
kind, exact amount, currency and account are checked before evidence is applied.
Notifications are staff-triggered simulation commands. A future provider requires
its own authenticated integration principal and contract review.

InboxEvidence durably deduplicates event identities. Older revisions remain
auditable without replacing a newer projection. Ingestion never requests Orders
or Inventory locks while retaining a Payments-only transaction. Applying evidence
starts a new transaction using the unchanged Inventory gate, then Orders and
Payment row locks. Application, Orders funding projection and both modules' Audit
records commit atomically. The simulator effect is intentionally not rolled back
when local application fails: explicit query/reconciliation recovers that gap.

Only one live or captured charge is allowed per intent. A rejected attempt can be
followed by an explicit new attempt. UNKNOWN, PENDING or DISPATCHING never permits
automatic resubmission. A dispatch lease is 30 seconds; expiry permits a query,
not another dispatch. Missing remote evidence leaves UNKNOWN. Interrupted work is
recovered by the same economic identity; no daemon, queue service or background
financial retry is introduced.

Confirmed refunds plus queued, pending, dispatching or UNKNOWN refunds cannot
exceed the captured amount. Pending refunds retain their capacity and reduce the
Orders coverage projection. Refund and fulfillment commands share the existing
Inventory/Orders serialization gate. Refunds never restock goods, create POS
entries or silently compensate a physical delivery.

Orders owns OrderFunding through a narrow application contract. Once attached,
all internal fulfillment requires exact COVERED funding. Old fictional orders
without funding retain their prior unsettled behavior; historical records are not
backfilled or relabelled. A capture observed after expiry, cancellation or other
ineligibility is retained as an EXCEPTION without resurrecting stock or refunding
automatically. A correctly funded FULFILLED order remains financially covered
when duplicate evidence arrives; that coverage never authorizes another delivery.

Reconciliation is an immutable comparison of local and simulated resource facts,
not a settlement report. Fees and settlement remain NOT_OBSERVED. Differences
are displayed and require explicit review; reconciliation does not invent funds,
execute corrections or convert absent evidence to rejection.

HTTP permissions are independent and denied by default. Test-only settings and
SQL destination guards remain mandatory. Staff reads and receipt recovery are
actor-scoped. No customer payment endpoint, role grant or POS authority is added.
The frontend persists its pending identity before POST and shares the existing
Orders browser lock, with a separate Payments namespace. Reload, another tab,
session expiry or actor change cannot discard that pending record. A malformed
200 or lost response remains uncertain. Only a matching accepted receipt can
acknowledge acceptance. An immediate, request-bound 409 rejection is exposed only
if no acceptance persisted; explicit review may acknowledge that rejection while
preserving the draft. A later absent GET is never equivalent evidence. Failure
after acceptance cannot be presented as a rejected command.

## Alternatives and consequences

Reusing POS settlement would conflate simulation/cash and could consume Inventory
twice; it is rejected. A service, Redis, Celery or broker is unnecessary for this
bounded simulator. Confirming via client state or retrying UNKNOWN would violate
economic identity and is rejected. A real provider adapter, settlement reporting,
guest payment policy and operational activation require separate approval.

New migrations are additive, without historical data conversion. Audit and Orders
migrations extend the merged WEB-01 leaves. Immutable facts, economic bindings and
forward projection transitions have database guards. Only the authorized native
runner may apply these migrations to existing test_mira. Rollback disables new
commands while retaining facts and unresolved identities; it does not delete or
fake migration history. No non-test migration, deployment or operational use is
authorized by this ADR draft.

## Verification and acceptance

Check exact Decimal/string ARS, same-request replay and conflicting UUID reuse,
permission revocation and cross-actor isolation, simultaneous charges/refunds,
refund versus fulfillment, failure before dispatch/after effect/before inbox/after
inbox/before funding Audit, duplicate and out-of-order notifications, late capture,
immutable history and zero POS/Inventory side effects. Browser verification uses
the existing Orders scenario, unchanged login reservation and native lifecycle,
with explicit financial/Inventory/Audit reconciliation. Frontend tests cover
storage/lock failure, reload, absent lookup, session changes and malformed DTOs.
Automated viewport/keyboard checks do not establish actual screen-reader output,
real zoom acceptance, WCAG conformance or production readiness.

This ADR remains Proposed. Local implementation approval is not ADR acceptance,
publication, merge, deployment or authority to handle real funds.
