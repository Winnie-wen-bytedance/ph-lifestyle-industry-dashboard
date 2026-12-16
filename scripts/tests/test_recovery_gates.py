
"""Release recovery regressions. GitHub/deploy/browser calls are mocked; no deployment."""
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import tarfile
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('recovery_http', ROOT / 'scripts/check_http_page.py')
http = importlib.util.module_from_spec(spec)
spec.loader.exec_module(http)


class RecoveryGates(unittest.TestCase):
    def setUp(self):
        self.sha = 'a' * 40
        self.run = {'id': 9, 'head_sha': self.sha, 'conclusion': 'success'}
        self.job = {'conclusion': 'success', 'steps': [
            {'name': 'Deploy', 'conclusion': 'success'},
            {'name': http.LIVE_STEP, 'conclusion': 'success'}]}
        self.raw = b'previous index bytes'
        self.manifest = {'ready_date': '2026-12-13', 'index_sha256': hashlib.sha256(self.raw).hexdigest()}

    def archive(self, corrupt=False):
        out = io.BytesIO()
        with tarfile.open(fileobj=out, mode='w') as tar:
            for name in http.PUBLISH_ASSETS:
                data = json.dumps(self.manifest).encode() if name == 'release-manifest.json' else self.raw
                if name == 'index.html' and corrupt:
                    data = b'corrupt'
                member = tarfile.TarInfo(name)
                member.size = len(data)
                tar.addfile(member, io.BytesIO(data))
        return out.getvalue()

    def api(self, endpoint):
        if '/runs?' in endpoint:
            return {'workflow_runs': [dict(self.run, id=10, head_sha='b' * 40), self.run]}
        if '/runs/10/jobs' in endpoint:
            return {'jobs': [{'conclusion': 'success', 'steps': []}]}
        if '/jobs?' in endpoint:
            return {'jobs': [self.job]}
        if '/statuses?' in endpoint:
            return [{'state': 'inactive'}, {'state': 'success'}]
        if '/deployments?' in endpoint:
            return [{'id': 7, 'sha': self.sha}]
        self.fail('unexpected API endpoint ' + endpoint)

    def test_locks_verified_run_not_newest_unverified_or_head_parent(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(http, 'gh_json', side_effect=self.api), \
                patch.object(http.subprocess, 'run') as fetch, \
                patch.object(http.subprocess, 'check_output', return_value=self.archive()) as archive:
            selected = http.resolve_previous('owner/repo', 99, tmp)
            self.assertEqual(selected, {'run_id': 9, 'sha': self.sha, 'deployment_id': 7})
            self.assertEqual({p.name for p in Path(tmp).iterdir()}, set(http.PUBLISH_ASSETS))
            self.assertIn(self.sha, archive.call_args.args[0])
            self.assertNotIn('HEAD^', archive.call_args.args[0])
            self.assertEqual(fetch.call_args.kwargs['env']['GIT_CONFIG_NOSYSTEM'], '1')

    def test_no_verified_previous_fails_closed(self):
        with patch.object(http, 'gh_json', return_value={'workflow_runs': []}), patch.object(http.subprocess, 'run') as git:
            with self.assertRaisesRegex(RuntimeError, 'No successful workflow'):
                http.resolve_previous('owner/repo', 99, '/unused')
            git.assert_not_called()

    def test_failed_online_step_is_not_successful_release(self):
        self.job['steps'][1]['conclusion'] = 'failure'
        with patch.object(http, 'gh_json', side_effect=self.api), patch.object(http.subprocess, 'run') as git:
            with self.assertRaisesRegex(RuntimeError, 'No successful workflow'):
                http.resolve_previous('owner/repo', 99, '/unused')
            git.assert_not_called()

    def test_missing_successful_deployment_rejected(self):
        original = self.api
        with patch.object(http, 'gh_json', side_effect=lambda endpoint: [] if '/statuses?' in endpoint else original(endpoint)):
            with self.assertRaisesRegex(RuntimeError, 'No successful workflow'):
                http.resolve_previous('owner/repo', 99, '/unused')

    def test_wrong_previous_hash_rejected(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(http, 'gh_json', side_effect=self.api), \
                patch.object(http.subprocess, 'run'), patch.object(http.subprocess, 'check_output', return_value=self.archive(True)):
            with self.assertRaisesRegex(RuntimeError, 'does not match'):
                http.resolve_previous('owner/repo', 99, tmp)

    def test_paginates_runs_beyond_first_page(self):
        with patch.object(http, 'gh_json', side_effect=[{'workflow_runs': [{'id': i} for i in range(100)]}, {'workflow_runs': [{'id': 101}]}]) as api:
            self.assertEqual(len(list(http.api_rows('runs?status=success', 'workflow_runs'))), 101)
            self.assertIn('page=2', api.call_args.args[0])

    def test_current_run_excluded(self):
        with patch.object(http, 'gh_json', return_value={'workflow_runs': [self.run]}):
            with self.assertRaisesRegex(RuntimeError, 'No successful workflow'):
                http.resolve_previous('owner/repo', 9, '/unused')

    def rendered(self):
        return '<html lang="en"><div>2026-12-13 L7D DGMV L7D WoW Growth MTD DGMV Monthly Growth</div><input id="mtdMin"><input id="mtdMax"><table id="shopTable"><thead></thead></table></html>'

    def response(self, status=200, raw=None):
        class Response:
            def __enter__(inner):
                return inner
            def __exit__(inner, *args):
                return None
            def read(inner):
                return self.raw if raw is None else raw
        result = Response()
        result.status = status
        return result

    def test_previous_manifest_used_and_browser_url_cache_busted(self):
        with patch.object(http.urllib.request, 'urlopen', return_value=self.response()), \
                patch.object(http.subprocess, 'run', return_value=SimpleNamespace(returncode=0, stdout=self.rendered())) as browser:
            result = http.verify_http('http://example.test/', self.manifest, 'chromium')
            self.assertEqual(result['index_sha256'], self.manifest['index_sha256'])
            self.assertEqual(result['status'], 'PASS')
            self.assertIn('release_check=', browser.call_args.args[0][-1])

    def test_bad_http_or_hash_blocks_browser(self):
        for response, message in [(self.response(503), 'HTTP status'), (self.response(raw=b'wrong'), 'hash')]:
            with self.subTest(message=message), patch.object(http.urllib.request, 'urlopen', return_value=response), \
                    patch.object(http.subprocess, 'run') as browser:
                with self.assertRaisesRegex(RuntimeError, message):
                    http.verify_http('http://example.test/', self.manifest, 'chromium')
                browser.assert_not_called()

    def test_loading_or_stale_browser_fails(self):
        for dom in [self.rendered() + '<div id="boot">Loading</div>', self.rendered().replace('2026-12-13', '2026-12-12')]:
            with patch.object(http.urllib.request, 'urlopen', return_value=self.response()), \
                    patch.object(http.subprocess, 'run', return_value=SimpleNamespace(returncode=0, stdout=dom)):
                with self.assertRaises(RuntimeError):
                    http.verify_http('http://example.test/', self.manifest, 'chromium')

    def test_explicit_manifest_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'previous-manifest.json'
            path.write_text(json.dumps(self.manifest))
            with patch('sys.argv', ['check_http_page.py', '--url', 'http://example.test/', '--manifest', str(path), '--attempts', '1']), \
                    patch.object(http.shutil, 'which', return_value='/browser'), patch.object(http, 'verify_http', return_value={'status': 'PASS'}) as verify:
                self.assertEqual(http.main(), 0)
                self.assertEqual(verify.call_args.args[1], self.manifest)

    def test_workflow_recovery_conditions_and_no_head_parent(self):
        text = (ROOT / '.github/workflows/pages.yml').read_text()
        self.assertIn('cancel-in-progress: false', text)
        self.assertNotIn('HEAD^', text)
        self.assertIn('--resolve-previous', text)
        self.assertEqual(text.count("always() && steps.live.outcome == 'failure'"), 4)
        self.assertIn('--manifest "$RUNNER_TEMP/previous/release-manifest.json"', text)
        self.assertIn("steps.rollback_upload.outcome == 'success'", text)
        self.assertIn("steps.rollback_deploy.outcome == 'success'", text)
        self.assertIn("RESTORE_VERIFY: ${{ steps.rollback_verify.outcome }}", text)
        self.assertTrue(text.rstrip().endswith('exit 1'))

    def test_every_prepublication_failure_stops_deploy(self):
        text = (ROOT / '.github/workflows/pages.yml').read_text()
        script = text.split('      - name: Validate dashboard release gates', 1)[1].split('        run: |\n', 1)[1].split('      - name:', 1)[0]
        script = '\n'.join(line[10:] for line in script.splitlines())
        for fail in ['validate_dashboard.py', 'unittest', 'check_http_page.py']:
            stub = 'python3(){ case "$*" in *"' + fail + '"*) return 7;; *"import json"*) echo 2026-12-13;; *) return 0;; esac; }\n'
            result = subprocess.run(['bash', '-c', stub + script + '\necho DEPLOY'], capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0, fail)
            self.assertNotIn('DEPLOY', result.stdout)

    def test_restore_failure_and_even_success_remain_failed(self):
        text = (ROOT / '.github/workflows/pages.yml').read_text()
        tail = text.split('      - name: Fail release when live verification failed', 1)[1]
        script = '\n'.join(line[10:] for line in tail.split('        run: |\n', 1)[1].splitlines())
        for failure in [None, 'RESTORE_UPLOAD', 'RESTORE_DEPLOY', 'RESTORE_VERIFY']:
            env = dict(http.os.environ, RESTORE_UPLOAD='success', RESTORE_DEPLOY='success', RESTORE_VERIFY='success')
            if failure:
                env[failure] = 'failure'
            result = subprocess.run(['bash', '-c', script], env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 1)
            self.assertIn('failed or unverified' if failure else 'independently verified', result.stdout)


if __name__ == '__main__':
    unittest.main()
