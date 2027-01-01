"""Extended integrity regressions: synthetic data is never production data.

Only current embedded assets are read for the real-snapshot compatibility test.
No query, network call, git operation or publication occurs in these tests.
"""
import copy
import importlib.util
import json
from pathlib import Path
import unittest
import sys
sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('extended_release_validator', ROOT / 'scripts/validate_dashboard.py')
v = importlib.util.module_from_spec(spec)
spec.loader.exec_module(v)
legacy_spec = importlib.util.spec_from_file_location('extended_legacy_fixture', ROOT / 'scripts/tests/test_release_gates.py')
legacy = importlib.util.module_from_spec(legacy_spec)
legacy_spec.loader.exec_module(legacy)


def source_proof(row):
    return {'coverage_by_window': {w: v.number(row[f].get('gmv_usd')) for w, f in v.SOURCE_WINDOWS.items()},
            'raw_source_values': {w: {'paid_gmv_usd': row[f].get('gmv_usd')}
                                  for w, f in v.SOURCE_WINDOWS.items()}}


def refresh_coverage(data, entity):
    rows = data['shops' if entity == 'seller' else 'creators']
    data.setdefault('sourceCoverage', {})[entity] = {
        'golden_' + entity + '_count': len(rows),
        'refreshed_' + entity + '_count': len(rows),
        'window_coverage': {w: sum(v.number(r[f].get('gmv_usd')) for r in rows)
                            for w, f in v.SOURCE_WINDOWS.items()},
        'missing_current_fact_ids': [r['id'] for r in rows if not v.number(r['current'].get('gmv_usd'))]}


def sync_weekly(data):
    row = data['weeklyMix']['weeks'][0]
    for key in v.MIX_SHARES:
        row[key + 'Share'] = v.safe_ratio(row.get(key), row.get('total'))
    weekly = {k: row[k] for k in ('start', 'end', 'days', 'partialWeek')}
    for amount, aliases in v.MIX_AMOUNTS.items():
        weekly.update({alias: row.get(amount) for alias in aliases})
    for amount, aliases in v.MIX_SHARES.items():
        weekly.update({alias: row.get(amount + 'Share') for alias in aliases})
    weekly.update(data_start_in_scope=row['start'], data_end_in_scope=row['end'])
    data['weekly'] = [weekly]


def extended_fixture():
    data, products = legacy.fixture()
    ids = json.loads((ROOT / 'scripts/tests/creator_population.json').read_text())['creator_ids']
    data['creators'] = [{'id': uid, **{f: {'creator_id': uid, 'gmv_usd': 100.0}
                                    for f in v.SOURCE_WINDOWS.values()}} for uid in ids]
    data['meta']['creatorCount'] = len(ids)
    for entity, rows in [('seller', data['shops']), ('creator', data['creators'])]:
        for row in rows:
            row['sourceProof'] = source_proof(row)
        refresh_coverage(data, entity)
    for am, seller in [('amL7dCurrent', 'sellerL7dCurrent'), ('amL7dBaseline', 'sellerL7dBaseline'),
                       ('amMtdCurrent', 'sellerMtdCurrent'), ('amMtdBaseline', 'sellerMtdBaseline')]:
        data['meta'][am] = data['meta'][seller]
    data['amRows'] = []
    data['weeklyMix'].update(valueUnit='USD', shareUnit='ratio',
                            selling_rule='Source native; not forced to reconcile',
                            reconciliation_status='Source daily/weekly Paid GMV reconciled')
    data['weeklyMix']['weeks'][0].update(partialWeek=False, total=100.0, live=20.0,
                                        video=30.0, productCard=40.0, affiliate=70.0, selfSelling=20.0)
    sync_weekly(data)
    sid = data['shops'][0]['id']
    row = {field: None for field in v.PRODUCT_FIELDS}
    row.update(product_id='1720000000000000000', product_title='Synthetic product',
               current_gmv=10.0, prior_gmv=5.0, current_orders=2, prior_orders=1,
               growth_rate=1.0, gmv_mix=0.1, impressions=100, page_views=15,
               clicks=10, ctr=0.1, click_to_order_rate=0.2, aov=5.0,
               seller_current_gmv_denominator=100.0,
               sourceProof={'raw_source_values': {'seller_current_gmv_denominator': 100.0}})
    products[sid] = [row]
    return data, products


class ExtendedIntegrityTests(unittest.TestCase):
    def setUp(self):
        self.data, self.products = extended_fixture()
        self.sid = self.data['shops'][0]['id']

    def validate(self, data=None, products=None):
        g = v.Gates()
        v.validate_data(self.data if data is None else data,
                        self.products if products is None else products, g, '2026-12-12')
        return g

    def assert_blocked(self, phrase, gate=None):
        errors = self.validate().errors
        self.assertTrue(any(phrase in e['message'] and (gate is None or e['gate'] == gate)
                            for e in errors), (phrase, errors[:10]))

    def test_extended_fixture_passes_without_forcing_native_split_to_one(self):
        self.assertEqual(self.validate().errors, [])

    def test_legacy_fixture_needs_no_creator_or_new_denominator_fields(self):
        data, products = legacy.fixture()
        self.assertEqual(self.validate(data, products).errors, [])

    def test_current_embedded_snapshot_passes_data_integrity(self):
        g = v.Gates()
        data, products, _ = v.embedded_data((ROOT / 'index.html').read_text(), g)
        v.validate_data(data, products, g, data['meta']['sellerMetricReadyDate'])
        self.assertEqual(g.errors, [])

    def test_fixed_creator_roster_is_227_unique_digit_strings(self):
        ids = json.loads((ROOT / 'scripts/tests/creator_population.json').read_text())['creator_ids']
        self.assertEqual(len(ids), 227)
        self.assertEqual(len(set(ids)), 227)
        self.assertTrue(all(isinstance(uid, str) and uid.isdigit() for uid in ids))

    def test_same_count_wrong_creator_population_is_blocked(self):
        self.data['creators'][0]['id'] = '9999999999999999999'
        self.assert_blocked('exact Creator population changed', 'population')

    def test_duplicate_creator_population_is_blocked(self):
        self.data['creators'][0]['id'] = self.data['creators'][1]['id']
        self.assert_blocked('duplicate Creator IDs', 'population')

    def test_numeric_or_nondigit_creator_id_is_blocked(self):
        for value in [int(self.data['creators'][0]['id']), '1e19', None]:
            with self.subTest(value=value):
                self.data['creators'][0]['id'] = value
                self.assert_blocked('full digit strings', 'population')

    def test_creator_window_identity_mutation_is_blocked(self):
        for field in v.SOURCE_WINDOWS.values():
            with self.subTest(window=field):
                old = self.data['creators'][0][field]['creator_id']
                self.data['creators'][0][field]['creator_id'] = '9999999999999999999'
                self.assert_blocked('Creator source creator_id ID mismatch', 'population')
                self.data['creators'][0][field]['creator_id'] = old

    def test_creator_raw_and_weekly_identity_mutations_are_blocked(self):
        creator = self.data['creators'][0]
        creator['sourceProof']['raw_source_values']['prior']['creator_uid'] = '9999999999999999999'
        self.assert_blocked('Creator source creator_uid ID mismatch', 'population')
        del creator['sourceProof']['raw_source_values']['prior']['creator_uid']
        creator['q4Weekly'] = [{'creator_uid': 123}]
        self.assert_blocked('Creator source creator_uid ID mismatch', 'population')

    def test_creator_count_and_declared_missing_module_are_blocked(self):
        self.data['meta']['creatorCount'] += 1
        self.assert_blocked('meta.creatorCount', 'population')
        del self.data['creators']
        self.assert_blocked('Creator module must contain', 'population')

    def test_all_seller_creator_window_count_mutations_are_blocked(self):
        for entity in ('seller', 'creator'):
            for window in v.SOURCE_WINDOWS:
                with self.subTest(entity=entity, window=window):
                    counts = self.data['sourceCoverage'][entity]['window_coverage']
                    counts[window] += 1
                    self.assert_blocked('sourceCoverage.window_coverage.' + window, 'coverage')
                    counts[window] -= 1

    def test_missing_or_boolean_window_count_is_blocked(self):
        for value in (None, True):
            with self.subTest(value=value):
                self.data['sourceCoverage']['seller']['window_coverage']['prior'] = value
                self.assert_blocked('sourceCoverage.window_coverage.prior', 'coverage')

    def test_deleting_declared_coverage_modules_is_blocked(self):
        for entity in ('seller', 'creator'):
            with self.subTest(entity=entity):
                old = self.data['sourceCoverage'].pop(entity)
                self.assert_blocked('missing declared ' + entity + ' sourceCoverage module', 'coverage')
                self.data['sourceCoverage'][entity] = old

    def test_deleting_all_channel_fields_cannot_hide_the_metric_module(self):
        row = self.data['weeklyMix']['weeks'][0]
        self.data['weeklyMix']['weeks'] = [{k: row[k] for k in ('start', 'end', 'days', 'partialWeek')}]
        self.assert_blocked('missing or nonfinite amount total', 'channel')

    def test_deleting_entire_channel_chart_cannot_hide_source_weekly_metrics(self):
        self.data['weeklyMix'] = {'readyThrough': '2026-12-12', 'weeks': []}
        self.assert_blocked('weeklyMix and weeklyMetrics date-window coverage differ', 'channel')

    def test_population_coverage_metadata_mutations_are_blocked(self):
        for entity in ('seller', 'creator'):
            for prefix in ('golden_', 'refreshed_'):
                with self.subTest(entity=entity, prefix=prefix):
                    block = self.data['sourceCoverage'][entity]
                    key = prefix + entity + '_count'
                    block[key] += 1
                    self.assert_blocked('sourceCoverage.' + key, 'coverage')
                    block[key] -= 1

    def test_missing_fact_id_list_mutation_is_blocked(self):
        self.data['sourceCoverage']['seller']['missing_current_fact_ids'] = [self.sid]
        self.assert_blocked('missing_current_fact_ids differ', 'coverage')

    def test_source_flag_and_raw_gmv_mutations_are_blocked(self):
        for field, entity in [('shops', 'Seller'), ('creators', 'Creator')]:
            with self.subTest(entity=entity):
                proof = self.data[field][0]['sourceProof']
                proof['coverage_by_window']['current'] = False
                self.assert_blocked(entity + ' source coverage flag differs', 'coverage')
                proof['coverage_by_window']['current'] = True
                proof['raw_source_values']['current']['paid_gmv_usd'] += 1
                self.assert_blocked(entity + ' source GMV differs from raw proof', 'coverage')

    def test_seller_true_zero_and_missing_gmv_preserve_distinct_coverage(self):
        shop = self.data['shops'][0]
        for value in (0.0, None):
            with self.subTest(value=value):
                shop['current']['gmv_usd'] = value
                shop['mtdDgmv'] = value / 12 if value is not None else None
                shop['momGrowth'] = v.ratio(shop['mtdDgmv'], shop['baseline']['gmv_usd'] / 12)
                shop['sourceProof'] = source_proof(shop)
                refresh_coverage(self.data, 'seller')
                g = self.validate()
                self.assertEqual(g.errors, [])
                self.assertEqual(g.sections['seller_window_coverage_recomputed']['current'],
                                 sum(v.number(r['current']['gmv_usd']) for r in self.data['shops']))

    def test_creator_content_coverage_does_not_create_transaction_coverage(self):
        creator = self.data['creators'][0]
        creator['current'].update(gmv_usd=None, live_count=1, live_hours=2.0, video_publish_count=3)
        creator['sourceProof'] = source_proof(creator)
        raw = creator['sourceProof']['raw_source_values']['current']
        raw.update(covered=True, content_covered=True, transaction_covered=False, gmv_covered=False)
        refresh_coverage(self.data, 'creator')
        self.assertEqual(self.validate().errors, [])
        raw['transaction_covered'] = True
        self.assert_blocked('transaction_covered differs from transaction GMV', 'coverage')

    def test_gmv_mix_below_one_but_wrong_formula_is_blocked(self):
        self.products[self.sid][0]['gmv_mix'] = 0.2
        self.assert_blocked('GMV Mix formula/null behavior mismatch', 'products')

    def test_gmv_mix_never_uses_top5_sum_as_denominator(self):
        self.products[self.sid][0]['gmv_mix'] = 1.0
        self.assert_blocked('GMV Mix formula/null behavior mismatch', 'products')

    def test_gmv_mix_denominator_raw_proof_mutation_is_blocked(self):
        row = self.products[self.sid][0]
        row['seller_current_gmv_denominator'] = 200.0
        row['gmv_mix'] = row['current_gmv'] / 200.0
        self.assert_blocked('denominator differs from raw source proof', 'products')

    def test_gmv_mix_without_explicit_legacy_denominator_is_not_back_solved(self):
        row = self.products[self.sid][0]
        del row['seller_current_gmv_denominator']
        row['sourceProof']['raw_source_values'].clear()
        self.assertEqual(self.validate().errors, [])

    def test_gmv_mix_zero_or_null_denominator_requires_null_not_zero(self):
        row = self.products[self.sid][0]
        for denominator in (0.0, None):
            with self.subTest(denominator=denominator):
                row['seller_current_gmv_denominator'] = denominator
                row['sourceProof']['raw_source_values']['seller_current_gmv_denominator'] = denominator
                row['gmv_mix'] = None
                self.assertEqual(self.validate().errors, [])
                row['gmv_mix'] = 0.0
                self.assert_blocked('GMV Mix formula/null behavior mismatch', 'products')

    def test_gmv_mix_nonfinite_denominator_is_blocked(self):
        self.products[self.sid][0]['seller_current_gmv_denominator'] = float('nan')
        self.assert_blocked('invalid all-product GMV Mix denominator', 'products')

    def test_same_seller_product_denominators_must_agree(self):
        row = copy.deepcopy(self.products[self.sid][0])
        row.update(product_id='1720000000000000001', current_gmv=9.0,
                   seller_current_gmv_denominator=200.0, gmv_mix=9.0 / 200.0,
                   growth_rate=v.ratio(9.0, row['prior_gmv']), aov=9.0 / row['current_orders'])
        row['sourceProof']['raw_source_values']['seller_current_gmv_denominator'] = 200.0
        self.products[self.sid].append(row)
        self.assert_blocked('denominators differ across products', 'products')

    def test_channel_amount_mutation_is_blocked(self):
        self.data['weeklyMix']['weeks'][0]['live'] += 1
        self.assert_blocked('weeklyMix amount differs from weeklyMetrics', 'channel')

    def test_channel_share_mutation_is_blocked(self):
        self.data['weeklyMix']['weeks'][0]['videoShare'] = 0.5
        self.assert_blocked('videoShare ratio/null behavior mismatch', 'channel')

    def test_channel_total_mutation_is_blocked(self):
        self.data['weeklyMix']['weeks'][0]['total'] += 1
        self.assert_blocked('weeklyMetrics field gmv_usd', 'channel')

    def test_weekly_source_amount_and_share_alias_mutations_are_blocked(self):
        for alias in ('paid_gmv_usd', 'live_gmv_usd', 'showcase_gmv_usd', 'self_selling_gmv_usd',
                      'window_gmv_percentage_usd', 'affiliate_gmv_percentage_usd'):
            with self.subTest(alias=alias):
                self.data['weekly'][0][alias] += 1
                self.assert_blocked('weeklyMetrics field ' + alias, 'channel')
                self.data['weekly'][0][alias] -= 1

    def test_coherent_native_split_need_not_sum_to_total_or_share_one(self):
        row = self.data['weeklyMix']['weeks'][0]
        row.update(live=10.0, video=20.0, productCard=30.0, affiliate=30.0, selfSelling=20.0)
        sync_weekly(self.data)
        self.assertEqual(self.validate().errors, [])

    def test_explicit_complete_channel_or_selling_split_requires_total_sum(self):
        for flag in ('channel_split_complete', 'selling_split_complete'):
            with self.subTest(flag=flag):
                self.data['weeklyMix'][flag] = True
                self.assert_blocked('declared complete source split does not sum to total: ' + flag, 'channel')
                del self.data['weeklyMix'][flag]

    def test_complete_channel_and_selling_splits_can_pass_independently(self):
        row = self.data['weeklyMix']['weeks'][0]
        row.update(productCard=50.0, selfSelling=30.0,
                   channel_split_complete=True, selling_split_complete=True)
        sync_weekly(self.data)
        self.assertEqual(self.validate().errors, [])

    def test_missing_channel_amount_or_share_is_blocked(self):
        row = self.data['weeklyMix']['weeks'][0]
        del row['liveShare']
        self.assert_blocked('liveShare ratio/null behavior mismatch', 'channel')
        del row['productCard']
        self.assert_blocked('missing or nonfinite amount productCard', 'channel')

    def test_channel_null_amount_has_null_ratio_and_is_not_zero_filled(self):
        row = self.data['weeklyMix']['weeks'][0]
        row['live'] = None
        sync_weekly(self.data)
        self.assertEqual(self.validate().errors, [])
        row['liveShare'] = 0.0
        self.assert_blocked('liveShare ratio/null behavior mismatch', 'channel')

    def test_channel_zero_or_missing_total_gives_null_ratios(self):
        row = self.data['weeklyMix']['weeks'][0]
        for total in (0.0, None):
            with self.subTest(total=total):
                row.update({amount: 0.0 for amount in v.MIX_AMOUNTS})
                row['total'] = total
                sync_weekly(self.data)
                self.assertEqual(self.validate().errors, [])

    def test_channel_nonfinite_is_blocked(self):
        self.data['weeklyMix']['weeks'][0]['affiliate'] = float('inf')
        self.assert_blocked('nonfinite amount affiliate', 'channel')

    def test_weekly_duplicate_and_mismatched_windows_are_blocked(self):
        self.data['weekly'].append(copy.deepcopy(self.data['weekly'][0]))
        self.assert_blocked('duplicate weeklyMetrics date window', 'channel')
        self.data['weekly'].pop()
        self.data['weekly'][0]['end'] = '2026-12-11'
        self.assert_blocked('no matching weeklyMetrics window', 'channel')

    def test_all_am_metadata_date_mutations_are_blocked(self):
        for field in ('amL7dCurrent', 'amL7dBaseline', 'amMtdCurrent', 'amMtdBaseline'):
            with self.subTest(field=field):
                old = self.data['meta'][field]
                self.data['meta'][field] = '2026-12-12 to 2026-12-12'
                self.assert_blocked(field + ' differs from Seller metric windows', 'dates')
                self.data['meta'][field] = old

    def test_declared_am_module_requires_all_four_date_metadata_fields(self):
        del self.data['meta']['amL7dCurrent']
        self.assert_blocked('missing AM metric period metadata: amL7dCurrent', 'dates')


if __name__ == '__main__':
    unittest.main()
