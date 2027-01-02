# PAY-03D — isolated fictional guest checkout

Status: local implementation; ADR-041 **Accepted** by Mauro Harretche on 2027-01-02.
No real provider compatibility,
operational activation, public exposure, credentials or financial operations.

## Ownership and configuration

Orders owns order state and frozen external terms. Payments owns financial
identity/evidence. Inventory is the only stock writer; C commits only original
eligible allocations. Audit remains transactional. No POS or Inventory accounting
change is introduced. PAY-02 simulator orders and commands remain available.

`STOREFRONT_PROVIDER_CHECKOUT_ENABLED` defaults to false. Native tests explicitly
enable it only inside the existing guarded test_mira/loopback context. It is not
a production environment toggle. Guest creation still uses existing cookies,
CSRF, limits and session lifetime. Cookie paths are not expanded to Next pages.

## Explicit HTTP V1 surface

Paths below are relative to `/api/v1/storefront`. POSTs require same-origin JSON,
native guest CSRF, a valid guest session and server-side operation authorization.
Unknown payload/query fields are rejected. Read responses inherit no-store and
noindex headers. No raw provider payload, contact or integration scope is public.

| Request | Closed command / response |
|---|---|
| POST `/checkout-orders` | Existing create envelope `{operation_id,payload:{quote_id,channel,method}}`; server alone freezes fictional terms. |
| POST `/orders/{order_id}/checkout` | `{operation_id,payload:{expected_version}}`; starts one first attempt. |
| GET `/orders/{order_id}/checkout` | Current local authoritative financial projection only. |
| GET `/checkout-operations/{operation_id}` | Owned stable acceptance receipt plus current projection. |

UUIDs and canonical positive version strings are validated. Amount, currency,
owner, provider, receiver, payer, outcome and return/checkout URL are not accepted
from the client. The existing `/orders` and `/orders/{id}/payment` remain simulator
commands. An old simulator order cannot be converted by calling a new route.

A live external order and newly created external receipt carry the explicit
`FICTIONAL_PROVIDER_CHECKOUT_V1` profile. Historical stored receipts are not
rewritten. Legacy designation fields are not provider authority.

## Acceptance, money and recovery

The stable receipt contains profile, operation_id, owner_id, order_id,
expected_version, accepted and checkout_path. Acceptance means only that the
command identity exists. The current projection separately contains profile,
owner_id, order_id, version, amount_ars, currency, state, order_state,
reservation_expires_at, as_of and can_start. ARS values are exact decimal strings.

An internal GuestCheckoutAuthority binds one current guest credential to one
order. It grants no general capability. Orders verifies ownership/frozen terms;
Payments shares its existing preparation/claim kernel behind a separate guest
boundary. The staff APIs and C's authorized provider lookup remain staff-only.

The first operation uses PaymentOperation action guest_checkout. Exact replay
returns the same acceptance and never sends again. Different content/actor/action
under that UUID conflicts. Another UUID cannot create a guest successor. Unknown
or absent lookup does not prove failure and does not permit resending.

Only the new accepting caller can dispatch. A crash before claim or interruption
following durable claim is recovered by observation, not POST retry. No GET,
refresh, return, browser back action or localStorage state invokes the provider,
claims work, reconciles facts or changes funding. C continues after guest expiry.
New guest sessions gain no old ownership from IDs, amounts, reference or email.

## Navigation and fictional outcomes

The explicit creation page is `/tienda/checkout/proveedor-ficticio`. The server
constructs only `/tienda/checkout-ficticio/{operation_id}`; its return links to the
validated owned order. UUIDs are references, not credentials. No external domain,
next URL, browser-selected result or financial query parameter is supported.
Private data is fetched client-side through the API-scoped guest cookie, not SSR.
The interface is Natural Editorial and identifies the simulation without copying
provider screens. It collects no card, bank, DNI, contact, name, address or phone.
The existing immutable synthetic payer remains internal and unchanged.

The fake page only navigates and reads. The native browser harness controls its
own peer through bounded process IPC, authenticates fictional intake and invokes
the C worker. There is no public test-control or payment-credit endpoint and no
permission grant. This is a deterministic demonstration, not a real provider.
The in-memory peer is not restart-durable; missing peer state leaves uncertainty.

## State semantics

- READY: eligible for the first attempt; can_start also requires the existing
  experimental 180-second margin before the original reservation deadline.
- PENDING / UNCERTAIN: verification is incomplete. Preserve the operation and
  offer consultation, with no automatic resend or new attempt.
- CREDITED: C application proof and consistent covered funding, with no known
  contradictory evidence pending. It is a fictional result, not delivery authority.
- CLOSED_UNPAID: authoritative closed-unpaid knowledge without positive history;
  this increment still offers no guest successor. A rejected create response
  alone is not sufficient evidence of definitive nonpayment.
- CANCELLED / EXPIRED: effective order/allocation state. Do not infer this from
  the client clock alone or erase observed money.
- REQUIRES_REVIEW: conflict, invalidation, pending negative authority, exceptional
  funding or incompatible money evidence. An old COVERED projection must not hide
  a journal contradiction whose Audit/quarantine projection has not completed.

A valid original paid commitment may protect an allocation after its initial
expiry. Each read is as-of; it cannot promise no later evidence. External
fulfillment remains denied and no replacement reservation/refund is introduced.
The local-final-validation/remote-action race remains explicitly unresolved.

## Client persistence and accessibility

The shared Web01 writer lock and synchronous exclusion remain in effect.
Version-2 create pending includes the explicit D profile; old version-1 pending
continues to parse. Financial pending stores only format/profile, owner, order,
operation and expected version. No token, URL, email or economic result is stored.
A matched receipt never licenses clearing or replacing an unresolved operation.
Owner/generation/version checks discard stale or cross-session responses.

Use meaningful headings, visible focus, associated errors, a single status region
per operation, 44x44 targets, wrapping and responsive layouts. On 2027-01-02,
Mauro Harretche confirmed satisfactory PAY-03D VoiceOver, real Chrome zoom
200/400%, global text enlargement, a full keyboard journey and visible focus.
Record these as maintainer-reported HUMAN VERIFIED results, not a new Codex
execution or reuse of PAY-02 manual results. Detailed spoken output, the text-size
mechanism and numeric enlargement percentage were not reported; preserve that
evidence limitation. Automated viewport checks remain separate. Do not claim full
WCAG conformance.

## Native verification and cleanup

Use the authorized Django runner, settings.test and existing connection guards,
exclusive lease, current_database()=test_mira, loopback binding and fictional
fixtures. Never start Playwright or a test-settings server independently. Never
access development mira, reset/drop/recreate databases or delete leases to force
success. No dependency installation or new infrastructure is required.

The full native browser method retains the original 54 core and four Storefront
cases. It then invokes a separate D batch with two cases per project: provider-
checkout-journey and provider-checkout-recovery, four additional cases. Preserve
workers=1/retries=0, prior deadlines and real budget windows. D has its own bounded
420-second workload, including scheduling barriers; no blind sleeps or retries.
Do not enable the targeted Storefront opt-in alongside the full method.

Journey verifies explicit external creation, one POST, local navigation, pending
return, genuine C reconciliation, original paid allocation and Audit. Recovery
loses the HTTP response after acceptance, closes the browser page before C,
reopens, consults the same identity and denies access after session expiry.
Native checks reconcile four orders/captures with four provider POSTs, unchanged
stock movements and matching Audit. Fixtures, sessions and business data are
removed by native teardown; owned Next/browser processes and ports are checked.

Run fresh focused Payments/HTTP/concurrency, full Django, schema/migrations,
engineering on native ARM64, Vitest, lint, typecheck, build and desktop/mobile
browser gates. Serialize build/typecheck because generated .next types are shared.
Store logs, actual exit codes/durations, screenshots and numeric measurements
privately outside Git. Screenshots are fictional; computed viewport metrics are
not real zoom. Publication requires a new canonical manifest digest and separate
human approval. ADR-041 is Accepted only within its local fictional scope;
acceptance does not grant publication, merge or deployment authorization.

## Availability rollback and future decisions

Disable new checkout starts/entry without removing owner-authorized recovery or
internal C processing. Retain all operation identities, bindings, evidence and
history. Do not reverse the action constraint while D facts exist or delete them
to make rollback possible. Never retry financial POSTs as a rollback mechanism.

Real provider/API compatibility, payer necessity/retention, explicit conflict
resolution, external cancellation, refunds and commercial release/expiry policies
require future approval. No PAY-03E/F or real Mercado Pago connection is included.


## Independent-review remediation B01/B02/R01

The maintainer approved a 37-path local scope after review. The exact Identity
route inventory adds only the three explicit checkout routes and retains its
assertCountEqual enforcement. The lockfile updates minimatch 11.0.10 to 11.0.25;
its required brace-expansion and nonrecursive-glob-match revisions are recorded
in private provenance evidence, with unrelated resolutions unchanged. No override,
new application dependency, audit exemption or workflow change is introduced.

Initiation and consultation have separate UI controllers and coordinator entry
points. A start requires a newly read eligible projection, enabled feature,
matching owner/version/profile, no incompatible local pending and the shared
writer lock. Its identity is persisted before the single POST. Recovery never
allocates a UUID or writes pending; an absent identity permits only an owned-order
read, not resending or cross-device recovery. Feature-disabled projections never
advertise can_start. Reads and internal reconciliation remain available.

Known financial review takes precedence over terminal order presentation. Older
projections and attempts to clear previously observed review are rejected in the
client as well. Authentication loss removes private state and does not authorize
another operation. Historical RED runs are retained with subsequent GREEN
regressions; no failed run or manual accessibility gap is presented as PASS.
