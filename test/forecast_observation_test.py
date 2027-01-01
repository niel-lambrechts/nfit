#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/forecast_observation_test.py
# PURPOSE  : nfit-forecast's readers of stored event occurrences (forecast contract step 2; D-041, D-042, FCT-2):
#            - the response a censored fit may use: the raw maximum of a completely measured occurrence (the raw
#              sibling of a latent estimate), never an estimate, never the profile percentile the writer stores in
#              the raw field without a daily peak series (schema v2 names it; earlier records show it as no peak
#              days), never a window measured in part;
#            - a window measured in part is withheld by every whole-window reader: the scoring target, both branches
#              of the occurrence lookup, the live series and the full-history table;
#            - the live loader keeps, per observation, what the censored path may use: the response or the reason,
#              the ceiling and its source, coverage and sampling interval.
#            The functions are extracted from nfit-forecast with ast and run in isolation (pandas and numpy only).
# USAGE    : python3 test/forecast_observation_test.py   (NFIT_FORECAST=<path> to test another copy)
# ==============================================================================
import ast
import contextlib
import io
import json
import os
import tempfile
import unittest
from collections import defaultdict
from datetime import datetime

from forecast_clipping import clipping_parts                                             # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
FORECAST = os.environ.get('NFIT_FORECAST') or os.path.abspath(os.path.join(HERE, '..', '..', 'nfit-forecast', 'nfit-forecast'))

try:
    import numpy as np
    import pandas as pd
except ImportError:          # the readers need pandas and numpy; nothing else
    pd = None


def load():
    if pd is None or not os.path.exists(FORECAST):
        return None
    with open(FORECAST, encoding='utf-8') as fh:
        tree = ast.parse(fh.read())
    names = {'_zone2_number', 'zone1_observations_usable', 'zone1_observed_results', '_iso_day', 'occurrence_window',
             'occurrence_complete_by', 'event_profile_target', 'occurrence_record', 'occurrence_window_partial', 'history_date_basis_census', 'history_date_basis_summary', 'censored_response',
             'event_peak_tables'}
    methods = {'_build_occurrence_peak_lookup', '_load_historical_snapshots_from_memory', 'load_full_history_as_dataframe'}
    nodes = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in names]
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            nodes += [n for n in node.body if isinstance(n, ast.FunctionDef) and n.name in methods]
    ns = {'ZONE1_EVENT_CALENDAR': {}, 'pd': pd, 'np': np, 'defaultdict': defaultdict, 'datetime': datetime, 'os': os, 'json': json, 'glob': __import__('glob'),
          'sys': __import__('sys'), 'ZONE1_NOT_READ': {}, 'ZONE2_MIN_SEMANTICS_VERSION': 2, 'OUTPUT_PROFILE_DEMAND': 'profile-requirement'}
    exec(compile(ast.Module(body=clipping_parts(tree, ns) + nodes, type_ignores=[]), FORECAST, 'exec'), ns)
    return ns if 'censored_response' in ns else None


NS = load()


class Reader:
    """The instance state the extracted methods read."""
    def __init__(self, history_dir=None):
        self.used_corrected_data_flags = {}
        self.event_config = {}
        self.log_messages = []
        self._history_dir = history_dir

    def _resolve_exclusion_dates(self, *args):
        return []

    def _get_history_dir(self):
        return self._history_dir


def occurrence(vm, raw, **extra):
    return {'vm': vm, 'profile': 'P', 'occurrence_start': '2026-09-24', 'occurrence_end': '2026-09-30', 'raw_peak_value': raw, **extra}


def snapshot(*entries, peaks=None, clipping=None):
    return {'generatedOn': '2026-10-01T01:00:00', 'periodEndDate': '2026-09-30', 'results': {
        'PeakValue': peaks or {e['vm']: {'P': 2.0} for e in entries},
        'ClippingInfo': clipping or {},
        'OccurrencePeaks': list(entries)}}


V2 = {'raw_peak_source': 'daily peak series (maximum of interval averages)', 'window_coverage': 'complete', 'sample_days_in_window': 7}


@unittest.skipUnless(NS, 'nfit-forecast, pandas or numpy unavailable')
class ForecastObservationTests(unittest.TestCase):

    def test_the_censored_response(self):
        respond = NS['censored_response']
        self.assertEqual(respond(occurrence('a', 3.5, latent_peak_value=4.2, **V2)), (3.5, None), 'the raw sibling, not the latent estimate')
        self.assertEqual(respond(occurrence('a', 3.5, **{**V2, 'window_coverage': 'partial'})), (None, 'window measured in part'))
        self.assertEqual(respond(occurrence('a', 2.0, **{**V2, 'raw_peak_source': 'profile percentile (no daily peak series)'})),
                         (None, 'profile percentile in the raw field'))
        self.assertEqual(respond(occurrence('a', 2.0, sample_days_in_window=0)), (None, 'profile percentile in the raw field'),
                         'a record before schema v2 without peak days: the profile percentile')
        self.assertEqual(respond(occurrence('a', 3.1, sample_days_in_window=7)), (3.1, None), 'one with peak days: a raw maximum')
        self.assertEqual(respond(None), (None, 'no occurrence record (profile value only)'))
        self.assertEqual(respond(occurrence('a', 'x', **V2)), (None, 'no raw peak'))

    def test_the_scoring_target_withholds_a_partial_window(self):
        target = NS['event_profile_target']
        snap = snapshot(occurrence('a', 3.0, **{**V2, 'window_coverage': 'partial'}), occurrence('b', 3.0, **V2))
        self.assertIsNone(target(snap, 'a', 'P'))
        self.assertEqual(target(snap, 'b', 'P')['target'], 2.0)

    def test_the_occurrence_lookup_withholds_a_partial_window(self):
        history = {'2026-09': {'SeasonalEventSnapshots': {'ev': snapshot(occurrence('a', 3.0, **{**V2, 'window_coverage': 'partial'}),
                                                                        occurrence('b', 3.0, **V2))}}}
        for quantity in ('peak', 'profile'):
            found = NS['_build_occurrence_peak_lookup'](Reader(), 'ev', history, quantity=quantity)
            self.assertEqual(sorted(found), [('b', 'P')], quantity)

    def test_the_live_loader(self):
        history = {'2026-09': {'SeasonalEventSnapshots': {'ev': snapshot(
            occurrence('a', 3.0, latent_peak_value=3.6, **{**V2, 'window_coverage': 'partial', 'ceiling': 4, 'ceiling_source': 'configuration state of the measured segment'}),
            occurrence('b', 3.0, latent_peak_value=3.6, sample_days_in_window=7),
            clipping={'b': {'P': {'capacityLimit': 4, 'isClipped': 1, 'clippingConfidence': 0.9}}})}}}
        reader = Reader()
        with contextlib.redirect_stdout(io.StringIO()) as out:
            frame = NS['_load_historical_snapshots_from_memory'](reader, {}, 'ev', None, None, history)[0]
        self.assertEqual(list(frame.columns), [('b', 'P')], 'the partial window is not in the live series')
        self.assertEqual(float(frame[('b', 'P')].iloc[0]), 3.6, 'the live series is otherwise unchanged (latent preferred)')
        self.assertEqual(reader.partial_windows_withheld, 1)
        self.assertIn("1 LPAR-profile occurrence(s) of 'ev' left out", out.getvalue())
        a, = reader.censored_observations[('a', 'P')]
        self.assertEqual((a['response'], a['reason'], a['ceiling'], a['ceiling_source']),
                         (None, 'window measured in part', 4, 'configuration state of the measured segment'))
        b, = reader.censored_observations[('b', 'P')]
        self.assertEqual((b['response'], b['reason'], b['ceiling'], b['ceiling_source']),
                         (3.0, None, 4, 'limit stored with the occurrence (newest state of its window)'),
                         'an older record: its raw sibling, and the limit stored with it, named as such')
        self.assertFalse(b['cadence_stated'], 'a snapshot without Derivation was written before v10 (D-048)')
        stated = snapshot(occurrence('c', 3.0, history_schema_version='v2', sampling_interval_s=60, **V2))
        stated['Derivation'] = {'smoothingTimeBasis': 'elapsed-time', 'rawPeak': 'maximum of interval averages'}
        reader = Reader()
        with contextlib.redirect_stdout(io.StringIO()):
            NS['_load_historical_snapshots_from_memory'](reader, {}, 'ev', None, None, {'2026-09': {'SeasonalEventSnapshots': {'ev': stated}}})
        c, = reader.censored_observations[('c', 'P')]
        self.assertEqual((c['cadence_stated'], c['sampling_interval_s']), (True, 60), 'a v10 snapshot states its interval')

    def test_the_full_history_table_withholds_a_partial_window(self):
        with tempfile.TemporaryDirectory() as folder:
            with open(os.path.join(folder, 'nfit.hist.2026-09.json'), 'w') as fh:
                json.dump({'2026-09': {'SeasonalEventSnapshots': {'ev': snapshot(
                    occurrence('a', 3.0, **{**V2, 'window_coverage': 'partial'}), occurrence('b', 3.0, **V2))}}}, fh)
            reader = Reader(folder)
            reader._resolved_layer_b_source = None
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                peaks = NS['load_full_history_as_dataframe'](reader)[0]
        self.assertEqual(list(peaks.columns), [('b', 'P')])


if __name__ == '__main__':
    unittest.main()
