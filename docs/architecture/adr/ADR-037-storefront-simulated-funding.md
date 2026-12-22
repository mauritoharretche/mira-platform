# ADR-037 · Full simulated funding for new guest orders

Status: Proposed · 2026-12-18 · Local test scope only

## Context and decision

The original storefront can fulfill an unpaid reservation. The existing funding
check applies only when a funding projection exists. The new policy applies even
before the guest initiates payment.

Orders records SIMULATED_FULL_V1 in the audited orders.created event for every
new storefront order. Existing database triggers protect this event from edits
and deletion. The additive Orders migration 0007 also guards INSERT: every new
storefront creation event must bind version one, its actual order actor, quote,
reservation, method and the exact policy marker. Omitting the marker cannot
masquerade as historical creation. No historical row is reclassified or backfilled. Only the exact historical event shape qualifies for legacy behavior.
Missing or unfamiliar evidence blocks the operation. The order creation time,
browser, quote age and presence of a payment attempt cannot select the policy.
New orders require a positive authoritative total.

Inventory remains the sole stock writer. The existing fulfillment transaction
checks coverage under the same inventory and order locks before consuming the
original allocation. Staff may prepare and mark ready before the simulation.
The internal Orders and POS workflows remain separate.

Payments reuses its durable intent, charge, audit, evidence and funding machinery.
The guest capability authorizes only a fixed simulated charge on the owner's
storefront order and a query of the original effect. The staff PAY capabilities
remain unavailable to guests. No new tables, provider, credentials or funds.

## Persistence boundary and compatibility

The immutable creation fact is authoritative, not a browser flag or a derived
funding row. A new Order boolean/column was considered but would require
retrospective classification of historical records without improving the existing
append-only event binding. An application-only marker was rejected because a
future writer could omit it. The new INSERT guard closes that path. Missing,
unknown or unbound creation evidence fails closed. Ordinary detail reads reuse
the creation fact already loaded in bounded history; paginated/older histories
use the unique version-one lookup. No unbounded event replay is required.

Migration is additive (one function and trigger, no data rewrite). Test migration
compatibility against the preceding schema and exact old event shape. Reversal
removes only this guard; it does not erase policy facts or make old application
code safe for new orders. Stop new checkout and affected fulfillment before an
application rollback; retain the forward financial and audit history. No
non-test migration is authorized by this decision.

## Alternatives and consequences

Defaulting to unpaid when funding is absent would let new orders bypass payment.
Retrofitting historical reservations would change their original terms. Recording
POS settlement would introduce an extra writer and an unrelated sale.

This limited pilot admits one charge per web order. Uncertain, late, rejected or
unrecoverable effects require explicit review. A captured order cancelled later
retains its immutable financial facts and displays a review warning. There is
no automatic refund or return to stock. Web refunds and guest recovery beyond
the existing owner lifetime require separate decisions.

See [PAY-02 contract](../../engineering/pay-02.md). Manual accessibility evidence is tracked separately from native acceptance.
The existing WEB01-A11Y-E01 exception is not proof of PAY-02 accessibility. This proposal authorizes no release.
