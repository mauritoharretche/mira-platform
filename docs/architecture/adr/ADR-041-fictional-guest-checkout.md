# ADR-041: Fictional guest checkout and authoritative payment recovery

- Status: Accepted
- Date: 2026-12-30
- Accepted by: Mauro Harretche on 2027-01-02, through the explicit PAY-03D final closure decision and subsequent manual-accessibility confirmations.
- Human owner: Mauro Harretche
- Scope: PAY-03D local, fictional, isolated guest experience only

## Context and authorization

The maintainer approved local implementation of the PAY-03D plan, its public
contracts, privacy decisions and original 35-file scope on 2026-12-30. The
subsequent local remediation authorization expanded that scope to 37 paths and
approved the B01/B02/R01 corrections. Those implementation decisions did not
accept this ADR. After favorable independent review and his satisfactory manual
accessibility confirmations, Mauro Harretche accepted this ADR on 2027-01-02.
Acceptance is limited to the local, fictional, isolated PAY-03D contracts and
does not authorize publication, merge, operational use or non-test migrations.
ADR-039/040 and their review-remediation guarantees remain in force.

The existing guest interface uses PAY-02's simulator. PAY-03B/C own fictional
provider identity, durable evidence, reconciliation and quarantine. Guests must
not borrow staff or integration capabilities. Browser navigation cannot establish
financial truth. A formerly covered projection can coexist with unapplied
contradictory evidence after an Audit failure.

## Decision

1. Create new orders with server-frozen fictional external terms through an
   explicit checkout-order command. Preserve simulator commands and historical
   orders/receipts. Derive the live profile from persisted external terms.
2. Authorize a dedicated Payments facade using WEB_PAY and fresh guest ownership.
   An internal single-order delegation is not accepted by general capability
   checkers. Staff provider preparation/lookup retain their existing authority.
3. Reuse PaymentOperation with the closed `guest_checkout` action. Expand its
   check through a compatible migration without changing immutable historical
   facts or triggers. Separate stable acceptance from current financial state.
4. Initiation and recovery use separate controllers. Initiation requires a fresh
   eligible projection and feature availability; consultation never generates an
   operation ID or creates pending, even when local recovery identity is absent.
   Only the caller that commits a new acceptance may attempt the existing
   single-use dispatch. Replay, GET, refresh, return and recovery never dispatch.
   A crash between acceptance and claim remains unresolved; no automatic resume
   is introduced. Guest successors are not exposed in this increment.
5. Construct a fixed same-origin relative fictional destination and fixed owned
   order return. Do not expose the provider placeholder URL, accept arbitrary
   destinations or enable real provider domains. Navigation carries no money,
   payment outcome, credentials or authorization.
6. Collect no contact data. The existing fixed synthetic payer satisfies the
   fictional contract. Real contact necessity and retention require a future
   explicit decision; contact must not enter immutable financial history.
7. Derive client state from applicable C proof, Orders coverage and known negative
   evidence. Pending contradiction/quarantine or resource conflicts take precedence
   over an old positive projection and terminal order presentation. A disabled
   feature must never advertise initiation eligibility. Read-only recovery does not repair history.
8. Preserve Inventory-first locking, original paid allocation, transactional Audit,
   leases/fencing and reconciliation independent of guest lifetime. No transaction
   or local lock spans fictional provider I/O.
9. Keep external fulfillment denied, and preserve simulator/POS behavior. No new
   refund, reserve replacement, expiry, no-show or handover policy is introduced.
10. Keep availability false by default and enforce native isolated test_mira,
    loopback, session, ownership, CSRF and exact fake transport. The native test
    driver alone controls fictional outcomes; there is no public credit endpoint.

## Public contract

The versioned profile is `FICTIONAL_PROVIDER_CHECKOUT_V1`. The explicit routes,
closed payloads, receipts, projection and recovery states are specified in
[PAY-03D engineering contract](../../engineering/pay-03d.md).

New DTOs and pending formats are explicit; existing simulator receipts remain
compatible. Adding a new action does not expose it through administrative generic
command parsing. Client storage contains only bounded operation scope/identity.

## Alternatives considered

Converting simulator orders was rejected because creation terms and historical
facts are immutable. Granting provider-management permission to guests violates
least privilege. Exposing the external placeholder URL risks real navigation.
A second operation ledger or contact table adds no necessary capability here.
Client-selected financial outcomes would create an inappropriate public authority.

## Consequences and rollback

The new boundary requires authorization, concurrency, historical-compatibility,
projection and native browser regressions. Disabling new starts must preserve
owner-authorized reads and internal reconciliation. Do not delete pending facts,
bindings, receipts or journals, reset databases, or reverse the action constraint
while durable D operations exist. Rollback is availability-based, not data erasure.

## Residual risks and future decisions

Real Mercado Pago compatibility remains NOT VERIFIED. The fake peer is in-memory;
its loss can leave an unresolved operation and is not proof that no payment occurred.
The residual race between the final local validation and future remote I/O remains.
External cancellation, explicit conflict resolution, real contacts/retention,
provider activation, refunds and commercial release policies belong to future
separately approved work. No PAY-03E/F implementation is authorized here.

On 2027-01-02, Mauro Harretche confirmed satisfactory PAY-03D VoiceOver, actual
Chrome 200/400% zoom, global text enlargement, a full keyboard journey and visible
focus. These are maintainer-reported HUMAN VERIFIED results, not a new Codex
execution. The detailed spoken-output transcript, text-enlargement mechanism and
numeric text-size percentage were not reported. Automated viewport/computed-style
checks remain separate evidence; neither establishes full WCAG conformance.
