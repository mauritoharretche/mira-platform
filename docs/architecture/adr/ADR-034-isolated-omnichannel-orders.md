# ADR-034: Isolated omnichannel order engine

- Status: Accepted
- Human owner: Mauro Harretche
- Scope: ORDERS-01, internal fictional operator only

## Context and decision

Preserve the modular monolith and existing Catalog/Inventory/POS/Audit ownership.
Orders owns quotes, immutable commercial snapshots, order lines/totals, preparation
projection/history, operation UUIDs and fulfillment intent. It does not own stock,
prices, payments or cash. Public/mobile channel identifiers are reserved concepts,
not executable checkout. Only INTERNAL_OPERATOR executes; pickup/delivery are
explicit fictional unpaid fulfillment methods without customer/address data.

Commercial eligibility means an **existing assigned category**, active Product
and Variant, valid price revision, compatible measurement and exact requested
quantity with eligible Inventory availability. Category has no independent
activation lifecycle; no Category schema, permission or Orders-specific flag is
introduced. Snapshot category identity; reassignment after quote conflicts at
creation or further commercial execution. Historical snapshots never follow edits.

## State, quantities and fulfillment

Quotes are QUOTED/CONSUMED with300s expiry and never reserve stock. Order creation
revalidates under locks and reserves every line atomically for900s; failure rolls
back quote consumption, order, reservation, operations and Audits together.
RESERVED → PREPARING → READY → FULFILLED. Nonterminal orders may explicitly cancel
or reconcile to EXPIRED/INVALIDATED. Terminal states cannot reopen. Reads report
stored state and effective reservation validity separately without changing them.
No refresh/preparation extends expiry. Reconciliation is one bounded order per
versioned idempotent command; no scheduler is introduced.

EACH uses integer counts; G accounting uses integer milligrams. PER_VARIANT and
PER_KG calculations call Catalog's exact Decimal/HALF_EVEN implementation. Totals
sum rounded line amounts. Requested mass is not a scale observation. Preparation
references exact Inventory allocations, is bounded by their original quantity,
and never changes stock. Explicit stable FICTIONAL_MANUAL mass evidence must match
the prepared quantity; its UUID is not reusable, is actor/line-bound, expires at
120s with5s future tolerance, and declares exact supported resolution. This is
test evidence, not device integration, physical certification or legal metrology.
An explicit re-verification may replace the preparation projection with new
evidence while preserving old measurements/events; no automatic refresh occurs.
READY/fulfillment require complete exact preparation and currently valid evidence.
Different actual mass conflicts; no silent quantity, total or reservation rewrite.

Fulfillment consumes the already-owned reservation, not a replacement. Inventory
rechecks effective expiry/eligibility and writes immutable movements/Audit; Orders
persists FULFILLED with FICTIONAL_UNSETTLED designation. No POS sale, settlement,
tender, payment or cash entry is created. Pickup and delivery follow the same
explicit prepare/ready/final fictional handover with method-specific history;
real dispatch, tracking and delivery providers remain future work.

## Locking, authorization and recovery

All mutations acquire the unchanged Inventory advisory transaction gate first,
then operation replay identity, quote/order rows, ordered Catalog Product/Variant
rows, and Inventory reservation/allocation/stock rows through owner APIs. Inventory
does not import Orders; Catalog/Audit never call Orders. Procurement's existing
order-before-gate path has no reverse edge from Orders to Procurement. No network
call or UI wait occurs under business locks. The pilot gate intentionally bounds
concurrency without a second protocol/cache/service.

Every mutation requires a UUID and canonical normalized actor/action/payload
fingerprint. Same committed request returns its saved result before checking
later state/version/expiry; changed content/actor/action conflicts. Quote consumption
is unique. Failed transactions leave no visible operation placeholder or partial
history. Explicit operation lookup is separately authorized and actor-bound;
absence is not failure evidence. History, line snapshots and operation receipts
are append-only through owner contracts; privileged administration is outside the
application's trust boundary.

Independent Orders discovery/read/quote/create/prepare/ready/fulfill/cancel/
reconcile/recovery capabilities are denied by default, with no staff grants.
Authorize before parsing identifiers or exposing existence. Narrow Catalog and
Inventory contracts reauthorize Orders capabilities, never borrowed POS principals
or broad Inventory grants. Existing sessions/CSRF/host/proxy guards remain intact.
Application and HTTP require exact native test settings, configured/effective
loopback PostgreSQL5432/55432, TEST.NAME and actual SQL test_mira; deployment and
operational_test cannot activate Orders.

The browser uses a separate Orders pending namespace, persistent before POST,
actor/context binding and Web Locks for same-origin tabs. Session/actor rechecks
precede transmission and result acceptance. Only the matching committed operation
receipt clears uncertainty, never an ordinary order GET, missing lookup, reload
or expired session. No automatic business retry or offline commitment.

## Alternatives, migration and verification

Reusing POS settlement would fabricate payment and is rejected. Orders-side stock
or FEFO would duplicate authority. Caches/queues/schedulers are unnecessary here.
Additive empty Orders/Audit structures and permissions preserve historical records;
no fabricated backfill, Category lifecycle or non-test migration is included.
Stop new-surface consumption for local rollback; preserve history/UUIDs and review
forward corrections. Future shared/production migration needs separate approval.

Follow the ORDERS-01 plan's concurrency, rollback, security, exact-mass, recovery,
native E2E and restore reconciliation gates. Partial browser/automated evidence is
not WCAG certification, real hardware testing or production readiness. ADR-018
controls canonical digest publication, four CI jobs and separate SHA-bound squash
merge approval. Acceptance under the WEB-01 mandate is limited to the verified merged internal operator scope. It does not authorize storefront, publication or operational activation.
