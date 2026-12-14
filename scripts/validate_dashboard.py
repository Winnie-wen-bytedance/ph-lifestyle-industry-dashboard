#!/usr/bin/env python3
"""Read-only release gates; a missing proof is not a passing check.

Run: python3 scripts/validate_dashboard.py [--expected-ready-date YYYY-MM-DD]
The expected date must come from the parent's verified data-source readiness.
No network writes, git writes, or modifications to production assets occur.

L7D proof contracts (explicit source totals, never back-solved from growth):
  shop.l7dCurrent.gmv_usd and shop.l7dBaseline.gmv_usd; or
  shop.l7d.current.gmv_usd and shop.l7d.baseline.gmv_usd; or
  shop.dailyGmv=[{date,gmv_usd}]; or
  data.sellerDailyGmv=[{seller_id,date,gmv_usd}].
Daily sources require one explicit row per seller/date in both full windows.
Top Products period proof: data.productTop5Meta={current,baseline,ready_date}
or meta.productMtdCurrent/productMtdBaseline/productMetricReadyDate.
"""
import argparse
import base64
from collections import Counter, defaultdict
from datetime import date, timedelta
import gzip
import html as html_lib
import json
import math
import sys
sys.dont_write_bytecode = True
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from html.parser import HTMLParser

ROOT = Path(__file__).resolve().parents[1]
CORE = ('l7dDgmv', 'l7dGrowth', 'mtdDgmv', 'momGrowth')
PRODUCT_FIELDS = {'product_id', 'product_title', 'current_gmv', 'prior_gmv',
                  'current_orders', 'prior_orders', 'growth_rate', 'gmv_mix',
                  'impressions', 'page_views', 'clicks', 'ctr',
                  'click_to_order_rate', 'aov'}


def number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def compatible(actual, expected):
    return actual is None if expected is None else number(actual) and math.isclose(actual, expected, rel_tol=1e-9, abs_tol=1e-7)


def ratio(current, baseline):
    return current / baseline - 1 if number(current) and number(baseline) and baseline > 0 else None


def period(value):
    found = re.findall(r'\d{4}-\d{2}-\d{2}', str(value))
    if len(found) != 2:
        raise ValueError('expected exactly two ISO dates')
    start, end = map(date.fromisoformat, found)
    if start > end:
        raise ValueError('period start is after its end')
    return start, end


def length(window):
    return (window[1] - window[0]).days + 1


class Gates:
    def __init__(self):
        self.errors, self.warnings = [], []
        self.checks = Counter()
        self.sections = {}

    def check(self, condition, message, gate='data'):
        self.checks[gate] += 1
        if not condition:
            self.errors.append({'gate': gate, 'message': message})
        return bool(condition)

    def warn(self, message):
        if message not in self.warnings:
            self.warnings.append(message)


class PageParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags = []

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))


def embedded_data(source, g):
    blobs = re.findall(r'["\']([A-Za-z0-9+/=]{1000,})["\']', source)
    decoded = []
    for value in blobs:
        try:
            raw = base64.b64decode(value, validate=True)
            g.check(raw[:2] == b'\x1f\x8b', 'embedded data is not gzip', 'inline')
            decoded.append(json.loads(gzip.decompress(raw)))
        except (ValueError, OSError, json.JSONDecodeError) as exc:
            g.check(False, 'embedded gzip/base64 JSON decode failed: ' + str(exc), 'inline')
    data = [x for x in decoded if isinstance(x, dict) and 'meta' in x and 'shops' in x]
    products = [x for x in decoded if isinstance(x, dict) and x not in data]
    g.check(len(data) == 1 and len(products) == 1 and len(decoded) == 2,
            'expected exactly one embedded main data object and one product object', 'inline')
    return (data[0] if len(data) == 1 else {}, products[0] if len(products) == 1 else {}, blobs)


def validate_periods(meta, g, expected_date=None):
    names = ('sellerL7dCurrent', 'sellerL7dBaseline', 'sellerMtdCurrent', 'sellerMtdBaseline')
    result = {}
    for name in names:
        try:
            result[name] = period(meta.get(name))
        except ValueError as exc:
            g.check(False, name + ': ' + str(exc), 'dates')
    try:
        ready = date.fromisoformat(meta.get('sellerMetricReadyDate', ''))
        if expected_date:
            g.check(ready == date.fromisoformat(expected_date), 'ready date does not match verified expected-ready-date', 'dates')
    except (TypeError, ValueError):
        g.check(False, 'missing or invalid sellerMetricReadyDate', 'dates')
        return result
    if all(name in result for name in names):
        current, previous = result[names[0]], result[names[1]]
        mtd, baseline = result[names[2]], result[names[3]]
        g.check(current == (ready - timedelta(days=6), ready), 'current L7D is not the latest consecutive seven days', 'dates')
        g.check(previous == (ready - timedelta(days=13), ready - timedelta(days=7)), 'previous L7D is not the immediately preceding consecutive seven days', 'dates')
        g.check(mtd == (ready.replace(day=1), ready), 'MTD does not start on month day 1 and end at data readiness', 'dates')
        prior_month_end = ready.replace(day=1) - timedelta(days=1)
        g.check(baseline[0] == prior_month_end.replace(day=1), 'baseline is not the previous month starting day 1', 'dates')
        g.check(baseline[1].month == prior_month_end.month and baseline[1].year == prior_month_end.year,
                'baseline extends outside the previous month', 'dates')
        g.check(length(mtd) == length(baseline), 'MTD and prior-month comparable windows have unequal day counts', 'dates')
        for key, expected in [('current', mtd), ('baseline', baseline), ('amL7dCurrent', current),
                              ('amL7dBaseline', previous), ('amMtdCurrent', mtd), ('amMtdBaseline', baseline)]:
            if key in meta:
                try:
                    g.check(period(meta[key]) == expected, key + ' differs from Seller metric windows', 'dates')
                except ValueError:
                    g.check(False, key + ' is not a valid period', 'dates')
    return result


def daily_totals(rows, windows, sid, g):
    dates = {}
    for row in rows:
        if not isinstance(row, dict):
            g.check(False, sid + ' daily source row is not an object', 'l7d')
            continue
        day, value = row.get('date'), row.get('gmv_usd')
        if day in dates:
            g.check(False, sid + ' duplicated daily GMV source date ' + str(day), 'l7d')
        dates[day] = value
    totals = []
    for window in windows:
        required = [(window[0] + timedelta(days=i)).isoformat() for i in range(length(window))]
        if not all(day in dates and number(dates[day]) for day in required):
            g.check(False, sid + ' missing or null daily GMV in an L7D source window', 'l7d')
            totals.append(None)
        else:
            totals.append(sum(dates[day] for day in required))
    return totals


def l7d_totals(shop, data_daily, windows, g):
    if 'l7dCurrent' in shop or 'l7dBaseline' in shop:
        objects = [shop.get('l7dCurrent'), shop.get('l7dBaseline')]
    elif 'l7d' in shop:
        objects = [shop.get('l7d', {}).get('current'), shop.get('l7d', {}).get('baseline')]
    elif 'dailyGmv' in shop or shop['id'] in data_daily:
        return daily_totals(shop.get('dailyGmv', data_daily.get(shop['id'], [])), windows, shop['id'], g)
    else:
        return None
    for obj in objects:
        g.check(isinstance(obj, dict) and 'gmv_usd' in obj,
                shop['id'] + ' L7D source object missing gmv_usd', 'l7d')
    return [obj.get('gmv_usd') if isinstance(obj, dict) else None for obj in objects]


def validate_data(data, products, g, expected_date=None):
    meta, shops = data.get('meta', {}), data.get('shops', [])
    golden = json.loads((ROOT / 'scripts/tests/seller_population.json').read_text())['seller_ids']
    ids = [s.get('id') for s in shops]
    g.check(all(isinstance(x, str) and re.fullmatch(r'\d+', x) for x in ids), 'Seller IDs must be full digit strings, not floating-point numbers', 'population')
    g.check(len(ids) == len(set(ids)), 'duplicate Seller IDs in dashboard', 'population')
    g.check(set(ids) == set(golden), 'exact Seller population changed: missing=' + str(len(set(golden)-set(ids))) + ', extra=' + str(len(set(ids)-set(golden))), 'population')
    g.check(meta.get('shopCount') == len(shops), 'meta.shopCount differs from actual rows', 'population')
    g.check(set(products) == set(golden), 'Top Products dictionary must have one key per exact baseline Seller ID (empty rows allowed)', 'population')
    g.check(meta.get('region') == 'PH' and meta.get('industry') == 'Lifestyle' and meta.get('sellerType') == 'Local', 'country/industry/seller scope mismatch', 'population')
    windows = validate_periods(meta, g, expected_date)
    daily = defaultdict(list)
    for row in data.get('sellerDailyGmv', []):
        sid = row.get('seller_id')
        g.check(isinstance(sid, str) and sid in set(golden), 'daily source contains unknown/non-string Seller ID', 'population')
        daily[sid].append(row)
    proven = 0
    for shop in shops:
        sid = str(shop.get('id'))
        g.check(all(k in shop for k in CORE), sid + ' missing one of four core field keys', 'seller')
        for key in CORE:
            g.check(shop.get(key) is None or number(shop.get(key)), sid + ' invalid/nonfinite numeric field ' + key, 'seller')
        for key in ['current', 'baseline']:
            obj = shop.get(key, {})
            g.check('gmv_usd' in obj, sid + ' missing source GMV in ' + key, 'seller')
            g.check(obj.get('gmv_usd') is None or number(obj.get('gmv_usd')), sid + ' nonfinite source GMV in ' + key, 'seller')
            if 'seller_id' in obj:
                g.check(obj['seller_id'] == shop.get('id'), sid + ' ' + key + ' Seller ID mismatch', 'population')
            if obj.get('country') is not None:
                g.check(obj['country'] == 'PH', sid + ' source country is not PH', 'population')
        current = shop.get('current', {}).get('gmv_usd')
        baseline = shop.get('baseline', {}).get('gmv_usd')
        if 'sellerMtdCurrent' in windows and 'sellerMtdBaseline' in windows:
            cd, bd = length(windows['sellerMtdCurrent']), length(windows['sellerMtdBaseline'])
            expected = current / cd if number(current) else None
            previous = baseline / bd if number(baseline) else None
            g.check(compatible(shop.get('mtdDgmv'), expected), sid + ' MTD DGMV != source current GMV / elapsed MTD days', 'seller')
            g.check(compatible(shop.get('momGrowth'), ratio(expected, previous)), sid + ' Monthly Growth formula mismatch', 'seller')
        if 'sellerL7dCurrent' in windows and 'sellerL7dBaseline' in windows:
            source = l7d_totals(shop, daily, [windows['sellerL7dCurrent'], windows['sellerL7dBaseline']], g)
            if source is not None:
                proven += 1
                current7, baseline7 = source
                expected7 = current7 / 7 if number(current7) else None
                previous7 = baseline7 / 7 if number(baseline7) else None
                g.check(compatible(shop.get('l7dDgmv'), expected7), sid + ' L7D DGMV formula mismatch', 'l7d')
                g.check(compatible(shop.get('l7dGrowth'), ratio(expected7, previous7)), sid + ' L7D WoW Growth formula mismatch', 'l7d')
    g.check(proven == len(shops), 'L7D source-window proof missing for ' + str(len(shops)-proven) + ' sellers; do not infer totals from displayed DGMV/growth', 'l7d')
    g.sections['l7d_source_sellers'] = proven
    g.warn('GMV Mix denominator is not independently recomputed unless all-product source totals are present; top-five rows must not be used as the denominator.')
    for sid, rows in products.items():
        if not g.check(isinstance(rows, list), sid + ' Top Products rows must be a list', 'products'):
            continue
        g.check(len(rows) <= 5, sid + ' more than five Top Products', 'products')
        product_ids = [row.get('product_id') for row in rows]
        g.check(len(product_ids) == len(set(product_ids)), sid + ' duplicate product IDs within seller', 'products')
        values = [row.get('current_gmv') for row in rows]
        if all(v is None or number(v) for v in values):
            sort_values = [v if v is not None else -math.inf for v in values]
            g.check(sort_values == sorted(sort_values, reverse=True), sid + ' Top Products are not current Paid GMV descending/null last', 'products')
        mixes = [row.get('gmv_mix') for row in rows]
        if all(value is None or number(value) for value in mixes):
            if any(value is not None and (value < 0 or value > 1 + 1e-9) for value in mixes) or sum(value for value in mixes if value is not None) > 1 + 1e-8:
                g.sections['gmv_mix_denominator_review_sellers'] = g.sections.get('gmv_mix_denominator_review_sellers', 0) + 1
                g.warn('Some GMV Mix rows or top-five sums exceed 100%; verify the all-product Paid GMV denominator and source compatibility. No correction or seller-GMV denominator substitution was made.')
        for row in rows:
            pid = str(row.get('product_id'))
            g.check(PRODUCT_FIELDS.issubset(row), sid + '/' + pid + ' missing required product keys', 'products')
            g.check(isinstance(row.get('product_id'), str) and bool(re.fullmatch(r'\d+', row['product_id'])), sid + ' product ID must be a full digit string', 'products')
            g.check(row.get('product_title') is None or isinstance(row.get('product_title'), str), sid + '/' + pid + ' title has invalid type', 'products')
            for key in PRODUCT_FIELDS - {'product_id', 'product_title'}:
                value = row.get(key)
                g.check(value is None or number(value), sid + '/' + pid + ' invalid/nonfinite ' + key, 'products')
            for actual, numerator, denominator, growth in [
                    ('growth_rate', 'current_gmv', 'prior_gmv', True),
                    ('ctr', 'clicks', 'impressions', False),
                    ('click_to_order_rate', 'current_orders', 'clicks', False),
                    ('aov', 'current_gmv', 'current_orders', False)]:
                n, d = row.get(numerator), row.get(denominator)
                expected = (n / d - (1 if growth else 0)) if number(n) and number(d) and d > 0 else None
                g.check(compatible(row.get(actual), expected), sid + '/' + pid + ' ' + actual + ' formula/null behavior mismatch', 'products')
    pmeta = data.get('productTop5Meta', {})
    pcurrent = pmeta.get('current', meta.get('productMtdCurrent'))
    pbaseline = pmeta.get('baseline', meta.get('productMtdBaseline'))
    pready = pmeta.get('ready_date', meta.get('productMetricReadyDate'))
    try:
        g.check(period(pcurrent) == windows.get('sellerMtdCurrent') and period(pbaseline) == windows.get('sellerMtdBaseline') and pready == meta.get('sellerMetricReadyDate'), 'Top Products comparison periods/readiness differ from the Seller MTD periods', 'dates')
    except ValueError:
        g.check(False, 'Top Products actual comparison-period/readiness metadata is missing; current Seller metadata alone does not prove product freshness', 'dates')
    category_meta = data.get('categoryData', {}).get('meta', {})
    for key, seller_key in [('current', 'sellerMtdCurrent'), ('baseline', 'sellerMtdBaseline'), ('l7d_current', 'sellerL7dCurrent'), ('l7d_baseline', 'sellerL7dBaseline')]:
        try:
            g.check(period(category_meta.get(key)) == windows.get(seller_key), 'category ' + key + ' period differs from Seller dates', 'dates')
        except ValueError:
            g.check(False, 'missing category comparison date: ' + key, 'dates')
    g.check(category_meta.get('ready_time') == meta.get('sellerMetricReadyDate'), 'category data-ready date differs from Seller readiness', 'dates')
    mix = data.get('weeklyMix', {})
    g.check(mix.get('readyThrough') == meta.get('sellerMetricReadyDate'), 'weekly mix readyThrough differs from Seller readiness', 'dates')
    weeks = mix.get('weeks', [])
    last = None
    for week in weeks:
        try:
            win = (date.fromisoformat(week['start']), date.fromisoformat(week['end']))
            g.check(win[0] <= win[1] and week.get('days') == length(win), 'weekly row day count/date mismatch', 'dates')
            if last:
                g.check(win[0] == last + timedelta(days=1), 'weekly chart has a gap, overlap or unsorted dates', 'dates')
            last = win[1]
        except (ValueError, KeyError, TypeError):
            g.check(False, 'invalid weekly chart dates', 'dates')
    g.check(bool(weeks) and last and last.isoformat() == mix.get('readyThrough'), 'weekly chart does not reach its declared readyThrough', 'dates')
    md = data.get('mtdDailyCategoryGmv', {})
    try:
        dmeta = md.get('meta', {})
        win = (date.fromisoformat(dmeta['start_date']), date.fromisoformat(dmeta['end_date']))
        g.check(win == windows.get('sellerMtdCurrent'), 'daily category table dates differ from current MTD', 'dates')
        expected_dates = [(win[0] + timedelta(days=i)).isoformat() for i in range(length(win))]
        g.check(md.get('dates') == expected_dates, 'daily category table date coverage is not continuous/complete/sorted', 'dates')
        # Explicit source-verified sparse category/day groups are null, never zero-filled.
        declared = dmeta.get('verified_missing_cells', [])
        declared_keys = [(c.get('name'), c.get('date')) for c in declared]
        actual_missing = [(row.get('name'), day) for row in md.get('rows', [])
                          for day, value in zip(expected_dates, row.get('values', [])) if value is None]
        g.check(len(declared_keys) == len(set(declared_keys)), 'duplicate sparse-category missing-cell declaration', 'dates')
        g.check(set(declared_keys) == set(actual_missing), 'daily category contains undeclared or stale missing cells', 'dates')
        if declared_keys:
            g.check(dmeta.get('verification_status') == 'PASS' and
                    dmeta.get('verified_missing_count') == len(actual_missing) and
                    re.fullmatch(r'[0-9a-f]{64}', str(dmeta.get('source_payload_sha256', ''))) and
                    dmeta.get('source_payload_sha256') == data.get('sourceCoverage', {}).get('source_payload_sha256'),
                    'sparse category nulls lack source-payload verification', 'dates')
        for row in md.get('rows', []):
            g.check(len(row.get('values', [])) == len(expected_dates), 'daily category row has missing date columns', 'dates')
            g.check(all(number(value) or (value is None and (row.get('name'), day) in set(declared_keys))
                        for day, value in zip(expected_dates, row.get('values', []))),
                    'daily category data contains unverified null/nonfinite values', 'dates')
            if row.get('kind') == 'total':
                g.check(all(number(value) for value in row.get('values', [])), 'daily industry Total must not contain missing values', 'dates')
    except (ValueError, KeyError, TypeError):
        g.check(False, 'missing/invalid daily category date coverage', 'dates')
    g.sections.update(ready_date=meta.get('sellerMetricReadyDate'), seller_count=len(shops),
                      top_product_sellers=len(products), top_product_rows=sum(len(r) for r in products.values() if isinstance(r, list)),
                      periods={k: str(meta.get(k)) for k in ['sellerL7dCurrent', 'sellerL7dBaseline', 'sellerMtdCurrent', 'sellerMtdBaseline']})
    g.warn('These checks establish consistency of the supplied embedded data, not independent proof that a business-data source has been refreshed. Use --expected-ready-date from verified source readiness.')


def validate_source(source, blobs, g, temp):
    parsed = PageParser()
    parsed.feed(source)
    for tag, attrs in parsed.tags:
        if tag == 'script':
            g.check(not attrs.get('src'), 'external script dependency found', 'inline')
        if tag == 'link' and 'stylesheet' in attrs.get('rel', '').lower():
            g.check(not attrs.get('href'), 'external stylesheet dependency found', 'inline')
    g.check(not re.search(r'\b(?:fetch|XMLHttpRequest|WebSocket)\s*\(', source), 'external data/network API dependency found', 'inline')
    plain = source
    for blob in blobs:
        plain = plain.replace(blob, '')
    g.check(not re.search(r'[\u4e00-\u9fff]', plain), 'non-English CJK interface source found (business titles in embedded data are excluded)', 'english')
    g.check('Historical Period Change' not in plain, 'forbidden Historical Period Change restored', 'seller_ui')
    scripts = re.findall(r'<script\b[^>]*>(.*?)</script>', source, re.S | re.I)
    node = shutil.which('node')
    g.check(bool(node), 'Node.js missing: cannot verify JavaScript syntax/runtime', 'javascript')
    if node:
        for i, script in enumerate(scripts):
            file = temp / ('inline-' + str(i) + '.js')
            file.write_text(script)
            proc = subprocess.run([node, '--check', str(file)], capture_output=True, text=True, timeout=60)
            g.check(proc.returncode == 0, 'inline JavaScript syntax error: ' + proc.stderr.strip()[:1000], 'javascript')


def run_runtime(g, target):
    node = shutil.which('node')
    if not node:
        return
    proc = subprocess.run([node, str(ROOT/'scripts/tests/runtime_dashboard.cjs'), str(target)], capture_output=True, text=True, timeout=90)
    try:
        result = json.loads(proc.stdout)
        g.sections['runtime'] = result
        g.check(proc.returncode == 0 and result.get('status') == 'PASS', 'real JavaScript runtime regression tests failed', 'runtime')
        for error in result.get('errors', []):
            g.check(False, error, 'runtime')
    except json.JSONDecodeError:
        g.check(False, 'runtime test returned no structured result: ' + (proc.stderr or proc.stdout)[:1000], 'runtime')


def run_browser(g, source, temp):
    browser = next((shutil.which(name) for name in ['chromium', 'chromium-browser', 'google-chrome', 'google-chrome-stable'] if shutil.which(name)), None)
    if not browser:
        g.check(False, 'browser not installed: computed th/td typography/alignment and overlay disappearance are unverified', 'browser')
        return
    error_capture = '<script>window.__dashboardGateErrors=[];addEventListener("error",e=>window.__dashboardGateErrors.push(e.message));addEventListener("unhandledrejection",e=>window.__dashboardGateErrors.push(String(e.reason)))</script>'
    injected = (ROOT/'scripts/tests/browser_dashboard.js').read_text()
    file = temp/'browser-dashboard.html'
    file.write_text(source.replace('<head>', '<head>'+error_capture, 1).replace('</body>', '<script>'+injected+'</script></body>', 1))
    try:
        proc = subprocess.run([browser, '--headless', '--no-sandbox', '--disable-dev-shm-usage', '--disable-gpu',
                               '--no-first-run', '--no-default-browser-check', '--disable-background-networking',
                               '--user-data-dir='+str(temp/'browser-profile'), '--virtual-time-budget=30000',
                               '--dump-dom', file.as_uri()], capture_output=True, text=True, timeout=180)
        found = re.search(r'<pre id="dashboard-browser-gate">(.*?)</pre>', proc.stdout, re.S)
        if not found:
            g.check(False, 'browser emitted no completed gate result: ' + proc.stderr[-1000:], 'browser')
            return
        result = json.loads(html_lib.unescape(found.group(1)))
        g.sections['browser'] = result
        g.check(proc.returncode == 0 and result.get('status') == 'PASS', 'browser computed-style/load/render checks failed', 'browser')
        for error in result.get('errors', []):
            g.check(False, error, 'browser')
    except (subprocess.TimeoutExpired, json.JSONDecodeError) as exc:
        g.check(False, 'browser test incomplete: ' + str(exc), 'browser')


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--expected-ready-date')
    args = parser.parse_args()
    g = Gates()
    try:
        source = (ROOT/'index.html').read_text()
        data, products, blobs = embedded_data(source, g)
        if data:
            validate_data(data, products, g, args.expected_ready_date)
            product_asset = ROOT/'product_top5.json'
            if product_asset.exists():
                g.check(json.loads(product_asset.read_text()) == products, 'product_top5.json and the embedded product data differ', 'products')
        with tempfile.TemporaryDirectory(prefix='.release-gates-', dir=ROOT/'scripts/tests') as directory:
            temp = Path(directory)
            validate_source(source, blobs, g, temp)
            run_runtime(g, ROOT/'index.html')
            run_browser(g, source, temp)
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as exc:
        g.check(False, 'validation could not complete: ' + str(exc), 'environment')
    result = {'status': 'PASS' if not g.errors else 'FAIL', 'scope': 'local pre-publish release gates; no refreshed-data claim',
              **g.sections, 'checks_by_gate': dict(g.checks), 'error_count': len(g.errors),
              'errors': g.errors[:100], 'errors_truncated': len(g.errors)>100, 'warnings': g.warnings,
              'post_publish_not_checked': ['GitHub Actions success', 'live HTTP 200', 'live loading-overlay disappearance']}
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 1 if g.errors else 0


if __name__ == '__main__':
    raise SystemExit(main())
