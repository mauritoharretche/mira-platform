# WEB-01 Engineering Plan

- Status: Done (local implementation/verification; human review and publication pending)
- Human owner: Mauro Harretche
- Technical owner: Codex
- Date: 2026-12-03
- Baseline: `7c0749a1426cd8388181643446170d9d23da1ecc`
- ADR: ADR-035 Proposed; ADR-034 conditional acceptance of integrated scope only

## Problem, outcome and scope

Build a real, isolated storefront backed by Catalog, Identity, Orders, Inventory
and Audit. Published food discovery and exact cart/checkout lead to a persisted
customer-owned order fulfilled by a separately authorized actual staff actor.
Preserve the modular monolith, native test_mira guards, default-disabled commercial
surfaces, internal Orders and every earlier financial/stock invariant.
Exclude real customer/contact/payment/fiscal/logistics, deployment, non-test
migrations, external analytics/CMS/search/storage, microservices and new worktrees.

## Design and files

A: `docs/design/storefront-{design-system,ux-blueprint}-v1.md`, this plan, ADR-035;
scoped storefront layouts/components/CSS and owned fictional assets; Catalog
publication models/services/HTTP, default unpublished and explicit variant policies.
B: safe Catalog projections, normalized bounded search/category/sort/pagination,
server-side exact estimate and Server Component catalog/editorial routes.
C: Identity guest models/contracts/session validation and rate limits; distinct
cookie/CSRF surface; Orders ownership/authority extension and immutable migrations;
cart and separate pending-operation coordinator, real quote/reserve/recovery.
D: customer order experience, narrow staff fulfillment/editorial UI, Django/
Vitest/E2E/security/concurrency tests, native runner and OPS restore/preflight
coverage, README/runbooks, final canonical candidate and dry-run.
Expected owner modules: catalog, identity, orders, inventory integration, audit and
system transport/config; web routes/lib/components; tests/engineering only where
packaging/safety contracts actually change. Do not alter delivery.py or lockfiles.

## Contracts and invariants

- Catalog owns publication, safe metadata, slug identity, explicit quantity policy
  and exact Decimal price calculation. No Category activation or schema lifecycle.
- Identity owns opaque server-established guest credentials and their fresh
  authorization. A supplied ActorContext/owner UUID never authenticates a guest.
  Separate default-denied storefront capabilities and staff customer-order actions.
- Orders owns immutable quotes/order snapshots, commercial owner/channel and
  operation identities; Inventory owns every reservation, eligibility and movement.
  Staff actor differs from commercial guest owner and is attributed honestly.
- Historical INTERNAL_OPERATOR rows retain their meanings. Add nullable reviewed
  owner/channel fields and guards, no data reinterpretation or fabricated backfill.
- Distinct application facades authorize guests/customer staff; no grant of existing
  internal/POS/Inventory capabilities to guests or borrowed principals.
- Existing Inventory gate remains first for stock-affecting commands; then operation,
  quote/order, Catalog and reservation/stock rows. Quotas protecting stock are checked
  under that same gate. No network calls while locked or reverse owner imports.
- Quote300s, reservation900s. Same committed operation replays before later expiry/
  state checks. New guest namespace binds owner/channel/action/request; unknown
  outcome survives reload/session changes/absent lookup, never an automatic retry.
- Per-variant quantity policies must be explicitly reviewed before publication;
  hard pilot bounds are abuse controls, not defaults inferred from stock or scales.
  Require exact increments/min/max, 10 guest lines/order and bounded request sizes.
  Pilot admission limits: at most2 effectively active reservations/guest and20 across
  the isolated storefront, atomically checked. Session/quote/confirmation windows
  are persisted and bounded; document all values in ADR-035/tests.

## Cache, discovery, privacy and activation

No customer PII. Separate opaque HttpOnly/SameSite session cookie and native Django
CSRF validation; no credentials/receipts in localStorage. All commercial APIs and
SSR fetches private/no-store. Server catalog/editorial rendering; interactive leaves
only on client. Fixed image sizes, local assets and no runtime font requests.
Stable slugs, plain-text content, reviewed facts or visible unknowns. Accent/case
normalization in owned search keys with a small documented synonym map, bounded
terms/filters/rows; no pg_trgm extension needed without measured evidence.
All fictional routes noindex/nofollow, no fake Offer schema or sitemap/serviceworker.
Deployment/operational/development settings cannot activate commerce by flags.
SQL/configured/effective test_mira and loopback5432/55432 required before access.

## Data, rollback and operation

Additive empty metadata/guest/ownership structures with constraints and indexes;
no historical publication or owner backfill. New migrations extend immutable guards
without editing historical migrations. Only the authorized native test runner
applies test schema. Disable new surface use for rollback, preserve identities and
review a forward correction; no non-test rollback/migration authorization.
Extend native fictional restore to publication, guest session/owner references,
quotes/orders/receipts/Audit and original stock/financial reconciliation. Rebuild
images with closed contexts/non-root/no-network runtime preflights. Use existing
owned lease and cleanup; no automatic drill recovery or retry.

## Verification and acceptance

Focused domain/HTTP/transaction tests → full Django, engineering, Vitest/lint/
typecheck/build/audits → native desktop/mobile existing and new journeys → actual
screenshots/accessibility/performance → OPS preflight/disposable restore → canonical
prepare/dry-run. Security includes guest A/B, guest/staff, direct calls, fixation/
rotation/expiry, CSRF/Origin/Host, unsafe destination before connection, cache leaks,
unpublished URLs, active reservation quotas and all original owner boundaries.
Concurrency: POS/internal Orders/two guests last unit, UUID deduplication, cancel/
expiry/safety races, multiline/Audit rollback. Reconcile stock, original allocations,
Orders/Audit and absence of financial fabrication.

Native login limit remains30/60s, workers1/retries0. Existing27 core scenarios and
30 reserved staff logins remain one core batch/project. New storefront cases run
in separately bounded batches with their own explicit reservation count and the
same real-expiry barrier; never clear throttle rows, hide scenarios or add retries.
Retain existing core deadline; new workload gets an explicit bounded budget.

Widths320/390/768/1024/1440, keyboard/focus/error handling,44px targets and numeric
contrast. Lab performance records workload/device/network/sample/percentiles;
not real-user p75. LCP2.5s/INP200ms/CLS0.1 are design targets, not production claims.
Manual zoom/text scaling/screen-reader only if genuinely performed; unsupported
criteria remain NOT VERIFIED, no WCAG certification claim.

## Sources, risks and approval

Reviewed available private Blueprint/Dossier locally, with no private text in Git.
The separately named technical-system PDF remains unavailable. The explicit mandate
is authoritative for this isolated scope. External pattern/official references are
linked in design/ADR documentation, never copied imagery or protected source.
Risks: accidental cross-owner authority, cache leakage, fixation, anonymous stock
exhaustion, stale metadata and duplicated uncertain commands. Mitigate through the
explicit owner boundaries/guards/quotas and deterministic tests above.
No unresolved production decision is silently adopted: production abuse protection,
PII/legal policies, media provenance, real shipping/payment and commercial quantity
policies all need separate future review. Current policies/fixtures are isolated.
ADR-018 exact-manifest publication approval, four remote checks, separate SHA-bound
merge and post-merge verification remain mandatory. No publication in this mandate.


## Local verification record — 2026-12-03

- Final native Django:678 tests,673 PASS and5 opt-in SKIP;316.586s. The two browser,
  two disposable recovery and interactive-demo sessions are opt-in. Browser and
  source/restored recovery were executed separately; no interactive demo was launched.
- Frontend: lint/typecheck PASS,113 Vitest PASS, production build PASS. No dependency
  or lockfile changes. Full and production audits:0 findings. The existing Vite
  native-config warning remains visible and unsuppressed. The existing native
  next-start/standalone warning is recorded; runtime images use server.js and pass preflight.
- Engineering:113 PASS. Original27 desktop/27 mobile scenarios and every prior
  persistence/Audit assertion passed in the complete native run, followed by2 new
  storefront cases per project (58 total). Later storefront-only loading geometry
  and added category/mass evidence were verified with2/2+2/2 installed-Chrome cases.
  No existing scenario or assertion was removed; workers1/retries0 and the real
  persisted login barrier remain intact.
- Storefront reconciliation:6 customer orders,4 fulfilled/2 reserved,2 exact mass
  verifications,28 operation receipts (26 committed/2 rejected), actual staff Audit,
  original Inventory allocations/ledger and no new POS financial records.
- 96 rendered layout observations,88 private fictional screenshots;320/390/768/1024/
  1280/1440 widths, no measured overflow, effective targets>=44px, text>=5.58:1 and
  measured essential boundaries>=3.51:1. Native keyboard quantity Tab/Shift+Tab and
  desktop G/KG selection passed. These are partial checks, not WCAG certification.
- Installed Chrome158.0.8127.91:18 warm-loopback navigation samples, observed LCP
  360–392ms and cumulative CLS0 after reserving loading geometry (earlier desktop
  sample0.246). No field p75, INP, real-device or production-capacity claim.
- Exact backend sample:5 sequential fictional guests; catalog p50~9.86ms,
  quote~36.90ms, confirmation~61.92ms. Tiny local application/ORM wall timings.
- Actual OPS disposable logical restore PASS, including new publication/guest/
  customer-order/receipt relationships and all previous financial/Inventory checks.
  All6 owned containers removed,0 volumes created, incumbent service preserved.
  Final backend/frontend images preflighted as10001:10001, storefront/proxies disabled,
  no DB connection or lease in runtime preflight. Backend image is byte-identical
  to the one used for restore; the frontend was rebuilt after its CSS correction.
- Native configured/effective/SQL test_mira, sole alias/no MIRROR/router/unsafe
  connection override, exclusive lease, fixture counts0, owned process/port cleanup,
  raw JSON/error-context removal and source integrity were verified after each run.

Resolved development findings include guest-only capability separation, malformed
capability validation, native second-batch origin/CSRF cache compatibility,
contrast and labels,320px quantity target width and loading-related layout shifts.
Test instrumentation waits for actual intercepted-write completion and visible
images only; no blind retries, arbitrary synchronization sleeps or relaxed assertions.
Earlier failures are preserved in private sanitized evidence, not reported as PASS.

NOT VERIFIED: actual Chrome zoom200/400, a complete manual keyboard/screen-reader
workflow, OS text enlargement/reduced-motion interaction, field INP/p75 and real
mobile hardware. Available Computer Use resolved a personal browser rather than
the isolated test instance; no personal tabs/settings were changed. These remain
explicit manual/future acceptance work, not fabricated successful observations.
The unavailable private system playbook was not claimed as reviewed. No publication,
non-test migration, real commercial operation or deployment occurred. New ADR-035
remains Proposed; ADR-018 exact-digest publication approval and remote CI are pending.
