
"""Synthetic period-label fixtures only; no network, production-data refresh or publish."""
import base64
from contextlib import redirect_stdout
from datetime import date, timedelta
import gzip
from html.parser import HTMLParser
import importlib.util
import io
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('refresh_period_builder', ROOT/'scripts/refresh_dashboard.py')
r = importlib.util.module_from_spec(spec)
spec.loader.exec_module(r)


def metadata(ready='2026-12-30'):
    windows = r.expected_windows(date.fromisoformat(ready))
    keys = {'current':'current', 'baseline':'prior',
            'sellerL7dCurrent':'l7d', 'sellerL7dBaseline':'previous_l7d',
            'sellerMtdCurrent':'current', 'sellerMtdBaseline':'prior',
            'amL7dCurrent':'l7d', 'amL7dBaseline':'previous_l7d',
            'amMtdCurrent':'current', 'amMtdBaseline':'prior',
            'productMtdCurrent':'current', 'productMtdBaseline':'prior'}
    return {'readyTime':ready, 'sellerMetricReadyDate':ready, 'productMetricReadyDate':ready,
            **{key:r.text_window(windows[window]) for key, window in keys.items()}}


def render_fixture(meta):
    return {'meta':meta, 'shops':[], 'creators':[],
            'productTop5Meta':{'coverage':{'sellers_with_rows':0,'missing_seller_ids':[]}}}


def baseline():
    return {'meta':{}, 'weekly':[{'week':'2026-09-28', 'start':'2026-10-01',
                                'data_start_in_scope':'2026-10-01', 'end':'2026-10-04'}],
            'shops':[{} for _ in range(1416)], 'creators':[{} for _ in range(227)]}


def early_build_fixture(ready='2026-12-30'):
    """Enough synthetic data to execute all build checks through Seller-row dispatch."""
    end = date.fromisoformat(ready)
    start = date(2026, 10, 1)
    windows = r.expected_windows(end)
    weekly = []
    day = start
    while day <= end:
        monday = day-timedelta(days=day.weekday())
        last = min(monday+timedelta(days=6), end)
        weekly.append({'week_monday':monday.isoformat(), 'start_date':day.isoformat(),
                       'end_date':last.isoformat(), 'actual_day_count':r.span((day, last)),
                       'paid_gmv_usd':float(r.span((day, last)))})
        day = last+timedelta(days=1)
    return {'ready_date':ready,
            'source_ready_dates':{ds:{'accessible':True, 'ready_date':ready} for ds in r.DATASETS},
            'windows':{key:{'start_date':win[0].isoformat(), 'end_date':win[1].isoformat()}
                       for key, win in windows.items()},
            'scope':{'market':'PH', 'currency':'USD',
                     'industry_filter_field':'lvl1_product_industry_local',
                     'industry_filter_value':'Lifestyle', 'local_filter_field':'seller_type_name',
                     'local_filter_value':'Local', 'category_dimension_field':'lvl2_product_industry_local',
                     'seller_scope':'all_store', 'managed_seller_filter_applied':False},
            'industry_windows':{key:{'paid_gmv_usd':float(r.span(win))} for key, win in windows.items()},
            'industry_daily':[{'date':(start+timedelta(days=i)).isoformat(), 'paid_gmv_usd':1.0}
                              for i in range(r.span((start, end)))],
            'industry_weekly':weekly}


class DivTexts(HTMLParser):
    def __init__(self):
        super().__init__()
        self.texts = []
        self.stack = []

    def handle_starttag(self, tag, attrs):
        if tag == 'div':
            self.stack.append([dict(attrs), ''])

    def handle_data(self, text):
        for entry in self.stack:
            entry[1] += text

    def handle_endtag(self, tag):
        if tag == 'div' and self.stack:
            self.texts.append(self.stack.pop())


class ReachedSellerRows(Exception):
    pass


class RefreshPeriodLabelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.template = (ROOT/'index.html').read_text()

    def label_texts(self, page):
        parser = DivTexts()
        parser.feed(page)
        return parser.texts

    def assert_period_labels(self, page, meta):
        divs = self.label_texts(page)
        am = [text for attrs, text in divs if attrs.get('id') == 'amPeriods']
        self.assertEqual(am, ['L7D: '+meta['amL7dCurrent']+' vs '+meta['amL7dBaseline']+
                              ' | MTD: '+meta['amMtdCurrent']+' vs '+meta['amMtdBaseline']])
        banners = [text for _, text in divs if text.startswith('Data ready through ')]
        self.assertEqual(len(banners), 1)
        self.assertTrue(banners[0].startswith('Data ready through '+meta['readyTime']+
                        ' · MTD '+meta['current']+' · Prior MTD '+meta['baseline']+
                        ' · L7D '+meta['sellerL7dCurrent']+
                        ' · Previous L7D '+meta['sellerL7dBaseline']+'.'))
        self.assertIn('Industry data ready through '+meta['readyTime'], [text for _, text in divs])
        cm = [text for _, text in divs if 'L7D metrics through ' in text and
              text.endswith('; MTD is daily-average GMV')]
        self.assertEqual(len(cm), 1)
        self.assertIn('L7D metrics through '+meta['readyTime']+';', cm[0])

    def test_december_30_has_exact_contiguous_and_equal_day_windows(self):
        meta = metadata()
        self.assertEqual(meta['amL7dCurrent'], '2026-12-24 to 2026-12-30')
        self.assertEqual(meta['amL7dBaseline'], '2026-12-17 to 2026-12-23')
        self.assertEqual(meta['amMtdCurrent'], '2026-12-01 to 2026-12-30')
        self.assertEqual(meta['amMtdBaseline'], '2026-11-01 to 2026-11-30')
        self.assert_period_labels(r.refresh_period_labels(self.template, meta), meta)

    def test_legacy_corrupted_banner_is_rebuilt_from_metadata(self):
        page = self.template.replace('L7D 2026-12-22 to 2026-12-28',
                                     'L7D 2026-12-28 to 2026-12-28')
        rendered = r.refresh_period_labels(page, metadata())
        self.assert_period_labels(rendered, metadata())
        self.assertNotIn('L7D 2026-12-28 to 2026-12-28', rendered)

    def test_old_ready_inside_unrelated_periods_and_scripts_is_not_replaced(self):
        sentinel = ('<p>Historical period: 2026-12-28 to 2027-01-03; ready 2026-12-28.</p>'
                    '<script>const historicalDate="2026-12-28";</script>')
        rendered = r.refresh_period_labels(self.template+sentinel, metadata())
        self.assertTrue(rendered.endswith(sentinel))
        self.assert_period_labels(rendered, metadata())

    def test_label_update_is_idempotent_and_preserves_all_other_bytes(self):
        rendered = r.refresh_period_labels(self.template, metadata())
        self.assertEqual(r.refresh_period_labels(rendered, metadata()), rendered)
        # The complete period-label updater does not touch scripts or embedded constants.
        self.assertEqual(re.findall(r'<script\b[^>]*>.*?</script>', self.template, re.S),
                         re.findall(r'<script\b[^>]*>.*?</script>', rendered, re.S))
        banner_tail = 'Exact roster:'
        self.assertEqual(self.template.split(banner_tail, 1)[1].split('</div>', 1)[0],
                         rendered.split(banner_tail, 1)[1].split('</div>', 1)[0])

    def test_wrong_metadata_fails_instead_of_rendering_wrong_dates(self):
        for key, replacement in [('amL7dCurrent', '2026-12-30 to 2026-12-30'),
                                 ('sellerMtdBaseline', '2026-11-01 to 2026-11-28'),
                                 ('productMetricReadyDate', '2026-12-28')]:
            with self.subTest(key=key):
                meta = metadata()
                meta[key] = replacement
                with self.assertRaises(r.BuildError):
                    r.refresh_period_labels(self.template, meta)

    def test_missing_or_duplicate_am_label_is_blocked(self):
        for page in [self.template.replace('id="amPeriods"', 'id="missingAmPeriods"'),
                     self.template+'<div id="amPeriods"></div>']:
            with self.assertRaisesRegex(r.BuildError, 'Date label not uniquely found: AM periods'):
                r.refresh_period_labels(page, metadata())

    def test_render_index_embeds_new_data_and_updates_all_known_labels(self):
        meta = metadata()
        page = r.render_index(ROOT, render_fixture(meta), {})
        for constant, expected in [('DASHBOARD_DATA_GZIP_BASE64', render_fixture(meta)),
                                   ('PRODUCT_TOP5_GZIP_BASE64', {})]:
            encoded = re.search(r'const\s+'+constant+r'\s*=\s*["\']([A-Za-z0-9+/=]+)', page)[1]
            self.assertEqual(json.loads(gzip.decompress(base64.b64decode(encoded))), expected)
        self.assert_period_labels(page, meta)

    @unittest.skipUnless(shutil.which('node'), 'Node.js unavailable')
    def test_actual_am_function_renders_metadata_in_january_and_december(self):
        function = next(line for line in self.template.splitlines() if line.startswith('function renderAM()'))
        for ready in ['2026-12-30', '2027-01-01']:
            meta = metadata(ready)
            program = ('const DATA='+json.dumps({'meta':meta, 'amRows':[]})+';'
                       'const nodes={"#amPeriods":{},"#amTable":{}};'
                       'const $=key=>nodes[key];'+function+
                       ';renderAM();process.stdout.write(nodes["#amPeriods"].textContent);')
            result = subprocess.run(['node', '-e', program], capture_output=True, text=True, check=True)
            self.assertEqual(result.stdout, 'L7D: '+meta['amL7dCurrent']+' vs '+meta['amL7dBaseline']+
                             ' | MTD: '+meta['amMtdCurrent']+' vs '+meta['amMtdBaseline'])

    @unittest.skipUnless(shutil.which('node'), 'Node.js unavailable')
    def test_javascript_syntax_in_december_30_candidate(self):
        page = r.render_index(ROOT, render_fixture(metadata()), {})
        scripts = re.findall(r'<script\b[^>]*>(.*?)</script>', page, re.S)
        with tempfile.TemporaryDirectory(prefix='period-label-syntax-') as directory:
            script = Path(directory)/'candidate.js'
            script.write_text('\n'.join(scripts))
            result = subprocess.run(['node', '--check', str(script)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_december_31_equal_day_comparison_is_explicitly_blocked(self):
        with self.assertRaisesRegex(r.BuildError, 'Previous month cannot cover equal elapsed-day count'):
            r.expected_windows(date(2026, 12, 31))
        with patch.object(r, 'atomic_write') as write:
            with self.assertRaisesRegex(r.BuildError, 'Previous month cannot cover equal elapsed-day count'):
                r.build({'ready_date':'2026-12-31', 'scope':early_build_fixture()['scope']}, baseline(), 'synthetic')
            write.assert_not_called()

    def test_blocked_december_31_main_writes_no_candidate(self):
        with tempfile.TemporaryDirectory(prefix='period-label-blocked-') as directory:
            directory = Path(directory)
            inp, base, output = directory/'input.json', directory/'baseline.json', directory/'candidate'
            inp.write_text(json.dumps({'ready_date':'2026-12-31', 'scope':early_build_fixture()['scope']}))
            base.write_text(json.dumps(baseline()))
            with patch.object(r, 'atomic_write') as write:
                with self.assertRaisesRegex(r.BuildError, 'Previous month cannot cover equal elapsed-day count'):
                    r.main(['--input',str(inp),'--baseline',str(base),'--root',str(ROOT),'--output-dir',str(output)])
                write.assert_not_called()
            self.assertFalse(output.exists())

    def test_january_1_periods_use_december_equal_days_without_october_reset(self):
        meta = metadata('2027-01-01')
        self.assertEqual(meta['amMtdCurrent'], '2027-01-01 to 2027-01-01')
        self.assertEqual(meta['amMtdBaseline'], '2026-12-01 to 2026-12-01')
        self.assertEqual(meta['amL7dCurrent'], '2026-12-26 to 2027-01-01')
        self.assertEqual(meta['amL7dBaseline'], '2026-12-19 to 2026-12-25')
        self.assert_period_labels(r.refresh_period_labels(self.template, meta), meta)

    def test_default_reporting_start_is_clipped_baseline_start_not_monday(self):
        for ready in [date(2026, 12, 30), date(2027, 1, 1)]:
            self.assertEqual(r.weekly_history_start({}, baseline(), ready), date(2026, 10, 1))

    def test_explicit_reporting_start_must_agree_everywhere_and_with_baseline(self):
        b = baseline()
        b['meta']['weekly_history_start'] = '2026-10-01'
        b['sourceCoverage'] = {'verified_scope':{'weekly_history_start':'2026-10-01'}}
        p = {'weekly_history_start':'2026-10-01', 'scope':{'weekly_history_start':'2026-10-01'},
             'builder_contract':{'weekly_history_start':'2026-10-01'}}
        self.assertEqual(r.weekly_history_start(p, b, date(2027, 1, 1)), date(2026, 10, 1))
        for scope in [p, p['scope'], p['builder_contract'], b['meta'], b['sourceCoverage']['verified_scope']]:
            with self.subTest(scope=scope):
                scope['weekly_history_start'] = '2027-10-01'
                with self.assertRaisesRegex(r.BuildError, 'established baseline reporting start'):
                    r.weekly_history_start(p, b, date(2027, 1, 1))
                scope['weekly_history_start'] = '2026-10-01'

    def test_ambiguous_or_missing_baseline_start_is_blocked(self):
        for b in [{'weekly':[]}, {'weekly':[{'week':'2026-09-28'}]},
                  {'weekly':[{'start':'2026-10-01', 'data_start_in_scope':'2026-09-28'}]}]:
            with self.assertRaises(r.BuildError):
                r.weekly_history_start({}, b, date(2027, 1, 1))

    def test_build_date_checks_accept_december_30_and_cross_year_history(self):
        for ready in ['2026-12-30', '2027-01-01']:
            with self.subTest(ready=ready), patch.object(r, 'seller_rows', side_effect=ReachedSellerRows) as seller:
                with self.assertRaises(ReachedSellerRows):
                    r.build(early_build_fixture(ready), baseline(), 'synthetic')
                schedule = seller.call_args.args[3]
                self.assertEqual(schedule[0]['start'], '2026-10-01')
                self.assertEqual(schedule[-1]['end'], ready)
                self.assertEqual(schedule[0]['week'], '2026-09-28')

    def test_changed_history_start_or_missing_daily_coverage_is_rejected(self):
        p = early_build_fixture('2027-01-01')
        p['industry_weekly'][0]['start_date'] = '2026-10-02'
        p['industry_weekly'][0]['actual_day_count'] = 3
        p['industry_weekly'][0]['paid_gmv_usd'] = 3.0
        with self.assertRaisesRegex(r.BuildError, 'established weekly_history_start'):
            r.build(p, baseline(), 'synthetic')
        p = early_build_fixture('2027-01-01')
        p['industry_daily'].pop(0)
        with self.assertRaisesRegex(r.BuildError, 'daily source incomplete'):
            r.build(p, baseline(), 'synthetic')

    def test_main_preview_keeps_final_labels_and_history_start_in_manifest(self):
        meta = metadata()
        data = {**render_fixture(meta), 'sourceCoverage':{},
                'mtdDailyCategoryGmv':{'meta':{'verified_missing_count':0}},
                'categoryData':{'rows':[]}}
        report = {'ready_date':'2026-12-30', 'weekly_history_start':'2026-10-01',
                  'windows':{key:r.text_window(win) for key, win in r.expected_windows(date(2026,12,30)).items()},
                  'seller_window_coverage':{}, 'creator_window_coverage':{}, 'product_row_count':0}
        with tempfile.TemporaryDirectory(prefix='period-label-preview-') as directory:
            directory = Path(directory)
            inp, base = directory/'input.json', directory/'baseline.json'
            output = directory/'candidate'
            inp.write_text(json.dumps({'ready_date':'2026-12-30', 'source_ready_dates':{}}))
            # A global ready-date replacement would change the valid new L7D start.
            base.write_text(json.dumps({'meta':{'sellerMetricReadyDate':'2026-12-24'}}))
            captured = {}

            def capture(path, raw):
                captured[path.name] = raw

            with patch.object(r, 'build', return_value=(data, {}, report)), \
                 patch.object(r, 'atomic_write', side_effect=capture), redirect_stdout(io.StringIO()):
                self.assertEqual(r.main(['--input',str(inp),'--baseline',str(base),
                                         '--root',str(ROOT),'--output-dir',str(output)]), 0)
            page = captured['index.html'].decode()
            self.assert_period_labels(page, meta)
            self.assertIn('L7D: 2026-12-24 to 2026-12-30', page)
            manifest = json.loads(captured['release-manifest.json'])
            self.assertEqual(manifest['weekly_history_start'], '2026-10-01')
            self.assertEqual(manifest['l7d'], meta['sellerL7dCurrent'])
            self.assertEqual(manifest['index_sha256'], r.sha(captured['index.html']))
            self.assertFalse(output.exists())

    def test_main_dry_run_has_no_global_date_replacement_or_file_writes(self):
        meta = metadata()
        data = {**render_fixture(meta), 'sourceCoverage':{},
                'mtdDailyCategoryGmv':{'meta':{'verified_missing_count':0}},
                'categoryData':{'rows':[]}}
        report = {'ready_date':'2026-12-30', 'weekly_history_start':'2026-10-01',
                  'windows':{key:r.text_window(win) for key, win in r.expected_windows(date(2026,12,30)).items()},
                  'seller_window_coverage':{}, 'creator_window_coverage':{}, 'product_row_count':0}
        with tempfile.TemporaryDirectory(prefix='period-label-dry-run-') as directory:
            inp, base = Path(directory)/'input.json', Path(directory)/'baseline.json'
            inp.write_text(json.dumps({'ready_date':'2026-12-30', 'source_ready_dates':{}}))
            # Deliberate collision: old readiness equals new L7D's first day.
            base.write_text(json.dumps({'meta':{'sellerMetricReadyDate':'2026-12-24'}}))
            actual_render = r.render_index
            pages = []

            def capture(root, fresh, products):
                page = actual_render(root, fresh, products)
                pages.append(page)
                return page

            with patch.object(r, 'build', return_value=(data, {}, report)), \
                 patch.object(r, 'render_index', side_effect=capture), \
                 patch.object(r, 'atomic_write') as write, redirect_stdout(io.StringIO()):
                self.assertEqual(r.main(['--input',str(inp),'--baseline',str(base),
                                         '--root',str(ROOT),'--dry-run']), 0)
                write.assert_not_called()
            self.assert_period_labels(pages[0], meta)
            self.assertIn('L7D: 2026-12-24 to 2026-12-30', pages[0])


if __name__ == '__main__':
    unittest.main()
