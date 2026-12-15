
"""Real-browser, event-driven regressions; no dashboard/data files are changed."""
import html
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


class WeeklyChartTests(unittest.TestCase):
    def test_weekly_data_svg_filters_and_details(self):
        browser = next((shutil.which(name) for name in (
            'chromium', 'chromium-browser', 'google-chrome', 'google-chrome-stable'
        ) if shutil.which(name)), None)
        self.assertIsNotNone(browser, 'Chromium is required for event-driven UI release validation')
        source = (ROOT / 'index.html').read_text()
        capture = ('<script>window.__weeklyAuditErrors=[];'
                   'addEventListener("error",e=>window.__weeklyAuditErrors.push(e.message));'
                   'addEventListener("unhandledrejection",e=>window.__weeklyAuditErrors.push(String(e.reason)));'
                   '</script>')
        injected = (ROOT / 'scripts/tests/weekly_charts_browser.js').read_text()
        candidate = source.replace('<head>', '<head>' + capture, 1).replace(
            '</body>', '<script>' + injected + '</script></body>', 1
        )
        with tempfile.TemporaryDirectory(prefix='dashboard-ui-audit-') as directory:
            temp = Path(directory)
            page = temp / 'dashboard.html'
            page.write_text(candidate)
            proc = subprocess.run([
                browser, '--headless', '--no-sandbox', '--disable-dev-shm-usage',
                '--disable-gpu', '--no-first-run', '--no-default-browser-check',
                '--disable-background-networking', '--user-data-dir=' + str(temp / 'profile'),
                '--virtual-time-budget=30000', '--dump-dom', page.as_uri()
            ], capture_output=True, text=True, timeout=180)
        match = re.search(r'<pre id="weekly-charts-gate">(.*?)</pre>', proc.stdout, re.S)
        self.assertIsNotNone(match, 'Browser emitted no completed UI test result: ' + proc.stderr[-1500:])
        result = json.loads(html.unescape(match.group(1)))
        print('WEEKLY_CHART_RESULT=' + json.dumps(result, ensure_ascii=False))
        self.assertEqual(proc.returncode, 0, proc.stderr[-1500:])
        self.assertEqual(result['status'], 'PASS', json.dumps(result, ensure_ascii=False))
        self.assertFalse(result['errors'])


if __name__ == '__main__':
    unittest.main()

