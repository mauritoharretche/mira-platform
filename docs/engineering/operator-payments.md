# PAY-01 operator payment simulator

Test-only pilot: no real provider, funds, customer payment API or POS cash effect.
ADR-036 remains Proposed. The existing test destination/connection guards apply;
never enable this workflow against development or production data.

## Operator journey

Open an owned internal order in Pedidos. Consult the simulated payment state,
review the original order version/amount and explicitly create an intent. This
attaches a funding requirement: internal fulfillment now requires full confirmed
simulated coverage. Creating or accepting a command is not capture confirmation.

Select a deterministic scenario and create an attempt, then explicitly execute
its queued command once. APPROVE observes capture, REJECT observes rejection,
PENDING needs explicit simulated resolution, LOST persists the fictional effect
without returning its observation, and INTERRUPTED persists it before simulated
delivery interruption. Consult UNKNOWN/DISPATCHING by identity; never resend.

An uncertain HTTP response persists the actor, request and operation identity
across reload/tabs. Select its original order and consult the pending receipt.
A matching accepted receipt establishes acceptance only. Consult the separate
economic evidence explicitly to establish its current simulated outcome. A common
payment/order GET does not acknowledge a pending POST. A bound immediate rejection
requires explicit review before another decision; the refund draft is retained.

After a capture, request a positive exact partial/full refund with a fictional
reason. Pending or uncertain refunds retain their refundable capacity; neither
query nor timeout releases it. Refunds do not modify physical stock. Register a
reconciliation to compare immutable local/simulator records. NOT_OBSERVED fees
and settlement are not zero and are not proof of external settlement.

If an accepted dispatch remains unresolved and its simulator resource is absent,
preserve the receipt and economic identity, leave the command UNKNOWN and request
authorized technical review. The reviewer must inspect durable command/inbox/
Audit facts under the native test guards. Do not delete pending browser state,
substitute another actor, reset databases, manufacture rejection or issue another
charge to escape the block. No UI action grants that escalation authority.

## Closed HTTP contract v1

All routes are same-origin under `/api/v1/operator/payments`; native session,
CSRF, Origin and operator/test isolation remain in force.

| Route | Capability | Contract |
|---|---|---|
| GET `/orders/{id}` | `payments.read_payment` | Owned internal order; `{intent: null | DTO}`; no query parameters |
| GET `/operations/{id}` | `payments.recover_payment` | Immutable owned accepted receipt; absence is not proof of failure |
| POST `/commands` | Action-specific below | `{operation_id, action, payload}`; canonical UUID and closed fields |

| Action | Independent capability | Payload fields |
|---|---|---|
| intent | manage_payment | order_id, expected_version |
| attempt | manage_payment | intent_id, scenario |
| refund | refund_payment | intent_id, amount_ars, reason, scenario |
| dispatch / recover | simulate_payment | command_id |
| notify | simulate_payment | command_id, event_id, revision |
| advance | simulate_payment | command_id, state (`CAPTURED` or `REJECTED`) |
| reconcile | reconcile_payment | intent_id |

Authorization precedes identifier normalization and subject lookup. Permissions
are never assigned automatically. The server does not require read permission as
a prerequisite to authorized command acceptance. The UI requires a consultable
state for its guided workflow and hides unavailable controls. Recovery belongs to
the initiating actor and independent recover permission, not another operator.

Money is a canonical two-decimal positive ARS string, bounded at 999999999999.99;
versions are canonical positive integer strings. No float parsing, zero charge or
browser-supplied charge amount is accepted. Scenario/action fields are closed.

HTTP 200 receipts say `command_outcome: ACCEPTED` and
`financial_result: NOT_ESTABLISHED_BY_ACCEPTANCE`. Only matching immutable request
identity can acknowledge that receipt. Immediate business 409 can include a
request-bound `rejection` with `status: REJECTED` if acceptance did not persist.
Errors after accepted work have no such rejection. 403/404/500 or unreadable
responses do not authorize financial resubmission.

## Local verification and boundaries

Use the approved native Django runner, existing test_mira, locked runtimes,
workers=1/retries=0 and real 30/60-second login barrier. Payments extends the
existing orders-journey, with no extra scenario or authentication. Confirm original
OrderOperation attribution plus funding-event attribution to PaymentEvent/Audit;
reconcile economic IDs, held/refunded totals and Inventory/POS invariants.

Do not run standalone Playwright, use SQLite, create a second test environment,
change the shared advisory lock, add external credentials or modify the public
storefront to demonstrate payments. WEB01-A11Y-E01 remains an explicit debt before
operational release and customer-interface reuse; this staff-only increment does
not claim to resolve it. Real providers, fiscal/accounting treatment, disputes,
retention and production operations remain separate decisions.
