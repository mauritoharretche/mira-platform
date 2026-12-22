# MIRA Platform

MIRA Platform is a modular retail management platform under active development.

> **Status:** Local operational increments for Catalog, Inventory, Procurement and isolated POS are implemented. POS-03 adds explicitly simulated peripherals and interruption recovery; no physical hardware interoperability is verified. Production operation, external integrations, deployment and non-test migrations require separate approval.

## Repository goals

- Maintain a high-quality, reviewable engineering codebase.
- Make architecture and operational decisions explicit.
- Build incrementally with security, data integrity, accessibility and reliability in mind.
- Keep internal business information and real customer data out of this public repository.

## Important: public repository, license status

This repository is public, but **no open-source license has been selected yet**. Public visibility does not automatically grant permission to reuse, redistribute or create derivative works. See [`LICENSE-STATUS.md`](LICENSE-STATUS.md). Do not add a license until the maintainers decide what rights they intend to grant.

## Local setup

1. Clone the repository.
2. Open the repository root in VS Code.
3. Read `AGENTS.md`, `CONTRIBUTING.md` and the engineering standards under `docs/engineering/`.
4. Internal, non-public reference material may be placed locally under `private/`. This directory is git-ignored and must never be force-added.
5. Install the locked local toolchain with `mise install --locked python node pnpm uv`, then follow [`docs/engineering/local-development.md`](docs/engineering/local-development.md). Do not use production credentials or data.

## Repository map

- `AGENTS.md` — working rules for humans and coding agents.
- `PLANS.md` — standard for planning non-trivial changes.
- `CONTRIBUTING.md` — contribution and pull-request process.
- `SECURITY.md` — vulnerability reporting policy.
- `docs/architecture/` — architecture principles and ADR templates.
- `docs/engineering/` — quality, review and delivery standards.
- `docs/security/` — public-repository security checklist.
- `private/` — local-only internal references; never committed.

## Development status

The Django/Next.js modular operator workspace includes products, variants, exact ARS pricing, commercial measurement declarations, physical stock, lots/locations, FEFO eligibility, measured reservations, counts/losses and purchase receipts. Inventory remains the sole stock writer.

- **POS-01 (integrated):** authoritative quotations, mixed EACH/G/KG lines, historical commercial snapshots and atomic isolated stock consumption. Legacy unsettled confirmation has a separate default-denied compatibility permission.
- **POS-02 (integrated):** assigned registers, cash sessions, exact mixed local tenders/change, atomic settlement, append-only cash ledger, partial/full returns, quarantine handling, blind count and reviewed close. All tender/refund records are fictional local simulations, not provider confirmations or fiscal documents.
- **POS-03 (integrated):** explicit keyboard-wedge scanning, bounded fictional PLU/variable-measure profiles, fresh reviewed measurements, simulated peripheral diagnostics/output jobs, immutable internal receipts/reprints, same-origin cross-tab financial recovery and bounded local performance evidence. Physical devices, scale protocols and legal metrology remain unverified.

**All financial and simulated peripheral operator commands remain server-side isolated to `test_mira`, with fictional data and the native connection/lifecycle guards.** No environment switch alone enables real trade. There are no real payment/refund providers, fiscal issuance, offline settlement, hardware commands, production deployment or authorization for non-test migrations.

See [operator cash](docs/engineering/operator-cash.md), [peripherals and recovery](docs/engineering/operator-peripherals.md), [commercial inventory](docs/engineering/commercial-inventory.md) and the [decision log](docs/architecture/decision-log.md). Production settings, staging, backups/restores, staff lifecycle/MFA, security validation, physical stock acceptance, returned-stock inspection/release, actual hardware POC and fiscal/metrological acceptance remain future work. Local tests and viewport checks do not certify production capacity or WCAG conformance.

## Maintainers

Repository owner and collaborators are listed in GitHub repository settings. Do not publish personal contact information in this README.

## OPS-01 operational foundation (integrated)

See [environment/packaging verification](docs/engineering/operational-foundation.md)
and [recovery/security runbooks](docs/engineering/recovery-and-security.md).
Future deployment settings fail closed and keep the operator disabled. Non-root
local images and a native fictional restore drill do not authorize deployment,
non-test migrations or real commercial operation. ADR-033 is Accepted for this local foundation only.

## ORDERS-01 (integrated isolated operator scope)

An independent Orders module adds actor-bound quotes, all-line atomic reservations,
preparation by reserved lot/location, explicit readiness, fictional unpaid pickup
or delivery, cancellation and reservation reconciliation. Catalog remains the
commercial metadata/arithmetic authority and Inventory the sole stock writer.
Requested mass is not a measurement: fulfillment requires fresh, explicitly
verified fictional evidence matching the original reserved quantity.

The [Orders workspace and API](docs/engineering/operator-orders.md) preserve
operation UUIDs across lost responses, reload and tabs; lookup absence never
authorizes a blind retry. Orders create no POS sale, payment or cash entry.
Every execution remains restricted to the guarded native `test_mira` runner, with
no automatic capability grants. ADR-034 is Accepted only for this isolated internal
operator scope; publication, merge and non-test activation are separate gates.


## WEB-01 (local, fictional storefront candidate)

[MIRA — Mercado Natural](docs/design/storefront-ux-blueprint-v1.md) introduces a
separate `/tienda` experience: explicitly published Catalog products, exact EACH
and G/KG quantities, persistent draft cart, authoritative quotes, atomic reservation,
own-order recovery and fictional fulfillment by a separately authorized operator.
No payment is collected. Guest owner, channel and actual executing staff actor are
distinct; Inventory remains the sole stock writer. There are no automatic grants,
POST retries, customer contact fields or real delivery promises.

The [storefront contract/runbook](docs/engineering/storefront.md),
[design system](docs/design/storefront-design-system-v1.md) and
[implementation plan](docs/engineering/web-01-plan.md) describe the bounds.
ADR-035 remains Proposed. All new commercial surfaces require the native isolated
`config.settings.test` runner and configured, effective and SQL `test_mira`;
development, operational, staging and production remain blocked even with a flag.
Deployment builds have no executable commerce proxy. No deployment, real commerce,
non-test migration or production-readiness claim is authorized.

## PAY-01 / PAY-02 (isolated financial simulator)

[Payments](docs/engineering/operator-payments.md) owns durable intents, charge and
refund identities, evidence, reconciliation and financial Audit. PAY-02 adds an
explicit guest action and query-only recovery for the guest's own new web order.
Server-calculated exact ARS coverage is required before delivery, even when no
payment attempt exists. Reservation, preparation and READY do not imply payment.
Historical web orders and internal Orders/POS retain their original policies.
Inventory alone consumes the original allocation at fulfillment; simulating a
payment creates neither a POS settlement nor physical stock movement.

See [PAY-02](docs/engineering/pay-02.md) and Proposed ADR-037. ADR-035/036 remain
Proposed. No real provider, money, payment credentials, background service,
automatic financial retry or non-test activation is included. Native `test_mira`
is the only execution destination. Manual accessibility gaps remain explicit;
local testing does not establish regulatory compliance or production readiness.
