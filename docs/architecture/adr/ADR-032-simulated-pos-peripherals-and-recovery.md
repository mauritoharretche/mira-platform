# ADR-032: Simulated POS peripherals and same-origin recovery

- Status: Accepted
- Date: 2026-12-01
- Human owner: Mauro Harretche
- Technical owner: MIRA engineering
- Local architecture/implementation: authorized by the consolidated POS-03 mandate. Formal technical acceptance was authorized under OPS-01 and verified against merged POS-03 on 2026-12-02. Exact-manifest publication and operational activation remain separate.

## Context and decision

Merged POS-02 remains the financial authority inside the modular monolith. Extend POS with transport-independent typed scanner, scale, printer and drawer contracts, deterministic simulators and persisted operational commands/events. Catalog owns namespaced lookup identifiers; Inventory remains the sole stock writer. Identity reauthorizes each command, and Audit records actor/operation/subject/action transactionally. No daemon, broker, cache, hardware library, external provider, shell, USB or serial command is introduced.

Configuration, simulated connection and physical evidence are distinct. Every current device has SIMULATED provenance; connection state and generation describe the simulator only. PHYSICALLY_VERIFIED is not assignable through this API. A configured device is initially disconnected. Model-specific physical interoperability and metrological verification remain untested until a separately authorized POC.

## Scanner and identification

Keyboard-wedge input uses a dedicated labelled input terminated explicitly by Enter. It does not capture global typing, infer device identity from typing speed or authorize settlement. Exact barcode/SKU lookup and commercial eligibility come from owner application contracts. Rapid events queue serially (maximum 32); duplicate software event UUIDs are recognized without dropping legitimate repeated codes. A batch retains at most 1000 UUIDs and rejects overflow explicitly; starting another batch requires an explicit action with an empty reviewed cart. This is a software input boundary, not persistent exactly-once delivery for unknown physical scanner protocols.

Catalog's immutable `PLU:namespace:code` identifiers are explicit and unique. Namespaces/codes retain their exact meaning, including leading zeros; no bare universal PLU is inferred. Known SKU/barcode collisions are rejected on creation and every resolution fails closed on any later ambiguity. Catalog does not import POS/Inventory transport code. Its metadata command keeps normal owner authorization; the operator adapter also uses the isolated destination guard.

Variable labels require an explicit fictional profile: namespace, non-overlapping prefix, PLU/measurement field sizes, G/KG unit, decimal places and NONE/MOD10 check-digit policy. Parsing is bounded (32 profiles); ambiguity, malformed fields, zero/overprecise mass and exact-identifier collisions are rejected. No label price overrides Catalog. A parsed quantity is only a proposal requiring explicit measurement capture/review. This is not a GS1-certified implementation or a national/device-specific label format. GS1 General Specifications release 26 and national/member-organization rules remain the reference for a future approved physical format.

## Measurements

Internal accounting remains integer milligrams; this does not imply physical accuracy or legal sale resolution. Technical freshness is 120 seconds, with 5 seconds future tolerance. Supported declared resolutions are 1/2/5 times a power of ten milligrams, bounded at one kilogram; these are software simulator limits, not legal instrument classes.

Captures bind identity, authenticated actor, variant, exact net/unit/resolution, optional paired gross/tare and an aware timestamp. Device captures additionally require stable=true, SIMULATED provenance and an exact device connection generation. Disconnect/reconnect invalidates old generations. Capture/quote/commit reject invalid, nonpositive, stale, future or inconsistent observations. New explicit capture/review never silently refreshes an existing cart timestamp.

The explicit capture endpoint requires an independent permission. Legacy manual quote inputs remain compatible, but their canonical actor/variant/data/timestamp derives a persistent observation identity. That observation can belong to only one quote. Explicit device inputs require an existing actor-bound capture. Quotation claims a capture under the unchanged Inventory gate; confirmation rechecks freshness/generation before atomic stock consumption and marks it consumed in the same transaction. Failure rolls everything back. Replaying an already committed financial UUID still returns its saved outcome after the observation expires.

The shared Inventory gate and original financial session/quote/Catalog ordering are unchanged. New POS capture/device row validation follows the existing commercial locks. Peripheral-only transactions never acquire the Inventory gate or call stock writers; no reverse wait edge is introduced.

## Financial and operational recovery

Same-origin financial tabs share an actor/context-bound pending UUID in localStorage and acquire the browser Web Locks mutex before confirmation or recovery. Current authenticated identity is freshly checked before transmission and before accepting a result. Storage, Web Locks, identity or pending-state failures block submission. Other operators see a generic block, not the protected result. Logout, reload, navigation, lookup absence or session expiry never discard unresolved identities. Only a matching committed operation result clears uncertainty; no automatic POST retry or offline settlement exists. Legacy unattributed per-tab state is preserved and sealed for escalation rather than guessed to belong to the new operator.

Browser coordination is not server locking. It requires a supported secure/loopback browser context and intact same-origin storage; different profiles, origins/devices, old app versions, malicious scripts and deliberate storage clearing are outside its guarantees. Backend authorization, financial UUID fingerprints, advisory locking and optimistic contracts remain authoritative. Never clear storage as an operational remedy. Unresolved operations require the responsible operator and authorized maintainer to preserve IDs and reconcile durable evidence before any separately reviewed recovery action.

Operational commands use their own persisted UUID/fingerprint namespace. A transaction inserts its identity before taking output/device rows; identical concurrent delivery waits for the saved outcome, while changed actor/action/payload conflicts. Failed transactions leave no command placeholder or partial Audit. These operational records are distinct from financial command records and confer no payment or stock authority.

## Receipts, print and drawer lifecycle

An internal receipt is created once per sale from immutable sale, settlement and original financial-operation register snapshots, with deterministic identity/content digest. It explicitly says NON-FISCAL, TEST OPERATION and NOT PROOF OF REAL PAYMENT. It contains no fiscal authorization, provider reference or PII. GET does not create history; explicit preparation is idempotent.

Printing/drawer simulation is outside financial locks. Joined ownership/snapshot reads use FOR UPDATE OF only the device/receipt itself, so they do not implicitly lock the related register or sale. Append-only ordered job events distinguish REQUESTED, SUBMITTED, CONFIRMED, FAILED and UNKNOWN; even CONFIRMED means simulator evidence, never physical printing/opening. A print failure does not roll back a sale. Unknown jobs require an independently authorized, reasoned simulated observation. Reprinting explicitly references the last job and the same receipt; receipt locking and a unique predecessor-successor constraint prevent concurrent branching. Histories/recovery restore own unknown jobs after reload. No job path changes Sale, Settlement, Tender, cash ledger, Reservation or Inventory.

Drawer commands bind register, actor, UUID, reason, optional eligible original cash sale and outcome. Manual opening is an independently authorized simulated action, not a cash movement. No automatic opening, arbitrary command bytes or physical activation is provided.

## Verification, limitations and rollout

Use only the native guarded test_mira lifecycle for schema/tests, with fictional fixtures, exclusive lease, workers=1, retries=0, the real login-window barrier and final domain/Audit reconciliation. Added tests cover typed observations, disconnect/expiry, collision/repeat handling, same-UUID concurrency, output uncertainty/reprint, actor/session changes and cross-tab financial recovery. A bounded local benchmark records workload/environment/sample size and measured wall times without changing locks or asserting production capacity.

WCAG 2.2 AA is the engineering target. Keyboard/focus/contrast/target/viewport tests are partial evidence; actual Chrome zoom and screen-reader results must be separately observed or explicitly marked unverified. Vite's existing warning is retained. No hardware, legal, fiscal, security or production certification is claimed.

Additive migrations preserve previous financial/stock history and assign no permissions. Pre-existing uncommitted mass quotations have no new capture linkage and must be explicitly recaptured/requoted; there is no synthetic observation backfill. Before real operation, separately approve production/staging, backups/restores, staff lifecycle/MFA, security testing, physical stock acceptance, returned-stock inspection/release, actual hardware/label POC, fiscal/legal metrology and outstanding accessibility work. Deployment, real commands/payments and non-test migrations remain forbidden here. ADR-018 governs publication, CI, separate SHA-bound merge approval and post-merge verification.
