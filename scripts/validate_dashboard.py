#!/usr/bin/env python3
import base64, csv, gzip, io, json, math, re, subprocess, sys, tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
HTML=(ROOT/'index.html').read_text()
errors=[]
def check(cond,msg):
    if not cond: errors.append(msg)
# embedded, no first-screen external requests
check(not re.findall(r'<script[^>]+src=',HTML,re.I),'external script dependency found')
check(not re.findall(r'<link[^>]+rel=["\']stylesheet["\'][^>]+href=',HTML,re.I),'external stylesheet dependency found')
check(not re.findall(r'\bfetch\s*\(',HTML),'fetch dependency found')
blobs=[m.group(2) for m in re.finditer(r'(["\'])([A-Za-z0-9+/=]{1000,})\1',HTML)]
check(len(blobs)==2,f'expected 2 embedded gzip/base64 blobs, got {len(blobs)}')
if len(blobs)==2:
    try:
        data=json.loads(gzip.decompress(base64.b64decode(blobs[0])))
        products=json.loads(gzip.decompress(base64.b64decode(blobs[1])))
    except Exception as e:
        errors.append(f'embedded data decode failed: {e}'); data={}; products={}
else: data={}; products={}
meta=data.get('meta',{}); shops=data.get('shops',[])
required_dates={'sellerL7dCurrent','sellerL7dBaseline','sellerMtdCurrent','sellerMtdBaseline','sellerMetricReadyDate'}
check(required_dates.issubset(meta),f'missing date labels: {sorted(required_dates-set(meta))}')
check(meta.get('sellerMetricReadyDate')=='2026-11-29','unexpected data-ready date')
check(meta.get('shopCount')==len(shops),'seller count mismatch')
check(len(shops)==1416,'seller coverage changed from validated population')
core={'l7dDgmv','l7dGrowth','mtdDgmv','momGrowth'}
for i,s in enumerate(shops):
    check(core.issubset(s),f'seller {s.get("id",i)} missing core field key')
    c=float(s.get('current',{}).get('gmv_usd') or 0); b=float(s.get('baseline',{}).get('gmv_usd') or 0)
    got=s.get('mtdDgmv')
    check(got is not None and math.isclose(float(got),c/29,rel_tol=0,abs_tol=1e-7),f'seller {s.get("id",i)} MTD DGMV formula mismatch')
    exp=(c/29)/(b/29)-1 if b else None
    mom=s.get('momGrowth')
    check((exp is None and mom is None) or (exp is not None and mom is not None and math.isclose(float(mom),exp,rel_tol=0,abs_tol=1e-7)),f'seller {s.get("id",i)} Monthly Growth formula mismatch')
ids={str(s.get('id')) for s in shops}
check(set(products)==ids,'Top Products seller population mismatch')
required_product={'product_id','product_title','current_gmv','prior_gmv','current_orders','prior_orders','growth_rate','gmv_mix','impressions','page_views','clicks','ctr','click_to_order_rate','aov'}
for sid,rows in products.items():
    check(len(rows)<=5,f'{sid} has more than 5 Top Products')
    vals=[float(r['current_gmv']) if r.get('current_gmv') is not None else float('-inf') for r in rows]
    check(vals==sorted(vals,reverse=True),f'{sid} Top Products not sorted by current GMV desc')
    for r in rows: check(required_product.issubset(r),f'{sid}/{r.get("product_id")} missing product fields')
# required seller controls, options, sorting and inclusive boundaries
for token in ['id="mtdMin"','id="mtdMax"','Min $','Max $','All Sellers','L7D WoW Decline','L7D WoW Growth','Monthly Growth Decline','Monthly Growth Increase','No Current Sales','v>=min','v<=max']:
    check(token in HTML,f'missing seller filter token: {token}')
check("r==='down'?Number(a.l7dGrowth)-Number(b.l7dGrowth)" in HTML,'decline sorting direction incorrect/missing')
check("r==='up'?Number(b.l7dGrowth)-Number(a.l7dGrowth)" in HTML,'growth sorting direction incorrect/missing')
check("r==='monthDown'?Number(a.momGrowth)-Number(b.momGrowth)" in HTML,'monthly decline sorting incorrect/missing')
check("r==='monthUp'?Number(b.momGrowth)-Number(a.momGrowth)" in HTML,'monthly growth sorting incorrect/missing')
check('Number(b.mtdDgmv||0)-Number(a.mtdDgmv||0)' in HTML,'default MTD DGMV descending sort missing')
for label in ['L7D DGMV','L7D WoW Growth','MTD DGMV','Monthly Growth']:
    check(label in HTML,f'missing core label {label}')
check('Historical Period Change' not in HTML,'forbidden Historical Period Change restored')
# CSV exact headers and full filtered result source
check("exportCSV(shopRows,'shop')" in HTML,'CSV does not export full filtered seller set')
check("['l7dDgmv','L7D DGMV']" in HTML and "['momGrowth','Monthly Growth']" in HTML,'CSV core headers missing')
# table typography/alignment hard gate
for token in ['font-size:11px','line-height:1.35','text-align:center!important','vertical-align:middle!important']:
    check(token in HTML,f'table style gate missing: {token}')
# Top Product null and growth mapping
check("function productMoney(v){return v==null?'':money2(v)}" in HTML,'Top Product null-money blank formatter missing')
check('${growth(r.growth_rate)}' in HTML,'Top Product growth_rate not rendered')
check('${growth(r.gmv_growth)}' not in HTML,'obsolete Top Product gmv_growth renderer remains')
check("product_title||'Untitled product'" not in HTML,'missing product title is being fabricated')
# English UI: reject known CJK in visible/code payload excluding embedded blobs and vendored minified pako comments/data
inspect=HTML
for b64 in blobs: inspect=inspect.replace(b64,'')
check(not re.search(r'[\u4e00-\u9fff]',inspect),'non-English CJK text found in interface source')
# JS syntax: extract inline script and check with node
scripts=re.findall(r'<script[^>]*>(.*?)</script>',HTML,re.S|re.I)
check(len(scripts)==1,'expected one inline script')
if scripts:
    with tempfile.NamedTemporaryFile('w',suffix='.js',delete=False) as f:
        f.write(scripts[0]); js=f.name
    cp=subprocess.run(['node','--check',js],text=True,capture_output=True)
    check(cp.returncode==0,'JavaScript syntax check failed: '+cp.stderr.strip())
if errors:
    print('VALIDATION FAILED')
    for e in errors[:100]: print('-',e)
    print('error_count',len(errors))
    sys.exit(1)
print(json.dumps({'status':'PASS','ready_date':meta['sellerMetricReadyDate'],'seller_count':len(shops),'top_product_sellers':len(products),'top_product_rows':sum(map(len,products.values())),'current_l7d':meta['sellerL7dCurrent'],'previous_l7d':meta['sellerL7dBaseline'],'mtd':meta['sellerMtdCurrent'],'prior_month_comparable':meta['sellerMtdBaseline']},indent=2))
