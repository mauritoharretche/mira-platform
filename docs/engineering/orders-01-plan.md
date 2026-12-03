# ORDERS-01 — isolated commercial orders

- Status: Done (local implementation and verification; publication not authorized)
- Human owner: Mauro Harretche
- Technical owner: Codex
- Issue / ADR: ORDERS-01 / ADR-034 (Proposed)
- Baseline: `a63c7ff87b1cd69415134e3abc6a6783813cde8e`

## Outcome and scope

One operator can quote, reserve, prepare and explicitly fulfill a fictional unpaid
pickup or delivery order, or cancel/reconcile it, through the real backoffice.
Orders owns its snapshots, lifecycle, preparation and operation identities;
Catalog owns commercial metadata/arithmetic, Inventory owns every reservation and
physical movement, Identity authorizes, Audit attributes. No POS financial record.

The maintainer clarified commercial eligibility: existing assigned Category,
active Product and Variant, current price, compatible measurement, exact quantity
and eligible Inventory availability. Category has no independent activation
lifecycle. Do not add a Category flag/schema/permission or infer one in Orders.

## Design and files

- New `orders` application: bounded contracts, isolated destination guard,
  persistent quotes/orders/lines/preparation/measurement/operation/event models,
  additive migrations, transactional services, versioned HTTP and tests.
- `catalog/orders.py` and `inventory/orders.py`: narrow capability-aware owner
  contracts; Orders never imports owner-private helpers or writes owner tables.
- Audit model/application/migration; Identity capabilities/session exposure;
  config app/URL registration; closed Next proxy routes.
- Orders API/coordinator/workspace, existing shell navigation, native browser
  scenarios/fixtures and final persistence/Audit checks. Reuse Libro operativo
  surfaces, native controls, visible recorded/draft/pending distinctions.
- ADR-034, API/runbook/README; accept ADR-033 only for the verified merged local
  foundation. Extend native fictional restore to Orders without changing leases.

## Transactions, state and data

Quote TTL300s; reservation TTL900s, never renewed by reads or preparation. All
mutations: unchanged Inventory transaction gate → operation replay lookup →
quote/order row → ordered Catalog rows → Inventory reservation/physical rows.
Reauthorize before identifiers/payload validation; no network calls under locks.
Canonical actor/action/payload UUID results replay before state/version/freshness
checks. One-time quote consumption and multiline reservation are atomic.

RESERVED → PREPARING → READY → FULFILLED; explicit cancellation or reconciliation
can end nonterminal orders as CANCELLED/EXPIRED/INVALIDATED. No terminal reopening.
Read effective validity separately; bounded versioned reconcile persists it.
Preparation names exact lines/allocations, cannot exceed reserved quantities and
never changes stock. Fulfillment consumes the existing reservation exactly once.
G uses integer milligrams; Catalog Decimal/HALF_EVEN arithmetic is authoritative.
Requested mass is not measurement. Explicit fresh stable fictional evidence must
match preparation and original reserved/quoted mass; mismatch requires re-quote.

Additive empty tables only, no historical backfill. Row-local constraints and
immutable history complement transactional cross-table checks. Rollback is to
stop consuming the new surface, preserve operation/history and use a reviewed
forward correction; non-test schema rollback/rollout is not authorized.

## Security, recovery and exclusions

Separate deny-by-default capabilities; actor-bound quotes/orders/operations;
configured/effective/SQL test_mira identity at HTTP/application boundaries;
native5432/55432 compatibility. No staging/production activation. UI stores its
Orders-specific pending UUID/action/context before POST, coordinates tabs, checks
fresh actor identity, and only accepts the exact committed result. Lookup absence,
reload, logout and session expiry do not clear unknown operations. No POST retry.
No public storefront/customer PII, real delivery/address, payment/tax, loyalty,
new service/dependency, locking redesign or production/development DB migration.

## Verification and acceptance

Focused domain/security/transaction/concurrency tests, then full native Django,
engineering, Vitest/lint/typecheck/build/audits and native desktop/mobile E2E.
Verify category reassignment/activation changes, EACH/mass arithmetic, quote and
reservation expiry, multiline rollback, same UUID replay/conflict, last-unit races
against POS, cancellation/expiry/safety invalidation versus fulfillment, Audit
rollback, reload/cross-tab/actor/session recovery and no POS financial fabrication.
Native runner alone owns test_mira, fixtures, schema, login barrier and browser
lifecycle; workers1/retries0. Verify persistence, stock and Audit, then rebuild
images/preflight and isolated owned restore including Orders. No automatic lease
recovery or drill retry. Record actual results and unperformed manual UI checks.

## Sources, risk and delivery

Review public owner contracts/ADRs027–033 and official locked-runtime docs.
Private Dossier and Blueprint were inspected locally; their broader paid/public
checkout roadmap is outside this explicit mandate. The separately named technical
system PDF is not yet available locally; do not claim it was reviewed. No private
source text enters Git. Principal risks are stale availability, reverse lock edges,
measurement reuse, optimistic UI and duplicated uncertain commands; tests above
must demonstrate rejection/atomicity. No implementation PASS until mandatory gates.
Canonical prepare/dry-run only after full verification. Exact digest publication
approval, remote four-job CI and SHA-bound merge approval remain separate.

## Local verification record — 2026-12-02

Native Django: 634 tests, 630 PASS and four opt-in SKIP. The separately invoked
native browser runner passed 27 desktop and 27 mobile scenarios, including both
fictional fulfillment methods, response loss, reload, cross-tab version conflict,
explicit rejection review, exact mass and final stock/Audit reconciliation. Four
orders consumed their original reservations once; 22 committed operations,
events and Order Audits matched, with no POS financial fabrication. The real
login-window barrier, workers=1 and retries=0 were retained. Existing browser
journeys remained intact. Development failures in two new locators were corrected
using semantic scopes; no assertions or safety controls were removed.

Engineering: 113 PASS. Vitest: 98 PASS. Lint, typecheck and production build PASS.
Both dependency audits returned zero known vulnerabilities without lockfile or
dependency changes. Vite's existing native-loader warning remains visible.

OPS-01 images/preflights and the disposable native restore drill passed, including
two Orders, seven preserved operation identities, exact schema/record hashes and
foreign keys, Inventory/financial/Audit reconciliation and owned fixture/resource
cleanup. Only isolated test migrations ran; existing resources were preserved.

Browser viewport measurements covered 320/390/768/1024/1280/1440, with no horizontal
overflow and minimum measured target dimensions of at least 44 × 44 CSS pixels (height
44). Keyboard checks were exercised in the Orders journey. Real Chrome zoom,
screen-reader use and numeric contrast measurement for the new workspace were
not performed; this is not a complete accessibility or production acceptance.
ADR-034 remains Proposed. Canonical review/dry-run and exact-digest human
publication approval are separate from these local functional results.
