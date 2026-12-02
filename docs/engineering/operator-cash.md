# Isolated cash sessions and local settlement — POS-02

This is a fictional test_mira-only workflow. No real trade, payment/refund execution, fiscal document or non-test migration is authorized. CARD, TRANSFER and QR mean LOCAL_SIMULATED records, not provider confirmations. Never enter card numbers, bank details, real supplier/customer information or payment credentials.

## Operator workflow

1. An authorized register administrator creates an explicit fictional code/name and assigns an active operator ID. This grants no capabilities. A register with an active session cannot be reassigned/deactivated.
2. Consult assigned registers/sessions and open the selected register with exact ARS opening cents. Only one active session exists. The opening is entered once in the cash ledger.
3. Build a mixed EACH/manual-mass cart in Caja. Consult the authoritative quote, review its prices and enter up to four distinct local tender types. Review quote and tenders explicitly. CASH received can exceed applied; the difference is change, not revenue. Non-cash must exactly match applied. A zero-total quote cannot be settled.
4. Confirm one atomic local settlement. The UI displays the immutable internal sale, Inventory trace and local simulated status; it is not proof of external payment. The former unsettled confirmation is only an independently permitted isolated compatibility path, not a cashier bypass.
5. For a return, consult the original sale/financial history. Select quantities in original accounting units (G accepts three exact decimal places), explicit physical disposition and, if physical, an active destination location. Obtain a server preview, allocate that exact amount among remaining original tenders, review and confirm. Current prices are irrelevant. Physical stock is quarantined/blocked and the general status command cannot release it. Closed original sessions are never changed; a cash refund belongs to the currently open session.
6. Record justified cash deposits/withdrawals. Corrections append compensating entries; there is no historical edit/delete operation.
7. Enter a blind cash count. It freezes further financial activity in that session. An independently authorized closer consults the latest count, reviews expected versus counted, supplies an explanation for variance and explicitly closes. Recounting appends; closing snapshots do not change.

Use dot-separated two-cent monetary strings such as `0.00`; never floats/exponents. Expected cash is OPENING + CASH_SALE + DEPOSIT - CASH_REFUND - WITHDRAWAL. Opening is not added a second time from the session field. Only applied cash and cash refunds affect that balance. The final cumulative full return equals the original line cents under ADR-031's HALF_EVEN proration; a zero-cent return increment has no fabricated refund.

## Permissions and API

Independent denied-by-default `pos.*` capabilities: `manage_register`, `open_cash_session`, `read_cash_session`, `settle_sale`, `move_cash`, `return_sale`, `count_cash`, `close_cash_session`, `supervise_cash`, `read_financial_history`, `recover_financial_operation`, and restricted `confirm_legacy_unsettled`. Existing discovery/quote/sale/history capabilities retain their separate meaning. Another responsible operator's session requires supervision as well as the operation permission. The server freshly reauthorizes every endpoint; session signals do not grant authority. A cashier inherits no Inventory administration permission.

All routes below are relative to `/api/v1/operator/pos`; no generic proxy is added:

| Route | Method and capability | Contract |
| --- | --- | --- |
| `/registers` | GET read_cash_session; POST manage_register | Explicit register/assignment; update requires ID/version; material POST requires operation_id |
| `/sessions` | GET read_cash_session; POST open_cash_session | Assigned session list; register ID and opening ARS |
| `/sessions/{id}` | GET read_cash_session | Scoped state/version/count; expected/ledger or review only with independent history/close permission |
| `/sessions/{id}/movements` | POST move_cash | operation_id, DEPOSIT/WITHDRAWAL, amount_ars, reason, expected_version |
| `/sessions/{id}/counts` | POST count_cash | operation_id, counted_ars, expected_version; freezes session |
| `/sessions/{id}/close` | POST close_cash_session | operation_id, latest count_id/version, explicit reason/review |
| `/settlements` | POST settle_sale | operation_id, session_id, quote_id and exact tender allocations; atomic checkout |
| `/sales/{id}/return-preview` | POST return_sale, read-only | Explicit original lines, quantity/unit, disposition/location; returns exact amount and state digest without persistence |
| `/returns` | POST return_sale | operation_id, session_id, sale_id, preview expected_return_state, same lines, explicit original-tender refunds and reason |
| `/return-locations` | GET return_sale | Bounded explicit active physical destinations, no Inventory write grant |
| `/financial-history` | GET read_financial_history | Bounded 50-entry settled-sale keyset page with optional after cursor |
| `/sales/{id}/financials` | GET read_financial_history | Immutable original sale, settlement/tenders and bounded prior returns |
| `/financial-operations/{id}` | GET recover_financial_operation | Only this actor's saved matching material command outcome |

Unknown fields/duplicate query parameters, numeric JSON money, overprecision, unknown tenders and provider-ID fields are rejected. Material operation identities bind actor/action/payload; identical replay yields the saved outcome, changed input conflicts. A session/history GET never confirms a previously uncertain write. Absence in operation lookup never permits blind resend. The UI persists pending UUID/action across reload and disables another financial command until matching recovery; do not erase browser state as a recovery method.

## Data and native verification

See ADR-031 and `pos-02-plan.md`. Apply additive migrations only through the guarded Django test runner against existing isolated test_mira; never run manual/non-test migrations as part of this workflow. The existing Inventory pilot gate is first in every financial writer, before session/quote/Catalog/Inventory row locks. No external payment call occurs inside a transaction. Historical POS-01 unsettled rows receive no synthetic settlement, tender, cash session or ledger backfill.

The native LiveServerTestCase owns frontend/browser lifecycle and fictional fixtures. Keep workers=1, retries=0, the real 30/60s login barrier and final physical/financial/Audit reconciliation. Exact local test results belong to canonical evidence, not a permanent claim in this runbook. Viewport testing does not stand in for real Chrome zoom or screen-reader acceptance. No migration, integration or dependency result authorizes production operation.

## POS-03 recovery and simulated peripherals

See [peripheral workflow](operator-peripherals.md) and Proposed ADR-032. Pending material commands are actor-bound in same-origin persistent browser storage, coordinated with Web Locks and freshly checked sessions. A tab or actor change never discards the unresolved identity. Neither a missing lookup nor a receipt/history read proves a failed write. Printer/drawer commands are independently authorized operational effects outside the financial/Inventory gate; failures cannot undo settlement. No physical device is verified by these simulators.
