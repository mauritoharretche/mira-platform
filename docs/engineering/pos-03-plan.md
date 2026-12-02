# POS-03 — Peripheral-assisted operation and interruption recovery

- Status: In Progress
- Human owner: Mauro Harretche
- Technical owner: MIRA engineering
- Date: 2026-12-01
- Authorization: consolidated POS-03 mandate; local architecture, additive schema, implementation and isolated verification approved. Publication remains exact-manifest-bound and separate.
- Baseline: e97ecfb7c7d831d9c63f458dfec3a6dcd7788e8e

## Problem and outcome

Extend the merged POS-02 engine with explicitly simulated peripherals, bounded scan/measurement inputs, immutable internal receipts and operational job history. An operator can recover from network, reload, account and peripheral interruptions without repeating uncertain financial effects. Software success never claims physical execution or production readiness.

## Scope and boundaries

POS owns peripheral configurations, captures, internal receipt snapshots, print/drawer jobs and their append-only events. Catalog owns explicit PLU identifiers and commercial prices. Inventory remains the only stock writer. Identity freshly authorizes every operation; Audit records transactional operational attribution. No lock protocol change, service, daemon, dependency, real device command, payment integration, deployment or non-test migration.

## Design and files

- Extend POS with typed transport-independent contracts/deterministic simulators, bounded peripheral/measurement/receipt applications and additive models/migrations; add strict HTTP serializers and explicit routes.
- Add Catalog-owned namespaced PLU registration/lookup with explicit collision rejection; no universal barcode layout. Fictional variable-measure parsing is bounded, configured and never imports label prices into Catalog.
- Extend Identity independent capabilities/session signals and Audit operational events. Preserve authorization-before-parsing and the native destination guard.
- Extend the existing cashier workspace with a dedicated scan input, explicit measurement capture/review, diagnostics and receipt/job controls using existing Libro operativo tokens. Add a shared browser pending-operation store guarded by Web Locks; bind it to the authenticated actor and context. Unknown/foreign/unreadable state fails closed. No storage-clearing recovery.
- Extend existing POS browser cases plus focused peripheral/recovery cases, pure frontend tests, PostgreSQL/concurrency/security/migration tests and a bounded native performance test. Preserve existing reconciliation and login-budget accounting.
- Accept ADR-031 only after its merged behavior review; create Proposed ADR-032. Update README, decision log and operator/hardware runbooks, including practical physical-POC matrix and future operational risks.

## Measurement policy

Integer milligrams remain internal accounting precision, not a scale accuracy or legal resolution claim. Technical freshness is 120 seconds; future tolerance is 5 seconds. Explicit manual/device captures carry identity, actor, variant, validity, timestamp, resolution and optional consistent gross/tare. Device readings also bind simulated device identity/connection generation and stable indication. A capture can belong to only one quotation, is checked again at commitment and cannot be silently refreshed or reused after disconnect/expiry. Existing immutable sale snapshots stay unchanged. Replay of an already committed operation remains recoverable after measurement expiry.

## Recovery and peripherals

Financial pending identities persist across same-origin tabs, reload and navigation. The browser mutex is advisory UI coordination; backend idempotency/authorization/locks remain authoritative. Changing operator does not expose or clear another actor's operation. Unsupported/blocked storage or Web Locks prevents financial submission. Separate browsers/devices and deliberate storage tampering remain documented limitations.

Printing/drawer work occurs outside financial locks. Job commands have persistent identities/fingerprints and append-only REQUESTED/SUBMITTED/CONFIRMED/FAILED/UNKNOWN events. Only deterministic simulators execute; outcomes are explicitly simulated. Unknown jobs require explicit observed resolution before an attributed reprint of the same receipt. Neither printing nor a drawer action changes sales, stock or cash ledgers.

## Verification and acceptance

Run locked frontend lint/typecheck/Vitest/build, official engineering tests, full guarded PostgreSQL Django suite and native desktop/mobile browser harness with workers=1, retries=0, real authentication-window barrier and final domain/Audit reconciliation. Use the existing exclusive test_mira lease and SQL identity guard; no manual/non-test migrations. Collect workload/environment/sample-size/latency evidence without changing locks or claiming production capacity.

Verify scan repetition/event identity, unknown/inactive/insufficient results, keyboard/focus safety, exact/unstable/stale/disconnected captures, configured PLU ambiguity, immutable receipt history, uncertain print and financial outcomes, cross-tab and account changes. Attempt actual Chrome zoom and screen-reader checks only through safe available tools; report missing evidence. Automated viewport/contrast checks do not certify WCAG.

## Research, risks and delivery

Consult official GS1 specifications, Argentine Resolution 25/2025 and WCAG 2.2; distinguish technical decisions from legal metrology. Physical models/protocols remain unselected until an authorized POC. Track production settings, staging, backups, staff lifecycle/MFA, security, physical stock acceptance, returned-stock release, fiscal/metrological validation and missing source documents as future work.

Additive migrations preserve old history and grant no permissions. Recovery uses immutable operation/job lookup and authorized escalation; no blind retry, history rewrite, reset or destructive storage clearing. Preserve private sources/evidence and historical branches/worktrees. Prepare one complete canonical candidate after actual verification, request its exact digest approval, and stop before commit/push/PR/merge/deployment.
