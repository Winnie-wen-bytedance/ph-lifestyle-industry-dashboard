"""Unit tests of the validator; synthetic fixtures are never production data."""
from datetime import date
import importlib.util
import json
from pathlib import Path
import unittest
import sys
sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('release_validator', ROOT/'scripts/validate_dashboard.py')
v = importlib.util.module_from_spec(spec)
spec.loader.exec_module(v)


def fixture():
    ids = json.loads((ROOT/'scripts/tests/seller_population.json').read_text())['seller_ids']
    meta = {'region':'PH','industry':'Lifestyle','sellerType':'Local','shopCount':len(ids),
            'sellerMetricReadyDate':'2026-12-12',
            'sellerL7dCurrent':'2026-12-06 to 2026-12-12',
            'sellerL7dBaseline':'2026-11-29 to 2026-12-05',
            'sellerMtdCurrent':'2026-12-01 to 2026-12-12',
            'sellerMtdBaseline':'2026-11-01 to 2026-11-12'}
    shops = [{'id':sid,'current':{'seller_id':sid,'gmv_usd':1200.0},
              'baseline':{'seller_id':sid,'gmv_usd':900.0},
              'l7dCurrent':{'gmv_usd':70.0},'l7dBaseline':{'gmv_usd':35.0},
              'l7dDgmv':10.0,'l7dGrowth':1.0,'mtdDgmv':100.0,'momGrowth':1/3}
             for sid in ids]
    category = {'meta':{'current':meta['sellerMtdCurrent'],'baseline':meta['sellerMtdBaseline'],
                         'l7d_current':meta['sellerL7dCurrent'],'l7d_baseline':meta['sellerL7dBaseline'],
                         'ready_time':meta['sellerMetricReadyDate']}}
    data = {'meta':meta,'shops':shops,'categoryData':category,
            'productTop5Meta':{'current':meta['sellerMtdCurrent'],'baseline':meta['sellerMtdBaseline'],'ready_date':meta['sellerMetricReadyDate']},
            'weeklyMix':{'readyThrough':'2026-12-12','weeks':[{'start':'2026-12-06','end':'2026-12-12','days':7}]},
            'mtdDailyCategoryGmv':{'meta':{'start_date':'2026-12-01','end_date':'2026-12-12'},
                                   'dates':['2026-12-'+str(i).zfill(2) for i in range(1,13)],
                                   'rows':[{'values':[1.0]*12}]}}
    return data, {sid:[] for sid in ids}


class ReleaseGateTests(unittest.TestCase):
    def validate(self,data,products):
        gates=v.Gates();v.validate_data(data,products,gates,'2026-12-12');return gates

    def test_dynamic_december_fixture_passes_with_twelve_day_divisor(self):
        data,products=fixture();g=self.validate(data,products);self.assertEqual(g.errors,[])

    def test_wrong_mtd_formula_is_rejected(self):
        data,products=fixture();data['shops'][0]['mtdDgmv']=1200/29
        g=self.validate(data,products);self.assertTrue(any('MTD DGMV' in e['message'] for e in g.errors))

    def test_l7d_formula_and_missing_source_are_rejected(self):
        data,products=fixture();data['shops'][0]['l7dDgmv']=99
        g=self.validate(data,products);self.assertTrue(any('L7D DGMV formula' in e['message'] for e in g.errors))
        del data['shops'][0]['l7dCurrent'];del data['shops'][0]['l7dBaseline']
        g=self.validate(data,products);self.assertTrue(any('source-window proof missing' in e['message'] for e in g.errors))

    def test_same_count_wrong_population_is_rejected(self):
        data,products=fixture();data['shops'][0]['id']='9999999999999999999'
        g=self.validate(data,products);self.assertTrue(any('exact Seller population changed' in e['message'] for e in g.errors))

    def test_comparison_day_count_and_l7d_gap_rejected(self):
        data,products=fixture();data['meta']['sellerMtdBaseline']='2026-11-01 to 2026-11-11'
        data['meta']['sellerL7dBaseline']='2026-11-28 to 2026-12-04'
        g=self.validate(data,products);self.assertTrue(any('unequal day counts' in e['message'] for e in g.errors));self.assertTrue(any('immediately preceding' in e['message'] for e in g.errors))

    def test_missing_daily_rows_not_coerced_to_zero(self):
        g=v.Gates();win=(date(2026,12,6),date(2026,12,12));totals=v.daily_totals([{'date':'2026-12-06','gmv_usd':0}],[win],'test',g)
        self.assertEqual(totals,[None]);self.assertTrue(g.errors)

    def test_duplicate_daily_rows_rejected(self):
        g=v.Gates();win=(date(2026,12,6),date(2026,12,6))
        v.daily_totals([{'date':'2026-12-06','gmv_usd':1},{'date':'2026-12-06','gmv_usd':1}],[win],'test',g)
        self.assertTrue(any('duplicated' in e['message'] for e in g.errors))

    def test_undefined_growth_and_nonfinite_are_not_numbers(self):
        self.assertIsNone(v.ratio(1,0));self.assertIsNone(v.ratio(None,2));self.assertFalse(v.number(float('nan')));self.assertFalse(v.number(True));self.assertFalse(v.compatible(0,None))

    def test_products_max_five_and_descending_enforced(self):
        data,products=fixture();sid=data['shops'][0]['id']
        row={key:None for key in v.PRODUCT_FIELDS};row['product_id']='1720000000000000000';row['current_gmv']=1
        products[sid]=[{**row,'product_id':str(1720000000000000000+i),'current_gmv':i} for i in range(6)]
        g=self.validate(data,products);self.assertTrue(any('more than five' in e['message'] for e in g.errors));self.assertTrue(any('descending' in e['message'] for e in g.errors))

    def test_only_source_verified_sparse_category_nulls_allowed(self):
        data,products=fixture();md=data['mtdDailyCategoryGmv'];md['rows']=[{'name':'Sparse','values':[None]+[1.0]*11}]
        g=self.validate(data,products);self.assertTrue(any('undeclared' in e['message'] for e in g.errors))
        digest='a'*64;data['sourceCoverage']={'source_payload_sha256':digest}
        md['meta'].update(verified_missing_cells=[{'name':'Sparse','date':'2026-12-01'}],verification_status='PASS',verified_missing_count=1,source_payload_sha256=digest)
        g=self.validate(data,products);self.assertEqual(g.errors,[])
        md['rows'][0]['kind']='total';g=self.validate(data,products);self.assertTrue(any('Total' in e['message'] for e in g.errors))

    def test_nonfinite_category_values_never_allowed(self):
        data,products=fixture();data['mtdDailyCategoryGmv']['rows'][0]['values'][0]=float('inf')
        g=self.validate(data,products);self.assertTrue(any('nonfinite' in e['message'] for e in g.errors))



if __name__ == '__main__':
    unittest.main()
