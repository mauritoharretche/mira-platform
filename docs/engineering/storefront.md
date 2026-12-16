# WEB-01: storefront contract and isolated workflow

## Status and authority

Local fictional candidate, ADR-035 Proposed. ADR-034 is Accepted only for the
integrated internal operator channel. A merged feature or runtime image does not
activate commerce. No customer PII, payment, tax, fee, live delivery, offline
commitment or production-readiness claim. No automatic permission grants.

Catalog owns publication and exact pricing; Identity owns guest authentication;
Orders owns quotes, owner/channel, state and operation receipts; Inventory is the
only reservation/stock writer; Audit preserves the actual executing actor. The
storefront transport coordinates owner contracts, not direct cross-module writes.
Old INTERNAL_OPERATOR access and historical snapshots retain their meaning.

## Versioned HTTP contract

Every route below is under `/api/v1`. Guest and operator responses are private,
no-store, noindex/nofollow. No arbitrary proxy, shared user cache or public sitemap.
JSON bodies are bounded to16KiB. Unknown/repeated parameters are rejected. Server
capability checks precede identity parsing, parameter validation and object lookup
on protected endpoints. Foreign guest identities receive no object disclosure.

| Surface | Method and suffix | Authority and input |
| --- | --- | --- |
| Guest CSRF | GET `/storefront/csrf` | Native Django CSRF, separate cookie/token |
| Guest session | GET/POST `/storefront/session` | Read own session; explicit empty-object creation |
| Rotation/logout | POST `/storefront/session/rotate`, `/logout` | Own credential plus native CSRF; empty object |
| Discovery | GET `/storefront/catalog`, `/categories`, `/products/{slug}` | Explicitly published compatible products only |
| Estimate | GET `/storefront/estimate` | Exact `variant_id`, `quantity`, `unit`; server amount and current requestability |
| Quote | POST `/storefront/quotes` | `storefront.quote`; operation envelope with exact lines |
| Quote read | GET `/storefront/quotes/{id}` | Authenticated owner and quote capability |
| Confirm | POST `/storefront/orders` | `storefront.create`; operation envelope with quote_id and PICKUP/DELIVERY |
| Order list/detail | GET `/storefront/orders`, `/{id}` | `storefront.read`, own only; detail accepts bounded before_version |
| Recovery | GET `/storefront/operations/{id}` | `storefront.recover`, own operation only |
| Publication | GET/POST `/operator/catalog/products/{id}/storefront` | Independent preview/edit/publish permissions; expected_version |
| Customer operations | GET `/operator/customer-orders`, `/{id}` | Independent customer-read permission, isolated pilot channel only |
| Staff receipt | GET `/operator/customer-orders/operations/{id}` | Customer-recover permission, actual staff actor's operation only |
| Staff commands | POST `/operator/customer-orders/{id}/{prepare,ready,fulfill,cancel,reconcile}` | Separate corresponding customer permission and route/payload identity |

Order commands use `{operation_id, payload}`. UUID identity binds normalized
payload, actual actor, guest owner and ISOLATED_STOREFRONT channel. Quote lines
contain only variant_id, exact quantity string and unit. Staff payload contracts
reuse the explicit Orders preparation/version/mass evidence requirements. Clients
supply neither totals nor authenticated ActorContext. Public projections omit staff
IDs, supplier/cost data, SKU, lots, locations and allocations. Staff operational
responses preserve actual actor attribution. Read history is version-paginated;
an older page cannot replace a newer current order.

A committed command returns an immutable receipt with owner_id, channel, action,
operation_id, canonical request, outcome and safe result. A supported definitive
rejection persists REJECTED in the same UUID namespace after domain rollback and
has no domain event, Audit or stock effect. Conflicting UUID reuse is409. Transport,
malformed response, missing receipt and expired session remain uncertain. Recovery
is an explicit authenticated matching lookup, never another blind POST. Replays
precede later business expiry/state checks, after fresh identity authorization.

Publication metadata uses optimistic expected_version, no-op with no extra
revision/Audit, immutable slug and transactional append-only revision/Audit. It is
not an Orders receipt. The editor blocks resending after an uncertain metadata
response; a preview is not attribution or proof of that write. Production-grade
metadata operation recovery remains a separate future contract.

## Exact quantities, discovery and content

EACH is an integer string. G/KG decimal strings convert exactly to integer mg;
requested mass is not observed scale evidence. Catalog Decimal/HALF_EVEN calculates
line amounts and Orders sums authoritative lines. Client BigInt checks consistency
of server DTOs and steps quantities; it does not calculate commercial prices.
Min/max/increment and suggestions are explicit reviewed per-variant publication
policies, independent of physical resolution. Pilot hard limits:10 lines/order,
20 EACH or5000G/line; stricter published policies are honored. Quote300s and
reservation900s never extend through reads/preparation.

Catalog pages contain at most20 products, bounded offset<=200, query<=90 characters
and3 terms, explicit category/unit and name/reverse-name/recent sorting. Accents/case/whitespace
normalize in owner code; reviewed per-publication aliases support exact synonym
search. No inferred spelling rewrite, pg_trgm, external search or fabricated
category activation. Slugs have immutable full UUID identity. A publication budget
serializes at most200 published products. Plain text has explicit bounds; images
come only from the reviewed local illustration registry with fixed dimensions.
Unknown ingredients/allergens/conservation remain visibly unknown. Illustrations
are fictional, owned placeholders, not verified actual product photography.

## Guest safety, bounds and recovery

Opaque random credentials are stored server-side as hashes. HttpOnly/SameSite Lax
cookies have distinct names and `/api/v1/storefront/` path. Secure follows the
native session setting; no real-host activation. Guest fixed lifetime is1h;
rotation revokes old tokens without extending owner lifetime. Operator cookies and
CSRF cannot replace guest credentials. Staff accounts, including superusers, do
not receive guest capabilities; guests cannot perform staff commands.

Persisted windows: creation global30/source10 per60s; catalog reads240/min;
session-surface reads120/min globally; quote attempts20/min and confirmation10/min per guest.
Orders enforces2 active unexpired slots/guest and20 global under the unchanged
Inventory transaction gate. Nonterminal unexpired safety-invalidated slots count
conservatively until explicit bounded staff reconciliation; original expiry ends
the slot. This is not production anonymous-abuse protection.

Cart localStorage contains only bounded product/variant IDs, quantities and price/
policy versions. A separate pending namespace stores UUID, owner, channel, action
and canonical request, never credentials or complete receipts. Persist-before-send,
Web Locks and fresh session checks before/after transmission prevent local tab
races. Clearing a cart does not clear pending identity. Session loss cannot transfer
an operation to another guest. An unresolved expired-owner operation needs reviewed
authorized escalation; there is no impersonation, automatic owner rebinding or
receipt inference from Inventory. Preserve its sanitized UUID and seek maintainer
review without publishing credentials or private data.

## Native verification and operational boundaries

All storefront owner contracts and transports require exact native test settings,
configured/effective PostgreSQL NAME and TEST.NAME test_mira, sole default alias,
no router/MIRROR/unsafe connection overrides, loopback5432/55432, cached connection
identity and SQL current_database(). Other settings fail closed before session or
business access. Next deployment builds set the disabled marker, emit no commerce
rewrites and return no storefront data. Deployment preflights verify these guards.

Use the existing Django-owned OperatorBrowserTests lifecycle; never standalone
Playwright against a development database. Original27 desktop/27 mobile scenarios
and final domain/Audit assertions execute before the extra2 storefront scenarios
per project. Workers1, retries0; the persisted30/60 global login barrier and per-user
limits remain unchanged. New staff fixture logins use their own additional bounded
batch. Native teardown owns all fictional fixtures, processes, ports and raw JSON.
Run only with an exclusive lease and actual test_mira identity. The ADR-022 operator
demo does not activate storefront commerce or grant its new capabilities.

OPS isolated source/restore reconciliation covers publication revisions and Audit,
hashed guest session/owner lifetime and FK binding, customer order snapshots,
operation fingerprints/rejections, actual staff attribution and all prior financial/
Inventory checks. New tables/constraints are additive with no fabricated metadata
or historical owner backfill. Only the authorized native test runners apply test
migrations. No non-test rollout is authorized. Disable new surfaces for rollback;
preserve guest/order/receipt history and use reviewed forward repairs. Schema
rollback that destroys referenced owners/history requires a separate migration plan.

## Accessibility, performance and future telemetry

Native evidence measures rendered contrast, focus, effective associated-label
44px targets and overflow at320/390/768/1024/1280/1440. Keyboard and actual Chrome
zoom must be distinguished from viewport emulation. Missing manual/screen-reader
checks are NOT VERIFIED; no WCAG compliance claim. Fonts fall back locally until
licensed Fraunces/Manrope files are approved. No external runtime font or analytics.

Bounded lab navigation LCP/CLS samples and native catalog/quote/confirmation latency
are environment-specific, not field p75/INP or production capacity. Future funnel
contracts could count anonymous aggregate discovery, explicit cart intent, quote
and confirmation outcomes without payloads/identifiers. No event collector,
tracking cookie or external analytics integration is included.
