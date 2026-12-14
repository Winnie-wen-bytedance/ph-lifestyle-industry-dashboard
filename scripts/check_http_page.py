
#!/usr/bin/env python3
"""Verify served index bytes, data freshness, HTTP status and actual Chromium boot."""
import argparse, contextlib, hashlib, http.server, json, pathlib, re, shutil, subprocess, tempfile, threading, time, urllib.request
ROOT=pathlib.Path(__file__).resolve().parents[1]
def main():
 p=argparse.ArgumentParser();p.add_argument('--url');p.add_argument('--serve-local',action='store_true');p.add_argument('--attempts',type=int,default=6);args=p.parse_args()
 manifest=json.loads((ROOT/'release-manifest.json').read_text());browser=next((shutil.which(x) for x in ['chromium','chromium-browser','google-chrome','google-chrome-stable'] if shutil.which(x)),None)
 if not browser:raise RuntimeError('Chromium is required for HTTP release validation')
 server=None
 if args.serve_local:
  class Quiet(http.server.SimpleHTTPRequestHandler):
   def __init__(self,*a,**k):super().__init__(*a,directory=str(ROOT),**k)
   def log_message(self,*a):pass
  server=http.server.ThreadingHTTPServer(('127.0.0.1',0),Quiet);threading.Thread(target=server.serve_forever,daemon=True).start();url='http://127.0.0.1:'+str(server.server_address[1])+'/'
 else:
  if not args.url:raise ValueError('--url or --serve-local required')
  url=args.url
 try:
  last=None
  for attempt in range(args.attempts):
   try:
    req=urllib.request.Request(url+('?release_check='+str(time.time_ns()) if '?' not in url else '&release_check='+str(time.time_ns())),headers={'Cache-Control':'no-cache','User-Agent':'DashboardReleaseValidator/1.0'})
    with urllib.request.urlopen(req,timeout=90) as response:status=response.status;raw=response.read()
    if status!=200:raise RuntimeError('HTTP status '+str(status))
    if hashlib.sha256(raw).hexdigest()!=manifest['index_sha256']:raise RuntimeError('served index hash is not the expected candidate')
    with tempfile.TemporaryDirectory(prefix='dashboard-http-browser-') as profile:
     proc=subprocess.run([browser,'--headless=new','--no-sandbox','--disable-gpu','--disable-dev-shm-usage','--no-proxy-server','--user-data-dir='+profile,'--virtual-time-budget=45000','--dump-dom',url],capture_output=True,text=True,timeout=150)
    dom=proc.stdout
    if proc.returncode!=0 or not dom:raise RuntimeError('Chromium HTTP load failed')
    if re.search(r'<[^>]+\bid=[\'"]boot[\'"]',dom):raise RuntimeError('loading overlay did not disappear')
    if not re.search(r'<html[^>]+lang=[\'"]en[\'"]',dom):raise RuntimeError('English interface not rendered')
    for required in ['L7D DGMV','L7D WoW Growth','MTD DGMV','Monthly Growth',manifest['ready_date'],'id="shopTable"','id="mtdMin"','id="mtdMax"']:
     if required not in dom:raise RuntimeError('rendered page missing '+required)
    if not re.search(r'<table[^>]+id=[\'"]shopTable[\'"][^>]*>\s*<thead',dom):raise RuntimeError('Seller table did not render')
    result={'status':'PASS','url':url,'http_status':status,'ready_date':manifest['ready_date'],'index_sha256':manifest['index_sha256'],'loading_overlay_disappeared':True,'seller_table_rendered':True,'english_interface':True,'attempt':attempt+1};print(json.dumps(result,indent=2));return 0
   except (RuntimeError,OSError,subprocess.TimeoutExpired) as exc:
    last=str(exc)
    if attempt+1<args.attempts:time.sleep(20)
  print(json.dumps({'status':'FAIL','url':url,'error':last},indent=2));return 1
 finally:
  if server:server.shutdown()
if __name__=='__main__':raise SystemExit(main())

