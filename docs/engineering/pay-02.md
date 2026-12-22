# PAY-02 · Guest payment simulator

Native test_mira only. Existing guest cookie, origin, CSRF, no-store, network
and destination guards apply. The client reads its current order before acting.

POST /api/v1/storefront/orders/{order_id}/payment

    {"operation_id":"<uuid>","payload":{"action":"pay","expected_version":"1"}}

For explicit lookup use action "recover" with the same operation, order and
original version. No amount, owner, scenario or result fields are accepted.
The server uses the immutable order snapshot and exact ARS total. Only pay can
claim a new dispatch. Recover never submits. A replay of pay with the identical
fingerprint returns the original acceptance or rejection without an effect.

A 200 response includes order_id, operation_id, expected_version, provenance
SIMULATOR and outcome ACCEPTED or REJECTED. Only the matching request receipt
acknowledges the operation. REJECTED means a durable business rejection of
that request. After ACCEPTED, read the order again for independent coverage.
A 400, 403, 404, 409, 429, 5xx, malformed receipt, missing lookup or network
failure does not prove rejection. Keep the local identity. Never auto-retry.
The existing 30-second dispatch lease applies before querying a dispatch in
progress. Guest payment attempts including recovery are limited to ten per
owner per minute. The original reservation and guest lifetimes do not extend.

Web detail designation FICTIONAL_WEB_SIMULATOR adds web_payment. REQUIRED means
no attempt, PENDING awaits evidence, COVERED means the exact total was secured,
BLOCKED or EXCEPTION requires review. Historical FICTIONAL_UNSETTLED receipts
remain readable. A terminal or invalid reservation cannot be reopened. Check
state and eligibility again at delivery. No web payment creates a POS ledger
entry or stock consumption.

## Verification and recovery

Use the repository's guarded native runners only. Exercise a unit and a measured
order, independent staff attribution, duplicate calls, malformed payloads, lost
responses, expiration, cancellation, cross-owner denial and restored financial
evidence. Reconfirm the historical and internal flows. Verify the guest status
and recovery controls with keyboard, VoiceOver, real zoom and enlarged text.
WEB01-A11Y-E01 must be addressed before customer-interface acceptance.

If an effect remains unresolved, preserve receipts and evidence for authorized
review. Never edit balances, impersonate a guest, resend a charge, clear a
pending identity or convert absence into rejection. Disable the new surface and
pause affected fulfillment before reverting. Old code cannot safely process new
orders because it cannot enforce the marker before the first payment attempt.

## Policy persistence and guest recovery controls

Orders migration 0007 adds an INSERT guard to the existing immutable creation
facts. Its exact marker binds every new storefront order; historical facts remain
unchanged. Never infer policy from missing PaymentIntent or OrderFunding. No new
public financial DTO exposes actors, simulator internals, stock IDs or Audit data.

The browser stores only owner/order/operation UUIDs and the original version in a
bounded per-order record before POST. Existing Web Locks serialize guest writers
across tabs. Blocked storage/coordination prevents transmission. A changed,
expired or revoked guest session cannot attribute an old response. An ordinary
GET never clears an uncertain operation. A matching receipt plus fresh status is
required; recovery uses the original UUID/version and the query-only action.
Synchronous UI exclusion and exception-safe cleanup do not remove the durable
pending record. Losing browser storage requires authorized review, not a new
charge or impersonation of a guest. A new guest cannot take ownership.

A cancelled/expired/invalidated order can retain a historical capture without
becoming deliverable. Show EXCEPTION as an effective review state; a read does not
rewrite the funding history. Do not refund automatically, reopen a reservation,
or manufacture an Inventory movement. Escalation requires the responsible
operator to preserve command, order and evidence identities, pause fulfillment,
and request an explicitly authorized resolution outside this pilot's guest API.

## Scope and verification boundaries

Use existing native Django-owned browser and disposable OPS restore procedures,
with fictional fixtures, exclusive lease, connection guards, workers=1, retries=0
and the real authentication barrier. Never launch standalone Playwright or point
a test at development `mira`. The restore includes a web capture, uncertain web
operation and PAY-01 pending refund; hashes include schema functions and triggers.
Existing shared data and volumes are not recovery targets.

Measure bounded local SQL counts, gate acquisition waits and operation duration;
these are not production capacity or latency guarantees. Use real browser
observations for zoom, global text enlargement and VoiceOver, and record every
unperformed item as NOT VERIFIED. Keep private screenshots outside Git. A viewport
capture is not browser zoom and a DOM tree is not spoken-output verification.

The expanded native storefront workload runs its same two scenarios separately
per project. A read-only barrier waits for the actual 120/60s guest-session read
window to expire naturally before each case; any competing activity or deadline
contradiction fails closed. Throttle rows and limits are never reset or raised.
The original 30/60s login barrier, scenario inventory, worker/retry settings and
240s storefront workload bound remain intact. This scheduling is not an
application retry or an arbitrary synchronization sleep.
