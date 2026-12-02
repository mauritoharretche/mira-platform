# ADR-031: Isolated cash sessions, local settlement and returns

- Status: Accepted
- Date: 2026-11-30
- Human owner: Mauro Harretche
- Technical owner: MIRA engineering
- Accepted by the maintainer on 2026-12-01 under the consolidated POS-03 mandate after review against merged POS-02 (PR #33). Acceptance does not authorize publication, deployment, real trade or non-test migrations.

## Context and ownership

POS-01 supplies immutable unsettled sales, authoritative quotes and atomic Inventory consumption. POS-02 extends the same module with explicit registers/assignments, cash sessions, immutable settlements/tenders, ledger, returns/refunds, counts and closing snapshots. A separate payment service or ledger writer would add no value to this isolated pilot and is rejected. Catalog remains commercial authority, Inventory alone changes physical stock, Identity controls independent permissions and Audit owns attribution. No cross-module ORM mutation or external provider call occurs.

Every new financial write uses POS-01's fail-closed metadata and SQL test_mira guard before transactions, including direct application calls. Native session/CSRF/host/proxy/database controls remain unchanged. No runtime flag alone authorizes real trade. All CARD/TRANSFER/QR entries and refund allocations carry LOCAL_SIMULATED provenance, without provider authorization IDs, card/bank data or customer identities. CASH is also a fictional local record, not a production payment confirmation. Fiscal and provider payment state are separate future concerns.

## Sessions and money

Registers have explicit code, name, responsible actor assignment, active flag and expected version. Assignments reference existing active Identity operators without granting permissions. Active sessions prevent register reassignment/deactivation. A partial unique constraint permits one OPEN/COUNTED session per register. Sessions carry their immutable responsible actor; other operators require the independent supervision capability in addition to the requested action permission.

Lifecycle: OPEN permits settlement, return and justified cash movement; a blind count transitions to COUNTED and freezes those writers; an explicit review closes to CLOSED. Recounts append observations with increasing session versions. Closing requires the latest count/version, a separate closing capability and a discrepancy explanation when nonzero. This freeze removes a sale/refund-versus-close gap rather than repairing a stale closing total. Closed sessions have no update/reopen path. No mandatory second human is invented; separation is by explicitly assigned capabilities.

ARS input is a canonical bounded string with two decimal places, never a float or implicit monetary rounding. Each applied, received, refund, count and aggregate session amount is technically bounded to 999999999999.99. Zero opening/count is valid. New settlement totals must be strictly positive; a positive mass price can round a tiny quote to zero, but that quote is not settled and no payment is fabricated. Negative totals are rejected.

A settlement has one to four distinct CASH/CARD/TRANSFER/QR allocations whose applied amounts exactly equal the revalidated quote total. CASH received = applied + change. Non-cash received = applied and change = zero. Change never enters revenue or the cash ledger. One OPENING ledger entry is authoritative; the opening amount on the session is a snapshot, not an additional inflow. Expected cash is the sum of IN minus OUT ledger amounts: opening + applied cash sales + deposits - cash refunds - withdrawals. Non-cash never changes it. Balances cannot go negative or overflow.

## Atomicity and idempotency

All financial writers acquire the existing pilot Inventory advisory transaction gate before register/session locks, then sale/quote and ordered Catalog Product/Variant locks. Existing Inventory and Procurement lock directions remain one-way. Quotation takes the same gate. Cancellation locks only a quote and never then requests Inventory. No writer takes the reverse session-to-gate edge; no network call occurs under transaction locks.

Settlement reauthorizes, locks an OPEN assigned session, validates the owned quote and exact tenders, rechecks commercial snapshots/expiry, then invokes Inventory's narrow settlement consumption command. Sale/lines, terminal reservation, immutable settlement/tenders, cash ledger, session version and owner Audits commit or roll back in one transaction. No pair of independent HTTP writes simulates checkout.

Every material financial command uses one global POS operation UUID with canonical actor/action/normalized-payload SHA-256 and an immutable result. Same request replay returns that outcome even after later session changes; changed actor/action/payload conflicts. Legacy sale operation identities cannot be reused as financial identities or vice versa. Read-only recovery is independently authorized and actor-bound. Absence is not proof of failure. The UI persists the pending action/UUID before sending and blocks another financial write after lost/malformed success, including reload; it never automatically retries POST. Only a matching committed operation result can clear uncertainty, not a session or history GET.

## Compatibility

Historical POS-01 Sale/SaleLine snapshots remain unchanged; no tender, session, timestamp or opening balance is backfilled. New sales use the explicit COMMITTED_LOCALLY_SETTLED / LOCAL_SIMULATED pair and a one-to-one immutable settlement relation. The legacy route additionally requires denied-by-default `confirm_legacy_unsettled` capability and retains the test-only guard. Only explicit historical test accounts receive it. Ordinary settlement cashiers cannot use it to bypass sessions/tenders. Historical unsettled sales have no simulated payment to refund through POS-02.

## Returns and physical safety

A return references original sale lines and tenders, original accounting units/base quantities and original rounded ARS amounts. Cumulative quantity cannot exceed the sold quantity. A read-only POST preview computes exact server amounts and remaining original tenders without creating an operation, reservation or Audit; its state digest binds the existing return quantities/amounts and exact requested lines, quantities, units, dispositions and destinations. Confirmation compares it under the same gate and sale lock. Concurrent changes require a new explicit preview. Final refund allocation must exactly equal that recalculated total and cannot exceed any original tender's remaining applied amount.

Cumulative line entitlement is HALF_EVEN(original rounded line cents × cumulative returned base quantity / original sold base quantity), at precision 60. Subtract earlier refunded cents to obtain this return's amount. The final full return equals the original line cents. A zero-cent measured increment creates no artificial refund allocation. Prices are not read again. A cash refund uses the authorized currently OPEN session; an original closed session/snapshot is untouched. Original sales and consumed reservations remain immutable.

Disposition is mandatory: NONE means no physical movement; PENDING_INSPECTION creates quarantine stock; UNSUITABLE creates blocked stock. Physical returns require an explicit active destination location. Inventory validates consumed source allocations, bounds cumulative physical returns, creates a distinct current return observation/lot, a positive RETURN movement, allocation links and Audit, all inside the outer return transaction. It does not claim supplier/manufacturer or unknown expiration provenance. The source lot, original exits and reservation remain unchanged. The generic status command cannot reactivate a returned lot. A future approved food-safety verification/release contract is required; no release shortcut is supplied here.

## Reconciliation, security and rollout

A closing snapshot preserves opening, ledger breakdown, expected/count/variance, exact sales/return totals, tender breakdown, actors/timestamps and review explanation. Blind entry-only readers cannot see expected cash before authorized review. Supervisory/history access is separate. Financial records have no public editing/deletion API; privileged direct SQL is outside these application guarantees. There is no cryptographic ledger or full accounting valuation claim.

Additive schema/constraints preserve prior migrations and data meanings. No destructive backfill, fabricated history or automatic staff grants. Test migration compatibility only through the native isolated runner. Production schemas, backup/preservation/rollout, money handling, metrology, fiscal/tax rules and deployment require separate decisions and qualified review. Recovery preserves operation identities/ledgers and uses explicit compensating deposits/withdrawals or reviewed forward fixes, never resets or historical edits.

Required verification covers concurrency, rollback after consumption/ledger/Audit, exact mixed tenders/change, old compatibility, mass rounding, return limits/quarantine, blind variance, closing races, denial and non-test fail-closed checks, native desktop/mobile workflows and domain/Audit reconciliation. Partial viewport/contrast tests do not imply full WCAG compliance or actual Chrome zoom. Report unperformed manual checks explicitly. Publication requires the exact canonical manifest approval, four CI successes and separate SHA-bound merge approval under ADR-018; none is granted by this ADR.
