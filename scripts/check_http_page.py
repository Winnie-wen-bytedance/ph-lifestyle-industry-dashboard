
#!/usr/bin/env python3
"""Verify an explicit release manifest; resolve a verified last-good Pages snapshot."""
import argparse
import hashlib
import http.server
import json
import os
import pathlib
import re
import shutil
import subprocess
import tarfile
import tempfile
import threading
import time
import urllib.request
import io

ROOT = pathlib.Path(__file__).resolve().parents[1]
PUBLISH_ASSETS = ('index.html', 'product_top5.json', 'product_top5.json.gz',
                  'release-manifest.json', '.nojekyll')
LIVE_STEP = 'Verify live HTTP and browser loading'


def gh_json(endpoint):
    return json.loads(subprocess.check_output(['gh', 'api', endpoint], text=True))


def api_rows(endpoint, key=None):
    """Read every page when necessary, stopping as soon as the caller has a match."""
    for page in range(1, 10001):
        payload = gh_json(endpoint + ('&' if '?' in endpoint else '?') + f'per_page=100&page={page}')
        rows = payload[key] if key else payload
        yield from rows
        if len(rows) < 100:
            return
    raise RuntimeError('GitHub pagination limit reached without a verified previous release')


def resolve_previous(repository, current_run_id, output_dir):
    if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repository):
        raise ValueError('Invalid repository')
    base = f'repos/{repository}'
    selected = None
    runs = api_rows(base + '/actions/workflows/pages.yml/runs?status=success&branch=main', 'workflow_runs')
    for run in runs:
        if str(run['id']) == str(current_run_id) or run.get('conclusion') != 'success':
            continue
        sha = run.get('head_sha', '')
        if not re.fullmatch(r'[0-9a-f]{40}', sha):
            continue
        jobs = api_rows(base + f"/actions/runs/{run['id']}/jobs", 'jobs')
        verified = any(job.get('conclusion') == 'success' and
                       all(any(step.get('name') == name and step.get('conclusion') == 'success'
                               for step in job.get('steps', [])) for name in ('Deploy', LIVE_STEP))
                       for job in jobs)
        if not verified:
            continue
        for deployment in api_rows(base + f'/deployments?sha={sha}&environment=github-pages'):
            if deployment.get('sha') != sha:
                continue
            statuses = list(api_rows(base + f"/deployments/{deployment['id']}/statuses"))
            if statuses and statuses[0].get('state') in ('success', 'inactive') and any(
                    state.get('state') == 'success' for state in statuses):
                selected = {'run_id': run['id'], 'sha': sha, 'deployment_id': deployment['id']}
                break
        if selected:
            break
    if not selected:
        raise RuntimeError('No successful workflow with successful Deploy, online verification and Pages deployment; refusing to deploy')
    env = dict(os.environ, GIT_CONFIG_NOSYSTEM='1')
    subprocess.run(['git', 'fetch', '--no-tags', 'origin', selected['sha']], cwd=ROOT, env=env, check=True)
    archive = subprocess.check_output(['git', 'archive', selected['sha'], *PUBLISH_ASSETS], cwd=ROOT, env=env)
    output_dir = pathlib.Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(archive)) as source:
        for name in PUBLISH_ASSETS:
            member = source.getmember(name)
            if not member.isfile():
                raise RuntimeError('Previous asset is not a regular file: ' + name)
            with source.extractfile(member) as content:
                (output_dir / name).write_bytes(content.read())
    manifest = json.loads((output_dir / 'release-manifest.json').read_text())
    if hashlib.sha256((output_dir / 'index.html').read_bytes()).hexdigest() != manifest['index_sha256']:
        raise RuntimeError('Previous snapshot does not match its manifest; refusing to deploy')
    return selected


def verify_http(url, manifest, browser):
    separator = '&' if '?' in url else '?'
    checked_url = url + separator + 'release_check=' + str(time.time_ns())
    request = urllib.request.Request(checked_url, headers={'Cache-Control': 'no-cache', 'User-Agent': 'DashboardReleaseValidator/1.0'})
    with urllib.request.urlopen(request, timeout=90) as response:
        status, raw = response.status, response.read()
    if status != 200:
        raise RuntimeError('HTTP status ' + str(status))
    if hashlib.sha256(raw).hexdigest() != manifest['index_sha256']:
        raise RuntimeError('served index hash is not the expected release')
    with tempfile.TemporaryDirectory(prefix='dashboard-http-browser-') as profile:
        proc = subprocess.run([browser, '--headless=new', '--no-sandbox', '--disable-gpu',
                               '--disable-dev-shm-usage', '--no-proxy-server', '--user-data-dir=' + profile,
                               '--virtual-time-budget=45000', '--dump-dom', checked_url],
                              capture_output=True, text=True, timeout=150)
    dom = proc.stdout
    if proc.returncode != 0 or not dom:
        raise RuntimeError('Chromium HTTP load failed')
    if re.search(r'<[^>]+\bid=[\'"]boot[\'"]', dom):
        raise RuntimeError('loading overlay did not disappear')
    if not re.search(r'<html[^>]+lang=[\'"]en[\'"]', dom):
        raise RuntimeError('English interface not rendered')
    for required in ['L7D DGMV', 'L7D WoW Growth', 'MTD DGMV', 'Monthly Growth',
                     manifest['ready_date'], 'id="shopTable"', 'id="mtdMin"', 'id="mtdMax"']:
        if required not in dom:
            raise RuntimeError('rendered page missing ' + required)
    if not re.search(r'<table[^>]+id=[\'"]shopTable[\'"][^>]*>\s*<thead', dom):
        raise RuntimeError('Seller table did not render')
    return {'status': 'PASS', 'url': url, 'http_status': status, 'ready_date': manifest['ready_date'],
            'index_sha256': manifest['index_sha256'], 'loading_overlay_disappeared': True,
            'seller_table_rendered': True, 'english_interface': True}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--url')
    parser.add_argument('--serve-local', action='store_true')
    parser.add_argument('--manifest', type=pathlib.Path, default=ROOT / 'release-manifest.json')
    parser.add_argument('--root', type=pathlib.Path, default=ROOT)
    parser.add_argument('--attempts', type=int, default=6)
    parser.add_argument('--resolve-previous', action='store_true')
    parser.add_argument('--repository')
    parser.add_argument('--current-run-id')
    parser.add_argument('--output-dir', type=pathlib.Path)
    args = parser.parse_args()
    try:
        if args.resolve_previous:
            if not all((args.repository, args.current_run_id, args.output_dir)):
                raise ValueError('--resolve-previous requires --repository, --current-run-id and --output-dir')
            print(json.dumps(resolve_previous(args.repository, args.current_run_id, args.output_dir), indent=2))
            return 0
        if args.attempts < 1:
            raise ValueError('--attempts must be positive')
        manifest = json.loads(args.manifest.read_text())
        browser = next((shutil.which(x) for x in ['chromium', 'chromium-browser', 'google-chrome', 'google-chrome-stable'] if shutil.which(x)), None)
        if not browser:
            raise RuntimeError('Chromium is required for HTTP release validation')
        server = None
        if args.serve_local:
            class Quiet(http.server.SimpleHTTPRequestHandler):
                def __init__(self, *a, **k):
                    super().__init__(*a, directory=str(args.root), **k)
                def log_message(self, *a):
                    pass
            server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Quiet)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            url = 'http://127.0.0.1:' + str(server.server_address[1]) + '/'
        else:
            if not args.url:
                raise ValueError('--url or --serve-local required')
            url = args.url
        try:
            last = None
            for attempt in range(args.attempts):
                try:
                    result = verify_http(url, manifest, browser)
                    result['attempt'] = attempt + 1
                    print(json.dumps(result, indent=2))
                    return 0
                except (RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
                    last = str(exc)
                    if attempt + 1 < args.attempts:
                        time.sleep(20)
            print(json.dumps({'status': 'FAIL', 'url': url, 'error': last}, indent=2))
            return 1
        finally:
            if server:
                server.shutdown()
                server.server_close()
    except (RuntimeError, OSError, ValueError, KeyError, subprocess.SubprocessError, tarfile.TarError) as exc:
        print(json.dumps({'status': 'FAIL', 'error': str(exc)}, indent=2))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())

