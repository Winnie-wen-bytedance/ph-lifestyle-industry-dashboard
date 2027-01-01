
#!/usr/bin/env python3
"""Fresh snapshot builder; read-only by default, --apply required for asset writes.
No git/network/publish actions. Baseline is used ONLY for identities, dictionaries
and layout. Input must contain verified scope or builder_contract metadata:
market='PH', currency='USD', industry_filter_field='lvl1_product_industry_local',
industry_filter_value='Lifestyle', local_filter_field/local_filter_value='Local'
(or a real local_predicate), category_dimension_field='lvl2_product_industry_local',
seller_scope='all_store'. Never add these assertions without source query proof.

JSON: ready_date, source_ready_dates, windows, industry_windows/daily/weekly,
category_windows/daily/weekly, sellers[{seller_id,windows,weekly}],
creators[{creator_uid,windows,weekly}], product_top5[{seller_id,products,
seller_current_gmv_denominator}]. --output-dir writes preview files only.
"""
import argparse
import base64
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import gzip
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sys
import tempfile

WINDOWS = ('current', 'prior', 'l7d', 'previous_l7d')
ALIASES = {'baseline': 'prior', 'prev_l7d': 'previous_l7d'}
CORE = ('l7dDgmv', 'l7dGrowth', 'mtdDgmv', 'momGrowth')
DATASETS = ('2276014', '2260782', '1315748')
FIELDS = {
 'gmv_usd': ('paid_gmv_usd', 'gmv_usd', 'total_gmv_usd'),
 'main_order_cnt': ('paid_main_orders', 'main_order_cnt', 'paid_order_cnt'),
 'live_video_gmv_usd': ('live_gmv_usd', 'live_video_gmv_usd'),
 'video_gmv_usd': ('video_gmv_usd',),
 'window_gmv_usd': ('product_card_gmv_usd', 'window_gmv_usd'),
 'affiliate_gmv_usd': ('affiliate_gmv_usd',),
 'self_promotion_gmv_usd': ('self_selling_gmv_usd', 'self_gmv_usd', 'self_promotion_gmv_usd'),
 'selling_shops': ('selling_seller_cnt', 'selling_seller_count', 'selling_sellers', 'selling_shops', 'distinct_selling_sellers'),
 'showcase_gmv_usd': ('showcase_gmv_usd', 'product_card_gmv_usd', 'window_gmv_usd'),
 'live_hours': ('live_duration_hours', 'ec_live_hours', 'live_hours'),
 'live_count': ('live_session_count', 'live_count', 'live_cnt'),
 'video_publish_count': ('video_publish_count', 'publish_video_count', 'post_cnt')}

class BuildError(ValueError):
    pass

def require(ok, message):
    if not ok:
        raise BuildError(message)

def canonical(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode()

def sha(value):
    return hashlib.sha256(value).hexdigest()

def first(row, names, default=None):
    # A present null is not replaced by another metric.
    for name in names:
        if name in row:
            return row[name]
    return default

def number(value):
    if value is None or value == '':
        return None
    require(not isinstance(value, bool), 'Boolean numeric business metric')
    try:
        d = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise BuildError('Invalid numeric value: ' + repr(value)[:80])
    require(d.is_finite(), 'Nonfinite numeric value')
    value = float(d)
    require(math.isfinite(value), 'Numeric value outside finite JSON range')
    return value

def rawnum(row, aliases):
    return number(first(row, aliases))

def covered(row):
    v = row.get('covered', True)
    require(v in (True, False, 'true', 'false', 'True', 'False', None), 'Invalid coverage marker')
    return v in (True, 'true', 'True')

def ratio(n, d, growth=False, signed=False):
    if n is None or d is None or (d == 0 if signed else d <= 0):
        return None
    return n / d - (1 if growth else 0)

def diff(n, d):
    return n - d if n is not None and d is not None else None

def sum_known(values):
    values = [v for v in values if v is not None]
    return math.fsum(values) if values else None

def sum_complete(values):
    return math.fsum(values) if values and all(v is not None for v in values) else None

def identifier(v):
    require(isinstance(v, str) and re.fullmatch(r'\d+', v), 'ID must be full digit string: ' + repr(v))
    return v

def win_key(v):
    v = ALIASES.get(v, v)
    require(v in WINDOWS, 'Unknown window: ' + str(v))
    return v

def period(v):
    if isinstance(v, dict):
        start, end = first(v, ('start_date','start')), first(v, ('end_date','end'))
    else:
        found = re.findall(r'\d{4}-\d{2}-\d{2}', str(v))
        require(len(found) == 2, 'Window needs exactly two ISO dates')
        start, end = found
    require(start and end, 'Window missing start/end')
    start, end = date.fromisoformat(start), date.fromisoformat(end)
    require(start <= end, 'Reversed window')
    return start, end

def span(w):
    return (w[1]-w[0]).days+1

def text_window(w):
    return w[0].isoformat()+' to '+w[1].isoformat()

def expected_windows(ready):
    prev = ready.replace(day=1)-timedelta(days=1)
    require(ready.day <= prev.day, 'Previous month cannot cover equal elapsed-day count')
    return {'current': (ready.replace(day=1), ready),
            'prior': (prev.replace(day=1), prev.replace(day=ready.day)),
            'l7d': (ready-timedelta(days=6), ready),
            'previous_l7d': (ready-timedelta(days=13), ready-timedelta(days=7))}

def weekly_history_start(p, b, ready):
    """Keep the established reporting start, including across calendar years.

    Explicit declarations may confirm the baseline start, never silently shift it.
    Monday week keys are not reporting starts: the first week can be clipped.
    """
    declared = []
    for label, obj in [('input', p), ('input scope', p.get('scope', {})),
                       ('input contract', p.get('builder_contract', {})),
                       ('baseline metadata', b.get('meta', {})),
                       ('baseline scope', b.get('sourceCoverage', {}).get('verified_scope', {}))]:
        if 'weekly_history_start' in obj:
            value = obj['weekly_history_start']
            require(isinstance(value, str), label+' weekly_history_start must be an ISO date')
            declared.append((label, date.fromisoformat(value)))
    rows = b.get('weekly', [])
    require(isinstance(rows, list) and rows, 'Baseline actual first-week reporting start missing')
    first_week = rows[0]
    starts = [date.fromisoformat(first_week[key]) for key in
              ('start_date', 'start', 'data_start_in_scope', 'actual_start_date') if first_week.get(key)]
    require(starts and len(set(starts)) == 1, 'Baseline first-week actual start missing or conflicting')
    baseline_start = starts[0]
    require(all(value == baseline_start for _, value in declared),
            'weekly_history_start differs from established baseline reporting start')
    require(baseline_start <= ready, 'Weekly history starts after ready date')
    return baseline_start


def window_objects(v):
    require(isinstance(v, (list, dict)), 'Missing aggregate window matrix')
    pairs = [(first(r, ('window','period')), r) for r in v] if isinstance(v,list) else v.items()
    out = {}
    for key, row in pairs:
        key = win_key(key)
        require(key not in out and isinstance(row,dict), 'Duplicate or invalid window aggregate')
        out[key] = row
    return out

def check_scope(p):
    s = {**p.get('scope', {}), **p.get('builder_contract', {})}
    require(first(s, ('market','country','region')) == 'PH', 'Explicit PH scope required')
    require(s.get('currency') == 'USD', 'Explicit USD currency required')
    require(s.get('industry_filter_field') == 'lvl1_product_industry_local' and
            s.get('industry_filter_value') == 'Lifestyle', 'Unverified Local Lifestyle predicate')
    pred = first(s, ('local_seller_predicate','local_predicate','local_filter_predicate','seller_type_predicate'))
    field = first(s, ('local_seller_filter_field','local_filter_field','seller_type_filter_field'))
    value = first(s, ('local_seller_filter_value','local_filter_value','seller_type_filter_value'))
    require((isinstance(pred,str) and 'local' in pred.lower() and '=' in pred) or
            (isinstance(field,str) and field.strip() and value == 'Local'),
            'Verified Local Seller predicate missing; All scope is not accepted')
    require(first(s, ('category_dimension_field','category_group_field','l2_industry_field')) in
            ('lvl2_product_industry_local','level2_product_industry_local'),
            'Category requires Local level-2 industry, not second_category_id/name')
    require(first(s, ('seller_scope','seller_gmv_scope')) in ('all_store','full_store','all_seller_products'),
            'Full-store Seller GMV proof missing; Lifestyle product subset is not Seller GMV')
    require(s.get('managed_seller_filter_applied') is not True, 'Industry must not be managed-roster-only')
    return s

def metrics(row, keys=()):
    result = {k: None for k in keys}
    result.update({k: None for k in FIELDS})
    if row and covered(row):
        for key in keys:
            if key in row and isinstance(row[key], (int,float,str)):
                result[key] = number(row[key])
        for key, aliases in FIELDS.items():
            result[key] = rawnum(row, aliases)
    result['aov_usd'] = ratio(result['gmv_usd'], result['main_order_cnt'])
    result['aov'] = result['aov_usd']
    result['showcase_gmv_percentage_usd'] = ratio(result['showcase_gmv_usd'], result['gmv_usd'])
    for target, source in [('affiliate_gmv_percentage_usd','affiliate_gmv_usd'),
                           ('live_gmv_percentage_usd','live_video_gmv_usd'),
                           ('video_gmv_percentage_usd','video_gmv_usd'),
                           ('window_gmv_percentage_usd','window_gmv_usd'),
                           ('self_promotion_gmv_percentage_usd','self_promotion_gmv_usd')]:
        result[target] = ratio(result[source], result['gmv_usd'])
    return result

def core(ws, elapsed):
    c,b,a,p = (ws[w].get('gmv_usd') for w in WINDOWS)
    return dict(l7dDgmv=ratio(a,7), l7dGrowth=ratio(a,p,True),
                mtdDgmv=ratio(c,elapsed), momGrowth=ratio(c,b,True))

def population(rows, aliases, golden, label):
    if isinstance(rows,dict):
        rows = [{aliases[0]: sid, **v} for sid,v in rows.items()]
    require(isinstance(rows,list), label+' needs full population')
    out = {}
    for row in rows:
        sid = identifier(first(row,aliases))
        require(sid not in out, label+' duplicate ID '+sid)
        out[sid] = row
    require(set(out) == set(golden), label+' population mismatch: missing='+
            str(len(set(golden)-set(out)))+', extra='+str(len(set(out)-set(golden))))
    return out



def week_dates(row):
    start = first(row, ('actual_start_date','start','start_date'))
    end = first(row, ('actual_end_date','end','end_date'))
    require(start and end, 'Weekly row lacks actual dates')
    start,end = date.fromisoformat(start),date.fromisoformat(end)
    days = span((start,end))
    require(1 <= days <= 7, 'Weekly span must be 1-7 actual days')
    declared = rawnum(row, ('actual_day_count','days','day_count'))
    require(declared is not None and declared == days, 'Weekly actual-day count mismatch')
    monday = first(row, ('week_monday','week_start'))
    monday = date.fromisoformat(monday) if monday else start-timedelta(days=start.weekday())
    require(monday.weekday() == 0 and monday <= start <= end <= monday+timedelta(days=6),
            'Weekly boundary does not belong to declared Monday week')
    return {'week':monday.isoformat(), 'week_start':monday.isoformat(),
            'data_start_in_scope':start.isoformat(), 'data_end_in_scope':end.isoformat(),
            'start':start.isoformat(), 'end':end.isoformat(),
            'days':days, 'partialWeek':days != 7,
            'label':start.strftime('%b %d')+'–'+end.strftime('%b %d')}

def weekly_rows(rows, schedule=None, extra_keys=()):
    require(isinstance(rows,list), 'Weekly source must be a list')
    out, seen = [], set()
    for row in rows:
        w = week_dates(row)
        require(w['start'] not in seen, 'Duplicate weekly row at entity grain')
        seen.add(w['start'])
        m = metrics(row, extra_keys)
        m.update(paid_gmv_usd=m['gmv_usd'],paid_main_orders=m['main_order_cnt'],
                 live_gmv_usd=m['live_video_gmv_usd'],product_card_gmv_usd=m['window_gmv_usd'],
                 self_selling_gmv_usd=m['self_promotion_gmv_usd'],
                 live_session_count=m['live_count'],live_duration_hours=m['live_hours'])
        out.append({**w, **m, 'covered':covered(row), 'dgmv':ratio(m['gmv_usd'],w['days'])})
    out.sort(key=lambda r:r['start'])
    if schedule is not None:
        actual=[(r['week'],r['start'],r['end'],r['days']) for r in out]
        expected=[(r['week'],r['start'],r['end'],r['days']) for r in schedule]
        mismatches=[{'source':a,'reporting':e} for a,e in zip(actual,expected) if a!=e]
        require(len(out)==len(schedule) and not mismatches,
                'Entity weekly reporting bounds unverified; first mismatches='+str(mismatches[:3]))
        require(all((r['end'],r['days']) == (s['end'],s['days']) for r,s in zip(out,schedule)),
                'Entity weekly dates differ from industry schedule')
    else:
        require(out, 'Industry weekly source is empty')
        for a,b in zip(out,out[1:]):
            require(date.fromisoformat(b['start']) == date.fromisoformat(a['end'])+timedelta(days=1),
                    'Industry weekly gap/overlap')
    for i,row in enumerate(out):
        row['growth'] = ratio(row['dgmv'],out[i-1]['dgmv'],True) if i else None
    return out

def summary_metric(m):
    return {'gmv_usd':m['gmv_usd'], 'main_order_cnt':m['main_order_cnt'],
            'aov':m['aov_usd'], 'selling_shops':m['selling_shops'],
            'affiliate_gmv_usd':m['affiliate_gmv_usd'],
            'affiliate_share':ratio(m['affiliate_gmv_usd'],m['gmv_usd']),
            'live_gmv_usd':m['live_video_gmv_usd'], 'video_gmv_usd':m['video_gmv_usd'],
            'product_card_gmv_usd':m['window_gmv_usd'],
            'self_selling_gmv_usd':m['self_promotion_gmv_usd']}

def source_proof(dataset, ready, windows, raw, coverage):
    return {'source_dataset_id':dataset, 'ready_date':ready,
            'windows':{k:text_window(v) for k,v in windows.items()},
            'covered':all(coverage.values()), 'coverage_by_window':coverage,
            'raw_source_values':raw,
            'null_policy':'Missing source facts stay null; explicit source zero is retained.'}

def aggregate_members(members, key, window, complete=False):
    vals = [m[window].get(key) for m in members]
    return sum_complete(vals) if complete else sum_known(vals)

def aggregate_weekly(members, schedule):
    out=[]
    for i,w in enumerate(schedule):
        source=[s['q4Weekly'][i] for s in members]
        keys=set().union(*(r.keys() for r in source)) & set(FIELDS)
        agg={k:sum_known([r.get(k) for r in source]) for k in keys}
        full={k:sum_complete([r.get(k) for r in source]) for k in keys}
        out.append({**{k:w[k] for k in ('week','start','end','days','partialWeek','label')},
                    **agg,'dgmv':ratio(agg.get('gmv_usd'),w['days']),
                    'completeDgmv':ratio(full.get('gmv_usd'),w['days']),
                    'known_fact_subtotal':True,
                    'source_covered':sum(r.get('gmv_usd') is not None for r in source),
                    'accounts':len(source)})
    for i,r in enumerate(out):
        r.update(week_start=r['week'],data_start_in_scope=r['start'],data_end_in_scope=r['end'],
                 paid_gmv_usd=r.get('gmv_usd'),paid_main_orders=r.get('main_order_cnt'),
                 live_gmv_usd=r.get('live_video_gmv_usd'),product_card_gmv_usd=r.get('window_gmv_usd'),
                 self_selling_gmv_usd=r.get('self_promotion_gmv_usd'),
                 live_session_count=r.get('live_count'),live_duration_hours=r.get('live_hours'))
        r['growth']=ratio(r['completeDgmv'],out[i-1]['completeDgmv'],True) if i else None
    return out

def seller_rows(p,b,windows,schedule):
    golden=[identifier(s['id']) for s in b['shops']]
    src=population(p.get('sellers'), ('seller_id','id','shop_id'), golden,'Seller')
    keys=[x['key'] for x in b.get('shopMetricDict',[]) if x.get('key') not in
          {'account_manager_name','country','seller_id','shop_id','store_code','store_name'}]
    shops=[]
    for old in b['shops']:
        sid=old['id']; row=src[sid]; raw=window_objects(row.get('windows',{}))
        require(set(raw)==set(WINDOWS),sid+' missing explicit source window object')
        for w,r in raw.items():
            if r.get('seller_id') is not None:
                require(r['seller_id']==sid,sid+' window Seller ID mismatch')
        for r in row.get('weekly',[]):
            require(first(r,('seller_id','shop_id'),sid)==sid,sid+' weekly source Seller mismatch')
        identity={k:old.get('current',{}).get(k) for k in ('store_name','store_code')}
        identity.update(seller_id=sid,shop_id=sid,account_manager_name=old.get('am'),country='PH')
        ws={w:{**metrics(raw[w],keys),**identity} for w in WINDOWS}
        shops.append({'id':sid,'am':old.get('am'), 'name':identity['store_name'],
                      'current':ws['current'], 'baseline':ws['prior'],
                      'l7dCurrent':ws['l7d'], 'l7dBaseline':ws['previous_l7d'],
                      **core(ws,span(windows['current'])), 'tier':None,'ses':None,'ccr':None,
                      'sourceProof':source_proof('2276014',p['ready_date'],windows,raw,
                           {w:covered(raw[w]) and ws[w]['gmv_usd'] is not None for w in WINDOWS}),
                      'q4Weekly':weekly_rows(row.get('weekly',[]),schedule)})
    for row in shops:
        row['sourceProof'].update(l7d_gmv_usd=row['l7dCurrent']['gmv_usd'],
                                 previous_l7d_gmv_usd=row['l7dBaseline']['gmv_usd'],
                                 current_gmv_usd=row['current']['gmv_usd'],
                                 prior_gmv_usd=row['baseline']['gmv_usd'])
    return shops

def am_rows(shops,b,windows,schedule):
    grouped=defaultdict(list)
    for shop in shops: grouped[shop['am']].append(shop)
    rows=[]
    total_current=sum_complete([s['current']['gmv_usd'] for s in shops])
    total_prior=sum_complete([s['baseline']['gmv_usd'] for s in shops])
    total_diff=diff(total_current,total_prior)
    for old in b.get('amRows',[]):
        am=old['am']; members=grouped.pop(am,[])
        require(members,'Baseline AM has no mapped Sellers: '+str(am))
        windows_m={}
        complete_m={}
        for outkey,source in [('current','current'),('prior','baseline'),('l7d','l7dCurrent'),
                              ('previous_l7d','l7dBaseline')]:
            keys=FIELDS.keys()
            m={k:aggregate_members(members,k,source) for k in keys}
            full={k:aggregate_members(members,k,source,True) for k in keys}
            m.update(shops=len(members),aov=ratio(m['gmv_usd'],m['main_order_cnt']),
                     affiliate_share=ratio(m['affiliate_gmv_usd'],m['gmv_usd']),
                     ads_total_revenue_usd=None,ads_roas=None)
            windows_m[outkey]=m;complete_m[outkey]=full
        c=core(windows_m,span(windows['current'])); comp=core(complete_m,span(windows['current']))
        # Subtotals are shown with coverage; comparisons require full relevant matrices.
        c['l7dGrowth']=comp['l7dGrowth'];c['momGrowth']=comp['momGrowth']
        rows.append({'am':am,'current':windows_m['current'],'baseline':windows_m['prior'],**c,
                     'gmvGrowth':comp['momGrowth'],
                     'contribution':ratio(diff(complete_m['current']['gmv_usd'],
                                  complete_m['prior']['gmv_usd']),total_diff,signed=True),
                     'targetAccounts':None,'okrDag':None,'actualDag':c['mtdDgmv'],
                     'targetAttainment':None,
                     'source_covered_current':sum(s['current']['gmv_usd'] is not None for s in members),
                     'source_covered_prior':sum(s['baseline']['gmv_usd'] is not None for s in members),
                     'coverage_note':'Known-fact subtotal; incomplete comparisons remain blank.',
                     'q4Weekly':aggregate_weekly(members,schedule)})
    require(not grouped,'Mapped Sellers have AM ownership absent from baseline AM rows')
    return sorted(rows,key=lambda r:-(r['current']['gmv_usd'] if r['current']['gmv_usd'] is not None else -math.inf))

def creator_rows(p,b,windows,schedule):
    golden=[identifier(s['id']) for s in b['creators']]
    src=population(p.get('creators'),('creator_uid','uid','creator_id','id'),golden,'Creator')
    owners={r['uid']:r for r in b['cmCreators']}
    require(set(owners)==set(golden),'CM baseline ownership does not match Creator roster')
    creators,details=[],[]
    for old in b['creators']:
        uid=old['id']; row=src[uid]; raw=window_objects(row.get('windows',{}));own=owners[uid]
        require(set(raw)==set(WINDOWS),uid+' missing Creator window object')
        for r in raw.values():
            cid=first(r,('creator_uid','uid','creator_id'))
            require(cid is None or cid==uid,'Creator UID mismatch in source window')
        for r in row.get('weekly',[]):
            require(first(r,('creator_uid','uid','creator_id'),uid)==uid,uid+' weekly source Creator mismatch')
        identity={'handle':old.get('current',{}).get('handle'),'mcn':None}
        identity['handle']=own.get('handle',identity['handle']);identity['creator_id']=uid
        ws={w:{**metrics(raw[w]),**identity} for w in WINDOWS}
        for w,m in ws.items():
            m.update(total_gmv_usd=m['gmv_usd'],total_main_orders=m['main_order_cnt'],
                     aov=m['aov_usd'],live_gmv_usd=m['live_video_gmv_usd'],
                     live_gmv_share=ratio(m['live_video_gmv_usd'],m['gmv_usd']),
                     video_gmv_share=ratio(m['video_gmv_usd'],m['gmv_usd']),
                     showcase_gmv_share=ratio(m['showcase_gmv_usd'],m['gmv_usd']))
        qw=weekly_rows(row.get('weekly',[]),schedule)
        proof=source_proof('2260782',p['ready_date'],windows,raw,
                           {w:covered(raw[w]) and ws[w]['gmv_usd'] is not None for w in WINDOWS})
        # This export may use Payment Orders for transactions and Author Details
        # for content. Preserve the verified split instead of mislabelling GMV.
        creator_sources=p.get('metric_sources',{}).get('creator')
        if creator_sources:
            require(creator_sources.get('transactions') in DATASETS and
                    creator_sources.get('content') in DATASETS,
                    'Unverified Creator metric source dataset')
            proof['source_dataset_id']=creator_sources['transactions']
            proof['source_dataset_ids']=list(dict.fromkeys(creator_sources.values()))
            proof['metric_sources']=creator_sources
        creators.append({'id':uid,'current':ws['current'],'baseline':ws['prior'],
                         'l7dCurrent':ws['l7d'],'l7dBaseline':ws['previous_l7d'],
                         **core(ws,span(windows['current'])),'q4Weekly':qw,'sourceProof':proof})
        a,z=ws['l7d'],ws['previous_l7d'];c=core(ws,span(windows['current']))
        detail={'uid':uid,'handle':identity['handle'],'cm':own['cm'],
                'dagmv':c['l7dDgmv'],'wow':c['l7dGrowth'],'mtd':c['mtdDgmv'],'mom':c['momGrowth'],
                'okr':None,'attainment':None,'gap':None,'octDagmv':None,
                'liveDagmv':ratio(a['live_video_gmv_usd'],7),
                'liveWow':ratio(a['live_video_gmv_usd'],z['live_video_gmv_usd'],True),
                'videoDagmv':ratio(a['video_gmv_usd'],7),
                'videoWow':ratio(a['video_gmv_usd'],z['video_gmv_usd'],True),
                'goLive':a['live_count'],'liveDuration':a['live_hours'],
                'liveDurationWow':ratio(a['live_hours'],z['live_hours'],True),
                'publishNum':a['video_publish_count'],
                'publishWow':ratio(a['video_publish_count'],z['video_publish_count'],True),
                'activePosting':None, 'source':proof,'sourceProof':proof,
                'channelWindows':{'uid':uid,'covered':proof['covered'],
                                  **{w:ws[w] for w in WINDOWS},'prev_l7d':ws['previous_l7d']},
                'current':ws['current'],'baseline':ws['prior'],
                'l7dCurrent':a,'l7dBaseline':z,'q4Weekly':qw}
        # Do not turn publish counts into registration or activity status.
        details.append(detail)
    groups=defaultdict(list)
    for d in details: groups[d['cm']].append(d)
    cmrows=[]
    for old in b['cmRows']:
        cm=old['cm']; members=groups.pop(cm,[]);require(members,'CM has no Creator members')
        agg,full={},{}
        for w,k in [('current','current'),('prior','baseline'),('l7d','l7dCurrent'),('previous_l7d','l7dBaseline')]:
            agg[w]={m:sum_known([s[k].get(m) for s in members]) for m in FIELDS}
            full[w]={m:sum_complete([s[k].get(m) for s in members]) for m in FIELDS}
        c=core(agg,span(windows['current']));q=core(full,span(windows['current']));a,z=agg['l7d'],full['previous_l7d']
        ac=full['l7d']
        cmrows.append({'cm':cm,'accounts':len(members), 'dagmv':c['l7dDgmv'],'mtd':c['mtdDgmv'],
                       'wow':q['l7dGrowth'],'mom':q['momGrowth'],
                       'liveDagmv':ratio(a['live_video_gmv_usd'],7),
                       'videoDagmv':ratio(a['video_gmv_usd'],7),
                       'goLive':a['live_count'],'liveDuration':a['live_hours'],'publishNum':a['video_publish_count'],
                       **{dest:ratio(ac[key],z[key],True) for dest,key in
                          [('liveWow','live_video_gmv_usd'),('videoWow','video_gmv_usd'),
                           ('liveDurationWow','live_hours'),('publishWow','video_publish_count')]},
                       'okr':None,'attainment':None,'gap':None,'octDagmv':None,
                       'source_covered_current':sum(s['current']['gmv_usd'] is not None for s in members),
                       'coverage_note':'Known-fact subtotal; comparisons require complete matrices.',
                       'q4Weekly':aggregate_weekly(members,schedule)})
    require(not groups,'Unexpected CM ownership outside baseline')
    return creators,details,cmrows



def category_id(row):
    label=first(row,('lvl2_product_industry_local','level2_product_industry_local',
                     'l2_industry_name','local_l2_industry','category','l2_category_name'))
    code=first(row,('level2_industry_code','l2_industry_code','lvl2_product_industry_local_code'))
    if label is None or label == '':
        return 'Unclassified (source L2 missing)',code,None
    require(isinstance(label,str),'Category label must be string or null')
    label={'Auto&Motor':'Auto & Motor'}.get(label,label)
    return label,code,first(row,('lvl2_product_industry_local','l2_industry_name','category','l2_category_name'))

def category_metric(raw,keys):
    m=metrics(raw)
    out={k:None for k in keys}
    out.update(gmv_usd=m['gmv_usd'],paid_order_cnt=m['main_order_cnt'],aov_usd=m['aov_usd'],
               selling_shops=m['selling_shops'],live_gmv_usd=m['live_video_gmv_usd'],
               video_gmv_usd=m['video_gmv_usd'],product_card_gmv_usd=m['window_gmv_usd'],
               affiliate_gmv_usd=m['affiliate_gmv_usd'],self_selling_gmv_usd=m['self_promotion_gmv_usd'])
    return out

def category_build(p,b,windows,schedule):
    rows=p.get('category_windows');require(isinstance(rows,list),'Need exact Local category window aggregates')
    grouped=defaultdict(dict);identity={}
    allowed={r['category'] for r in b['categoryData']['rows'] if not r.get('is_total')}
    for row in rows:
        label,code,source=category_id(row);w=win_key(first(row,('window','period')))
        require(label in allowed,'Unexpected non-Local industry group '+label)
        require(w not in grouped[label],'Duplicate category window; never sum conflicting IDs')
        grouped[label][w]=row;identity[label]=(code,source)
    require(grouped,'No category source rows')
    absent_groups=sorted(label for label in allowed if label not in grouped or not any(covered(row) for row in grouped[label].values()))
    for label in absent_groups:
        grouped[label]={}
        identity[label]=(None,None if label=='Unclassified (source L2 missing)' else label)
    daily=p.get('category_daily');require(isinstance(daily,list),'Missing category daily source')
    byday={};
    for row in daily:
        label,code,source=category_id(row);dt=row.get('date');date.fromisoformat(dt)
        require(label in allowed,'Daily category outside fixed Local industry groups')
        require((label,dt) not in byday,'Duplicate category/day grain')
        byday[label,dt]=row;identity.setdefault(label,(code,source))
    keys=[z['key'] for z in b['categoryData'].get('detail_metric_dict',[])]
    iw=window_objects(p.get('industry_windows',[]));full={w:category_metric(iw[w],keys) for w in WINDOWS}
    total_diff=diff(full['current']['gmv_usd'],full['prior']['gmv_usd'])
    output=[]
    for label,raw in grouped.items():
        ws={w:category_metric(raw.get(w),keys) for w in WINDOWS}
        c,z=ws['current'],ws['prior'];a,v=ws['l7d'],ws['previous_l7d'];code,source=identity[label]
        result={'category':label,'level2_industry_code':code,'current':c,'baseline':z,
                'change':{k:ratio(c.get(k),z.get(k),True) for k in c},
                'shares':{k:ratio(c.get(k),c['gmv_usd']) for k in
                          ('live_gmv_usd','video_gmv_usd','product_card_gmv_usd')},
                'target':{'monthly_gmv_usd':None,'dag_usd':None},'target_attainment':None,
                'actual_dag_usd':ratio(c['gmv_usd'],span(windows['current'])),
                'mtd_dgmv_usd':ratio(c['gmv_usd'],span(windows['current'])),
                'monthly_growth':ratio(c['gmv_usd'],z['gmv_usd'],True),
                'l7d':{'current_gmv_usd':a['gmv_usd'],'baseline_gmv_usd':v['gmv_usd'],
                       'dgmv_usd':ratio(a['gmv_usd'],7),'growth':ratio(a['gmv_usd'],v['gmv_usd'],True)},
                'detail_metric_count':len(keys),'source_l2_category':source,
                'source_l2_missing':source is None,'is_total':False,
                'gmv_delta_usd':diff(c['gmv_usd'],z['gmv_usd']),
                'gmv_share':ratio(c['gmv_usd'],full['current']['gmv_usd']),
                'contribution':ratio(diff(c['gmv_usd'],z['gmv_usd']),total_diff,signed=True),
                'source_window_rows':{w:int(w in raw and covered(raw[w])) for w in WINDOWS}}
        weekly=[r for r in p.get('category_weekly',[]) if category_id(r)[0]==label]
        result['q4Weekly']=weekly_rows(weekly,schedule) if weekly else []
        output.append(result)
    for i,w in enumerate(schedule):
        vals=[r['q4Weekly'][i]['gmv_usd'] for r in output if r['q4Weekly']]
        v=sum_known(vals)
        require(v is not None and abs(v-w['gmv_usd'])<=0.0001,
                'Local category weekly/industry reconciliation failed '+w['start'])
    output.sort(key=lambda r:(r['current']['gmv_usd'] is None,
                  -(r['current']['gmv_usd'] or 0),r['category']))
    for rank,row in enumerate(output,1):row['rank']=rank
    for w in WINDOWS:
        val=sum_known([category_metric(raw.get(w),keys)['gmv_usd'] for raw in grouped.values()])
        expected=full[w]['gmv_usd']
        require(val is not None and expected is not None and abs(val-expected)<=0.0001,
                'Category/industry GMV window reconciliation failed: '+w)
    total={'category':'Total','level2_industry_code':None,'current':full['current'],'baseline':full['prior'],
           'change':{k:ratio(full['current'].get(k),full['prior'].get(k),True) for k in full['current']},
           'shares':{k:ratio(full['current'][k],full['current']['gmv_usd']) for k in
                      ('live_gmv_usd','video_gmv_usd','product_card_gmv_usd')},
           'target':{'monthly_gmv_usd':None,'dag_usd':None},'target_attainment':None,
           'actual_dag_usd':ratio(full['current']['gmv_usd'],span(windows['current'])),
           'mtd_dgmv_usd':ratio(full['current']['gmv_usd'],span(windows['current'])),
           'monthly_growth':ratio(full['current']['gmv_usd'],full['prior']['gmv_usd'],True),
           'l7d':{'current_gmv_usd':full['l7d']['gmv_usd'],
                  'baseline_gmv_usd':full['previous_l7d']['gmv_usd'],
                  'dgmv_usd':ratio(full['l7d']['gmv_usd'],7),
                  'growth':ratio(full['l7d']['gmv_usd'],full['previous_l7d']['gmv_usd'],True)},
           'detail_metric_count':len(keys),'is_total':True,'source_l2_category':'Total',
           'source_l2_missing':False,'rank':None,'gmv_delta_usd':total_diff,
           'gmv_share':1.0 if full['current']['gmv_usd'] else None,
           'contribution':1.0 if total_diff else None,'q4Weekly':schedule}
    meta={k:v for k,v in b['categoryData'].get('meta',{}).items() if k in
          ('data_source','target_status','category_scope_note','ranking_definition')}
    meta.update(country='PH',business_scope='Local',industry_l1='Lifestyle',
                current=text_window(windows['current']),baseline=text_window(windows['prior']),
                ready_time=p['ready_date'],l7d_current=text_window(windows['l7d']),
                l7d_baseline=text_window(windows['previous_l7d']),
                sub_industry_id=None,unverified_industry_codes_cleared=True,
                absent_source_groups=absent_groups,
                target_status='No verified current-month target supplied',
                order_count_note='Source window distinct Paid main orders. Never sum category orders to Total.',
                sparse_category_note='Missing category/day and empty source windows stay null.')
    cat={'meta':meta,'metrics':b['categoryData']['metrics'],'rows':output+[total],
         'targets':{'lifestyle':{'monthly_gmv_usd':None,'dag_usd':None},'am':{}},
         'detail_metric_dict':b['categoryData'].get('detail_metric_dict',[]),
         'detail_metric_count':len(keys),'lifestyle_actual_dag_usd':total['actual_dag_usd'],
         'lifestyle_target_attainment':None,'lifestyle_current':full['current'],
         'lifestyle_baseline':full['prior'],'lifestyle_change':total['change'],
         'lifestyle_l7d':total['l7d'],'lifestyle_mtd_dgmv_usd':total['mtd_dgmv_usd'],
         'lifestyle_monthly_growth':total['monthly_growth']}
    dates=[(windows['current'][0]+timedelta(days=i)).isoformat() for i in range(span(windows['current']))]
    daily_out=[];missing=[]
    for r in output:
        values=[]
        for dt in dates:
            val=rawnum(byday.get((r['category'],dt),{}),('paid_gmv_usd','gmv_usd'))
            values.append(val)
            if val is None:missing.append({'name':r['category'],'date':dt})
        daily_out.append({'name':r['category'],'kind':'category',
                          'source_l2_category':r['source_l2_category'],'values':values})
    industry={r['date']:r for r in p['industry_daily']}
    daily_out.append({'name':'Total','kind':'total','values':[
        rawnum(industry.get(dt,{}),('paid_gmv_usd','gmv_usd')) for dt in dates]})
    daily_meta={'country':'PH','scope':'Local','industry':'Lifestyle','currency':'USD','metric':'Paid GMV',
                'start_date':dates[0],'end_date':dates[-1],
                'month_label':windows['current'][1].strftime('%B %Y'),
                'latest_partition_ready':True,'latest_day_status':'complete',
                'latest_queried_at':datetime.now(timezone.utc).isoformat(),'source_dataset_id':'2276014',
                'verified_missing_cells':missing,'verified_missing_count':len(missing),
                'all_returned_source_categories_in_total':True,
                'missing_value_policy':'Missing category/day groups stay null; Total uses industry source.'}
    # Reconcile ALL Q4 source dates; sparse cells are never invented as zero.
    for dt,r in industry.items():
        vals=[rawnum(v,('paid_gmv_usd','gmv_usd')) for (label,d),v in byday.items() if d==dt]
        val=sum_known(vals);expected=rawnum(r,('paid_gmv_usd','gmv_usd'))
        require(val is not None and expected is not None and abs(val-expected)<=0.0001,
                'Daily Local category reconciliation failed '+dt)
    return cat,{'meta':daily_meta,'dates':dates,'rows':daily_out}

def product_build(p,ids,windows):
    src=population(p.get('product_top5'),('seller_id','id'),ids,'Product Seller')
    output={};coverage={};denominator_checks=[]
    for sid in ids:
        entry=src[sid];products=entry.get('products',[])
        require(isinstance(products,list) and len(products)<=5,'Each Seller must have at most 5 products')
        ranked=[];seen=set();entry_den=rawnum(entry,('seller_current_gmv_denominator',))
        for raw in products:
            pid=identifier(raw.get('product_id'));require(pid not in seen,'Duplicate product per Seller')
            seen.add(pid);require(raw.get('seller_id',sid)==sid,'Product source Seller mismatch')
            r={'seller_id':sid,'product_id':pid,'product_title':raw.get('product_title')}
            for k in ['current_gmv','prior_gmv','current_main_orders','prior_main_orders',
                      'current_sub_orders','prior_sub_orders','current_sku_orders','prior_sku_orders']:
                r[k]=number(raw.get(k))
            r['current_orders']=r['current_main_orders'];r['prior_orders']=r['prior_main_orders']
            for dest,aliases in [('impressions',('current_impressions','current_exposure','impressions')),
                                 ('page_views',('current_page_views','page_views')),
                                 ('clicks',('current_clicks','clicks')),
                                 ('prior_impressions',('prior_impressions','prior_exposure')),
                                 ('prior_page_views',('prior_page_views',)),('prior_clicks',('prior_clicks',))]:
                r[dest]=rawnum(raw,aliases)
            den=rawnum(raw,('seller_current_gmv_denominator','all_product_seller_current_gmv'))
            if den is None: den=entry_den
            if den is not None and entry_den is not None:
                require(math.isclose(den,entry_den,rel_tol=1e-10,abs_tol=0.0001),'Product denominator disagrees with entry')
            require(r['current_gmv'] is not None,'Ranked product missing current Paid GMV')
            require(den is not None,'Ranked product missing full all-product Seller denominator')
            r.update(seller_current_gmv_denominator=den,
                     growth_rate=ratio(r['current_gmv'],r['prior_gmv'],True),
                     gmv_mix=ratio(r['current_gmv'],den),ctr=ratio(r['clicks'],r['impressions']),
                     click_to_order_rate=ratio(r['current_orders'],r['clicks']),
                     aov=ratio(r['current_gmv'],r['current_orders']),
                     sourceProof={'source_dataset_id':'1315748','ready_date':p['ready_date'],
                                  'order_definition':'source Paid main orders',
                                  'denominator_scope':'complete all-product current-MTD Paid GMV per Seller supplied upstream',
                                  'raw_source_values':raw})
            ranked.append(r)
        ranked.sort(key=lambda r:(-r['current_gmv'],r['product_id']))
        for rank,r in enumerate(ranked,1):r['product_rank']=rank
        output[sid]=ranked;coverage[sid]=bool(ranked)
        if ranked:
            den=ranked[0]['seller_current_gmv_denominator']
            require(all(math.isclose(r['seller_current_gmv_denominator'],den,rel_tol=1e-10,abs_tol=.0001)
                        for r in ranked),'Denominator differs across Seller products')
            require(math.fsum(r['current_gmv'] for r in ranked)<=den+0.0001,
                    'Top5 exceeds source all-product denominator')
            denominator_checks.append({'seller_id':sid,'denominator':den,'passed':True})
    meta={'current':text_window(windows['current']),'baseline':text_window(windows['prior']),
          'ready_date':p['ready_date'],'current_days':span(windows['current']),
          'baseline_days':span(windows['prior']),'source_dataset_id':'1315748',
          'source_asset_url':p['source_ready_dates']['1315748'].get('asset_url'),
          'current_gmv_definition':'Source Product Detail Paid GMV USD',
          'ranking':'Current MTD Paid GMV DESC, product ID ASC, at most 5 per exact Seller',
          'prior_join':'Same current Top5 product IDs; equal elapsed-day prior MTD',
          'gmv_mix_definition':'Product Paid GMV / full all-product Seller Paid GMV from Product Detail',
          'gmv_mix_denominator_scope':'all products','gmv_mix_denominator_substitution':False,
          'gmv_mix_normalization':False,'zero_denominator_policy':'null',
          'orderDefinition':'Paid main orders; raw main/sub/sku retained',
          'sourceQueryContract':p.get('metric_definitions',{}).get('product_detail',p.get('metric_definitions',{}).get('products',{})),
          'denominatorCheckSummary':{'checked':len(denominator_checks),'failed':0},
          'coverage':{'sellers':len(ids),'sellers_with_rows':sum(coverage.values()),
                      'missing_seller_ids':[k for k,v in coverage.items() if not v]}}
    return output,meta



def build(p,b,input_sha):
    scope=check_scope(p)
    require(isinstance(p.get('ready_date'),str),'Missing verified latest-ready date')
    ready=date.fromisoformat(p['ready_date']);windows=expected_windows(ready)
    actual={win_key(k):period(v) for k,v in p.get('windows',{}).items()}
    require(actual==windows,'Source windows are not the required exact latest contiguous/equal-day windows')
    sources=p.get('source_ready_dates',{})
    for ds in DATASETS:
        row=sources.get(ds);require(isinstance(row,dict),'Missing dataset readiness proof '+ds)
        require(row.get('accessible') is True,'Dataset accessibility not verified '+ds)
        dsdate=date.fromisoformat(row['ready_date'])
        require(dsdate>=ready,'Dataset not ready through unified date '+ds)
    require(min(date.fromisoformat(sources[ds]['ready_date']) for ds in DATASETS)==ready,
            'Unified ready date must equal latest common complete dataset readiness')
    iw=window_objects(p.get('industry_windows',[]))
    require(set(iw)==set(WINDOWS),'Industry missing window aggregate')
    for w,row in iw.items():require(metrics(row)['gmv_usd'] is not None,'Industry aggregate is missing '+w)
    history_start=weekly_history_start(p,b,ready)
    schedule=weekly_rows(p.get('industry_weekly',[]))
    require(schedule[0]['start']==history_start.isoformat(),
            'Weekly schedule must start at the established weekly_history_start')
    require(schedule[-1]['end']==ready.isoformat(),'Weekly schedule does not reach ready date')
    daily=p.get('industry_daily');require(isinstance(daily,list),'Industry daily source missing')
    dts=[r.get('date') for r in daily]
    require(len(dts)==len(set(dts)),'Industry duplicate daily dates')
    expect=[(history_start+timedelta(days=i)).isoformat()
            for i in range(span((history_start,ready)))]
    require(sorted(dts)==expect,'Industry weekly-history daily source incomplete or future-dated')
    dm={r['date']:r for r in daily}
    for row in schedule:
        start,end=date.fromisoformat(row['start']),date.fromisoformat(row['end'])
        vals=[rawnum(dm[(start+timedelta(days=i)).isoformat()],('paid_gmv_usd','gmv_usd')) for i in range(span((start,end)))]
        val=sum_complete(vals)
        require(val is not None and abs(val-row['gmv_usd'])<=0.0001,
                'Industry weekly/daily Paid GMV mismatch '+row['start'])
    for w in ('current','l7d','previous_l7d'):
        if windows[w][0]>=date.fromisoformat(schedule[0]['start']):
            val=sum_complete([rawnum(dm[(windows[w][0]+timedelta(days=i)).isoformat()],('paid_gmv_usd','gmv_usd'))
                              for i in range(span(windows[w]))])
            target=metrics(iw[w])['gmv_usd']
            require(val is not None and abs(val-target)<=0.0001,
                    'Industry daily/window mismatch '+w)
    require(len(b.get('shops',[]))==1416 and len(b.get('creators',[]))==227,
            'Baseline must be verified exact 1416-Seller/227-Creator snapshot')
    shops=seller_rows(p,b,windows,schedule)
    ams=am_rows(shops,b,windows,schedule)
    creators,cmdetails,cms=creator_rows(p,b,windows,schedule)
    for r in creators:
        for w in ('current','baseline','l7dCurrent','l7dBaseline'):
            r[w]['order_cnt']=r[w]['main_order_cnt'];r[w]['avg_follower_cnt']=None
    cats,md=category_build(p,b,windows,schedule)
    products,pmeta=product_build(p,[s['id'] for s in shops],windows)
    im={w:metrics(iw[w]) for w in WINDOWS};c,z=summary_metric(im['current']),summary_metric(im['prior'])
    summary={'current':c,'baseline':z,**{out:ratio(c[k],z[k],True) for out,k in
             [('gmvGrowth','gmv_usd'),('ordersGrowth','main_order_cnt'),('aovGrowth','aov'),('sellingGrowth','selling_shops')]}}
    mixweeks=[]
    for w in schedule:
        v={k:w[k] for k in ('start','end','days','partialWeek','label')}
        if w['partialWeek']:v['label']+='*'
        for k,raw in [('total','gmv_usd'),('live','live_video_gmv_usd'),('video','video_gmv_usd'),
                      ('productCard','window_gmv_usd'),('affiliate','affiliate_gmv_usd'),
                      ('selfSelling','self_promotion_gmv_usd')]:v[k]=w[raw]
        for key in ('live','video','productCard','affiliate','selfSelling'):v[key+'Share']=ratio(v[key],v['total'])
        mixweeks.append(v)
    mix={'title':'Channel & Selling Mix — Q4 Weekly Trend','subtitle':'PH Local Lifestyle',
         'readyThrough':p['ready_date'],'weekly_history_start':history_start.isoformat(),
         'valueUnit':'USD','shareUnit':'ratio',
         'partialWeeks':[w['label'] for w in mixweeks if w['partialWeek']],
         'series':b['weeklyMix']['series'],'weeks':mixweeks,'source_dataset_id':'2276014',
         'selling_rule':p.get('metric_definitions',{}).get('selling_mix',
                        'Official source Affiliate/Self-Selling aggregates; no invented complement.'),
         'reconciliation_status':'Source daily/weekly Paid GMV reconciled'}
    movers=[]
    for s in shops:
        n,d=s['current']['gmv_usd'],s['baseline']['gmv_usd']
        if n is not None and d is not None:
            movers.append({'id':s['id'],'name':s['name'],'am':s['am'],'cur':n,'base':d,
                           'diff':diff(n,d),'growth':ratio(n,d,True)})
    up=sorted([m for m in movers if m['diff']>0],key=lambda m:(-m['diff'],m['id']))[:10]
    down=sorted([m for m in movers if m['diff']<0],key=lambda m:(m['diff'],m['id']))[:10]
    scount={w:sum(s[k]['gmv_usd'] is not None for s in shops) for w,k in
            [('current','current'),('prior','baseline'),('l7d','l7dCurrent'),('previous_l7d','l7dBaseline')]}
    ccount={w:sum(s[k]['gmv_usd'] is not None for s in creators) for w,k in
            [('current','current'),('prior','baseline'),('l7d','l7dCurrent'),('previous_l7d','l7dBaseline')]}
    published_scope={k:v for k,v in scope.items() if k!='seller_weekly_query_proof'}
    published_scope['weekly_history_start']=history_start.isoformat()
    weekly_proof=scope.get('seller_weekly_query_proof')
    if weekly_proof:
        published_scope['seller_weekly_query_verified']=True
        published_scope['seller_weekly_query_sha256']=sha(weekly_proof['evidence'].encode())
        published_scope['seller_weekly_query_grain']=weekly_proof['row_grain']
    coverage={'seller':{'golden_seller_count':len(shops),'refreshed_seller_count':len(shops),
                       'window_coverage':scount,'missing_current_fact_ids':[s['id'] for s in shops if s['current']['gmv_usd'] is None],
                       'identity_policy':'Exact ID/name/code/AM copied from baseline; no old business values reused.'},
              'creator':{'golden_creator_count':len(creators),'refreshed_creator_count':len(creators),
                         'window_coverage':ccount,'identity_policy':'Exact UID/handle/CM preserved.'},
              'source_payload_sha256':input_sha,'source_ready_dates':sources,
              'fixed_seller_identity_sha256':sha(canonical([{k:s['current'].get(k) for k in ('seller_id','store_name','store_code','account_manager_name')} for s in shops])),
              'fixed_creator_identity_sha256':sha(canonical([{k:s.get(k) for k in ('uid','handle','cm')} for s in cmdetails])),
              'verified_scope':published_scope,'upstream_coverage':p.get('coverage',{}),
              'industry_category_validation':{'status':'PASS','scope':'PH Local Lifestyle',
                    'source_group_count':len(cats['rows'])-1-len(cats['meta']['absent_source_groups']),
                    'source_rows':len(p['category_daily']),'category_count':len(cats['rows'])-1,
                    'absent_source_groups':cats['meta']['absent_source_groups']},
              'product_top5':pmeta['coverage'],
              'missing_fact_policy':'Null is not zero; AM/CM show known-fact subtotals and coverage; incomplete growth is null.'}
    md['meta'].update(source_payload_sha256=input_sha,verification_status='PASS')
    meta={k:b.get('meta',{}).get(k) for k in ('industry','sellerType','region')}
    meta.update(industry='Lifestyle',sellerType='Local',region='PH',shopCount=len(shops),
                creatorCount=len(creators),current=text_window(windows['current']),
                baseline=text_window(windows['prior']),readyTime=p['ready_date'],
                weekly_history_start=history_start.isoformat(),
                scopeNote='PH Local Lifestyle industry total; Seller/Creator tables use exact fixed rosters. '
                          'Known-fact subtotals show coverage; missing facts stay blank.',
                sellerMetricReadyDate=p['ready_date'],productMetricReadyDate=p['ready_date'],
                productMtdCurrent=text_window(windows['current']),productMtdBaseline=text_window(windows['prior']),
                sellerL7dCurrent=text_window(windows['l7d']),sellerL7dBaseline=text_window(windows['previous_l7d']),
                sellerMtdCurrent=text_window(windows['current']),sellerMtdBaseline=text_window(windows['prior']),
                amL7dCurrent=text_window(windows['l7d']),amL7dBaseline=text_window(windows['previous_l7d']),
                amMtdCurrent=text_window(windows['current']),amMtdBaseline=text_window(windows['prior']),
                sellerMetricNote='L7D DGMV = 7-day Seller GMV / 7; L7D WoW Growth = current / previous 7-day DGMV - 1. '
                 'MTD DGMV = Seller MTD GMV / elapsed days; Monthly Growth = current / equal-day prior MTD DGMV - 1.',
                sellerMetricDefinitions={'l7dDgmv':'l7d_gmv / 7','l7dGrowth':'l7d_gmv / previous_l7d_gmv - 1',
                  'mtdDgmv':'current_gmv / elapsed_days','momGrowth':'current_gmv / prior_equal_day_gmv - 1'},
                dataReadinessNote='Unified latest verified complete day across all required datasets: '+p['ready_date'])
    data={'meta':meta,'weekly':schedule,'summary':summary,'shops':shops,'creators':creators,
          'amRows':ams,'cmRows':cms,'cmCreators':cmdetails,'topUp':up,'topDown':down,
          'categoryData':cats,'mtdDailyCategoryGmv':md,'weeklyMix':mix,
          'shopMetricDict':b.get('shopMetricDict',[]),'creatorMetricDict':b.get('creatorMetricDict',[]),
          'sourceCoverage':coverage,'productTop5Meta':pmeta,
          'cmStatus':{'available':True,'reason':'Fixed '+str(len(creators))+' Creator UID roster; refreshed through '+
                p['ready_date']+'. LIVE, video, sessions, hours and publishing use L7D; MTD uses daily-average GMV. '
                'Missing source metrics stay blank; fixed CM ownership preserved.'}}
    canonical(data);canonical(products)
    report={'status':'BUILD_PASS_NOT_PUBLISHED','ready_date':p['ready_date'],
            'weekly_history_start':history_start.isoformat(),
            'windows':{w:text_window(v) for w,v in windows.items()},
            'seller_count':len(shops),'creator_count':len(creators),'seller_window_coverage':scount,
            'creator_window_coverage':ccount,'product_row_count':sum(len(v) for v in products.values()),
            'product_sellers_without_rows':pmeta['coverage']['missing_seller_ids'],
            'industry_category_reconciled':True,
            'source_category_group_count':len(cats['rows'])-1-len(cats['meta']['absent_source_groups']),
            'missing_source_category_groups':cats['meta']['absent_source_groups'],
            'formula_checks':len(shops)*4,
            'ui_browser_actions_not_checked':True,
            'unavailable_fields':'No old targets, Seller tier/SES/CCR, follower counts or unreturned business fields reused.',
            'input_sha256':input_sha,'dashboard_data_sha256':sha(canonical(data)),
            'products_sha256':sha(canonical(products))}
    return data,products,report

def refresh_period_labels(page, meta):
    """Update only known HTML date labels, never arbitrary date occurrences.

    In particular, a ready date may also be a period's first day: substituting it
    globally corrupts complete ranges. Metadata is the single source of truth.
    """
    ready = meta.get('readyTime')
    require(isinstance(ready, str), 'Date labels need verified readyTime')
    windows = expected_windows(date.fromisoformat(ready))
    keys = {'current':'current', 'baseline':'prior',
            'sellerL7dCurrent':'l7d', 'sellerL7dBaseline':'previous_l7d',
            'sellerMtdCurrent':'current', 'sellerMtdBaseline':'prior',
            'amL7dCurrent':'l7d', 'amL7dBaseline':'previous_l7d',
            'amMtdCurrent':'current', 'amMtdBaseline':'prior',
            'productMtdCurrent':'current', 'productMtdBaseline':'prior'}
    for key, window in keys.items():
        require(meta.get(key) == text_window(windows[window]), 'Date label metadata mismatch: '+key)
    require(meta.get('sellerMetricReadyDate') == ready and meta.get('productMetricReadyDate') == ready,
            'Date label readiness metadata mismatch')
    iso = r'\d{4}-\d{2}-\d{2}'
    period_pattern = iso+r' to '+iso
    labels = [
        ('readiness banner',
         r'(<div\b[^>]*>)Data ready through '+iso+r' · MTD '+period_pattern+
         r' · Prior MTD '+period_pattern+r' · L7D '+period_pattern+
         r' · Previous L7D '+period_pattern+r'\.',
         'Data ready through '+ready+' · MTD '+meta['current']+' · Prior MTD '+meta['baseline']+
         ' · L7D '+meta['sellerL7dCurrent']+' · Previous L7D '+meta['sellerL7dBaseline']+'.'),
        ('industry readiness', r'(<div\b[^>]*>)Industry data ready through '+iso+r'(?=</div>)',
         'Industry data ready through '+ready),
        ('AM periods', r'(<div\b(?=[^>]*\bid=["\']amPeriods["\'])[^>]*>)[^<]*(?=</div>)',
         'L7D: '+meta['amL7dCurrent']+' vs '+meta['amL7dBaseline']+
         ' | MTD: '+meta['amMtdCurrent']+' vs '+meta['amMtdBaseline']),
        ('CM readiness', r'(<div\b[^>]*>[^<]*?L7D metrics through )'+iso+
         r'(?=; MTD is daily-average GMV</div>)', ready),
    ]
    for label, pattern, replacement in labels:
        page, count = re.subn(pattern, lambda match: match[1]+replacement, page)
        require(count == 1, 'Date label not uniquely found: '+label)
    return page


def refresh_release_notes(page, data):
    """Rebuild coverage/source notes; never carry historical snapshot counts."""
    shops, creators = data['shops'], data['creators']
    missing_current = sum(row['current']['gmv_usd'] is None for row in shops)
    missing_all = sum(all(row[key]['gmv_usd'] is None for key in
                         ('current','baseline','l7dCurrent','l7dBaseline')) for row in shops)
    products = data['productTop5Meta']['coverage']
    product_sellers = products['sellers_with_rows']
    missing_products = len(products['missing_seller_ids'])
    note = (f" Exact roster: {len(shops):,} Sellers; {missing_all:,} have no facts across queried windows, "
            f"{missing_current:,} have no current-MTD fact. Top Products: {product_sellers:,} Sellers with rows; "
            f"{missing_products:,} gaps stay empty. All {len(creators):,} Creator UIDs are retained. "
            "Missing metrics remain blank, never zero. Industry, Seller and Creator transactions: Payment Orders; "
            "Creator content activity: Author Details; Products: Product Detail. Current-month targets, Ads, SES "
            "and unavailable funnels are not carried forward. AM/CM totals show known-fact subtotals; "
            "growth stays blank for incomplete comparison groups. Native channel and selling splits are retained "
            "without normalization or inferred complements.")
    pattern = r'(Data ready through [^<]*?Previous L7D \d{4}-\d{2}-\d{2} to \d{4}-\d{2}-\d{2}\.)[^<]*(?=</div>)'
    page, count = re.subn(pattern, lambda match:match[1]+note, page)
    require(count == 1, 'Coverage banner not uniquely found')
    page = page.replace('Creator UID '+"'+uid+'"+' · Source: Author Details',
                        'Creator UID '+"'+uid+'"+' · Transactions: Payment Orders; content: Author Details')
    return page

def render_index(root,data,products):
    original=(root/'index.html').read_text()
    for name,obj in [('DASHBOARD_DATA_GZIP_BASE64',data),('PRODUCT_TOP5_GZIP_BASE64',products)]:
        blob=base64.b64encode(gzip.compress(canonical(obj),mtime=0)).decode()
        pattern=r'(const\s+'+name+r'\s*=\s*["\'])[A-Za-z0-9+/=]+(["\'])'
        original,count=re.subn(pattern,lambda m:m[1]+blob+m[2],original)
        require(count==1,'Embedded constant not uniquely found '+name)
    return refresh_release_notes(refresh_period_labels(original,data['meta']),data)

def atomic_write(path,raw):
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
        temp=Path(f.name);f.write(raw)
    try:os.replace(temp,path)
    finally:
        if temp.exists():temp.unlink()

def main(argv=None):
    ap=argparse.ArgumentParser(description=__doc__,formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--input',type=Path,required=True)
    ap.add_argument('--baseline',type=Path,required=True)
    ap.add_argument('--root',type=Path,required=True)
    ap.add_argument('--apply',action='store_true',help='Explicitly write candidate repo assets; no git or publish')
    ap.add_argument('--dry-run',action='store_true',help='Read-only build (default)')
    ap.add_argument('--output-dir',type=Path,help='Write preview assets to separate directory, not repository')
    args=ap.parse_args(argv)
    require(not(args.apply and (args.dry_run or args.output_dir)),'--apply conflicts with --dry-run/--output-dir')
    root=args.root.resolve();raw=args.input.read_bytes();p=json.loads(raw);b=json.loads(args.baseline.read_bytes())
    data,products,report=build(p,b,sha(raw))
    page=render_index(root,data,products)
    manifest={'ready_date':p['ready_date'],'release_date':datetime.now(timezone.utc).date().isoformat(),
              'data_ready_through':p['ready_date'],'windows':report['windows'],
              'weekly_history_start':report['weekly_history_start'],
              'seller_count':len(data['shops']),'creator_count':len(data['creators']),
              'exact_seller_count':len(data['shops']),'exact_creator_count':len(data['creators']),
              'current_mtd':report['windows']['current'],'prior_mtd':report['windows']['prior'],
              'l7d':report['windows']['l7d'],'previous_l7d':report['windows']['previous_l7d'],
              'null_policy':'Missing facts stay null/blank; explicit zero only; no historical absence inferred',
              'source_category_missing_values':data['mtdDailyCategoryGmv']['meta']['verified_missing_count'],
              'category_order_boundary':'Source window distinct main orders; Total is not sum of category counts',
              'product_order_basis':'Paid main orders; raw main/sub/sku retained',
              'selling_mix':'Official source split retained; no normalization or inferred complement',
              'source_coverage':data['sourceCoverage'],'coverage':report['seller_window_coverage'],
              'sources':p['source_ready_dates'],'industry_category_groups':len(data['categoryData']['rows'])-1,
              'product_rows':report['product_row_count'],'exact_seller_roster_preserved':True,
              'exact_creator_roster_preserved':True,'index_sha256':sha(page.encode()),
              'dashboard_data_sha256':sha(canonical(data)),'products_sha256':sha(canonical(products)),
              'data_sha256':sha(canonical(data)),'source_payload_sha256':sha(raw),
              'seller_coverage':report['seller_window_coverage'],'creator_coverage':report['creator_window_coverage'],
              'source_datasets':list(DATASETS),'status':'CANDIDATE_UNPUBLISHED',
              'publication_gate':'Must separately pass JS, runtime, browser, all data gates and GitHub Actions/HTTP checks.'}
    destination=root if args.apply else args.output_dir
    if destination:
        destination=destination.resolve()
        require(args.apply or destination!=root,'Preview output-dir cannot be repository root')
        files={'index.html':page.encode(),'product_top5.json':canonical(products),
               'product_top5.json.gz':gzip.compress(canonical(products),mtime=0),
               'release-manifest.json':json.dumps(manifest,indent=2).encode(),
               **({'dashboard_data.json':canonical(data)} if not args.apply else {})}
        # No writes occur until every build/data check and serialization succeeds.
        for name,content in files.items():atomic_write(destination/name,content)
        report['assets_written']=str(destination)
    else:report['assets_written']=False
    print(json.dumps(report,indent=2));return 0

if __name__=='__main__':
    try:raise SystemExit(main())
    except (BuildError,ValueError,KeyError,TypeError,OSError) as exc:
        print(json.dumps({'status':'BUILD_BLOCKED_NO_WRITES','error':str(exc)}),file=sys.stderr)
        raise SystemExit(1)

