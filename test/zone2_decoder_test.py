#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/zone2_decoder_test.py
# PURPOSE  : The Zone 2 record decoder of nfit-forecast (zone2-record-decoder-1):
#            one reading of the records nfit-profile stores under
#            SeasonalEventSnapshots.<event>.ModelForecasts.<model>.
#            1. A record is a candidate only when it states the profile
#               requirement (a supported semantics version: 2). Records without a
#               marker and version 1 records are not read, and say why.
#            2. The forecast is read from <LPAR>.forecast.<profile> only: the
#               sized result, the baseline, the components, the observed value
#               and the peak-capacity estimate are never read as forecasts.
#            3. Every Zone 2 consumer in nfit-forecast goes through the decoder
#               (live candidates, bootstrap median, strategic extraction,
#               scoring, staleness gate); the earlier ad hoc readings are gone.
#               Python candidates (AdaptiveForecast) are not judged by it.
#            4. The records nfit-profile writes today are read, value for
#               value.
#            5. End to end, where nfit-forecast's own modules are installed: a
#               current record becomes a live candidate; a record from before
#               stays in history, is not read, is named once with its reason,
#               and the Zone 2 gate asks for the month to be re-run. The run
#               leaves the stored observations (results) as they were.
#            6. The Zone 1 observation gate (zone1-observation-gate-1), the
#               same rule as nfit-profile's: stored results are read as
#               observations only when the history generator stamped them, they
#               are not marked, and no multiplicative or recency record from
#               before the correction sits beside them. Every reader of
#               results in nfit-forecast goes through it.
#            The block is extracted from ../nfit-forecast/nfit-forecast (or
#            $NFIT_FORECAST) and run in isolation: no third-party modules.
# USAGE    : python3 test/zone2_decoder_test.py
# ==============================================================================
import copy
import glob
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, '..'))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
FORECAST = os.environ.get('NFIT_FORECAST') or os.path.abspath(os.path.join(REPO, '..', 'nfit-forecast', 'nfit-forecast'))
import member_exposure_test as M
import event_window_test as E

SOURCE = ''
if os.path.exists(FORECAST):
    with open(FORECAST, encoding='utf-8') as fh:
        SOURCE = fh.read()


def load_decoder():
    """The decoder block and the bootstrap median that uses it, run in isolation (None when absent)."""
    if '# Zone 2 record decoder (zone2-record-decoder-1)' not in SOURCE:
        return None
    start = SOURCE.rindex('# ====', 0, SOURCE.index('# Zone 2 record decoder (zone2-record-decoder-1)'))
    end = SOURCE.index('# --- End of Zone 2 record decoder ---')
    ns = {}
    exec(compile(SOURCE[start:end], FORECAST, 'exec'), ns)
    median = re.search(r'^def compute_ensemble_median\(.*?(?=^(?:def|class) )', SOURCE, re.S | re.M)
    exec(compile(median.group(0), FORECAST, 'exec'), ns)
    return ns


D = load_decoder()
V2 = {'version': 2, 'forecast': 'profile-demand', 'sized': 'sized-result', 'peakCapacity': 'peak-capacity-estimate'}


def record(semantics=V2, **lpars):
    out = {'_meta': {'generated_on': '2026-11-24T10:00:00'}}
    if semantics is not None:
        out['_meta']['semantics'] = dict(semantics)
    out.update(lpars)
    return out


LPAR = {'forecast': {'G3-95W15': 1.5, 'G2-98W10': '1.75', 'O1-99W5': None, 'bad': 'n/a'},
        'sized': {'G3-95W15': 2.0, 'P-99W1': 2.4},
        'baseline': {'G3-95W15': 1.2},
        'components': {'G3-95W15': {'seasonal_multiplier': 1.25}},
        'observed': {'G3-95W15': 1.4},
        'peakCapacity': {'G3-95W15': {'value': 2.9, 'source': 'occurrence_peaks', 'observations': {'raw': 3}},
                         'G2-98W10': {'unavailable': 'mixed occurrence and legacy observations', 'observations': {'raw': 1, 'legacy': 1}}}}


@unittest.skipUnless(D, 'nfit-forecast source with the Zone 2 record decoder not found')
class Zone2DecoderTests(unittest.TestCase):

    # -- 1. eligibility ------------------------------------------------------------------
    def test_only_a_record_that_states_the_profile_requirement_is_a_candidate(self):
        ok = D['zone2_record_eligibility']
        self.assertEqual(ok(record(vmA=LPAR)), (True, 'profile-demand, semantics version 2'))
        # CA-5: a later version needs declared compatibility; a larger number is not assumed to mean the same.
        self.assertEqual(ok(record(dict(V2, version=3), vmA=LPAR)), (False, 'semantics version 3 is not one this reader supports (2)'))
        cases = {
            'no semantics marker': record(None, vmA={'G3-95W15': 2.0}),                          # flat, before the separation
            'no semantics marker ': record(None, vmA={'forecast': {'G3-95W15': 2.0}}),           # nested, before the marker
            'semantics version 1 (model-demand)': record({'version': 1, 'forecast': 'model-demand', 'sized': 'sized-result'}, vmA=LPAR),
            'semantics marker without a version': record({'forecast': 'profile-demand'}, vmA=LPAR),
            "forecast quantity 'peak-capacity-estimate' is not the profile requirement": record(dict(V2, forecast='peak-capacity-estimate'), vmA=LPAR),
            'not a record': 3.5,
        }
        for expected, rec in cases.items():
            eligible, reason = ok(rec)
            self.assertFalse(eligible, expected)
            self.assertIn(expected.strip(), reason)
            if isinstance(rec, dict):
                self.assertEqual(D['zone2_record_forecasts'](rec), {}, expected)                 # nothing is read from it
                self.assertIsNone(D['zone2_forecast_value'](rec, 'vmA', 'G3-95W15'), expected)

    # -- 2. what is read ------------------------------------------------------------------
    def test_the_forecast_block_is_read_and_no_other_quantity(self):
        rec = record(vmA=LPAR, vmB={'sized': {'G3-95W15': 9.0}}, vmC='text')
        self.assertEqual(D['zone2_record_forecasts'](rec), {'vmA': {'G3-95W15': 1.5, 'G2-98W10': 1.75}})
        self.assertEqual(D['zone2_forecast_value'](rec, 'vmA', 'G3-95W15'), 1.5)
        self.assertIsNone(D['zone2_forecast_value'](rec, 'vmA', 'P-99W1'))                       # only sized: no forecast
        self.assertIsNone(D['zone2_forecast_value'](rec, 'vmB', 'G3-95W15'))
        self.assertIsNone(D['zone2_forecast_value'](rec, '_meta', 'semantics'))
        for name in D['ZONE2_NOT_PROFILES']:                                                     # a block name is never a profile
            self.assertIsNone(D['zone2_forecast_value'](rec, 'vmA', name), name)
        # The peak-capacity estimate has its own accessor and its own shape.
        self.assertEqual(D['zone2_peak_capacity'](rec, 'vmA', 'G3-95W15')['value'], 2.9)
        self.assertNotIn('value', D['zone2_peak_capacity'](rec, 'vmA', 'G2-98W10'))
        self.assertIsNone(D['zone2_peak_capacity'](rec, 'vmA', 'O1-99W5'))

    def test_a_block_is_decoded_record_by_record_and_tallied(self):
        block = {'predictive_peak': record(vmA=LPAR),
                 'recency_decay': record({'version': 1, 'forecast': 'model-demand'}, vmA=LPAR),
                 'multiplicative_seasonal': record(None, vmA={'G3-95W15': 2.2}),
                 '_meta': {'note': 'not a model'}}
        tally = {}
        decoded = D['zone2_eligible_forecasts'](block, tally)
        self.assertEqual(sorted(decoded), ['predictive_peak'])
        self.assertEqual(decoded['predictive_peak']['vmA']['G3-95W15'], 1.5)
        self.assertEqual(tally['eligible'], 1)
        self.assertEqual(sum(tally['notEligible'].values()), 2)
        self.assertRegex(D['zone2_block_stale_reason'](block), r'^multiplicative_seasonal: no semantics marker')
        self.assertIsNone(D['zone2_block_stale_reason']({'predictive_peak': record(vmA=LPAR)}))
        self.assertEqual(D['zone2_eligible_forecasts'](None), {})

    def test_the_bootstrap_median_takes_eligible_records_and_python_candidates_as_they_are(self):
        candidates = {'ets': {'vmA': {'G3-95W15': {'forecast': 1.0}}}, 'theta': {'vmA': {'G3-95W15': {'forecast': 3.0}}}}
        legacy = {'recency_decay': record(None, vmA={'G3-95W15': 50.0}),                        # a sized figure from before: not read
                  'multiplicative_seasonal': record({'version': 1, 'forecast': 'model-demand'}, vmA={'forecast': {'G3-95W15': 60.0}})}
        got = D['compute_ensemble_median'](candidates, legacy, 'vmA', 'G3-95W15')
        self.assertEqual((got['value'], sorted(got['contributing_models'])), (2.0, ['ets', 'theta']))
        current = dict(legacy, predictive_peak=record(vmA=LPAR))
        got = D['compute_ensemble_median'](candidates, current, 'vmA', 'G3-95W15')
        self.assertEqual((got['value'], sorted(got['contributing_models'])), (1.5, ['ets', 'predictive_peak', 'theta']))

    # -- 6. the observation gate ---------------------------------------------------------------
    def test_stored_results_are_observations_only_with_verified_provenance(self):
        usable, read = D['zone1_observations_usable'], D['zone1_observed_results']
        results = {'PeakValue': {'vmA': {'G3-95W15': 2.0}}}
        stamped = {'eventName': 'ev', 'periodEndDate': '2026-08-01', 'generatedOn': '2026-08-02T00:00:00', 'results': results}
        self.assertEqual(usable(stamped), (True, ''))
        self.assertIs(read(stamped), results)
        # A current record of any model beside them changes nothing.
        self.assertTrue(usable(dict(stamped, ModelForecasts={'multiplicative_seasonal': record(vmA=LPAR), 'predictive_peak': record(None)}))[0])
        cases = {
            'not written by the history generator': {k: v for k, v in stamped.items() if k != 'generatedOn'},
            'marked: a model store from before the correction': dict(stamped, observationsUnverified='a recency_decay record ...'),
            'holds a recency_decay record from before the correction': dict(stamped, ModelForecasts={'recency_decay': record(None, vmA={'G3-95W15': 9})}),
            'holds a multiplicative_seasonal record from before the correction':
                dict(stamped, ModelForecasts={'multiplicative_seasonal': record({'version': 1, 'forecast': 'model-demand'}, vmA=LPAR)}),
            'no results': {'eventName': 'ev', 'generatedOn': '2026-08-02T00:00:00'},
        }
        D['ZONE1_NOT_READ'].clear()
        for expected, snapshot in cases.items():
            ok, reason = usable(snapshot)
            self.assertFalse(ok, expected)
            self.assertIn(expected, reason)
            self.assertEqual(read(snapshot, 'ev'), {}, expected)                                 # nothing is trained on
        self.assertEqual(sorted(D['ZONE1_NOT_READ']), [('ev', '2026-08-01')])                    # what was left out is remembered, once
        self.assertEqual(read({'generatedOn': 'x', 'results': {}}), {})                           # an empty wrapper: nothing to read, nothing to report
        self.assertEqual(len(D['ZONE1_NOT_READ']), 1)
        D['ZONE1_NOT_READ'].clear()
        # No reader of results is left outside the gate.
        body = SOURCE[:SOURCE.index('# Zone 2 record decoder (zone2-record-decoder-1)')]
        self.assertNotIn("snapshot.get('results'", body)
        self.assertGreaterEqual(body.count('zone1_observed_results('), 5)

    # -- 3. one decoder for every consumer --------------------------------------------------
    def test_every_zone2_consumer_reads_through_the_decoder(self):
        body = SOURCE[:SOURCE.index('# Zone 2 record decoder (zone2-record-decoder-1)')]
        self.assertGreaterEqual(body.count('zone2_eligible_forecasts('), 1)       # bootstrap median
        self.assertEqual(body.count('tournament_candidates('), 1)                  # scoring: admission through the same decoder
        self.assertEqual(body.count(' = tournament_live_pool('), 1)                   # selection: the same admission, for the occurrence ahead
        self.assertEqual(body.count('zone2_forecast_value('), 1)                   # strategic extraction
        self.assertEqual(body.count('zone2_block_stale_reason('), 1)               # the Zone 2 staleness gate
        # The earlier readings of a Zone 2 record are gone ...
        for gone in ("profile_data.get('forecast', profile_data.get('value'))", "val_block.get('forecast', val_block.get('value'))",
                     "val.get('forecast', val.get('value'))", 'Path A (scalar)', "vm_block['forecast'].get(profile_name)"):
            self.assertNotIn(gone, SOURCE, gone)
        compile(SOURCE, FORECAST, 'exec')


@unittest.skipUnless(D, 'nfit-forecast source unavailable')
class EventEvidenceTests(unittest.TestCase):

    # -- a figure no measured occurrence supports is no forecast (27 December 2026) -------------------
    def test_a_figure_without_event_evidence_is_not_read_as_a_forecast(self):
        stated = lambda evidence: {'seasonal_multiplier': 1.4 if evidence else 1.0, 'event_evidence': evidence, 'measured_occurrences': 2 * evidence}
        record = {'_meta': {'semantics': {'version': 2, 'forecast': 'profile-demand'}},
                  'app1': {'forecast': {'G3-95W15': 2.0, 'O3-95W15': 1.0}, 'components': {'G3-95W15': stated(1), 'O3-95W15': stated(0)}},
                  'app2': {'forecast': {'G3-95W15': 0.9}, 'components': {'G3-95W15': stated(0)}},
                  # From before the statement: a multiplier of exactly 1 is that of a run that found no occurrence.
                  'app3': {'forecast': {'G3-95W15': 0.9, 'O3-95W15': 0.9}, 'components': {'G3-95W15': {'seasonal_multiplier': 1.0},
                                                                                           'O3-95W15': {'seasonal_multiplier': 1.0002}}},
                  'app4': {'forecast': {'G3-95W15': 0.7}}}                           # states nothing: read as it is
        self.assertEqual(D['zone2_record_forecasts'](record), {'app1': {'G3-95W15': 2.0}, 'app3': {'O3-95W15': 0.9}, 'app4': {'G3-95W15': 0.7}})
        value = lambda vm, profile: D['zone2_forecast_value'](record, vm, profile)
        self.assertEqual((value('app1', 'G3-95W15'), value('app1', 'O3-95W15'), value('app2', 'G3-95W15'), value('app3', 'G3-95W15')), (2.0, None, None, None))


@unittest.skipUnless(D and M.perl_ready(), 'nfit-forecast source or perl with JSON unavailable')
class WrittenRecordTests(unittest.TestCase):

    # -- 4. the records nfit-profile writes --------------------------------------------------
    def test_the_records_nfit_profile_writes_are_read_value_for_value(self):
        harness = E.EventWindowTests
        harness.fixture = M.MemberExposureTests
        harness.fixture.roots = []
        self.addCleanup(harness.fixture.tearDownClass)
        # The last run has one occurrence measured, and a trend needs two: its figures are ordinary baselines.
        for model, supported in (('predictive_peak', True), ('recency_decay', True), ('predictive_peak', False)):
            harness.seasonal('2026-09-01:2026-09-01', history=True, model=model, prior=(supported and model == 'predictive_peak'))
            found = None
            for path in sorted(glob.glob(os.path.join(harness.fixture.roots[-1], 'history', M.SERIAL, 'nfit.hist.*.json'))):
                with open(path) as fh:
                    for data in json.load(fh).values():
                        found = (((data.get('SeasonalEventSnapshots') or {}).get('ev') or {}).get('ModelForecasts') or {}) or found
            self.assertIn(model, found)
            self.assertEqual(D['zone2_record_eligibility'](found[model]), (True, 'profile-demand, semantics version 2'), model)
            decoded = D['zone2_eligible_forecasts'](found)[model]
            lpars = [vm for vm in found[model] if not vm.startswith('_')]
            self.assertGreaterEqual(len(lpars), 3)
            if not supported:
                self.assertEqual(decoded, {})                                       # kept in the record, read as no forecast
                self.assertTrue(all(found[model][vm]['forecast'] for vm in lpars))
                self.assertTrue(all(D['zone2_forecast_value'](found[model], vm, p) is None for vm in lpars for p in found[model][vm]['forecast']))
                continue
            for vm in lpars:
                written = found[model][vm]['forecast']
                self.assertEqual(decoded[vm], {k: float(v) for k, v in written.items()}, (model, vm))
                self.assertNotIn('sized', decoded[vm])
            self.assertIsNone(D['zone2_block_stale_reason'](found))


RUNTIME = all(importlib.util.find_spec(m) for m in ('numpy', 'pandas', 'scipy', 'statsmodels', 'sklearn', 'ruptures', 'pytdigest'))


@unittest.skipUnless(D and M.perl_ready() and RUNTIME, "nfit-forecast, perl with JSON or nfit-forecast's Python modules unavailable")
class LiveCandidateTests(unittest.TestCase):

    # -- 5. end to end --------------------------------------------------------------------
    def test_a_current_record_is_a_live_candidate_and_an_earlier_one_is_kept_and_not_read(self):
        import profile_demand_test as P
        M.MemberExposureTests.roots = []
        self.addCleanup(M.MemberExposureTests.tearDownClass)
        # September holds a current record, made with September's occurrence in history: it is for October's.
        case = P.Case('legacy', peak={P.PROFILE: 1.2}, models=('predictive_peak',),
                      target_event={'eventName': 'ev', 'periodEndDate': '2026-09-12', 'generatedOn': '2026-09-13T00:00:00'})
        earlier = {'recency_decay': {'_meta': {'generated_on': '2026-08-02T00:00:00', 'model_version': 1}, 'vmA': {P.PROFILE: 9.0}}}
        path = os.path.join(case.folder, 'nfit.hist.2026-08.json')
        with open(path) as fh:
            august = json.load(fh)
        august['2026-08']['SeasonalEventSnapshots']['ev']['ModelForecasts'] = copy.deepcopy(earlier)     # August: one from before
        with open(path, 'w') as fh:
            json.dump(august, fh)
        with open(os.path.join(case.root, 'etc', 'nfit.seasonality.cfg'), 'a') as fh:
            fh.write('\n[ad]\nmodel = adaptive_peak\nsource_event = ev\npriority = 10\ndates = %s\nbaseline_period_days = 8\n'
                     'min_historical_years = 0\nmin_historical_peaks = 1\nmin_historical_periods = 1\n' % P.DATES)
        shutil.copy(FORECAST, os.path.join(case.root, 'nfit-forecast'))
        before = P.snapshots(case.folder)
        run = subprocess.run([sys.executable, '-W', 'ignore', os.path.join(case.root, 'nfit-forecast'), '--nmondir',
                              os.path.join(case.root, 'stage', M.SERIAL), '--seasonal-event', 'ad'],
                             capture_output=True, text=True, timeout=150, env=dict(os.environ, PYTHONWARNINGS='ignore'))
        text = run.stdout + run.stderr
        self.assertEqual(run.returncode, 0, text[-1500:])
        # The pool is that of the latest month alone: September's record is in it, August's earlier one is not looked at.
        self.assertRegex(text, r'candidates for selection: those stored in 2026-09')
        self.assertRegex(text, r'predictive_peak\s+Zone 2 \(nfit-profile\)\s+ev\s+participates')
        self.assertNotRegex(text, r'recency_decay\s+Zone 2 \(nfit-profile\)\s+ev\s+participates')
        self.assertRegex(text, r'2026-08 / ev\s+: \[Z-Gate\] Zone 2 record is no candidate \(recency_decay: no semantics marker')
        # August's results sit beside that earlier record: they are not trained on, and the run says so.
        self.assertRegex(text, r'Stored results not read as observations \(zone1-observation-gate-1\): '
                               r'ev 2026-08-01 \(holds a recency_decay record from before the correction\)')
        pool = re.search(r'Live Candidate Pool: (\d+) forecasts loaded', text)
        self.assertTrue(pool and int(pool.group(1)) > 0, text[-800:])
        after = P.snapshots(case.folder)
        self.assertEqual(after['2026-08']['ModelForecasts'], earlier)                         # kept as it was
        for month, event in before.items():
            self.assertEqual(after[month].get('results'), event.get('results'), month)       # observations untouched
            self.assertNotIn('observationsUnverified', after[month])


if __name__ == '__main__':
    unittest.main(verbosity=2)
