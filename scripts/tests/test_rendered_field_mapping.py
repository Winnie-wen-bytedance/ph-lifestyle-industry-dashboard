
"""Independent browser cell-mapping checks plus fail-closed mutation regressions.
Only temporary HTML copies are changed; published dashboard/data stay untouched.
"""
import html
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


class RenderedFieldMappingTests(unittest.TestCase):
    def run_browser(self, source):
        browser = next((shutil.which(name) for name in (
            'chromium', 'chromium-browser', 'google-chrome', 'google-chrome-stable'
        ) if shutil.which(name)), None)
        self.assertIsNotNone(browser, 'Chromium required for rendered-cell release validation')
        capture = ('<script>window.__mappingAuditErrors=[];'
                   'addEventListener("error",e=>window.__mappingAuditErrors.push(e.message));'
                   'addEventListener("unhandledrejection",e=>window.__mappingAuditErrors.push(String(e.reason)));'
                   '</script>')
        injected = (ROOT / 'scripts/tests/rendered_field_mapping_browser.js').read_text()
        candidate = source.replace('<head>', '<head>' + capture, 1).replace(
            '</body>', '<script>' + injected + '</script></body>', 1)
        with tempfile.TemporaryDirectory(prefix='dashboard-mapping-audit-') as directory:
            temp = Path(directory)
            page = temp / 'dashboard.html'
            page.write_text(candidate)
            proc = subprocess.run([
                browser, '--headless', '--no-sandbox', '--disable-dev-shm-usage',
                '--disable-gpu', '--no-first-run', '--no-default-browser-check',
                '--disable-background-networking', '--user-data-dir=' + str(temp / 'profile'),
                '--virtual-time-budget=30000', '--dump-dom', page.as_uri()
            ], capture_output=True, text=True, timeout=180)
        self.assertEqual(proc.returncode, 0, proc.stderr[-1500:])
        match = re.search(r'<pre id="rendered-field-mapping-gate">(.*?)</pre>', proc.stdout, re.S)
        self.assertIsNotNone(match, 'No completed rendered-cell audit: ' + proc.stderr[-1500:])
        return json.loads(html.unescape(match.group(1)))

    def test_all_rendered_seller_core_and_product_fields(self):
        result = self.run_browser((ROOT / 'index.html').read_text())
        print('RENDERED_FIELD_MAPPING_RESULT=' + json.dumps(result, ensure_ascii=False))
        self.assertEqual(result['status'], 'PASS', json.dumps(result, ensure_ascii=False))
        self.assertFalse(result['errors'])

    def assert_render_mutation_rejected(self, before, after, message):
        source = (ROOT / 'index.html').read_text()
        self.assertEqual(source.count(before), 1, 'Mutation must target one exact rendering expression')
        result = self.run_browser(source.replace(before, after, 1))
        self.assertEqual(result['status'], 'FAIL', 'Faulty rendering unexpectedly passed')
        self.assertTrue(any(message in error for error in result['errors']), json.dumps(result, ensure_ascii=False))

    def test_seller_core_column_swap_is_rejected(self):
        self.assert_render_mutation_rejected(
            "${esc(c.shop_tier||'—')}</td><td class=\"right\">${money(x.l7dDgmv)}</td>",
            "${esc(c.shop_tier||'—')}</td><td class=\"right\">${money(x.mtdDgmv)}</td>",
            'seller core field l7dDgmv')

    def test_product_current_prior_column_swap_is_rejected(self):
        self.assert_render_mutation_rejected(
            '${productMoney(r.current_gmv)}</b>', '${productMoney(r.prior_gmv)}</b>', 'product field current_gmv')

    def test_product_missing_value_fabrication_is_rejected(self):
        self.assert_render_mutation_rejected(
            "function productMoney(v){return v==null?'':money2(v)}",
            "function productMoney(v){return v==null?'$0.00':money2(v)}", 'product field')


if __name__ == '__main__':
    unittest.main()

