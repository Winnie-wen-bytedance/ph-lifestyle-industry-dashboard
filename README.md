# PH Lifestyle Industry Dashboard

Static English PH Local Lifestyle operational dashboard deployed through GitHub Pages.

## Current snapshot

- Data ready through **2026-12-16**. Current MTD: December 1–16; comparison: November 1–16. L7D: December 10–16; previous L7D: December 3–9.
- The exact 1,416-Seller and 227-Creator rosters and their fixed AM/CM ownership are preserved. Missing source facts remain blank, not zero.
- Industry/AM/Seller: Payment Orders; Creator/CM: Author Details; Top Products: Product Detail. These sources are labeled explicitly and are not represented as country-dashboard metrics.
- Top Products uses Paid main orders for orders, Click-to-Order and AOV. GMV Mix uses the supplied complete all-product Seller Paid GMV denominator. Affiliate/Self source splits exclude unclassified selling-type orders and are not normalized.
- Unsupported refreshed fields and unverified December targets remain blank; prior-month values are not reused as current values.

## Release safety

Main dashboard and products are gzip/base64 embedded in `index.html`; initial render has no external data requests.

Run `python3 scripts/validate_dashboard.py --expected-ready-date 2026-12-16` and `python3 -m unittest discover -s scripts/tests -p 'test_*.py'` before publishing. Validation checks exact rosters, dates, formulas, filters and complete filtered CSV export, products, English interface, real browser loading, and unified table typography. The workflow repeats release validation before deployment.

The Validate & Deploy control reruns validation/deployment of the existing snapshot. It does not fetch new business data. A daily data refresh requires new source-verified inputs, complete recalculation, and the same passing release gates; this release does not create or verify a scheduler. Redeploying the existing snapshot alone is not a data refresh.

## Source-verified coverage (December 16)

- All 1,416 fixed Sellers and 227 fixed Creators are retained. Seller current-MTD facts cover 1,399; prior MTD 1,401; L7D 1,395; previous L7D 1,390. Creator coverage is 227 in each window. Missing values stay blank.
- 6,942 products cover 1,399 Sellers. All 1,416 Seller entries are retained: eight have no returned Product Detail rows and nine have explicit zero full-product GMV without ranked products. Seventy-one products have no prior-period facts; prior values and growth remain blank. No padding is invented.
- Seven actual L2 groups plus Total are displayed. Mom & Babies and the missing-L2 group remain blank because no rows were returned in the checked scope. Daily/category/weekly GMV reconciles.
- Affiliate/Self-Selling use source is_seller=0 / is_seller=1. Unclassified orders are excluded from both, so their sum may be below total GMV; no complement is inferred.
- AM/CM show known-fact subtotals with coverage. Missing comparisons, unsupported fields and unverified targets remain blank; old business values are not carried forward.
- Source hashes, source-window coverage, full-product denominators and missing IDs are retained in the release manifest.

Main Orders are not additive across L2 categories; the category Total uses the source distinct order count, never the sum of category order counts.

## Verified refresh — December 16, 2026

- The latest compatible complete day is **2026-12-16** across Payment Orders, Author Details and Product Detail.
- Preserve the exact 1,416-Seller / 227-Creator rosters and existing AM/CM identities. Seller metrics use full-shop Paid GMV; the industry uses PH, Local, Lifestyle and the verified Local L2 industry grouping.
- Overview, Category, AM/CM, filtered Seller/Creator and individual detail charts now consume actual Q4 weekly data. DGMV uses calendar reporting days, never active transaction days. The first reporting week is October 1–4 (4 days); subsequent full weeks are 7 days; the final partial week is December 14–16 (3 days). Missing points are gaps; incomplete group subtotals disclose coverage.
- Top Products contains 6,942 actual product rows across 1,399 Sellers, with an explicit entry for all 1,416 Sellers. The 17 Sellers without ranked current-MTD products stay empty; source absence and explicit zero are distinguished. GMV Mix is independently checked against full all-product Seller GMV from Product Detail, not the Top 5 sum.
- Current-MTD Seller facts cover 1,399 / 1,416 Sellers; comparison MTD 1,401; L7D 1,395; prior L7D 1,390. Missing facts remain blank; there is no zero-fill or historical carry-forward. Mom & Babies and the missing-L2 group are retained as blank because no rows were returned in the verified scope.
- Main Seller columns remain L7D DGMV, L7D WoW Growth, MTD DGMV and Monthly Growth. Optional numeric Min/Max accept fractional dollar amounts, apply inclusive real-time boundaries, and stack with AM, growth and search filters. All growth filters, ordering and full-filter CSV export are tested through real browser interactions.
- `scripts/refresh_dashboard.py` rebuilds a candidate from a verified full export; it is read-only by default and writes only with `--output-dir` or explicit `--apply`. Data acquisition credentials and raw query SQL are never embedded in the published page. A scheduled workflow that merely redeploys a stale snapshot is intentionally not configured.
- Pushes to main must pass all prepublish gates before deployment. Releases are serialized without canceling an in-progress recovery. Before deploying, the workflow locks the most recent successful Pages workflow whose Deploy and live HTTP/hash/browser verification steps succeeded and whose matching Pages deployment recorded success. It stages that exact SHA's complete published assets and manifest, never `HEAD^`; no verified predecessor means no deployment.
- A failed candidate live check triggers restoration of the locked snapshot, followed by HTTP/hash/browser verification against its own manifest. The release remains failed even after verified restoration. Upload, deployment or restore-verification failure is reported as failed/unverified recovery, not success. Manual cancellation, runner outage, expired permissions or platform failure still require operator intervention.
- Seller period labels are rendered from `DATA.meta`; browser gates check the Seller-local label rather than dates elsewhere on the page.

## December 16 verification record

- Full source CSV-to-input reconciliation passed; the original coverage-summary typo was corrected using raw results, with no changes to business values. Seller window facts: 5,585 returned / 5,664 expected; 79 missing facts stay blank.
- Source-verified build: 5,664 core-formula checks. Local release gate: PASS; 27 unit/browser tests PASS; 486 filter combinations and six CSV cases PASS; weekly chart checks PASS.
- All table headers/cells use the same Inter/system font stack, 11px size and 15.4px line height, horizontally centered and vertically middle-aligned.
- Publishing remains conditional on the workflow gates and verified previous-release protection; final Actions and live HTTP/hash/loading status are verified after push.
