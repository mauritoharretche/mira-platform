# ADR-035: Isolated Natural Editorial Storefront

- Status: Proposed
- Date: 2026-12-03
- Human owner: Mauro Harretche
- Scope: WEB-01 grouped local mandate, fictional test_mira only

## Context and decision

Keep one modular monolith and the existing Next application. A separate `/tienda`
layout consumes customer-safe Catalog/Orders projections through an explicit
same-origin `/api/v1/storefront` surface. The operator remains separate and keeps
its own cookies, capabilities, DTOs, design system and routes. A small storefront
transport package orchestrates public owner contracts; it owns no stock or price.

Catalog owns explicit presentation/publication, immutable slug identity and
per-variant commercial quantity policies. Existing products remain unpublished;
no metadata/backfill is inferred. Category means an existing assignment, not an
activation lifecycle. Publication requires active Product/Variant, compatible
price/measurement and explicitly reviewed policies. Ingredients/allergens and
other facts are shown only when explicitly reviewed; otherwise visibly unknown.
All content is plain text and local image references come from a closed registry.
No upload/remote-image/health-claim infrastructure is introduced.

Product slugs contain an immutable full UUID suffix and do not follow later title
edits. Category slugs use UUID identity. Search keys normalize Unicode accents,
case and whitespace within Catalog, with explicitly reviewed per-publication aliases;
bounded terms/category/unit/sort/20-row pages, no new extension or search service.
Public DTOs never contain procurement costs, supplier identity, private stock,
lot/location/allocation identities or administrative/Audit records.

## Identity, ownership and authority

Identity establishes opaque HttpOnly/SameSite guest credentials, backed by hashed
server-side tokens and an independently expiring guest owner. No customer PII,
shared operator account, staff impersonation or client ActorContext authentication.
The application validates credentials freshly; passing an owner UUID is not proof.
Guest and operator session/CSRF cookies have distinct names and paths. CSRF uses
Django's locked native validation on a separate request context; no handwritten
cryptographic token acceptance. Origin/Host/loopback/destination checks precede
unsafe reads/writes. Fixed one-hour guest lifetime, explicit token rotation revokes
old tokens without extending that deadline; invalidation/expiry cannot silently
reassign a pending operation to a new owner.

Orders adds an explicit fictional storefront channel and protected nullable guest
owner relationship, without reinterpreting historical INTERNAL_OPERATOR rows.
Creating actor, commercial owner, channel and executing actor are distinct.
Guest capabilities allow their own quote/create/read/recovery only; no preparation,
fulfillment, reconciliation or administration. Staff customer-order actions each
need a separate default-denied permission and are limited to the single pilot
storefront channel. Staff act as themselves; Orders/Audit/Inventory preserve actual
executing attribution while the immutable customer owner remains unchanged.
Existing internal principals, receipts, fingerprint algorithms and endpoints retain
their semantics. New facades never borrow a POS/customer principal for staff work.

## Transactions, reservations and recovery

Inventory remains the sole stock writer and FEFO authority. Reuse its unchanged
transaction advisory gate → operation → quote/order → Catalog → Inventory rows.
No network under business locks and no reverse Inventory→Orders import. All-line
reservation, order/history and domain Audit commit/rollback together. Quote TTL300s,
reservation TTL900s; reads/preparation never renew either. Requested mass is not a
measurement. Existing exact verified fictional mass and fulfillment invariants hold.

Guest quote/confirmation fingerprints bind actual actor, owner, channel, action
and canonical normalized payload. Lookup/replay of committed results precedes
later state/expiry checks. New storefront operational receipts can persist a
matching definitive rejection after the business savepoint is rolled back, under
the same operation/gate namespace. Rejected commands create no domain event or
stock/financial effect; their immutable rejection occupies the UUID so a delayed
copy cannot subsequently commit it. Legacy INTERNAL_OPERATOR rejection contracts
are unchanged. Unknown transport/parser failures remain uncertain, not rejection.

The draft cart and pending-operation record have distinct bounded local namespaces.
No credentials, personal data or full receipts in localStorage. Pending identity
is persisted before POST, coordinates tabs using Web Locks and binds owner/context.
Ordinary GET, missing receipt, reload, cart clearing or identity change does not
clear it. Only a matching committed receipt or supported definitive rejection,
explicitly reviewed, resolves it. No automatic POST retry, offline order or queue.

## Quantity, abuse and publication policy

Commercial min/max/increment/suggestions are explicit per variant, independent of
physical precision and scale resolution. EACH integers; mass canonical G/KG to mg;
Catalog Decimal/HALF_EVEN per-line calculation. UI never computes monetary totals.
Pilot guardrails bound a guest order to10 lines, at most20 EACH or5000G per line;
metadata may define stricter rules and must be reviewed before publication. These
are isolated abuse bounds, not approved production commercial defaults.

Session creation is persisted/rate-limited (global30/min, per-loopback-source10/min).
Public catalog reads240/min and guest/session reads120/min have separate persisted
global windows. Guest quote attempts20/min and confirmation attempts10/min are charged before the
business transaction, with immutable receipt/replay coordination so quota rejection
cannot contradict a concurrent committed operation. Effectively active storefront
reservations are capped at2/guest and20 globally, under the existing Inventory gate.
Expired slots stop counting at their original deadline. Nonterminal unexpired slots
count conservatively until staff reconciliation, including safety-invalidated ones;
explicit bounded staff reconciliation records lifecycle without physical stock changes. No jobs,
external rate-limit service, resetting throttle rows or browser-only enforcement.
Anonymous resource/identity farming remains a future production risk; this milestone
is not public activation or production abuse assurance.

Publication/quantity version is frozen in the quote and revalidated at confirmation.
Unpublished products are excluded from listing/direct detail/estimate/checkout.
Later merchandising edits do not rewrite already-created private order history;
Catalog commercial/safety changes still block further execution under ORDERS-01.
Administrative activation never automatically publishes. No fake substitutions,
repricing, fees, discount, tax, payment, address or delivery-window promise.

## Rendering, caching, assets and operation

Server Components render editorial/catalog data; client leaves own selection/cart/
checkout/recovery only. All fictional catalog/customer/transaction data uses
private/no-store; no shared user cache. Pages and APIs noindex/nofollow; no fake
Offer schema, indexable sitemap, service worker or offline commercial commitment.
Native test settings plus configured/effective/SQL test_mira and loopback5432/55432
are mandatory. Development/operational/staging/production cannot activate commerce
by a flag. Deployment builds omit executable storefront routes/proxies.

Use scoped natural-editorial tokens and documented local font fallbacks until
reviewed files exist. Only owned local fictional illustrations/placeholders; fixed
image geometry. No competitor asset copying or runtime font/analytics request.

Additive empty publication/guest/owner/receipt structures and reviewed constraints
preserve existing data. New migrations extend immutable guards; do not edit old
migrations or backfill historical owners/publication. Only native isolated runners
apply test migrations. Disable new-surface use for local rollback and preserve
owner/UUID history for reviewed forward corrections. Production rollout/rollback
needs separate authorization. Extend native OPS restore to guest relationships,
publication, receipts and order snapshots, retaining existing resource guards.

## Alternatives and verification

Reject shared operator cookies, customer impersonation, a second Orders/stock/
price engine, microservices/CMS/search infrastructure, arbitrary image URLs,
automatic substitutions/retries and production activation. Use focused owner/
HTTP/security/concurrency/rollback tests, Vitest, all prior native journeys plus
real storefront/staff flows, responsive screenshots and accessibility/performance
measurements. Manual gaps remain NOT VERIFIED, not compliance. Source/benchmark
patterns are documented in the two design documents; private source text is not
published. ADR-018 exact-digest approval, four CI jobs, separate SHA-bound squash
and post-merge verification still apply. This Proposed ADR authorizes no publication.
