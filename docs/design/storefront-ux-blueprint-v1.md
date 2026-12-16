# Storefront UX Blueprint v1

Status: Approved scope, local implementation. Owner: Mauro Harretche. 2026-12-03.

## Routes and responsive wireframes

- `/tienda`: factual brand introduction, search, real published categories,
  explicitly featured products, bulk explanation, fictional fulfillment and story.
- `/tienda/categorias/[slug]`: published category products and pagination to the existing filtered listing.
- `/tienda/buscar`: bounded search, category/unit filters, explicit order and useful
  empty state. No invented suggestions; only reviewed documented synonyms.
- `/tienda/productos/[slug]`: image/provenance, title, description, verified facts
  or unknowns, full variant selection, quantity ticket and draft-cart intent.
- `/tienda/carrito`: restored bounded draft, explicit revalidation, changed prices
  or unavailable/invalid items retained, explicit removal and quantity selection through the product, checkout link.
- `/tienda/checkout`: guest identity status, draft review, fictional method,
  explicit server quote/review/confirmation and persistent uncertain-operation UI.
- `/tienda/pedidos/[id]`: owned order, recorded/effective state, original quantities
  and totals, truthful timeline, expiry and recovery; no fake shipment progress.

Desktop home: compact brand/cart header → category rail → editorial split with search in the introduction
intro and owned illustration → curated products → bulk/how-it-works → footer.
Mobile: header identity/cart → wrapping category links → introduction with full-width search
→ two-column product cards, one column below360px to preserve44px targets in real Chrome. No hamburger needed for a small actual route surface.
Detail: gallery | content/selection/ticket, then factual information; mobile same
semantic order in one column. Cart/checkout: lines | summary; mobile lines then
summary, no CSS reordering of focus. Staff stays in Libro operativo.

## Customer journey and safety

Browsing does not create a session. Adding to cart stores only bounded product/
variant/quantity/unit and observed revision/policy identities; no credentials,
receipts or personal data. Each reload/checkout revalidates explicitly. No price
is invented from a stale local draft and no item silently disappears.
A deliberate action starts a fictional guest session. It is separate from operator
cookies and CSRF. Guest A never acquires Guest B's owner or staff authority.

Checkout: review → choose fictional method → quote → inspect current server totals
and changes → check review control → confirm once → see committed order. Quotes
last300s, reservations900s, never renewed by browsing. Requested mass is not a
measurement; staff must later verify exact fictional observed mass.

Storefront pending identity is separate from the cart. It persists before POST,
binds owner/channel/action/context/content and uses same-origin Web Locks. Read,
reload, cookie rotation or cart clearing cannot silently confirm or erase an
uncertain command. Recover using the matching committed receipt; a missing
receipt remains unresolved. Another identity cannot adopt it. Definitive matching
rejections require explicit review. No automatic POST retry or offline queue.

A separate authorized operator lists only fictional storefront orders in the pilot
operation, prepares allocations, verifies mass, marks ready and completes pickup/
delivery using their own actor. No customer impersonation or automatic staff grant.
Internal Orders history/ownership and existing operator flows are unchanged.

## Content, publication and quantity policies

Administrative activation is necessary but does not publish. Empty metadata stays
unpublished; no fabricated backfill. Category requires an existing assignment only.
Product slug is fixed on first metadata creation with full product UUID suffix;
no rename on title edits. Category identity uses its UUID in a stable category slug.
No unpublished product leaks through search/detail/estimate/quote/confirmation.
Existing owned order snapshots remain readable after later merchandising changes.

Each published variant explicitly declares commercial quantity unit, minimum,
maximum, increment and optional suggestions. No inference from scale resolution.
Fixture policies are fictional, not production commercial decisions. EACH integral;
mass exact G/KG mapped to mg. Unit price, chosen quantity and calculated amount
are visible together. Configuration changes after quote require explicit new review.
No real delivery address, contact, time slot, fee, discount, tax or payment field.

## Acceptance journeys

A: browse/search EACH → cart → quote → reserve → separate staff preparation and
fulfillment → customer state. B: exact mass with an explicit matching fictional
measurement. C: price/publication/availability change is visible and conflicts at
confirmation. D: lost result/reload/tab → matching receipt, one order/consumption.
E: independent guest cannot read another guest's quote/order/receipt, including
through direct application calls. Also test invalid restoration, partial staff
permissions, session rotation/expiry, malformed response and absent receipt.

Capture actual fictional rendered home/list/detail/cart/checkout/order and staff
states at desktop/mobile. Measure all five widths, focus/keyboard, text/controls,
reduced motion and layout shifts. Real Chrome zoom/screen reader are separately
identified manual observations, never inferred from viewport emulation.
