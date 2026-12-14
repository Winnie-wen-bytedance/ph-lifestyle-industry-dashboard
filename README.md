# PH Lifestyle Industry Dashboard

Static English PH Local Lifestyle operational dashboard deployed through GitHub Pages.

## Current snapshot

- Data ready through **2026-12-12**. Current MTD: December 1–12; comparison: November 1–12. L7D: December 6–12; previous L7D: November 29–December 5.
- The exact 1,416-Seller and 227-Creator rosters and their fixed AM/CM ownership are preserved. Missing source facts remain blank, not zero.
- Industry/AM/Seller: Payment Orders; Creator/CM: Author Details; Top Products: Product Detail. These sources are labeled explicitly and are not represented as country-dashboard metrics.
- Top Products uses Paid main orders for orders, Click-to-Order and AOV. GMV Mix uses the supplied complete all-product Seller Paid GMV denominator. Affiliate/Self predicates may overlap and are not normalized.
- Unsupported refreshed fields and unverified December targets remain blank; prior-month values are not reused as current values.

## Release safety

Main dashboard and products are gzip/base64 embedded in `index.html`; initial render has no external data requests.

Run `python3 scripts/validate_dashboard.py --expected-ready-date 2026-12-12` and `python3 -m unittest discover -s scripts/tests -p 'test_*.py'` before publishing. Validation checks exact rosters, dates, formulas, filters and complete filtered CSV export, products, English interface, real browser loading, and unified table typography. The workflow repeats release validation before deployment.

The Validate & Deploy control reruns validation/deployment of the existing snapshot. It does not fetch new business data. A daily data refresh requires new source-verified inputs, complete recalculation, and the same passing release gates; the existing Tiko daily refresh task runs at 10:00 Asia/Shanghai and executes source retrieval, recalculation and guarded release. No duplicate task was created.

## Source-verified coverage (December 12)

- All 1,416 fixed Sellers and 227 fixed Creators are retained. Seller source facts are missing for 14 Sellers across all checked windows; current-MTD GMV is missing for 23 Sellers. Missing core fields remain blank.
- 7,031 ranked products cover 1,408 Sellers; 8 Sellers have no current product rows in the checked source scope. Each Seller has at most 5 current-GMV-ranked products.
- All 9 returned L2 groups plus Total are displayed; 16 sparse category/day facts remain source-verified nulls. Industry daily and weekly totals reconcile.
- AM sums are known-fact totals; incomplete comparisons remain blank. Unverified targets, Ads, SPS/SES, follower and other unavailable fields remain blank.
- Source payload hashes, source-window coverage and missing IDs are retained in the release manifest.

Main Orders are not additive across L2 categories; the category Total uses the source distinct order count, never the sum of category order counts.
