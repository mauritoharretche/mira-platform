# Architecture Decision Log

| ADR | Topic | Status | Date |
|---|---|---|---|
| [ADR-011](adr/ADR-011-technology-stack-selection.md) | Engineering stack selection | Accepted | 2026-11-06 |
| [ADR-012](adr/ADR-012-modular-monolith-boundaries.md) | Modular monolith and API boundaries | Accepted | 2026-11-06 |
| [ADR-013](adr/ADR-013-minimal-identity-and-access.md) | Minimal internal identity and access | Accepted | 2026-11-06 |
| [ADR-014](adr/ADR-014-catalog-authorization-and-transactional-audit.md) | Catalog authorization and transactional audit | Accepted | 2026-11-07 |
| [ADR-015](adr/ADR-015-catalog-categories-and-activation.md) | Catalog categories, activation and typed change audit | Accepted | 2026-11-07 |
| [ADR-016](adr/ADR-016-catalog-pricing-foundation.md) | Internal Catalog pricing foundation | Accepted | 2026-11-07 |
| [ADR-017](adr/ADR-017-catalog-commercial-measurement.md) | Catalog commercial units and measurement specification | Accepted | 2026-11-07 |
| [ADR-018](adr/ADR-018-reviewed-delivery-automation.md) | Reviewed delivery automation and SHA-bound integration | Accepted | 2026-11-08 |
| [ADR-019](adr/ADR-019-inventory-stock-movements.md) | Inventory accounting and stock movements | Accepted | 2026-11-08 |
| [ADR-020](adr/ADR-020-same-origin-operator-workflow.md) | Same-origin operator workflow and native sessions | Accepted | 2026-11-08 |
| [ADR-021](adr/ADR-021-operator-catalog-navigation-and-classification.md) | Operator catalog navigation, classification and activation | Accepted | 2026-11-09 |
| [ADR-022](adr/ADR-022-runner-controlled-interactive-demo.md) | Native-runner-controlled interactive demonstration | Accepted | 2026-11-09 |
| [ADR-023](adr/ADR-023-operator-variant-management.md) | Operator variant management | Accepted | 2026-11-16 |
| [ADR-024](adr/ADR-024-operator-variant-pricing.md) | Operator variant pricing | Accepted | 2026-11-17 |
| [ADR-025](adr/ADR-025-operator-variant-measurements.md) | Operator variant measurement declarations | Accepted | 2026-11-18 |
| [ADR-026](adr/ADR-026-procurement-purchasing-and-receipts.md) | Procurement purchasing and goods receipts | Accepted | 2026-11-22 |
| [ADR-027](adr/ADR-027-inventory-lots-locations-fefo.md) | Physical lot attribution and FEFO | Accepted | 2026-11-24 |
| [ADR-029](adr/ADR-029-measured-inventory-and-counts.md) | Exact measured inventory, physical counts and losses | Accepted | 2026-11-24 |
| [ADR-028](adr/ADR-028-commercial-inventory-reservations.md) | Commercial inventory and transactional reservations | Accepted | 2026-11-24 |
| [ADR-030](adr/ADR-030-isolated-retail-sales-engine.md) | Isolated retail sales engine | Accepted | 2026-11-25 |
| [ADR-031](adr/ADR-031-local-cash-and-settlement.md) | Isolated cash sessions, local settlement and returns | Accepted | 2026-11-30 |

| [ADR-032](adr/ADR-032-simulated-pos-peripherals-and-recovery.md) | Simulated POS peripherals, fresh captures and browser recovery | Accepted | 2026-12-01 |

| [ADR-033](adr/ADR-033-secure-operational-foundations.md) | Local secure operational foundation | Accepted | 2026-12-02 |
| [ADR-034](adr/ADR-034-isolated-omnichannel-orders.md) | Isolated omnichannel orders | Accepted | 2026-12-03 |

| [ADR-035](adr/ADR-035-isolated-natural-storefront.md) | Isolated Natural Editorial Storefront | Proposed | 2026-12-03 |
| [ADR-036](adr/ADR-036-isolated-payments-and-reconciliation.md) | Isolated Payments, durable evidence and reconciliation | Proposed | 2026-12-16 |
| [ADR-037](adr/ADR-037-storefront-simulated-funding.md) | Full simulated funding for new guest orders | Proposed | 2026-12-18 |
| [ADR-038](adr/ADR-038-ubuntu-ci-local-darwin.md) | Ubuntu CI and local Apple Silicon verification | Accepted | 2026-12-23 |
| [ADR-039](adr/ADR-039-mercadopago-provider-foundation.md) | Isolated Mercado Pago provider foundation and paid allocation contracts | Accepted | 2026-12-27 |
| [ADR-040](adr/ADR-040-durable-fictional-provider-reconciliation.md) | Durable fictional notification intake and provider reconciliation | Accepted | 2026-12-28 |

See `adr/ADR-TEMPLATE.md` for the required format.

ADR-029 acceptance was authorized by the maintainer on 2026-11-25 after reviewing the integrated implementation. ADR-030 was accepted under the explicit POS-02 mandate on 2026-11-30 after reviewing the merged implementation. Publication, merge and non-test operation remain separate approvals.

ADR-031 acceptance was authorized under the consolidated POS-03 mandate on 2026-12-01 after comparison with the merged POS-02 implementation. ADR-032 was accepted under the explicit OPS-01 mandate on 2026-12-02 after comparison with merged POS-03; publication, merge, physical hardware and non-test operation remain separate approvals.

## ADR-033 — secure operational foundations

Accepted under the explicit ORDERS-01 mandate after review of merged OPS-01
(PR #35) and its successful four-job post-merge CI, run `46994435253`, attempt 1.
Fail-closed future environments, disabled remote operator,
non-root locked packaging, bounded private telemetry and fictional native
backup/restore verification. No deployment or commercial activation approval.
See [ADR-033](adr/ADR-033-secure-operational-foundations.md).

ADR-034 was accepted under the explicit WEB-01 mandate after checking the merged ORDERS-01 tree and all four post-merge jobs in run47151394372, attempt1. Acceptance covers existing isolated internal operator behavior only, not storefront or non-test activation.

## ADR-038 — Ubuntu CI and local Apple Silicon verification

Accepted by Mauro Harretche on 2026-12-23 under the explicit CI-03 final candidate
consolidation decision. Backend Ubuntu, frontend Ubuntu and toolchain Ubuntu x64
remain required remotely; native macOS ARM64 engineering validation moves to
local review. Only the historical remote job set and Darwin verification location
are amended; all other ADR-018 protections remain. Acceptance does not authorize
publication, Gate B settings changes, merge or deployment. The existing four-check
execution gates remain in place until the separately approved coordinated transition.

## ADR-039 — isolated provider foundation

Accepted by Mauro Harretche on 2026-12-28 after favorable independent review,
including PAY03B-R01/PAY03B-R02. Acceptance is limited to local provider contracts,
fictional REST transport, persistent economic identity, idempotency, uncertain
recovery, immutable evidence and original-reservation protection in PAY-03B.
The creation date remains 2026-12-27. The residual race between final local
validation and a future remote action remains documented. PAY-03C, real financial
operations, public exposure, publication, deployment and non-test migrations
require separate authorization.

## ADR-040 — durable fictional intake and reconciliation

Accepted by Mauro Harretche on 2026-12-29 after favorable final independent
review of PAY-03C, R01/R02 and their recovery edge cases. The creation date remains
2026-12-28. Acceptance covers local fictional authenticated durable intake,
deduplication, PostgreSQL jobs/leases/fencing, fake GET recovery, atomic local
reconciliation, immutable evidence, quarantine, Audit recovery and protection of
original reservations. Real provider compatibility remains NOT VERIFIED; the
local/remote race, explicit conflict resolution and pending commercial policies
remain documented. No new E2E run is claimed. Acceptance does not authorize
operational activation, PAY-03D, publication, deployment or non-test migrations.

## ADR-041 — fictional guest checkout and authoritative recovery

Accepted by Mauro Harretche on 2027-01-02 after favorable independent review of
PAY-03D and B01/B02/R01, followed by his satisfactory manual accessibility
confirmations recorded as HUMAN VERIFIED. The creation date remains 2026-12-30.
Acceptance covers only the local, isolated fictional guest checkout and
authoritative recovery contracts. PAY-02, provider evidence/quarantine, original
allocations and the documented residual local/remote race remain preserved.
Publication and merge require separate authorization. No real provider,
operational activation, deployment or non-test migration is authorized.
