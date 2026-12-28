# PAY-03B: local provider foundation

This increment is fictional, test-only and non-operational. It does not enable
Mercado Pago, external checkout, real sandbox, credentials, public ingress,
financial capture, refund, authoritative funding or production use.

## Ownership and contracts

Payments reuses its one intent per order, immutable operation receipts and
PaymentCommand economic identity. ProviderBinding freezes provider, SANDBOX mode,
receiver/application, policy, opaque binding reference and terms hash. Each
ProviderAttempt has a distinct opaque reference, immutable key/body/deadline and
the same PaymentCommand ID; a binding groups safe successive attempts. Resource
uniqueness includes provider, mode, receiver, kind and external ID, so duplicate
resources cannot be silently attributed to two attempts. Facts are append-only;
only local generation/knowledge and existing command projection can advance.

Orders records EXTERNAL_FULL_MP_FAKE_V1 terms through a server-only typed argument
when creating a new order. Existing HTTP payload shapes do not accept that
argument. Default SIMULATED_FULL_V1 and exact legacy creation forms keep their
meaning. Old facts cannot acquire external terms retrospectively. The pending
Orders funding identity is attached after the intent/binding, without a circular
foreign key. It has zero secured ARS. External delivery is blocked in B even if a
caller attempts to write a covered projection.

`payments.provider_service.prepare` requires explicit manage_provider permission,
an immutable order context, operation UUID and original reservation. Replaying
the same request returns the same accepted receipt, not evidence of payment.
The guest does not inherit this permission. No automatic role grants exist.
`dispatch` accepts a reviewed fake adapter and claims once before I/O.
`lookup` explicitly queries the original resource/reference without requiring a
live guest session, but still requires the staff provider capability. No worker
or unauthenticated integration endpoint is provided.

## Provider profile

The profile follows official [Checkout Pro create](https://www.mercadopago.com.ar/developers/es/reference/online-payments/checkout-pro/create-order/post),
[get](https://www.mercadopago.com.ar/developers/es/reference/online-payments/checkout-pro/get-order/get)
and [search](https://www.mercadopago.com.ar/developers/es/reference/online-payments/checkout-pro/search-orders/get)
references: online/manual Orders, automatic_async capture mode, X-Idempotency-Key,
`/v1/orders`, string money, receiver/application and explicit search pagination.
No Preferences or Checkout API transaction contract is substituted.

An immutable commercial line becomes one charged portion, quantity 1 with its
already-rounded line amount. Its title retains original quantity/unit; Orders
keeps EACH/base mg/snapshot unchanged. Exact line totals must equal the server
snapshot. Zero-priced lines remain in that snapshot without adding a charge item.
No float, caller-supplied amount or second rounding is accepted.

The fake peer's state lives only for the fixture lifetime. Reusing that peer with
a fresh adapter can model a local dispatcher interruption; it is not evidence
of provider durability across real process/host loss. Restore and external-store
recovery remain explicit C/F work, not a guarantee from an in-memory fake.

Only the fixed fictional payer fixture is used; there is no new contact form or
real PII storage. Response bodies are bounded; duplicate JSON keys, invalid dates,
non-finite numbers, contradictory identity/amount/status and ambiguous resources
fail safely. Sensitive provider extras are discarded, not logged. Navigation
links are validated on creation but not returned from the public receipt.

Creation returns Created, Rejected or Unknown; lookup returns Observed,
NotObserved or Unavailable. A request Rejected result is not an authoritative
unpaid/closed proof. Command protection therefore remains UNKNOWN until a
validated terminal unpaid order is observed. `failed` is not enough to establish
that a provider order is no longer payable. New attempt always requires a new
explicit local operation after all prior attempts are CLOSED_UNPAID.

REVIEW involving positive paid history does not clear automatically in B. A later unpaid response cannot erase
any positive paid amount in the immutable observation history, including stale
reads. Successor preparation checks that history as well as the latest projection.
Resolving that paid contradiction belongs to C's separately reviewed authority,
not GET. A verified terminal unpaid closure with no observed money still permits
an explicit successor, preserving the existing safe unpaid recovery case.
Prior-attempt state and paid history are rechecked before the dispatch claim and
again before I/O. A contradiction arriving after preparation or claim blocks
the send; a claimed command is not reset or blindly retried. No lock spans I/O.

The experimental 180-second margin is a local safety experiment, not a provider
TTL or SLA claim. A frozen TTL reserves a conservative dispatch margin; the
remaining original deadline is rechecked after the claim and before send.
Delayed sends stop instead of modifying the body/key or extending stock. Exact
provider TTL limits, method support and real latency remain PAY-03F checks.

Normalized CAPTURE_OBSERVED is knowledge only. It does not change financial
totals or authorize delivery. Old GET generations and old pending results cannot
erase later capture observations. Metadata and its corresponding Payment Audit
commit together; a failure remains recoverable by explicit lookup, never resend.

## Paid allocation contract

Inventory's scoped paid commitment preserves the original reservation ID,
deadline, allocation IDs/balances/quantities and an immutable evidence reference.
It creates no physical movement and holds availability after the initial deadline.
The explicit future Orders financial application must call this only after its
approved verification. B does not invoke it from provider observations.
Expiry winning first makes conversion impossible. A later timestamp or payment
cannot take goods from another buyer. Safety classification can still invalidate
allocations through the existing audited Inventory contract.

The integration actor is distinct from the original guest and cannot use general
Inventory/POS/refund capabilities. It is issued internally from a verified binding
and must never be constructed from HTTP body values. A scope is not a substitute
for future webhook authentication. Pickup duration, preservation/no-show and
late-payment resolution remain business decisions before external activation.

## Verification and phased work

Use the native isolated test_mira harness and approved additive migration plan.
Do not run against development mira. Backend covers contracts, persistence,
concurrency, migration compatibility, simulator and new/legacy order behavior.
Preserve strict required remote backend/frontend/Ubuntu toolchain checks and
native Apple Silicon engineering review under ADR-038. Local runs and exact
results are recorded in the external canonical evidence, not invented here.

C remains responsible for authenticated durable intake/ACK, authoritative
observations and funding application, PostgreSQL jobs/lease recovery and evidence
after session expiry. D adds approved contact/customer UI; E adds explicit
refund/dispute actions; F validates real sandbox/TTL/methods/restore only under
separate authority. B scenarios are mapped to the original 61 plus nine additions
in the private review evidence; partial foundations are not called full end-to-end
acceptance of later phases.

Rollback stops new fake policies and commands, retaining all identities/evidence.
Keep paid commitments safe and do not run old code over new terms. Reverse
migration tests do not authorize deleting operational facts, resets or non-test
migrations. Publication and integration require their own exact-content approvals.

## Independent-review fixes

PAY03B-R01 preserves the complete sanitized normalized input when resource
ownership conflicts. `resource_identity_conflict` is processing metadata, separate
from the original reason and economic observation. Replay checks the same input
identity and does not duplicate Audit. The foreign resource is never rebound.
Positive money and unresolved identity conflicts, including stale/zero-paid
conflicts, remain durable blockers for preparation and dispatch. A later unpaid
response does not clear that quarantine; B adds no resolution endpoint.

PAY03B-R02 revalidates the live Orders/Inventory subject on the original reservation
before claim and before send, under the unchanged Inventory-first protocol.
Order cancellation, released/invalidated allocations and original deadline or
snapshot mismatch block I/O when observed. The transaction commits before calling
the adapter. A post-claim rejection retains the original UUID, key, body and
uncertain claim; read-only lookup is allowed, never automatic POST replay.

The final local check cannot atomically include a remote action. Cancellation
after that check can still race a future send. Fake tests deliberately show this
remaining window without changing funding, consuming/recreating stock, delivering
an order or performing refunds. Real external cancellation belongs to C/E and is
not solved or enabled by this increment. No schema or dependency change is needed
for these review fixes; ADR-039 was accepted by the maintainer on 2026-12-28 for
local, fictional PAY-03B only. Publication and operational activation remain
separate approvals.
