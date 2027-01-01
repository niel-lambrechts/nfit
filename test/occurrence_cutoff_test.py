#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/occurrence_cutoff_test.py
# PURPOSE  : FCT-1 (forecast code trace, 30 November 2026): at a historical forecast
#            origin, nfit-forecast's _build_occurrence_peak_lookup admits an
#            occurrence only once it has ended (its end day on or before the
#            origin's last day), in both its branches: the occurrence peak and the
#            profile value (whose window is the snapshot's). Cases: complete, ended
#            on the origin day, spanning the origin, entirely future, missing and
#            invalid end, a snapshot holding several occurrences, and later records
#            that must not change what an earlier origin knew. The functions are
#            extracted from nfit-forecast with ast and run in isolation (pandas
#            only).
# USAGE    : python3 test/occurrence_cutoff_test.py   (NFIT_FORECAST=<path> to test another copy)
# ==============================================================================
import ast
import os
import unittest
from collections import defaultdict

from forecast_clipping import clipping_parts                                             # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
FORECAST = os.environ.get('NFIT_FORECAST') or os.path.abspath(os.path.join(HERE, '..', '..', 'nfit-forecast', 'nfit-forecast'))

try:
    import pandas as pd
except ImportError:          # the lookup needs pandas; nothing else
    pd = None


def load():
    """The lookup and the module functions it calls, run in isolation (None when unavailable)."""
    if pd is None or not os.path.exists(FORECAST):
        return None
    with open(FORECAST, encoding='utf-8') as fh:
        tree = ast.parse(fh.read())
    names = {'_zone2_number', 'zone1_observations_usable', 'zone1_observed_results', '_iso_day', 'occurrence_window',
             'occurrence_complete_by', 'event_profile_target', 'occurrence_record', 'occurrence_window_partial'}
    nodes = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in names]
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            nodes += [n for n in node.body if isinstance(n, ast.FunctionDef) and n.name == '_build_occurrence_peak_lookup']
    ns = {'ZONE1_EVENT_CALENDAR': {}, 'pd': pd, 'defaultdict': defaultdict, 'ZONE1_NOT_READ': {}, 'ZONE2_MIN_SEMANTICS_VERSION': 2,
          'OUTPUT_PROFILE_DEMAND': 'profile-requirement'}
    exec(compile(ast.Module(body=clipping_parts(tree, ns) + nodes, type_ignores=[]), FORECAST, 'exec'), ns)
    return ns if '_build_occurrence_peak_lookup' in ns else None


NS = load()


def snapshot(end, occurrences):
    return {'generatedOn': end + 'T01:00:00', 'periodEndDate': end, 'results': {
        'HistoricPeak': {'vm': {'P': 2.0}},
        'OccurrencePeaks': [{'vm': 'vm', 'profile': 'P', 'occurrence_start': s, 'raw_peak_value': v,
                             **({'occurrence_end': e} if e is not None else {})} for s, e, v in occurrences]}}


@unittest.skipUnless(NS, 'nfit-forecast or pandas unavailable')
class OccurrenceCutoffTests(unittest.TestCase):

    def lookup(self, history, origin, quantity='peak'):
        result = NS['_build_occurrence_peak_lookup'](None, 'ev', history, cutoff_date=pd.Timestamp(origin), quantity=quantity)
        return [entry['occurrence_start'] for entry in result.get(('vm', 'P'), [])]

    def test_complete_by_the_origin_day(self):
        complete = NS['occurrence_complete_by']
        self.assertTrue(complete('2026-10-07', pd.Timestamp('2026-10-07 23:59:59')))
        self.assertTrue(complete('2026-10-07', pd.Timestamp('2026-10-07')), 'ended on the origin day: known (inclusive)')
        self.assertFalse(complete('2026-10-07', pd.Timestamp('2026-10-06')), 'not yet ended')
        self.assertFalse(complete(None, pd.Timestamp('2026-10-31')), 'no end: not shown to be complete')
        self.assertFalse(complete('2026-13-45', pd.Timestamp('2026-10-31')), 'unreadable end: withheld')
        self.assertFalse(complete('garbage', pd.Timestamp('2026-10-31')))
        self.assertTrue(complete(None, None), 'no cutoff (the live path): everything is known')

    def test_peak_branch_admits_only_completed_occurrences(self):
        history = {'2026-09': {'SeasonalEventSnapshots': {'ev': snapshot('2026-09-30', [('2026-09-24', '2026-09-30', 3.0)])}},
                   '2026-10': {'SeasonalEventSnapshots': {'ev': snapshot('2026-10-07', [('2026-10-01', '2026-10-07', 4.0)])}}}
        self.assertEqual(self.lookup(history, '2026-10-03'), ['2026-09-24'], 'spanning the origin (1-7 October at 3 October): not admitted')
        self.assertEqual(self.lookup(history, '2026-10-07'), ['2026-09-24', '2026-10-01'], 'ended on the origin day: admitted')
        self.assertEqual(self.lookup(history, '2026-09-15'), [], 'entirely after the origin: not admitted')

    def test_profile_branch_uses_the_snapshot_window(self):
        # The ChatGPT reproduction: origin 3 October, occurrence 1-7 October, stored profile target. Not admitted now.
        history = {'2026-10': {'SeasonalEventSnapshots': {'ev': snapshot('2026-10-07', [('2026-10-01', '2026-10-07', 4.0)])}}}
        self.assertEqual(self.lookup(history, '2026-10-03', 'profile'), [])
        self.assertEqual(self.lookup(history, '2026-10-07', 'profile'), ['2026-10-01'])

    def test_missing_or_invalid_end_is_withheld(self):
        history = {'2026-09': {'SeasonalEventSnapshots': {'ev': snapshot('2026-09-30', [('2026-09-01', None, 3.0),
                                                                                         ('2026-09-08', 'not-a-day', 3.1),
                                                                                         ('2026-09-15', '2026-09-21', 3.2)])}}}
        self.assertEqual(self.lookup(history, '2026-10-31'), ['2026-09-15'])

    def test_a_snapshot_holding_several_occurrences(self):
        # A weekly event: the snapshot's profile value spans all its occurrences, so it is known only when the last ended.
        weekly = snapshot('2026-09-28', [('2026-09-01', '2026-09-07', 3.0), ('2026-09-22', '2026-09-28', 3.4)])
        history = {'2026-09': {'SeasonalEventSnapshots': {'ev': weekly}}}
        self.assertEqual(self.lookup(history, '2026-09-10'), ['2026-09-01'], 'peak branch: the first occurrence alone')
        self.assertEqual(self.lookup(history, '2026-09-10', 'profile'), [], 'profile branch: the snapshot is not yet complete')
        self.assertEqual(self.lookup(history, '2026-09-28', 'profile'), ['2026-09-01'])

    def test_later_records_do_not_change_an_earlier_origin(self):
        past = {'2026-09': {'SeasonalEventSnapshots': {'ev': snapshot('2026-09-30', [('2026-09-24', '2026-09-30', 3.0)])}}}
        later = dict(past)
        later['2026-10'] = {'SeasonalEventSnapshots': {'ev': snapshot('2026-10-07', [('2026-09-30', '2026-10-07', 9.9)])}}
        later['2026-11'] = {'SeasonalEventSnapshots': {'ev': snapshot('2026-11-07', [('2026-11-01', '2026-11-07', 8.8)])}}
        for quantity in ('peak', 'profile'):
            self.assertEqual(self.lookup(later, '2026-09-30', quantity), self.lookup(past, '2026-09-30', quantity), quantity)


if __name__ == '__main__':
    unittest.main()
