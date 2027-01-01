#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/forecast_identity_test.py
# PURPOSE  : nfit-forecast's event identity, backfill origin and clipping-flag time check (forecast contract FCT-7):
#            - event values are kept per event: two events ending on one date with different values remain distinct;
#              one event with two different values for one end date is withheld (occurrences indistinguishable);
#            - a backfill task's origin is the data end all its models state; different data ends withhold the task;
#              reversing the models' order changes nothing;
#            - the clipping flag of a backfill comes from the source event's newest occurrence ended by the origin;
#              a later flag, or another event's, cannot apply;
#            - the ensemble's clipping penalty applies only where the flag describes the series' last value.
#            Functions are extracted from nfit-forecast with ast (pandas and numpy only).
# USAGE    : python3 test/forecast_identity_test.py   (NFIT_FORECAST=<path> to test another copy)
# ==============================================================================
import ast
import contextlib
import io
import json
import os
import tempfile
import unittest
from collections import OrderedDict, defaultdict
from datetime import datetime

from forecast_clipping import clipping_parts                                             # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
FORECAST = os.environ.get('NFIT_FORECAST') or os.path.abspath(os.path.join(HERE, '..', '..', 'nfit-forecast', 'nfit-forecast'))

try:
    import numpy as np
    import pandas as pd
except ImportError:
    pd = None


def load():
    if pd is None or not os.path.exists(FORECAST):
        return None
    with open(FORECAST, encoding='utf-8') as fh:
        tree = ast.parse(fh.read())
    names = {'_iso_day', '_zone2_number', 'zone1_observations_usable', 'zone1_observed_results', 'occurrence_record',
             'occurrence_window_partial', 'history_date_basis_census', 'history_date_basis_summary', 'event_peak_tables', 'backfill_origin', 'clipping_as_of', 'clipping_flag_applies'}
    nodes = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in names]
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            nodes += [n for n in node.body if isinstance(n, ast.FunctionDef) and n.name == 'load_full_history_as_dataframe']
    ns = {'ZONE1_EVENT_CALENDAR': {}, 'pd': pd, 'np': np, 'defaultdict': defaultdict, 'datetime': datetime, 'os': os, 'json': json,
          'glob': __import__('glob'), 'sys': __import__('sys'), 'ZONE1_NOT_READ': {}, 'ZONE2_MIN_SEMANTICS_VERSION': 2}
    exec(compile(ast.Module(body=clipping_parts(tree, ns) + nodes, type_ignores=[]), FORECAST, 'exec'), ns)
    return ns if 'backfill_origin' in ns else None


NS = load()


def record(event, date, vm, value, profile='P'):
    return {'date': pd.Timestamp(date), 'vm': vm, 'profile': profile, 'value': value, 'event': event}


def snapshot(end, peaks, clipping=None):
    return {'generatedOn': '2026-10-01T01:00:00', 'periodEndDate': end,
            'results': {'PeakValue': peaks, 'ClippingInfo': clipping or {}}}


@unittest.skipUnless(NS, 'nfit-forecast, pandas or numpy unavailable')
class EventIdentity(unittest.TestCase):

    def test_two_events_on_one_date_remain_distinct(self):
        tables, ambiguous = NS['event_peak_tables']([record('month_end', '2026-03-31', 'a', 2.0),
                                                    record('quarter_end', '2026-03-31', 'a', 3.5)])
        self.assertEqual(float(tables['month_end'][('a', 'P')].iloc[0]), 2.0)
        self.assertEqual(float(tables['quarter_end'][('a', 'P')].iloc[0]), 3.5)
        self.assertEqual(ambiguous, {'month_end': 0, 'quarter_end': 0})

    def test_indistinguishable_occurrences_are_withheld(self):
        tables, ambiguous = NS['event_peak_tables']([record('ev', '2026-03-31', 'a', 2.0), record('ev', '2026-03-31', 'a', 2.6),
                                                    record('ev', '2026-03-31', 'b', 1.0), record('ev', '2026-03-31', 'b', 1.0)])
        self.assertTrue(np.isnan(tables['ev'][('a', 'P')].iloc[0]))
        self.assertEqual(float(tables['ev'][('b', 'P')].iloc[0]), 1.0, 'the same value twice is one occurrence')
        self.assertEqual(ambiguous['ev'], 1)

    def test_the_full_history_loader_keeps_events_apart(self):
        class Reader:
            used_corrected_data_flags, event_config, log_messages = {}, {}, []
            _resolved_layer_b_source = None

            def _resolve_exclusion_dates(self, *args):
                return []

        with tempfile.TemporaryDirectory() as folder:
            with open(os.path.join(folder, 'nfit.hist.2026-03.json'), 'w') as fh:
                json.dump({'2026-03': {'SeasonalEventSnapshots': {
                    'month_end': snapshot('2026-03-31', {'a': {'P': 2.0}}),
                    'quarter_end': snapshot('2026-03-31', {'a': {'P': 3.5}})}}}, fh)
            reader = Reader()
            reader._get_history_dir = lambda: folder
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                pooled = NS['load_full_history_as_dataframe'](reader)[0]
        self.assertEqual(float(pooled[('a', 'P')].iloc[0]), 3.5, 'the pooled table is unchanged')
        self.assertEqual(float(reader.event_peak_tables['month_end'][('a', 'P')].iloc[0]), 2.0)


@unittest.skipUnless(NS, 'nfit-forecast, pandas or numpy unavailable')
class BackfillOrigin(unittest.TestCase):

    @staticmethod
    def models(*ends, horizon=30):
        return OrderedDict((f'm{i}', {'_meta': {'AnalysisContext': {'l1_cache_end': end, 'adaptive_horizon_days': horizon}}})
                           for i, end in enumerate(ends))

    def test_all_models_state_one_data_end(self):
        got = NS['backfill_origin'](self.models('2026-09-30T23:59:00', '2026-09-30'), '2026-10-31')
        self.assertEqual((got['origin'], got['horizonDays'], got['reason']), ('2026-09-30', 30, None))

    def test_different_data_ends_withhold_the_task_in_any_order(self):
        forward = NS['backfill_origin'](self.models('2026-09-30', '2026-10-15'), '2026-10-31')
        backward = NS['backfill_origin'](OrderedDict(reversed(list(self.models('2026-09-30', '2026-10-15').items()))), '2026-10-31')
        self.assertIsNone(forward['origin'])
        self.assertEqual(forward, backward, 'reversing the order of the models changes nothing')

    def test_no_stated_data_end(self):
        got = NS['backfill_origin']({'_meta': {}, 'm': {'_meta': {}}}, pd.Timestamp('2026-10-31'))
        self.assertEqual((got['origin'], got['source']), ('2026-10-31', 'task window end (no data end stated)'))
        mixed = NS['backfill_origin']({'a': {'_meta': {'AnalysisContext': {'adaptive_horizon_days': 30}}},
                                       'b': {'_meta': {'AnalysisContext': {'adaptive_horizon_days': 60}}}}, '2026-10-31')
        self.assertIsNone(mixed['horizonDays'], 'a horizon only where the models agree')


@unittest.skipUnless(NS, 'nfit-forecast, pandas or numpy unavailable')
class ClippingFlag(unittest.TestCase):

    HISTORY = {
        '2026-08': {'SeasonalEventSnapshots': {'ev': snapshot('2026-08-31', {}, {'a': {'P': {'isClipped': 0}}})}},
        '2026-09': {'SeasonalEventSnapshots': {'ev': snapshot('2026-09-30', {}, {'a': {'P': {'isClipped': 1}}}),
                                               'other': snapshot('2026-09-30', {}, {'b': {'P': {'isClipped': 1}}})}},
        '2026-10': {'SeasonalEventSnapshots': {'ev': snapshot('2026-10-31', {}, {'a': {'P': {'isClipped': 1}}})}},
    }

    def test_the_flag_as_known_at_the_origin(self):
        early = NS['clipping_as_of'](self.HISTORY, 'ev', '2026-09-15')
        self.assertEqual(early['a']['P'], {'isClipped': 0, 'clippingWindowEnd': '2026-08-31'}, 'a later flag cannot apply')
        at = NS['clipping_as_of'](self.HISTORY, 'ev', pd.Timestamp('2026-09-30'))
        self.assertEqual(at['a']['P']['clippingWindowEnd'], '2026-09-30')
        self.assertNotIn('b', at, "another event's flag is not used")
        self.assertEqual(NS['clipping_as_of'](self.HISTORY, 'ev', '2026-07-31'), {})

    def test_the_flag_must_describe_the_last_value(self):
        applies = NS['clipping_flag_applies']
        monthly = pd.Series([1.0, 2.0], index=pd.to_datetime(['2026-08-31', '2026-09-30']))
        weekly = pd.Series([1.0, 2.0], index=pd.to_datetime(['2026-09-20', '2026-09-27']))
        self.assertTrue(applies({'isClipped': 1, 'clippingWindowEnd': '2026-09-30'}, monthly))
        self.assertTrue(applies({'isClipped': 'true', 'clippingWindowEnd': '2026-09-30'}, monthly))
        self.assertFalse(applies({'isClipped': 1, 'clippingWindowEnd': '2026-10-31'}, monthly), 'a later flag')
        self.assertFalse(applies({'isClipped': 1, 'clippingWindowEnd': '2026-09-30'}, weekly), 'a weekly series')
        self.assertFalse(applies({'isClipped': 1}, monthly), 'a flag without its window')
        self.assertFalse(applies({'isClipped': 0, 'clippingWindowEnd': '2026-09-30'}, monthly))

    def test_the_ensemble_and_backfill_use_the_rules(self):
        with open(FORECAST, encoding='utf-8') as fh:
            source = fh.read()
        self.assertIn('is_currently_clipped = clipping_flag_applies(clipping_info_for_series, time_series)', source)
        self.assertIn('_bf_clipping = clipping_as_of(raw_history, _bf_source_event, cutoff_date)', source)
        self.assertIn("_origin = backfill_origin(model_forecasts, task['window_end'])", source)
        self.assertNotIn('_first_model_key', source)


if __name__ == '__main__':
    unittest.main()
