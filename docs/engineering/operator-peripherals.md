# POS-03 — Isolated peripheral-assisted operation

All operation is fictional and restricted to the guarded native `test_mira` runner. Nothing here authorizes real trading, physical commands, payment, fiscal issuance, deployment or non-test migrations. See Proposed ADR-032, accepted ADR-029/030/031 and the POS/cash runbooks.

## Operator workflow

1. Consult the assigned register/session and peripheral diagnostics. CONFIGURED means a record exists; CONNECTED means a simulated connection was explicitly selected. Every device and output remains SIMULATED and physically_verified=false. No browser transport, shell, USB, serial or network command is issued.
2. Use the dedicated reader input. Enter terminates one bounded printable frame; ordinary manual entry remains possible. Identical codes with different event identities are legitimate separate scans; a repeated event identity is not. The queue is bounded (32 pending, 1000 identities per explicit batch), rejects overflow and can be reset only deliberately with no pending/cart/quote work. There is no timing debounce. Quick EACH addition is explicit; a scan never authorizes a financial action. Checkout disables/discards late scan results.
3. For mass, select manual or a configured simulated scale. Enter exact net/resolution and optional paired gross/tare. Capture and review explicitly before adding the observation. Device input requires stability and a connected matching generation. Disconnection invalidates earlier captures even after reconnection. Technical freshness is 120 seconds, future tolerance five seconds; neither means legal accuracy. Resolution is one, two or five times a decimal power in integer milligrams, from 1 through 1000000 mg. Re-quotation and confirmation validate freshness; expired observations need explicit recapture, never a refreshed timestamp on an old reading.
4. Catalog owns PLUs (`PLU:NAMESPACE:digits`, namespace at most 12 uppercase identifier characters, code 1–8 ASCII digits, leading zeros significant). Configuration is explicit and denied by default. SKU/barcode/PLU collisions fail closed. At most 32 explicit fictional label profiles define non-overlapping prefix, identifier/measurement widths, exact G/KG scale and optional MOD10 check digit. No universal GS1 prefix, PLU or embedded-price meaning is assumed. Extracted quantity is a proposal requiring capture/review. Catalog prices remain authoritative.
5. Review quote and local simulated tenders, then settle once. No offline commitment. A pending financial UUID/action/context is preserved in same-origin localStorage and protected by an exclusive Web Lock. Both sending and accepting a result freshly verify the authenticated actor. Other tabs block; another operator receives an opaque notice, never a protected result. Unsupported storage/locks or malformed legacy state fail closed. This is browser coordination, not the server transaction authority and not cross-device coordination.
6. Prepare the deterministic internal receipt explicitly. GET never creates one. The immutable sale/settlement/register snapshots retain historical prices, quantities, actor and local tender/change attribution. The notice is NON-FISCAL · TEST OPERATION · NOT PROOF OF REAL PAYMENT. No CAE/provider authorization is invented.
7. A simulated output has REQUESTED → SUBMITTED → CONFIRMED / FAILED / UNKNOWN events. Submission is not physical execution. A lost communication response preserves its operational UUID; consult the actor-bound operation by GET. A known UNKNOWN job can also be restored from actor-scoped output history after reload. Review it and record an explicit simulated observation before a reprint. Reprint appends a successor to the same receipt; it never creates a sale, settlement, tender, cash entry or stock movement. History and pending communication identity are distinct; a history read cannot silently clear uncertainty.
8. An authorized manual drawer request needs a reason and assigned register. A cash-sale-associated request additionally requires that register's own CASH settlement. Either is SIMULATED; neither changes the cash ledger. A drawer command cannot contain arbitrary hardware bytes or shell input.

## Recovery and escalation

Never automatically resend an uncertain POST or clear browser storage to unlock it. API absence, network failure, session expiry, missing operation lookup, tab closure and logout are not proof of rollback. Reauthenticate as the original operator and consult the saved operation identity. Only a matching authorized result reconciles that command. Other operators cannot inspect it. If still unresolved, keep the block and escalate to a separately authorized maintainer investigation of that UUID and immutable server records; do not improvise a replacement financial command, manual stock correction or storage deletion. Cross-device pending-state discovery and durable workstation recovery remain limitations; server UUID idempotency still applies.

## HTTP and authorization

All paths are under `/api/v1/operator`. Native session, CSRF, exact loopback proxy allowlist and no-store responses apply. Authorization precedes protected parameter/existence checks. Monetary/quantity/version fields are strings, operation/device/receipt IDs canonical UUIDs; unknown fields and duplicate query parameters are rejected. Every endpoint freshly reauthorizes; session capability signals never grant access.

| Path | Methods | Independent capability |
| --- | --- | --- |
| `/pos/peripherals` | GET / POST | read_peripheral / manage_peripheral |
| `/pos/peripherals/{id}/connection` | POST | manage_peripheral |
| `/pos/measurements` | POST | capture_measurement |
| `/pos/sales/{id}/receipt` | GET / POST (prepare) | print_receipt (both methods) |
| `/pos/outputs` | GET / POST | read_peripheral / print_receipt or open_drawer for the specified kind |
| `/pos/outputs/{id}/resolve` | POST | resolve_peripheral |
| `/pos/peripheral-operations/{id}` | GET | read_peripheral, own actor only |
| `/catalog/pos-lookups` | POST | catalog.manage_pos_lookup |
| `/pos/label-profiles` | POST | manage_peripheral |
| `/pos/scans` | GET | existing pos.read_product |

Configuration does not grant capabilities. Register ownership scopes diagnostics/actions, with independently authorized supervisor access where supported. Output history remains actor-bound and bounded to 50 UUID-keyset items. Reprint history per receipt is bounded to 1000 jobs. Operational identities bind actor/action/payload in one atomic transaction and Audit; an audit failure rolls back that operational command only. Printing occurs outside the unchanged Inventory advisory lock protocol. Its joined reads lock only the device/receipt, not related financial register/session/sale rows. A concurrent NOWAIT regression verifies this boundary.

## Data and verification

Additive migrations introduce Catalog PLUs, peripheral configuration/captures/receipts/output events and operational Audit, with uniqueness constraints for UUID replay, reprint successors and event sequence. No historical stock/sale/settlement is inferred or rewritten. Uncommitted pre-POS-03 mass quotations have no capture linkage and are rejected at confirmation until the operator explicitly captures/requotes; no measurement is backfilled. Only the authorized native Django runner may apply them to isolated `test_mira`. Non-test rollout and backups require separate approval. Roll back functionality by disabling the surface; preserve receipts, commands, captures and Audit, using reviewed forward migrations rather than deleting history.

Native E2E retains workers=1, retries=0 and the real 30/60-second login barrier: 26 scenarios and 29 reserved logins per project. It verifies existing domain reconciliation plus simulated hardware, disconnection/recapture, unknown output restoration, explicit reprint and lost financial/output responses across reload, tabs, expiry and identity changes. Dependency and performance results belong to the actual local evidence, not a permanent claim here. Local performance uses a bounded fictional dataset and two independent cashier connections; it does not establish production throughput. Keep the existing Vite warning visible and report measured test/CLI durations without attributing all startup cost to that warning.

## Physical POC — pending separate approval

| Equipment / environment | Information required | Explicit POC evidence |
| --- | --- | --- |
| Scanner | Exact model, interface, OS, code symbology, terminator/configuration | Repeated/rapid/manual input, duplicate events, focus, modal/checkout behavior, disconnect/reconnect |
| Scale | Exact model, approved legal class/resolution, protocol manual, stability/validity framing, calibration/verification records | Net/gross/tare, unit conversion, stale/future/disconnected observations, explicit capture review; qualified metrological validation |
| PLU/labels | Actual issuing organization, namespace, documented prefix/width/check digit/unit | Known valid/invalid examples, collision rejection, no embedded-price override |
| Printer | Model, interface, driver, paper width and status protocol | Submitted versus physically inspected output, unknown/failure/reprint trace and no financial effects |
| Drawer | Model, activation mechanism, compatibility and safety interlocks | Authorized reason/register, safe physical observation, no cash ledger side effect |
| Workstation | OS/version, browser/version, connection policy and privileges | Keyboard, permissions/transport limits, zoom, screen reader, connection loss, cleanup |

No model or physical interoperability is verified yet. Browser WebUSB/WebSerial support and permission/lifecycle constraints differ by OS/device/browser; selecting a transport or local bridge requires model-specific documentation, evidence and separate approval. No new service is assumed.

## References and unresolved operational risks

- [GS1 variable-measure guidance](https://support.gs1.org/support/solutions/articles/43000734396-what-is-a-variable-measure-trade-item-) and [General Specifications](https://ref.gs1.org/standards/genspecs/): identification/measure encodings depend on the application and regional issuing organization. The fictional parser is not GS1 certification.
- [Argentina Resolution 25/2025](https://www.argentina.gob.ar/normativa/nacional/resoluci%C3%B3n-25-2025-410061/texto): software milligram accounting is distinct from scale resolution, model verification and legal metrology. No compliance claim.
- [WCAG 2.2](https://www.w3.org/TR/WCAG22/): keyboard, labels, focus, status, text enlargement and reflow are verification targets; partial testing does not establish conformance.
- [Web Locks](https://developer.mozilla.org/en-US/docs/Web/API/Web_Locks_API) and [storage events](https://developer.mozilla.org/en-US/docs/Web/API/Window/storage_event): supported secure-context, same-origin browser coordination only.

Production settings, staging, backup/restore, staff access/MFA, security verification, physical inventory acceptance, returned-stock inspection/release, physical hardware POC, fiscal/metrological validation and outstanding manual accessibility checks remain future work, not approval for OPS-01. The private technical-development source document was unavailable; private source material must not be copied into public artifacts.
