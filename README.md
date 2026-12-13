# PH Lifestyle Industry Dashboard

Static English PH Local Lifestyle operational dashboard deployed through GitHub Pages.

## Current snapshot

- Data ready through **2026-12-11**. Current MTD: December 1–11; comparison: November 1–11. L7D: December 5–11; previous L7D: November 28–December 4.
- The exact 1,416-Seller and 227-Creator rosters and their fixed AM/CM ownership are preserved. Missing source facts remain blank, not zero.
- Industry/AM/Seller: Payment Orders; Creator/CM: Author Details; Top Products: Product Detail. These sources are labeled explicitly and are not represented as country-dashboard metrics.
- Top Products uses Paid main orders for orders, Click-to-Order and AOV. GMV Mix uses the supplied complete all-product Seller Paid GMV denominator. Affiliate/Self predicates may overlap and are not normalized.
- Unsupported refreshed fields and unverified December targets remain blank; prior-month values are not reused as current values.

## Release safety

Main dashboard and products are gzip/base64 embedded in `index.html`; initial render has no external data requests.

Run `python3 scripts/validate_dashboard.py --expected-ready-date 2026-12-11` and `python3 -m unittest discover -s scripts/tests -p 'test_*.py'` before publishing. Validation checks exact rosters, dates, formulas, filters and complete filtered CSV export, products, English interface, real browser loading, and unified table typography. The workflow repeats release validation before deployment.

The Validate & Deploy control reruns validation/deployment of the existing snapshot. It does not fetch new business data. A daily data refresh requires new source-verified inputs, complete recalculation, and the same passing release gates; this repository does not claim an automatic retrieval schedule.
