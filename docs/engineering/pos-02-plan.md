# POS-02 — Local cash and settlement

- Status: In Progress
- Human owner: Mauro Harretche
- Technical owner: MIRA engineering
- ADR: ADR-031 (Proposed); ADR-030 acceptance explicitly authorized
- Date: 2026-11-30
- Authorization: grouped local architecture/implementation mandate; publication remains digest-bound and separate.

## 1. Problem and observable outcome

Extend the isolated POS engine into a complete fictional register session: opening, mixed-unit quotation, exact tender allocation, atomic local settlement, attributed return, cash movement, blind count and reviewed close. Every physical and financial effect must reconcile or roll back together. No real payment, refund, fiscal issue or trade is authorized.

## 2. Scope and ownership

POS owns registers, responsible operator assignment, sessions, immutable settlements/tenders, cash ledger, returns/refund allocations, counts, closing snapshots and financial operation identities. Catalog remains the commercial authority, Inventory the sole stock writer and Audit the attribution owner. No services, dependencies, global configuration or new worktrees.

## 3. Lifecycle and financial rules

Registers are explicitly administered. A partial unique constraint permits one OPEN/COUNTED session per register. The responsible operator may act on their session; another operator requires a separate supervisor capability in addition to the operation capability. Opening is represented exactly once by an OPENING ledger entry. OPEN permits financial activity; COUNTED freezes it; close requires explicit review of the latest count/version. Discrepancies require a reason. Counts and close snapshots append; CLOSED has no mutation path.

ARS uses bounded cent-exact Decimal strings. Tender applied amounts must equal a strictly positive authoritative quote total. Zero-total quotations cannot be settled in this increment and fabricate no tender. CASH received minus applied equals change; only applied money enters the ledger. CARD/TRANSFER/QR persist LOCAL_SIMULATED provenance, never provider IDs. Non-cash cannot give change. Every material command uses a global POS financial operation UUID and canonical actor/action/payload fingerprint. Identical replay returns its immutable outcome; any mismatch conflicts. Lookup absence never licenses resend.

## 4. Locking and atomicity

All financial writers acquire the existing Inventory pilot advisory gate first, then register/session, sale or quote rows, then Catalog's ordered Product/Variant locks. Inventory writers never call POS. Thus no session-before-gate reverse edge is introduced. Revalidate trusted principal, test destination, quote, tenders and open session; consume through an Inventory-owned narrow contract; save sale, immutable settlement, tenders, cash ledger and Audit in the same default transaction. No network calls occur inside it.

## 5. Compatibility and returns

Historical POS-01 sales and snapshots are unchanged. New settled sales use an explicit additive state/immutable settlement relation. The old confirmation path additionally requires a denied-by-default isolated legacy compatibility capability, granted only to explicit historical test fixtures; an ordinary cashier cannot bypass settlement.

Returns reference original sale lines and original consumed allocations. Cumulative per-line refunds equal HALF_EVEN(original rounded line amount × cumulative returned base quantity / original base quantity), minus previously returned cents. The final full return therefore equals the original line cents. Refunds are explicitly allocated against remaining original tenders. A zero-cent partial return has no fabricated refund allocation. Physical disposition is mandatory: NONE, PENDING_INSPECTION or UNSUITABLE. Returned stock is recorded by Inventory into a distinct QUARANTINE/BLOCKED return lot linked to the original allocation; it never reopens reservations or asserts historical supplier provenance. No automatic resale eligibility or release is added.

## 6. Files and contracts

Extend `pos/models.py`, `application.py`, `http.py`; add focused financial command/contract modules and migrations. Add narrow Catalog settlement reads and Inventory consumption/return commands; extend owner movement/Audit contracts and additive constraints. Extend Identity capability mapping/session surface and explicit URL/proxy allowlists. Extend POS API/client components, existing styles and native browser fixtures/scenarios. Add focused PostgreSQL/concurrency/HTTP/migration tests, frontend tests, operator runbook and ADR-031. Do not alter delivery tooling, dependency manifests, historical migrations or unrelated panels.

## 7. Security and recovery

Every financial write requires the existing fail-closed test_mira metadata and SQL guard, before transactions. Granular permissions authorize before identifier validation/existence. No role auto-assignment, Inventory administration inheritance, PII or provider credential fields. Persist pending operation/action identity before browser writes; malformed/lost outcomes remain blocked across reload and recover only by authorized GET. Financial history and supervisory visibility are independently authorized. Keep CSRF, session, loopback, host and proxy protections.

## 8. UI and accessibility

Retain Libro operativo's paper/ink/green/focus tokens, tabular amounts, native controls and 44px targets. The focal element is the authoritative total beside explicit tender review, not a dashboard of invented metrics. Clearly separate En edición, Registrado, local simulation, conflict and uncertainty. Register/session management and returns/counting follow the same ledger-like hierarchy. Test keyboard navigation, narrow wrapping, responsive layout and status semantics. Actual Chrome zoom and assistive technology need actual observations; otherwise remain explicit gaps.

## 9. Verification

Use only the native guarded PostgreSQL test_mira runner and exclusive lease. Focused tests cover all mandate cases: concurrent openings, ownership, missing/closed sessions, each tender/change/total/precision, stale quote/final-unit/mixed-unit races, UUID replay/mismatch, rollback after stock/ledger/Audit, historical compatibility, partial/full/mass returns/refund limits/quarantine, cash adjustments, blind variance/review, close races and closed immutability. Extend native desktop/mobile workflows and persisted domain/Audit reconciliation without weakening previous assertions; preserve workers=1, retries=0 and the real authentication expiry barrier. Run full relevant Django, engineering, lint, typecheck, Vitest, build and both audits.

## 10. Acceptance and rollout

One complete fictional opening → sale → return → count → close journey reconciles exact cash, tenders, physical quantities and attribution, with no duplicate effect under replay/concurrency. Additive migrations preserve old rows without fabricated financial history and are applied only by the test runner. Non-test rollout needs separate backup/compatibility, security and operational approvals. Recovery preserves ledgers and uses explicit compensating entries/forward fixes, never resets or history edits.

## 11. Evidence and delivery

External private evidence records commands and actual results, integrity and limitations. Prepare one complete patch, inventory/tree and canonical manifest through the trusted baseline tool; request only its exact publication approval. No commit, push, PR, merge, deployment or non-test migration is authorized by this plan.
