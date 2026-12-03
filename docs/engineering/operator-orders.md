# ORDERS-01: isolated internal orders

Status: local candidate; ADR-034 Proposed. All execution uses fictional data in
the authorized native Django-owned `test_mira` environment. The default-disabled
operator, session, CSRF, loopback and connection guards remain mandatory. No
public checkout, customer registration, delivery address, payment or fiscal act.

## Ownership and commercial contract

Orders owns quotes, original commercial snapshots, order lines/totals,
preparation, lifecycle events and operation receipts. Catalog owns products,
variants, assigned categories, price revisions, measurement metadata and exact
Decimal calculation. Inventory alone owns stock, FEFO, reservation allocation
and physical movements. Identity authorizes; Audit appends attribution in the
same transaction. No Orders command invokes a POS settlement or writes an owner
table directly. Existing POS, Procurement and Inventory APIs remain unchanged.

An existing assigned category, active Product and Variant, current ARS revision,
compatible measurement and sufficient eligible Inventory are required. Category
has no independent activation state. Reassignment or changes to the original
commercial snapshot conflict at order creation or further commercial execution;
history retains its original identities and values. Cancellation can release a
still-active reservation despite commercial changes. Explicit reconciliation
invalidates a changed commercial contract without physical consumption.

EACH is integral. G accounting uses integer milligrams; G strings have three
decimal places and KG strings six. Catalog calculates PER_VARIANT or PER_KG,
rounding each line HALF_EVEN to cents, then sums those rounded amounts. JSON
money/quantities are strings. No float, client total or silent repricing.

## Lifecycle and interface

1. Discover and select at most 30 unique variants; enter exact requested units.
2. Explicitly request the server quote. A quote expires after 300 seconds and
   never reserves stock. Review it and choose fictional pickup/delivery.
3. Confirm once. The server revalidates the commercial snapshot and atomically
   reserves all lines for 900 seconds; one quote creates at most one order.
4. Prepare each exact reserved allocation. Show requested and prepared separately.
   Preparation cannot exceed its reservation or remove recorded picking. It does
   not decrement physical stock or renew expiry. Complete preparation permits
   READY, followed by an explicit fictional unpaid fulfillment.
5. Fulfillment consumes the original reservation once. It creates attributed
   Inventory movements, not a POS sale, settlement, payment, tender or cash entry.
6. Nonterminal orders can be cancelled with a reason or explicitly reconciled
   for expiry/invalidation. Terminal states never reopen. The list records stored
   state; the detail also shows effective reservation validity at read time.

For mass, a request is **not** a measurement. Each allocation needs a new UUID,
fresh stable explicitly verified FICTIONAL_MANUAL observation matching its exact
prepared/reserved mass, with supported declared resolution. Maximum observation
age is 120 seconds, with five seconds future tolerance; old evidence is not
reused. READY may be explicitly reverified using a new observation while the
history remains immutable. Different actual mass requires a new reviewed quote
or future adjustment flow. No device command or legal-metrology claim.

## Versioned HTTP surface and capabilities

All paths below are under `/api/v1/operator`. Each authorizes independently,
before identifier/payload validation and existence queries. Session capability
hints grant nothing; every server/owner command reauthorizes. Direct/group grants
and revocation use existing Identity. No new permission is assigned by default.

| Method / path | Required capability | Contract |
|---|---|---|
| GET `/orders/products` | `orders.discover` | `search` (120 chars), UUID `after`; at most 50 rows |
| POST `/orders/quotes` | `orders.quote` | `lines`: variant UUID, quantity string, EACH/G/KG |
| GET `/orders/quotes/{id}` | `orders.quote` | Actor-owned quote; effective expiry, no mutation |
| POST `/orders` | `orders.create` | `quote_id`, `channel: INTERNAL_OPERATOR`, `method: PICKUP/DELIVERY` |
| GET `/orders` | `orders.read` | `search` (64 chars), exact `state`, UUID `after`; 50 rows |
| GET `/orders/{id}` | `orders.read` | Actor-owned detail; optional `before_version`; 50 history events |
| POST `/orders/{id}/prepare` | `orders.prepare` | Exact line/allocation UUID, quantity/unit, measurement or null |
| POST `/orders/{id}/ready` | `orders.ready` | Complete fresh preparation required |
| POST `/orders/{id}/fulfill` | `orders.fulfill` | READY + valid original reservation; fictional unpaid only |
| POST `/orders/{id}/cancel` | `orders.cancel` | Bounded nonempty `reason`; active reservation release |
| POST `/orders/{id}/reconcile` | `orders.reconcile` | One order; persist effective expiry/invalidation |
| GET `/orders/operations/{id}` | `orders.recover` | Actor-owned immutable committed receipt; absence is not failure |

Every POST envelope is `operation_id` UUID plus `payload`. Transition payloads
include route-matching `order_id` and positive string `expected_version`.
Preparation measurement fields: `id`, `net`, `unit: G`, `resolution`, UTC
`observed_at`, `provenance: FICTIONAL_MANUAL`, `verified: true`, `stable: true`.
Unknown/repeated fields and unsupported units are rejected. Requests are bounded
at 16 KiB, 30 lines, 200 allocations and 1,000 events per order. Errors include
400 `validation_error`, 403 denied, 404 `orders_not_found` and 409
`orders_conflict`. Unsafe deployment destinations are denied before connection.

## Uncertain writes and safe recovery

The separate Orders pending record is persisted before POST and coordinates tabs
through a Web Lock. It binds actor, action, normalized request, context and UUID.
Reload, another tab, logout, expired session and ordinary GET do not clear it.
Recovery requires the same current actor and exact committed operation receipt,
including canonical request fingerprint. An absent lookup does not prove failure.
Do not delete the record, invent a replacement UUID or blindly resend. If still
unresolved, stop that context and request authorized reconciliation against the
original operation identity; preserve private evidence without exposing sessions.

A known atomic command rejection includes a matching request-bound REJECTED
receipt. Only explicit operator acknowledgement unlocks editing; preserve the
draft and consult current state before a new decision. Malformed or lost replies
remain pending. No automatic POST retry exists. Reads cannot attribute writes.

## Verification and operational limits

Use native `manage.py test` with exact test settings and source/effective SQL
`test_mira`, exclusive lease, no mirror/router/ambient destination overrides.
Only that runner applies additive test migrations. Browser lifecycle belongs to
`OperatorBrowserTests`, workers=1/retries=0; 27 scenarios plus three explicit
re-authentications reserve 30 logins per project under the existing 30/60s barrier.
The Orders browser journey covers unpaid pickup/delivery, exact mass, lost reply,
reload/tabs, conflict acknowledgement, keyboard and viewport checks. Final native
assertions reconcile original reservations, operations/history/Audit and physical
stock without creating POS financial records. Viewport tests are not real Chrome
zoom, screen-reader acceptance, WCAG certification or production capacity.

The existing disposable OPS-01 procedure includes representative Orders and their
operation recovery after exact restore. No non-test schema, service, existing
volume, supervisor permission or delivery control is changed. Additive migrations
create empty owned structures; no historical backfill. Disable new-surface use
for rollback, preserve history/identities and review forward corrections; shared
or production rollout requires separate authorization. Publication is separately
bound to the exact canonical manifest digest under ADR-018.
