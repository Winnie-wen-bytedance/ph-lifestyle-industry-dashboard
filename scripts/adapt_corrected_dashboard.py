
#!/usr/bin/env python3
"""Adapt verified corrected export. Does not publish or touch repository assets.
No guessed source definitions. A weekly query proof, when supplied, must explicitly
state whole-quarter filtering and week_monday-only aggregation for Seller amounts;
active-day min/max bounds are never converted without that proof.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
from datetime import date,timedelta


def require(ok,msg):
    if not ok:raise ValueError(msg)


def adapt(p,source_hash,proof=None):
    scope=p['scope'];definitions=p['metric_definitions']['payment_orders'];v=p['verification']
    local=v.get('local_seller_predicate',{})
    require(local.get('status')=='verified' and local.get('field')==scope.get('local_seller_filter_field')
            and local.get('enum')==scope.get('local_seller_filter_value')=='Local',
            'Corrected export lacks verified matching Local field/enum')
    require(scope.get('market')=='PH' and scope.get('currency')=='USD','Wrong PH/USD scope')
    require(scope.get('industry_filter_field')=='lvl1_product_industry_local' and
            scope.get('industry_filter_value')=='Lifestyle','Wrong industry predicate')
    require(definitions.get('industry')==scope.get('local_seller_predicate'),'Industry proof/predicate mismatch')
    require(str(definitions.get('l2','')).startswith('lvl2_product_industry_local'),
            'Local category dimension not confirmed')
    seller=scope.get('seller_roster_metric_scope','');sellerdef=definitions.get('seller_roster_scope','')
    require('full shop' in seller and 'exact seller_id roster only' in seller and
            'no Lifestyle or Local product filter' in seller and
            'seller_id IN exact 1,416-ID roster only; no industry or Local filter'==sellerdef,
            'Full-store Seller definition missing')
    p['builder_contract']={'market':'PH','currency':'USD',
        'industry_filter_field':scope['industry_filter_field'],
        'industry_filter_value':scope['industry_filter_value'],
        'local_filter_field':local['field'],'local_filter_value':local['enum'],
        'local_predicate':scope['local_seller_predicate'],
        'category_dimension_field':'lvl2_product_industry_local','seller_scope':'all_store',
        'proof_origin':'Corrected source scope + verification.local_seller_predicate + metric_definitions.payment_orders',
        'original_payload_sha256':source_hash}
    for key in ('category_windows','category_daily','category_weekly'):
        for row in p[key]:
            for k in ('level2_industry_code','l2_industry_code','lvl2_product_industry_local_code'):
                require(row.get(k) is None,'Unverified category industry code present')
    schedule={r['week_monday']:r for r in p['industry_weekly']}
    upstream=p.get('query_contracts',{}).get('seller_weekly_full_shop')
    if upstream is not None:
        sql=upstream.get('sql','').replace('`','')
        require(upstream.get('dataset_id')==2276014 and ' WHERE ' in sql and ' GROUP BY ' in sql,
                'Invalid final source Seller weekly SQL proof')
        predicate=sql.split(' WHERE ',1)[1].split(' GROUP BY ',1)[0]
        group=sql.split(' GROUP BY ',1)[1].split(' ORDER BY ',1)[0]
        date_clause="p_date BETWEEN DATE '"+scope['q4_start']+"' AND DATE '"+scope['q4_end']+"'"
        require(predicate.startswith(date_clause+' AND seller_id IN ('),
                'Final Seller weekly SQL does not cover complete Q4/date-ready range')
        ids=re.search(r'seller_id IN \(([^)]+)\)',predicate)
        require(ids and set(ids.group(1).split(','))=={e['seller_id'] for e in p['sellers']},
                'Final weekly SQL exact roster mismatch')
        require(predicate==date_clause+' AND seller_id IN ('+ids.group(1)+')',
                'Unexpected extra Seller weekly filter')
        require(group=="seller_id, CAST(DATE_TRUNC('week',p_date) AS DATE)",
                'Final SQL weekly aggregation grain mismatch')
        require('MIN(p_date) AS actual_start_date' in sql.split(' FROM ',1)[0] and
                'MAX(p_date) AS actual_end_date' in sql.split(' FROM ',1)[0],
                'Final SQL does not prove original fact-span bounds')
        proof={'source_dataset_id':'2276014','status':'verified',
               'query_start':scope['q4_start'],'query_end':scope['q4_end'],
               'row_grain':['seller_id','week_monday'],
               'amount_query_covers_full_reporting_week':True,
               'actual_bounds_definition':'min_max_fact_dates','evidence':upstream['sql']}
    proof_verified=False
    if proof is not None:
        qstart=scope.get('q4_start');qend=scope.get('q4_end')
        require(proof.get('source_dataset_id')=='2276014' and proof.get('status')=='verified',
                'Seller weekly proof not source verified')
        require(proof.get('query_start')==qstart and proof.get('query_end')==qend,
                'Seller weekly proof query dates mismatch')
        require(proof.get('row_grain')==['seller_id','week_monday'] and
                proof.get('amount_query_covers_full_reporting_week') is True and
                proof.get('actual_bounds_definition')=='min_max_fact_dates',
                'Seller weekly proof must distinguish full query aggregation from active min/max dates')
        require(isinstance(proof.get('evidence'),str) and proof['evidence'].strip(),
                'Seller weekly proof lacks returned query evidence')
        proof_verified=True
        p['builder_contract']['seller_weekly_query_proof']=proof
    bad=[];normalized=[]
    for target,idkey in [('sellers','seller_id'),('creators','creator_uid')]:
        for e in p[target]:
            for r in e['weekly']:
                ref=schedule.get(r['week_monday']);require(ref,'Entity week not in industry schedule')
                if any(r.get(k)!=ref[k] for k in ('actual_start_date','actual_end_date','actual_day_count')):
                    record={idkey:e[idkey],'week_monday':r['week_monday'],
                        'source_start':r.get('actual_start_date'),'source_end':r.get('actual_end_date'),
                        'source_days':r.get('actual_day_count'),
                        'reporting_start':ref['actual_start_date'],'reporting_end':ref['actual_end_date'],
                        'reporting_days':ref['actual_day_count'],'covered':r.get('covered')}
                    if target=='sellers' and proof_verified:
                        r['source_actual_bounds']={k:r.get(k) for k in
                            ('actual_start_date','actual_end_date','actual_day_count')}
                        for k in ('actual_start_date','actual_end_date','actual_day_count'):r[k]=ref[k]
                        r['reporting_bounds_proof']=proof
                        normalized.append(record)
                    else:bad.append(record)
    report={'status':'ADAPTED_WITH_UNRESOLVED_WEEKLY_BOUNDS' if bad else 'ADAPTED_VERIFIED',
            'original_payload_sha256':source_hash,'unresolved_weekly_rows':len(bad),
            'unresolved_weekly_entities':len({r.get('seller_id',r.get('creator_uid')) for r in bad}),
            'unresolved_weekly_details':bad,'normalized_weekly_rows':len(normalized),
            'normalized_weekly_details':normalized,
            'cleared_unverified_industry_codes':True,
            'local_l2_groups':sorted({r['lvl2_product_industry_local'] for r in p['category_windows']}),
            'missing_old_dashboard_groups':['Mom & Babies','Unclassified (source L2 missing)'],
            'null_policy':'Missing old group business metrics and missing source facts remain null.'}
    return p,report


def main():
    a=argparse.ArgumentParser(description=__doc__);a.add_argument('--input',type=Path,required=True)
    a.add_argument('--output',type=Path,required=True);a.add_argument('--report',type=Path,required=True)
    a.add_argument('--expected-sha256',required=True);a.add_argument('--weekly-proof',type=Path)
    x=a.parse_args();raw=x.input.read_bytes();h=hashlib.sha256(raw).hexdigest()
    require(h==x.expected_sha256,'Original export SHA256 mismatch')
    p,report=adapt(json.loads(raw),h,json.loads(x.weekly_proof.read_text()) if x.weekly_proof else None)
    out=json.dumps(p,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()
    report['adapted_payload_sha256']=hashlib.sha256(out).hexdigest()
    x.output.parent.mkdir(parents=True,exist_ok=True);x.output.write_bytes(out)
    x.report.parent.mkdir(parents=True,exist_ok=True);x.report.write_text(json.dumps(report,ensure_ascii=False,indent=2))
    print(json.dumps({k:v for k,v in report.items() if not k.endswith('_details')},ensure_ascii=False,indent=2))

if __name__=='__main__':main()

