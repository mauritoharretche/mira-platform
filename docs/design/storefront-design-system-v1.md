# Storefront Design System v1

Status: Approved direction / local WEB-01 implementation under the maintainer mandate.
Owner: Mauro Harretche. Direction: Natural Editorial Commerce. Date: 2026-12-03.

## Intent and domain

A person putting together everyday groceries needs to find familiar food, choose an
exact pack or requested weight, and understand what has actually been confirmed.
The experience should feel like a welcoming natural-market counter, with editorial
clarity and practical grocery density. Domain: despensa, semillas, frasco, medida,
papel, preparación, retiro. Color world: olive foliage, sage leaves, cream paper,
oat sand, terracotta vessels, dark vegetable ink. No health promises or false urgency.

Signature: the **quantity ticket**, putting unit price, exact chosen quantity and
server-calculated amount together. It recurs in product selection, cart, quote,
checkout and the immutable order summary. A cart is an intention, never a reservation.
Reject generic full-screen promotion → useful search and food navigation; green
on everything → mostly paper/white with one olive action; product-name truncation
→ readable wrapping and complete selected variant identity.

## Scoped tokens and typography

All tokens live below `.storefront`; do not replace Libro operativo tokens.

| Purpose | Candidate value |
|---|---|
| Olive / primary action | #394A32 |
| Sage / supporting illustration | #A9B69A |
| Paper / canvas | #F8F5ED |
| Sand / editorial inset | #E6D8C3 |
| Terracotta / illustration accent | #B46E50 |
| Ink | #252B23 |
| Supporting text | #596653 |
| Surface | #FFFFFF |
| Decorative border | #D8DDD2 |
| Essential control border | #69745F |
| Focus | #783F25 |
| Error | #8E3029 |
| Warning ink / ground | #684712 / #FFF2D6 |
| Confirmation ink / ground | #294B32 / #EFF5EB |

Measure actual rendered pairs, including focus and essential control boundaries.
Never rely on decoration colors for essential low-contrast boundaries.
Headings use editorial serif; controls/body use functional sans. Preferred Fraunces
and Manrope are not currently approved local font files. Use installed Georgia,
Times New Roman/serif and system ui-sans/Arial fallbacks; distribute no font files
and make no runtime font request. Their typography may vary by local platform.
Official upstream font repositories are reference-only, not assets copied here.
Scale ~1.25: body16, labels14, secondary18–20, section28–32, display40–64 with
responsive clamp; tabular numerals for money/quantity. Headings tight; body1.5.

## Composition and components

Base4px spacing:4/8/12/16/24/32/48/64. Comfortable consumer controls min44×44.
White product surfaces on cream; sand editorial inset; quiet tonal depth, not a
grid of heavy bordered cards. Inputs have their own inset/border/focus tokens.
Maximum content width1280; product grid4 columns desktop,3 medium,2 narrow with
wrapping; product detail2 columns then1, cart/checkout main plus summary then1.
One focal point per view: search/home, product selection/detail, quote/checkout.

| Component | Contract and states |
|---|---|
| StorefrontHeader / CategoryNavigation | Actual categories, search and cart only; skip link, current route, wrap-safe mobile |
| SearchInput / FilterPanel | Native form, bounded query, category/sale-unit and explicit sort; empty/error visible |
| ProductCard / ProductGallery | Fixed-ratio owned illustration or designed placeholder, truthful alt/provenance; direct intent only for one unambiguous EACH variant |
| PriceDisplay / UnitPrice | Exact server strings, current basis and observed price; no client monetary calculation |
| VariantSelector / WeightSelector / QuantityStepper | Visible labels, full identity, exact strings/BigInt quantities; policy-driven min/max/increments and suggested weights |
| AvailabilityIndicator | Observed request eligibility, never physical stock IDs/counts or a sellability guarantee |
| CartLine / CartSummary | Draft vs reviewed server estimate, changed/invalid items retained, empty/error states |
| FulfillmentSelector / QuoteSummary | Explicit fictional pickup/delivery, no fee/window/address, immutable total and expiry |
| OrderTimeline | Customer-safe state/time, no staff identifiers or allocation/Audit payload |
| LoadingSkeleton / EmptyState / ErrorState | Reserved geometry, clear text and retry reads; no automatic POST |
| ConflictNotice / RecoveryNotice | Persistent inline notices, one appropriate announcement, explicit review/recovery, absence is not failure |

Each component uses this intent, hierarchy, token, depth, typography and spacing
contract before implementation; native links/buttons/selects/details first. No new
UI framework. Disabled controls explain why. Status uses text as well as color.

## Assets, content and motion

No competitor photographs, arbitrary URLs, uploads, remote media or generated
imagery presented as real merchandise. Local owned SVG illustrations/placeholders
are explicitly fictional, with reserved sizes and responsive image handling.
No unverified organic/origin/allergen/nutrition claims. Unknown stays unknown.
Reduced-motion removes nonessential motion; no animated checkout transitions.

## Acceptance and references

320/390/768/1024/1440 widths, wrapping, keyboard/focus,44px targets, measured text4.5:1
and essential boundary/focus3:1 where applicable. Target WCAG2.2AA, not certification.
Real zoom/text scaling/screen reader only when actually tested; record gaps.

Reference patterns, never copied assets or source:
[Baymard grocery](https://baymard.com/research-articles/grocery-site-ux-launch),
[quantity selection](https://baymard.com/research-articles/grocery-add-to-cart-buttons),
[The Source](https://shop.thesourcebulkfoods.com.au/), [Graza](https://www.graza.co/),
[Nuts.com](https://nuts.com/), [Thrive](https://thrivemarket.com/),
[New Garden](https://newgarden.com.ar/), [WCAG2.2](https://www.w3.org/TR/WCAG22/).
Borrow clear units, grocery efficiency and editorial hierarchy; reject their real
payment/subscription/promotional/health claims for this fictional scope.
