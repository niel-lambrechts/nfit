#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/censored_fit_test.py
# PURPOSE  : nfit-forecast's censored path (forecast contract step 3, FCT-2 to FCT-4, D-043):
#            - each occurrence is judged against its own ceiling: the record's, where it states the ceiling of a
#              completely measured window, else the configuration timeline's where one ceiling covers the window; a
#              legacy stored limit alone certifies nothing;
#            - a value is censored only where its own clipping flag is set and it is at its limit; a set flag with the
#              value below its limit is withheld; near the limit without a flag the value is observed;
#            - the sampling interval is recorded, or declared for history before v10; unknown or mixed withholds;
#            - at least two occurrences below their own limits after cleaning;
#            - the daily support (FCT-5): only the days of the occurrence windows kept, each with its own ceiling
#              and flag, cut off at origin; shared dates that disagree withheld; empty support is unavailable;
#              the daily diagnostics run with per-day limits;
#            - TobitModel takes a limit per observation and the caller's censoring classification, and behaves as
#              before with one limit;
#            - where no fit is made the result says why and keeps the engine's estimate as a named diagnostic; no
#              breakout uplift: the daily series changes neither the forecast nor its interval.
#            Functions are extracted from nfit-forecast with ast. The model cases need scipy and statsmodels.
# USAGE    : python3 test/censored_fit_test.py   (NFIT_FORECAST=<path> to test another copy)
# ==============================================================================
import ast
import json
import os
import tempfile
import unittest
from collections import defaultdict
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
FORECAST = os.environ.get('NFIT_FORECAST') or os.path.abspath(os.path.join(HERE, '..', '..', 'nfit-forecast', 'nfit-forecast'))

try:
    import numpy as np
    import pandas as pd
except ImportError:
    pd = None
try:
    import statsmodels.api as sm
    from scipy import optimize, stats
    from scipy.stats import norm
except ImportError:
    sm = None


def load():
    if pd is None or not os.path.exists(FORECAST):
        return None
    with open(FORECAST, encoding='utf-8') as fh:
        tree = ast.parse(fh.read())
    names = {'state_ceiling', 'load_states_timeline', 'timeline_ceiling', 'censored_fit_inputs', 'event_daily_support',
             '_ceiling_sources_text', 'censored_classification', '_census_text', 'occurrence_pool_state'}
    consts = {'CENSORED_NEAR_LIMIT_EPS', 'CENSORING_MECHANISM', 'INFERRED_CENSORING_SCREEN', 'INFERRED_CENSORING_RUN_MINUTES',
              'INFERRED_CENSORING_INTERVAL_S', 'CENSORED_CLASSES', 'POOL_STATES', 'POOL_STATE_TIE_ORDER'}
    classes = {'TobitModel', 'CLADModel', 'CensoredModelDiagnostics'} if sm is not None else set()
    methods = {'_censored_timeline_rows', '_censored_fit_withheld', '_censored_projection_model'}
    nodes = []
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name in names:
            nodes.append(node)
        elif isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id in consts for t in node.targets):
            nodes.append(node)
        elif isinstance(node, ast.ClassDef) and node.name in classes:
            nodes.append(node)
        elif isinstance(node, ast.ClassDef):
            nodes += [n for n in node.body if isinstance(n, ast.FunctionDef) and n.name in methods]
    ns = {'pd': pd, 'np': np, 'defaultdict': defaultdict, 'datetime': datetime, 'timezone': timezone, 'os': os, 'json': json,
          'logging': __import__('logging')}
    if sm is not None:
        ns.update({'sm': sm, 'optimize': optimize, 'stats': stats, 'norm': norm})
    exec(compile(ast.Module(body=nodes, type_ignores=[]), FORECAST, 'exec'), ns)
    return ns if 'censored_fit_inputs' in ns else None


NS = load()


def obs(date, value, *, start=None, clipped=False, schema='v2', cadence=True, ceiling=4.0, interval=60,
        source='configuration state of the measured segment', coverage='complete', reason=None):
    return {'date': date, 'start': start or date, 'clipped': clipped, 'schema': schema, 'cadence_stated': cadence, 'response': value,
            'reason': reason, 'ceiling': ceiling, 'ceiling_source': source, 'window_coverage': coverage,
            'sampling_interval_s': interval}


DATES = ['2026-03-31', '2026-04-30', '2026-05-31', '2026-06-30', '2026-07-31']


@unittest.skipUnless(NS, 'nfit-forecast, pandas or numpy unavailable')
class ObservationRules(unittest.TestCase):

    def inputs(self, observations, timeline=None, declared=None, kept=None):
        return NS['censored_fit_inputs'](observations, set(kept if kept is not None else [o['date'] for o in observations]),
                                         timeline or [], declared)

    def test_each_value_against_its_own_ceiling_in_both_directions(self):
        got = self.inputs([obs(DATES[0], 2.0), obs(DATES[1], 3.98, clipped=True), obs(DATES[2], 3.98, ceiling=6.0),
                           obs(DATES[3], 5.95, clipped=True, ceiling=6.0), obs(DATES[4], 2.5, ceiling=3.0)])
        self.assertIsNone(got['reason'])
        self.assertEqual(got['limits'], [4.0, 4.0, 6.0, 6.0, 3.0])
        self.assertEqual(got['censored'], [False, True, False, True, False], 'at its own limit and flagged: censored')
        self.assertEqual(got['below_limit'], 3)

    def test_near_the_limit_without_a_flag_is_observed(self):
        got = self.inputs([obs(DATES[0], 3.99), obs(DATES[1], 2.0), obs(DATES[2], 2.5)])
        self.assertEqual(got['censored'], [False, False, False])
        self.assertEqual(got['below_limit'], 2, 'it is not below its limit either')

    def test_a_flag_with_the_value_below_its_limit_is_withheld(self):
        got = self.inputs([obs(DATES[0], 3.0, clipped=True), obs(DATES[1], 2.0), obs(DATES[2], 2.5), obs(DATES[3], 2.7)])
        self.assertEqual(got['withheld'], {'clipping flag set but the value is below its limit': 1})
        self.assertEqual(got['dates'], DATES[1:4])

    def test_a_legacy_stored_limit_certifies_nothing_without_a_timeline(self):
        legacy = dict(schema=None, cadence=False, source='limit stored with the occurrence (newest state of its window)', coverage=None)
        got = self.inputs([obs(d, 2.0 + i / 10, **legacy) for i, d in enumerate(DATES[:3])], declared=60)
        self.assertEqual(got['withheld'], {'no configuration timeline for the LPAR': 3})
        self.assertIsNotNone(got['reason'])

    def test_a_legacy_occurrence_is_certified_by_one_ceiling_in_the_timeline(self):
        legacy = dict(schema=None, cadence=False, source='limit stored with the occurrence (newest state of its window)', coverage=None)
        timeline = [('2026-01-01', '2026-05-15', 4.0), ('2026-05-16', '2026-12-31', 6.0)]
        got = self.inputs([obs(DATES[0], 2.0, start='2026-03-25', **legacy), obs(DATES[1], 2.2, start='2026-04-24', **legacy),
                           obs(DATES[2], 2.4, start='2026-05-10', **legacy), obs(DATES[3], 2.6, start='2026-06-24', **legacy)],
                          timeline=timeline, declared=60)
        self.assertEqual(got['limits'], [4.0, 4.0, 6.0])
        self.assertEqual(got['withheld'], {'ceiling changed inside the occurrence': 1})
        self.assertEqual(got['ceiling_sources'], {'timeline': 3}, 'where each ceiling used came from (step 6)')
        self.assertEqual((got['interval_s'], got['interval_basis']), (60, 'declared for history before v10'))

    def test_an_old_certified_occurrence_needs_no_timeline(self):
        got = self.inputs([obs(d, 2.0 + i / 10) for i, d in enumerate(DATES[:3])], timeline=[])
        self.assertIsNone(got['reason'])
        self.assertEqual(got['ceiling_sources'], {'record': 3})
        self.assertEqual(got['interval_basis'], 'recorded')

    def test_a_partial_window_or_another_source_is_not_certified_by_the_record(self):
        got = self.inputs([obs(DATES[0], 2.0, coverage='partial'), obs(DATES[1], 2.0, source='other')])
        self.assertEqual(sum(got['withheld'].values()), 2)

    def test_sampling_interval(self):
        legacy = dict(schema=None, cadence=False, source='x', coverage=None)
        timeline = [('2026-01-01', '2026-12-31', 4.0)]
        rows = [obs(d, 2.0 + i / 10, **legacy) for i, d in enumerate(DATES[:3])]
        self.assertEqual(self.inputs(rows, timeline=timeline)['withheld'], {'sampling interval unknown': 3}, 'not declared')
        self.assertIsNone(self.inputs(rows, timeline=timeline, declared=60)['reason'])
        v2_unknown = [obs(d, 2.0, interval=None) for d in DATES[:3]]
        self.assertEqual(self.inputs(v2_unknown, declared=60)['withheld'], {'sampling interval unknown': 3},
                         'a v10 record without its interval is not covered by the declaration')
        # Schema v2 was written from March 2026, before v10 stated intervals (D-048): such a record, without the
        # v10 Derivation on its snapshot, is history before v10 and takes the declared interval.
        before_v10 = [obs(d, 2.0 + i / 10, cadence=False, interval=None) for i, d in enumerate(DATES[:3])]
        got = self.inputs(before_v10, declared=60)
        self.assertIsNone(got['reason'])
        self.assertEqual((got['interval_s'], got['interval_basis']), (60, 'declared for history before v10'))
        self.assertEqual(self.inputs(before_v10)['withheld'], {'sampling interval unknown': 3}, 'not declared')
        mixed = [obs(DATES[0], 2.0), obs(DATES[1], 2.1, interval=900), obs(DATES[2], 2.2)]
        self.assertEqual(self.inputs(mixed)['reason'], 'sampling intervals differ across the occurrences')

    def test_two_below_their_own_limits_after_cleaning(self):
        rows = [obs(DATES[0], 2.0), obs(DATES[1], 3.98, clipped=True), obs(DATES[2], 2.4), obs(DATES[3], 3.99, clipped=True)]
        got = self.inputs(rows, kept=[DATES[0], DATES[1], DATES[3]])
        self.assertEqual(got['cleaned'], 1)
        self.assertEqual(got['reason'], '1 occurrence(s) below their own limit (at least 2 needed)')

    def test_none_usable_is_said_as_such(self):
        # Every occurrence left out for a reason of its own: the reason is that none is usable, with the counts.
        legacy = dict(schema=None, cadence=False, source='limit stored with the occurrence (newest state of its window)', coverage=None)
        got = self.inputs([obs(d, 3.99, clipped=True, **legacy) for d in DATES[:4]], declared=60)
        self.assertEqual(got['reason'], '0 usable occurrence(s) (at least 3 needed)')
        self.assertEqual(got['withheld'], {'no configuration timeline for the LPAR': 4})
        # Two usable, both below their limits: too few, not too few below.
        got = self.inputs([obs(DATES[0], 2.0), obs(DATES[1], 2.2)])
        self.assertEqual(got['reason'], '2 usable occurrence(s) (at least 3 needed)')

    def test_estimates_and_profile_values_never_enter(self):
        rows = [obs(DATES[0], None, reason='profile percentile in the raw field'),
                obs(DATES[1], None, reason='no occurrence record (profile value only)')]
        self.assertEqual(self.inputs(rows)['withheld'],
                         {'profile percentile in the raw field': 1, 'no occurrence record (profile value only)': 1})

    def test_the_timeline(self):
        rows = [('2026-02-01', '2026-03-10', 4.0), ('2026-03-12', '2026-12-31', 4.0)]
        ceiling = NS['timeline_ceiling']
        self.assertEqual(ceiling(rows, '2026-03-11', '2026-03-11'), (None, 'occurrence not covered by the configuration timeline'))
        self.assertEqual(ceiling(rows, '2026-01-20', '2026-01-31'), (None, 'occurrence older than the configuration timeline'))
        self.assertEqual(ceiling(rows, '2026-04-01', '2026-04-07'), (4.0, None))
        self.assertEqual(NS['state_ceiling']({'capped': 1, 'entitlement': 1.5, 'virtual_cpus': 4}), 1.5)
        self.assertEqual(NS['state_ceiling']({'capped': 0, 'virtual_cpus': 8, 'pool_cpu': 6}), 6.0)
        self.assertEqual(NS['state_ceiling']({'capped': 0, 'virtual_cpus': 8}), 8.0, 'unknown pool: the VPs')
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, '.nfit.cache.states')
            with open(path, 'w') as fh:
                json.dump({'a': [{'start_epoch': 1772323200, 'end_epoch': 1772928000,
                                  'metadata': {'capped': 1, 'entitlement': 2}}]}, fh)
            self.assertEqual(NS['load_states_timeline'](path), {'a': [('2026-03-01', '2026-03-08', 2.0)]})
            self.assertEqual(NS['load_states_timeline'](os.path.join(folder, 'missing')), {})


def evidence(run=20, interval=60, status='assessed', reason=None):
    out = {'version': 1, 'status': status, 'sampling_interval_s': interval, 'minutes_at_90': 400, 'minutes_at_95': 160,
           'minutes_at_99': 0, 'longest_run_minutes': run}
    if reason:
        out = {'version': 1, 'status': status, 'reason': reason}
    return out


def near(date, value, *, kind='virtual processors', ev=None, clipped=True, **kw):
    """An occurrence near its 4-core ceiling, as v10 stores it: with its ceiling evidence and kind."""
    row = obs(date, value, clipped=clipped, **kw)
    row.update({'ceiling_evidence': ev, 'ceiling_kind': kind, 'flag_missing': False})
    return row


@unittest.skipUnless(NS, 'nfit-forecast, pandas or numpy unavailable')
class InferredCensoring(unittest.TestCase):
    """D-049: a flagged occurrence held at its VPs is censored at its own raw maximum where its ceiling evidence shows an
    unbroken stay at the ceiling; the below-limit count and the earlier rule elsewhere are unchanged."""

    def classify(self, row, interval=60):
        return NS['censored_classification'](row, 4.0, interval)

    def test_a_sustained_stay_at_the_vps_is_censored_at_its_own_maximum(self):
        self.assertEqual(self.classify(near(DATES[0], 3.84, ev=evidence())), ('censored at the observed maximum (inferred)', 3.84, None))
        self.assertEqual(self.classify(near(DATES[0], 3.80, ev=evidence(run=10))), ('censored at the observed maximum (inferred)', 3.80, None),
                         'exactly 95% of the ceiling, a run of exactly 10 minutes')

    def test_without_a_sustained_stay_or_below_95_per_cent_it_is_withheld(self):
        self.assertEqual(self.classify(near(DATES[0], 3.84, ev=evidence(run=9)))[:2],
                         (None, 'clipping flag set but no sustained stay at the ceiling'))
        self.assertEqual(self.classify(near(DATES[0], 3.70, ev=evidence()))[:2], (None, 'clipping flag set but no sustained stay at the ceiling'))
        self.assertEqual(self.classify(near(DATES[0], 3.99, ev=evidence(run=3)))[:2], (None, 'clipping flag set but no sustained stay at the ceiling'),
                         'at the ceiling without a sustained stay: the evidence decides, not the band')

    def test_unassessed_evidence_is_withheld_with_its_reason(self):
        row = near(DATES[0], 3.99, ev=evidence(status='unassessed', reason='the raw maximum is not reproduced'))
        self.assertEqual(self.classify(row)[:2], (None, 'ceiling evidence not reproduced (the raw maximum is not reproduced)'),
                         'measured again and not reproduced: never returned to the earlier rule')

    def test_the_earlier_rule_elsewhere(self):
        note = 'flagged with evidence, outside the inferred rule (another ceiling or interval)'
        for kind in ('entitlement', 'pool size', None):
            self.assertEqual(self.classify(near(DATES[0], 3.98, kind=kind, ev=evidence())), ('censored at the ceiling', 4.0, note), kind)
            self.assertEqual(self.classify(near(DATES[0], 3.84, kind=kind, ev=evidence())),
                             (None, 'clipping flag set but the value is below its limit', note), kind)
        self.assertEqual(self.classify(near(DATES[0], 3.84, ev=evidence(interval=300)), interval=300)[:2],
                         (None, 'clipping flag set but the value is below its limit'), '300-second evidence: the earlier rule')
        self.assertEqual(self.classify(near(DATES[0], 3.84, ev=evidence()), interval=300)[:2],
                         (None, 'clipping flag set but the value is below its limit'), 'the record at another interval')
        self.assertEqual(self.classify(near(DATES[0], 3.98)), ('censored at the ceiling', 4.0, None), 'no evidence (written before it)')
        self.assertEqual(self.classify(near(DATES[0], 3.84))[:2], (None, 'clipping flag set but the value is below its limit'))

    def test_unflagged_and_missing_flags_are_observed_and_counted_apart(self):
        self.assertEqual(self.classify(near(DATES[0], 3.92, clipped=False, ev=evidence())),
                         ('observed', 4.0, 'observed although it stayed at the ceiling (unflagged)'))
        missing = near(DATES[0], 3.92, clipped=False)
        missing['flag_missing'] = True
        self.assertEqual(self.classify(missing), ('observed', 4.0, 'no clipping flag recorded'))

    def test_inputs_keep_ceilings_and_censoring_points_apart(self):
        rows = [obs(DATES[0], 2.0), near(DATES[1], 3.84, ev=evidence()), obs(DATES[2], 3.92), near(DATES[3], 3.99),
                near(DATES[4], 3.84, ev=evidence(run=4))]
        got = NS['censored_fit_inputs'](rows, set(DATES), [], None)
        self.assertEqual(got['limits'], [4.0, 4.0, 4.0, 4.0], 'the ceilings: reporting, the below-limit count, the daily diagnostics')
        self.assertEqual(got['points'], [4.0, 3.84, 4.0, 4.0], 'the censoring points the fit uses')
        self.assertEqual(got['censored'], [False, True, False, True])
        self.assertEqual(got['below_limit'], 2, 'an unflagged 98% observation is below its limit, as before; an inferred one is not')
        self.assertEqual(got['classes'], {'observed': 2, 'censored at the observed maximum (inferred)': 1, 'censored at the ceiling': 1})
        self.assertEqual(got['withheld'], {'clipping flag set but no sustained stay at the ceiling': 1})
        self.assertIsNone(got['reason'])

    def test_the_pool_state_at_the_ceiling_is_read_cautiously(self):
        state = NS['occurrence_pool_state']
        self.assertEqual(state(None), 'not stated')
        self.assertEqual(state(evidence()), 'not stated', 'written before the pool minutes')
        minutes = lambda o, c, a, u: dict(evidence(), pool_minutes={'open': o, 'contested': c, 'alone': a, 'unknown': u})
        self.assertEqual(state(minutes(0, 0, 0, 0)), 'none')
        self.assertEqual(state(minutes(30, 8, 4, 0)), 'open')
        self.assertEqual(state(minutes(8, 8, 8, 0)), 'contested', 'a tie: the more cautious state')
        self.assertEqual(state(minutes(8, 0, 8, 0)), 'alone')
        self.assertEqual(state(minutes(5, 5, 0, 10)), 'unknown', 'not observed as often as observed')
        self.assertEqual(state(minutes(6, 5, 0, 10)), 'open')

    def test_inputs_split_the_classes_by_pool_state(self):
        spare = dict(evidence(), pool_minutes={'open': 20, 'contested': 2, 'alone': 0, 'unknown': 0})
        busy = dict(evidence(run=4), pool_minutes={'open': 0, 'contested': 9, 'alone': 0, 'unknown': 1})
        rows = [obs(DATES[0], 2.0), near(DATES[1], 3.84, ev=spare), obs(DATES[2], 3.92), near(DATES[3], 3.84, ev=busy)]
        got = NS['censored_fit_inputs'](rows, set(DATES), [], None)
        self.assertEqual(got['pools'], {'observed / pool not stated': 2, 'censored at the observed maximum (inferred) / pool open': 1,
                                        'withheld / pool contested': 1})
        self.assertEqual(got['classes'], {'observed': 2, 'censored at the observed maximum (inferred)': 1}, 'the classification is unchanged')


@unittest.skipUnless(NS, 'nfit-forecast, pandas or numpy unavailable')
class DailySupport(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        # Built here, not in the class body: without pandas the class is skipped, and its body must still load.
        cls.DAILY = pd.Series(2.0, index=pd.date_range('2026-01-01', '2026-06-30', freq='D'))

    def test_only_the_windows_kept(self):
        support = NS['event_daily_support'](self.DAILY, ['2026-01-25', '2026-03-25'], ['2026-01-31', '2026-03-31'],
                                            [4.0, 6.0], [False, True])
        self.assertEqual(len(support['dates']), 14)
        self.assertFalse(any(d.startswith('2026-02') for d in support['dates']),
                         'neither the removed middle occurrence nor the ordinary days between enter')
        self.assertEqual(sorted(set(support['limits'])), [4.0, 6.0], 'each day with its own ceiling')

    def test_empty_support_is_unavailable(self):
        self.assertIsNone(NS['event_daily_support'](self.DAILY, [], [], [], []), 'never the full daily archive')
        self.assertIsNone(NS['event_daily_support'](self.DAILY, ['2027-01-01'], ['2027-01-07'], [4.0], [False]))

    def test_excluded_days_origin_and_shared_dates(self):
        daily = self.DAILY.copy()
        daily.loc['2026-01-27'] = np.nan
        support = NS['event_daily_support'](daily, ['2026-01-25', '2026-01-30'], ['2026-01-31', '2026-02-03'],
                                            [4.0, 6.0], [False, False], origin='2026-02-02')
        self.assertNotIn('2026-01-27', support['dates'], 'a masked (excluded) day does not enter')
        self.assertNotIn('2026-02-03', support['dates'], 'cut off at origin')
        self.assertEqual(support['sharedDatesWithheld'], 2, 'shared dates whose ceilings disagree')
        self.assertNotIn('2026-01-30', support['dates'])

    def test_a_day_is_censored_only_where_its_occurrence_was_flagged(self):
        daily = pd.Series(3.99, index=pd.date_range('2026-01-25', '2026-02-07', freq='D'))
        support = NS['event_daily_support'](daily, ['2026-01-25', '2026-02-01'], ['2026-01-31', '2026-02-07'],
                                            [4.0, 4.0], [False, True])
        self.assertEqual(int(support['censored'].sum()), 7)
        self.assertEqual(list(support['censored'][:7]), [False] * 7)


class Engine:
    def __init__(self, observations, declared=None):
        self.censored_observations = {('a', 'P'): observations}
        self.declared_legacy_interval_s = declared
        self._states_timeline = {}
        self.log_messages = []

    def _censored_timeline_rows(self, vm_name):
        return NS['_censored_timeline_rows'](self, vm_name)

    def _censored_fit_withheld(self, *args):
        return NS['_censored_fit_withheld'](self, *args)


@unittest.skipUnless(NS and sm is not None, 'scipy or statsmodels unavailable')
class CensoredModel(unittest.TestCase):

    def test_tobit_with_one_limit_per_observation(self):
        y = np.array([2.0, 2.3, 2.6, 3.98, 2.9, 3.97])
        X = sm.add_constant(np.arange(len(y)))
        scalar = NS['TobitModel'](right_censoring_point=4.0).fit(y, X)
        vector = NS['TobitModel'](right_censoring_point=[4.0] * len(y)).fit(y, X)
        self.assertTrue(np.allclose(scalar.params, vector.params) and np.isclose(scalar.sigma, vector.sigma),
                        'equal limits give the scalar fit')
        given = NS['TobitModel'](right_censoring_point=[4.0] * len(y)).fit(y, X, censored_right=[False, False, False, False, False, False])
        self.assertFalse(np.isclose(given.sigma, scalar.sigma), 'the caller classification overrides closeness to the limit')
        changed = NS['TobitModel'](right_censoring_point=[4, 4, 4, 4, 6, 6]).fit(y, X, censored_right=[0, 0, 0, 1, 0, 0])
        self.assertEqual(changed.right_censoring_point, 6.0, 'the display cap takes the newest limit')
        result = changed.predict_with_intervals(sm.add_constant([len(y)]), n_obs=len(y))
        self.assertIn('upper_bound_fitted', result)

    def series(self, dates):
        return pd.Series([1.0] * len(dates), index=pd.to_datetime(dates), name=('a', 'P'))

    def test_withheld_names_the_reason_and_the_estimate(self):
        engine = Engine([obs(DATES[0], 3.98, clipped=True), obs(DATES[1], 3.99, clipped=True), obs(DATES[2], 2.0)])
        result = NS['_censored_projection_model'](engine, self.series(DATES[:3]), {}, {'unclippedPeakEstimate': 4.7})
        self.assertIsNone(result['forecast'])
        withheld = result['censoredWithheld']
        self.assertEqual(withheld['reason'], '1 occurrence(s) below their own limit (at least 2 needed)')
        self.assertEqual(withheld['heuristicEstimate'], 4.7)
        self.assertIn('not a fitted result', withheld['heuristicSource'])
        line = next(l for l in engine.log_messages if 'CENSORED FIT WITHHELD' in l)
        self.assertIn(', ceilings=record:3, classes=censored at the ceiling:2|observed:1, notes=none, pools=censored at the ceiling / pool not stated:2|'
                      'observed / pool not stated:1. Using the ordinary forecast', line)

    def test_a_fit_and_no_breakout(self):
        week = lambda end: (pd.Timestamp(end) - pd.Timedelta(days=6)).strftime('%Y-%m-%d')
        rows = [obs(DATES[0], 2.0, start=week(DATES[0])), obs(DATES[1], 2.4, start=week(DATES[1])),
                obs(DATES[2], 3.98, clipped=True, start=week(DATES[2])), obs(DATES[3], 2.9, start=week(DATES[3])),
                obs(DATES[4], 3.99, clipped=True, start=week(DATES[4]))]
        days = pd.date_range('2026-03-01', '2026-07-31', freq='D')
        daily = pd.Series(np.where(np.arange(len(days)) % 3 == 0, 3.99, 2.0), index=days)
        without = NS['_censored_projection_model'](Engine(rows), self.series(DATES), {}, {}, daily_peak_series=None)
        engine = Engine(rows)
        withdaily = NS['_censored_projection_model'](engine, self.series(DATES), {}, {}, daily_peak_series=daily)
        self.assertIsNotNone(without['forecast'])
        self.assertEqual((without['forecast'], without['pi_lower'], without['pi_upper']),
                         (withdaily['forecast'], withdaily['pi_lower'], withdaily['pi_upper']),
                         'the daily series changes neither the forecast nor its interval (FCT-4)')
        meta = withdaily['meta']
        self.assertEqual(meta['censoredInputs']['censored'], 2)
        self.assertEqual(meta['censoredInputs']['belowLimit'], 3)
        self.assertEqual(meta['censoredInputs']['ceilingSources'], {'record': 5})
        self.assertTrue(any('TOBIT DIAGNOSTIC: ' in l and ' ceilings=record:5 ' in l for l in engine.log_messages))
        self.assertEqual(meta['saturationEvidence']['days'], 35, 'evidence over the five week-long windows only, with its denominator')
        self.assertIn('own clipping flag', meta['censoringMechanism'])
        self.assertFalse(any('BREAKOUT' in line for line in engine.log_messages))

    def test_the_fit_censors_an_inferred_occurrence_at_its_own_maximum(self):
        # Two occurrences held at 4 VPs: one reached the ceiling (censored there), one stayed at 96% for 20 minutes
        # (censored at 3.84, inferred). The forecast is a censored fit, its log and metadata state the classes.
        week = lambda end: (pd.Timestamp(end) - pd.Timedelta(days=6)).strftime('%Y-%m-%d')
        rows = [obs(DATES[0], 2.0, start=week(DATES[0])), obs(DATES[1], 2.4, start=week(DATES[1])),
                near(DATES[2], 3.84, ev=evidence(), start=week(DATES[2])), obs(DATES[3], 2.9, start=week(DATES[3])),
                near(DATES[4], 3.99, start=week(DATES[4]))]
        engine = Engine(rows)
        result = NS['_censored_projection_model'](engine, self.series(DATES), {}, {})
        self.assertIsNotNone(result['forecast'])
        inputs = result['meta']['censoredInputs']
        self.assertEqual(inputs['classes'], {'observed': 3, 'censored at the observed maximum (inferred)': 1, 'censored at the ceiling': 1})
        self.assertEqual((inputs['censored'], inputs['belowLimit']), (2, 3))
        self.assertIn('inferred censoring', result['meta']['censoringMechanism'])
        line = next(l for l in engine.log_messages if 'TOBIT DIAGNOSTIC: ' in l)
        self.assertIn(' classes=censored at the ceiling:1|censored at the observed maximum (inferred):1|observed:3 notes=none ', line)
        # Censoring at the observed maximum claims less than censoring at the ceiling: the fit's forecast is lower.
        at_ceiling = [dict(r) for r in rows]
        at_ceiling[2]['response'] = 3.98
        ceiling_fit = NS['_censored_projection_model'](Engine(at_ceiling), self.series(DATES), {}, {})
        self.assertLess(result['forecast'], ceiling_fit['forecast'])

    def test_the_daily_diagnostics_take_per_day_limits(self):
        week = lambda end: (pd.Timestamp(end) - pd.Timedelta(days=6)).strftime('%Y-%m-%d')
        rows = [obs(DATES[0], 2.0, start=week(DATES[0])), obs(DATES[1], 2.4, start=week(DATES[1])),
                obs(DATES[2], 3.98, clipped=True, start=week(DATES[2])), obs(DATES[3], 2.9, ceiling=6.0, start=week(DATES[3])),
                obs(DATES[4], 5.97, clipped=True, ceiling=6.0, start=week(DATES[4]))]
        days = pd.date_range('2026-03-01', '2026-07-31', freq='D')
        rng = np.random.default_rng(7)
        daily = pd.Series(2.0 + rng.random(len(days)), index=days)
        engine = Engine(rows)
        result = NS['_censored_projection_model'](engine, self.series(DATES), {}, {}, daily_peak_series=daily)
        diag = result['meta']['censored_model_diagnostics']
        self.assertEqual(diag['support_days'], 35)
        self.assertIsNone(diag['capacity_limit'], 'the limit changed: no single limit is reported')
        self.assertTrue(diag['diagnostic_ran'], 'per-day limits: the diagnostics run where the limit changed')

    def test_the_caller_falls_back_to_the_ordinary_forecast(self):
        with open(FORECAST, encoding='utf-8') as fh:
            source = fh.read()
        self.assertIn("if not final_forecast or final_forecast.get('forecast') is None:", source)
        self.assertIn("final_forecast['censoredWithheld'] = censored_withheld", source)


if __name__ == '__main__':
    unittest.main()
