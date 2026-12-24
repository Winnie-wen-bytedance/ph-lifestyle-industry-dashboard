# PH Lifestyle Industry Dashboard

Static English PH Local Lifestyle dashboard deployed from the main branch through GitHub Pages.

## Current verified snapshot — December 22, 2026

- Data ready through **2026-12-22** across Payment Orders, Author Details and Product Detail.
- Current MTD: December 1–22; prior equal-day MTD: November 1–22. L7D: December 16–22; previous L7D: December 9–15.
- The exact 1,416-Seller and 227-Creator rosters and fixed AM/CM ownership are preserved. Industry and categories cover the whole PH Local Lifestyle industry; Seller metrics cover each whole store, not only Lifestyle products.
- Overview, Category, AM/CM, Seller/Creator and Channel & Selling Mix consume verified Q4 weekly data from October 1 through December 22. Monday weeks are clipped to the actual reporting scope; DGMV divides by calendar days, not active sales days.
- Seller window coverage: current MTD 1,401, prior MTD 1,402, L7D 1,393, previous L7D 1,396. All 1,416 identities remain present. Uncovered facts stay blank, never zero or copied from historical snapshots. Creator coverage is 227 in each window.
- Top Products has 7,032 source-ranked rows across 1,408 Sellers, with an entry for every Seller. Eight Sellers without current product-source rows retain empty arrays and null denominators. Each store has at most five products, sorted by current Paid GMV descending, product ID ascending on ties.
- Products compare the same current Top 5 IDs with November 1–22. Paid main orders are used for orders, Click-to-Order Rate and AOV. GMV Mix uses full all-product Seller Paid GMV from Product Detail, not the Top 5 sum. Missing prior facts and undefined rates stay blank.
- Seven actual Local L2 groups plus Total reconcile to industry daily, weekly and window GMV. Mom & Babies and missing-L2 groups retained from the existing layout remain blank: no rows were returned in the checked scope. Distinct main orders are not additive across categories.
- Affiliate and Self-Selling use the source split; unclassified selling-type orders are excluded from both. Their sum is not normalized to total GMV and no complement is inferred. Incomplete AM/CM group facts disclose coverage; incomplete comparisons stay blank.

## Seller table contract

The main table retains only the four core performance fields:

- L7D DGMV = latest verified consecutive 7-day Seller Paid GMV / 7.
- L7D WoW Growth = current L7D DGMV / preceding consecutive 7-day DGMV - 1.
- MTD DGMV = current-month Seller Paid GMV through ready day / elapsed calendar days.
- Monthly Growth = MTD DGMV / prior-month same elapsed-day DGMV - 1.

GMV and Historical Period Change are not restored as main-table columns. Zero or missing comparison denominators yield blank growth rates.

Optional fractional-dollar Min $ and Max $ apply inclusive real-time MTD DGMV bounds and combine with AM, growth and search filters. All Sellers, L7D WoW Decline, L7D WoW Growth, Monthly Growth Decline, Monthly Growth Increase and No Current Sales remain available. Growth filters sort by their relevant growth rate; the default sorts by MTD DGMV descending. CSV exports all current filtered results, not just the visible page, including all four core fields.

All table header and data cells use the same Inter/system font stack, 11px size, 15.4px line height, horizontal center alignment and vertical middle alignment.

## Compatible offline-first architecture

Main data and products are gzip/base64 embedded in index.html; the first render makes no external data request. Product files are retained as compatible optional assets. Raw query SQL, credentials and unverified targets are not embedded in the public page.

## Refresh and release safety

scripts/refresh_dashboard.py builds from a newly source-verified complete export. It is read-only by default; --output-dir writes a separate candidate and --apply explicitly writes local repo assets. New inputs must pass coverage, exact roster, source date, window, formula, product ranking and denominator checks before candidate writes.

Run:

```bash
python3 scripts/validate_dashboard.py --expected-ready-date 2026-12-22
python3 -m unittest discover -s scripts/tests -p 'test_*.py'
python3 scripts/check_http_page.py --serve-local --attempts 1
```

The December 22 candidate passed independent verification of 5,664 Seller core formulas, product rates and raw values, all runtime checks, all 31 tests, 486 filter combinations, six full-filter CSV cases, computed typography/alignment checks and real HTTP/browser loading. Added rendered-field mapping checks for every Seller core-field cell and Top Products metric, including explicit null/zero and swapped-field regression fixtures. All 24 returned query contracts were checked against raw CSV/SQL hashes and row counts before building.

Pushes to main trigger the Pages workflow. It repeats all gates before deployment, serializes releases, locks the latest independently verified successful Pages SHA and stages its exact published assets and manifest. No verified predecessor means no deployment. A failed candidate live HTTP/hash/browser check triggers restoration and independent validation against the locked predecessor manifest; the release stays failed even after successful restoration. Platform outages, permission loss or manual cancellation can still require intervention.

The page Validate & Deploy action revalidates/redeploys the existing snapshot; it does not acquire new data. A true daily refresh must run data acquisition and these gates, not merely redeploy a stale snapshot. No unattended daily source-acquisition schedule is configured: the repository currently has no source-acquisition credentials. This release refreshes the latest verified snapshot; it does not claim daily automation.
