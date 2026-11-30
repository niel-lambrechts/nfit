#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/forecast_history_census_test.py
# PURPOSE  : dev/forecast-history-census on a synthetic root (no estate data):
#            ChatGPT's worked example (2 VPs, then 4; readings 1.98 and 3.96),
#            a capped LPAR read through the legacy profile path, an occurrence
#            crossing a month end, a snapshot the observation gate leaves out,
#            two events pooling on one date, a month that states its processing
#            basis. Checks every section's counts and that no LPAR or system
#            name is printed.
# USAGE    : python3 test/forecast_history_census_test.py
# ==============================================================================
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(os.path.dirname(HERE), 'dev', 'forecast-history-census')


def epoch(text):
    return int(datetime.strptime(text, '%Y-%m-%d').replace(tzinfo=timezone.utc).timestamp())


def occurrence(vm, start, end, raw, latent=None, days=7):
    record = {'vm': vm, 'profile': 'P', 'occurrence_start': start, 'occurrence_end': end, 'raw_peak_value': raw, 'sample_days_in_window': days}
    if latent is not None:
        record['latent_peak_value'] = latent
    return record


def snapshot(end, occurrences=(), peaks=None, clipping=None, stamped=True):
    snap = {'eventName': 'ev', 'periodEndDate': end, 'results': {'PeakValue': peaks or {}, 'ClippingInfo': clipping or {}}}
    if occurrences:
        snap['results']['OccurrencePeaks'] = list(occurrences)
    if stamped:
        snap['generatedOn'] = end + 'T01:00:00'
    return snap


class ForecastHistoryCensusTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = cls.tmp.name
        os.makedirs(os.path.join(root, 'stage', 'SYSTEMSERIAL1'))
        os.makedirs(os.path.join(root, 'history', 'SYSTEMSERIAL1'))
        states = {
            'secretlpar1': [
                {'start_epoch': epoch('2026-01-01'), 'end_epoch': epoch('2026-02-14'),
                 'metadata': {'capped': 0, 'entitlement': 1.0, 'virtual_cpus': 2, 'pool_cpu': 8, 'pool_id': 0, 'smt': 8}},
                {'start_epoch': epoch('2026-02-15'), 'end_epoch': epoch('2026-04-30'),
                 'metadata': {'capped': 0, 'entitlement': 1.0, 'virtual_cpus': 4, 'pool_cpu': 8, 'pool_id': 0, 'smt': 8}}],
            'secretlpar2': [
                {'start_epoch': epoch('2026-01-01'), 'end_epoch': epoch('2026-04-30'),
                 'metadata': {'capped': 1, 'entitlement': 1.0, 'virtual_cpus': 2, 'pool_cpu': 8, 'pool_id': 0, 'smt': 8}}],
        }
        with open(os.path.join(root, 'stage', 'SYSTEMSERIAL1', '.nfit.cache.states'), 'w') as fh:
            json.dump(states, fh)
        clip = lambda limit, confidence, clipped=0, estimate=None: dict(capacityLimit=limit, clippingConfidence=confidence, isClipped=clipped,
                                                                         **({'unclippedPeakEstimate': estimate} if estimate is not None else {}))
        legacy = lambda: ({'secretlpar2': {'P': 0.99}}, {'secretlpar2': {'P': clip(1.0, 0.95, 1, 1.2)}})
        days = {'2026-01-31': 1.0, **{'2026-02-%02d' % d: 1.5 for d in range(12, 19)}}
        daily = {'secretlpar1': {'DailyProfileSeries': {'P': days}}, 'secretlpar2': {}}
        months = {
            '2026-01': {'MonthlyWorkloadAnalysis': daily, 'SeasonalEventSnapshots': {
                'ev': snapshot('2026-01-31', [occurrence('secretlpar1', '2026-01-25', '2026-01-31', 1.98)],
                               legacy()[0], {**legacy()[1], 'secretlpar1': {'P': clip(2.0, 0.9)}}),
                'other': snapshot('2026-01-31', [occurrence('secretlpar1', '2026-01-25', '2026-01-31', 1.5)], {'secretlpar1': {'P': 1.2}}),
                'old': snapshot('2026-01-20', peaks={'secretlpar1': {'P': 1.0}}, stamped=False)}},
            '2026-02': {'MonthlyWorkloadAnalysis': daily, 'SeasonalEventSnapshots': {
                # A window across the first LPAR's configuration change (15 February): event value 3.0, daily values 1.5.
                'split': snapshot('2026-02-18', [occurrence('secretlpar1', '2026-02-12', '2026-02-18', 2.0)], {'secretlpar1': {'P': 3.0}}),
                'ev': snapshot('2026-02-28', [occurrence('secretlpar1', '2026-02-22', '2026-02-28', 3.0, latent=3.5)],
                               legacy()[0], {**legacy()[1], 'secretlpar1': {'P': clip(4.0, 0.9, 1)}})}},
            '2026-03': {'Metadata': {'Derivation': {'MonthlyWorkloadAnalysis': {'samplingIntervalsS': [60], 'smoothingTimeBasis': 'elapsed-time'}}},
                        'MonthlyWorkloadAnalysis': daily, 'SeasonalEventSnapshots': {
                'ev': snapshot('2026-03-31', [occurrence('secretlpar1', '2026-03-25', '2026-03-31', 3.96)],
                               legacy()[0], {**legacy()[1], 'secretlpar1': {'P': clip(4.0, 0.9)}})}},
            '2026-04': {'SeasonalEventSnapshots': {
                'q': snapshot('2026-04-03', [occurrence('secretlpar1', '2026-03-28', '2026-04-03', 2.0)])}},
        }
        for month, data in months.items():
            with open(os.path.join(root, 'history', 'SYSTEMSERIAL1', 'nfit.hist.%s.json' % month), 'w') as fh:
                json.dump({month: data}, fh)
        cls.out_path = os.path.join(root, 'census.json')
        proc = subprocess.run([sys.executable, TOOL, '--root', root, '--out', cls.out_path], capture_output=True, text=True)
        cls.stdout, cls.stderr, cls.rc = proc.stdout, proc.stderr, proc.returncode
        with open(cls.out_path) as fh:
            cls.counts = json.load(fh)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_runs_and_prints_no_names(self):
        self.assertEqual(self.rc, 0, self.stderr)
        for secret in ('secretlpar', 'SYSTEMSERIAL1', self.tmp.name):
            self.assertNotIn(secret, self.stdout)
            self.assertNotIn(secret, self.stderr)
            self.assertNotIn(secret, json.dumps(self.counts))

    def test_processing_basis_and_record_classes(self):
        p = self.counts['partitions']
        self.assertEqual((p['months'], p['months stating cadence (samplingIntervalsS)'], p['months without stated cadence']), (4, 1, 3))
        self.assertEqual(self.counts['gate']['not read: not written by the history generator'], 1)
        self.assertEqual(self.counts['snapshots']['without periodStartDate'], 6)

    def test_live_responses_and_quantities(self):
        r = self.counts['responses']
        self.assertEqual(r['raw daily maximum'], 5)                              # 1.98, 3.96, the other event, q, split
        self.assertEqual(r['latent estimate (raw + unmet demand)'], 1)
        self.assertEqual(r['profile value raised to its unclipped estimate'], 3)
        q = self.counts['seriesQuantity']
        self.assertEqual(q['mixed: estimates with observed values'], 1)          # ev on the first LPAR
        self.assertEqual(q['one quantity: profile value raised to its unclipped estimate'], 1)

    def test_ceiling_changes(self):
        self.assertEqual(self.counts['ceilingChanges'], {'VPs up': 1})
        self.assertEqual(self.counts['ceilingDirection'], {'ceiling up': 1})
        self.assertEqual(self.counts['lpars']['with at least one ceiling change'], 1)
        s = self.counts['seriesCeiling']
        self.assertEqual(s['ceiling varies between observations'], 1)
        self.assertEqual(s["newest stored limit differs from an earlier observation's ceiling (FCT-3 exposure)"], 1)

    def test_censored_path_today_and_proposed(self):
        c = self.counts['censoredPath']
        self.assertEqual(c['series reaching the censored path'], 2)
        f = self.counts['censoredFit']
        # First LPAR: today 1.98 and 3.5 lie below 0.99 x 4, so the fit runs, although 1.98 was at its own ceiling of 2.
        # Proposed: raw maxima at their own ceilings leave one (3.0): withheld. Second LPAR: estimates only.
        self.assertEqual(f['lost (withheld)'], 1)
        self.assertEqual(f['neither'], 1)
        # With the stored limits (2 then 4, 4): 1.98 is at its own limit, 3.0 below, 3.96 at it: one qualifies.
        g = self.counts['censoredFitStored']
        self.assertEqual(g['withheld (fewer than 2 qualifying observations)'], 2)
        self.assertEqual(g['lost (withheld)'], 1)

    def test_uncovered_observations_have_a_reason(self):
        # The legacy LPAR's observations are all covered; nothing uncovered in this fixture.
        self.assertEqual(self.counts.get('stateCoverage', {}), {})

    def test_event_value_against_daily_values_by_states(self):
        ratios = self.counts['eventValueRatios']['P']
        self.assertEqual(ratios['one state'], {'n': 1, 'median': 1.2})                 # the other event: 1.2 / 1.0
        self.assertEqual(ratios['across a state boundary'], {'n': 1, 'median': 2.0})   # split: 3.0 / 1.5
        self.assertIn('9. Event value / median daily value of its window', self.stdout)

    def test_backfill_exposure(self):
        b = self.counts['backfill']
        self.assertEqual(b['occurrences crossing a month end (FCT-1 exposure)'], 1)
        self.assertEqual(b['dates where several events pool into one monthly value (FCT-7)'], 1)
        self.assertEqual(b['LPAR-profiles with event observations and no DailyProfileSeries (monthly fallback)'], 1)
        self.assertEqual(self.counts['byEvent']['q']['occurrences crossing a month end'], 1)


if __name__ == '__main__':
    unittest.main()
