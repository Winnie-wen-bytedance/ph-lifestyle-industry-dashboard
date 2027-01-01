# PH Lifestyle Industry Dashboard

Static English PH Local Lifestyle dashboard deployed from the main branch through GitHub Pages.

## Current verified snapshot — December 30, 2026

- Data ready through **2026-12-30** across Payment Orders, Author Details and Product Detail.
- Current MTD: December 1–30; prior equal-day MTD: November 1–30. L7D: December 24–30; previous L7D: December 17–23.
- The exact 1,416-Seller and 227-Creator rosters and fixed AM/CM ownership are preserved. Industry and categories cover the whole PH Local Lifestyle industry; Seller metrics cover each whole store, not only Lifestyle products.
- Overview, Category, AM/CM, Seller/Creator and Channel & Selling Mix consume verified Q4 weekly data from October 1 through December 30. Monday weeks are clipped to the actual reporting scope; DGMV divides by calendar days, not active sales days.
- Seller window coverage: current MTD 1,401, prior MTD 1,402, L7D 1,382, previous L7D 1,392. All 1,416 identities remain present. Uncovered facts stay blank, never zero or copied from historical snapshots. Creator paid-GMV coverage: current MTD 221, prior MTD 221, L7D 214, previous L7D 216. All 227 Creator identities remain present; missing transaction facts are blank.
- Top Products has 7,032 source-ranked rows across 1,408 Sellers, with an entry for every Seller. Eight Sellers without current product-source rows retain empty arrays and null denominators. Each store has at most five products, sorted by current Paid GMV descending, product ID ascending on ties.
- Products compare the same current Top 5 IDs with November 1–30. Paid main orders are used for orders, Click-to-Order Rate and AOV. GMV Mix uses full all-product Seller Paid GMV from Product Detail, not the Top 5 sum. Missing prior facts and undefined rates stay blank.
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
python3 scripts/validate_dashboard.py --expected-ready-date 2026-12-30
python3 -m unittest discover -s scripts/tests -p 'test_*.py'
python3 scripts/check_http_page.py --serve-local --attempts 1
```

The December 28 candidate passed independent verification of 5,664 Seller core formulas, product rates and raw values, all runtime checks, all 31 tests, 486 filter combinations, six full-filter CSV cases, computed typography/alignment checks and real HTTP/browser loading. Added rendered-field mapping checks for every Seller core-field cell and Top Products metric, including explicit null/zero and swapped-field regression fixtures. The complete fresh export includes original queries, verified source dates, USD definitions and coverage. An independent Python audit passed 79,266 checks against raw returned values; all Seller core formulas, exact rosters and product row mappings were checked before staging. Creator transactions come from Payment Orders; LIVE duration, sessions and publishing come from Author Details. That split is preserved in the source metadata.

Pushes to main trigger the Pages workflow. It repeats all gates before deployment, serializes releases, locks the latest independently verified successful Pages SHA and stages its exact published assets and manifest. No verified predecessor means no deployment. A failed candidate live HTTP/hash/browser check triggers restoration and independent validation against the locked predecessor manifest; the release stays failed even after successful restoration. Platform outages, permission loss or manual cancellation can still require intervention.

The page Validate & Deploy action revalidates/redeploys the existing snapshot; it does not acquire new data. A true daily refresh must run data acquisition and these gates, not merely redeploy a stale snapshot. The existing authorized Tiko task “PH Lifestyle Dashboard Daily Update” is enabled daily at 10:00 Asia/Shanghai, through November 29, 2027, with the full refresh and fail-closed publication requirements. It is not a GitHub cron: the repository itself has no data-source credentials or unattended acquisition workflow. Each triggered run must independently acquire fresh data and pass all gates; failures do not authorize publishing stale or fabricated data.

## January 1, 2027 refresh verification

- Latest common complete source partition is December 30, 2026. MTD follows the data-ready month, not the runtime month. December 31 is blocked if November cannot supply an equal-day baseline; comparison dates are never silently shortened.
- All successful query CSV and SQL hashes and returned row counts were verified. Seller/Creator window values, every weekly series, industry/category daily values, every Top Product and full-store denominator were independently matched against complete source CSVs. Empty source cells remain null; unavailable order counts are not converted to zero.
- AM and Seller intervals render from metadata; targeted labels replace unsafe global date substitution. Weekly reporting keeps its verified October 1, 2026 start through a year rollover.
- Extended gates protect exact Creator identity, recomputed source coverage, explicit all-product GMV Mix denominators, Channel aliases, and all four actual AM period labels.
- The existing daily refresh task remains enabled at 10:00 Asia/Shanghai; no duplicate schedule is created.
