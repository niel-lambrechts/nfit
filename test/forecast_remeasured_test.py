#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/forecast_remeasured_test.py
# PURPOSE  : What nfit-forecast makes of a history in which nfit-profile measured
#            months again (--remeasure-history, 29 December 2026):
#              1. an LPAR withheld in an occurrence has no result in it, the others
#                 keep theirs, the run's note says so, and the snapshot stays;
#              2. forecasts that were set aside (Superseded) are missing, not fresh:
#                 the month is made again;
#              3. where nfit-profile has yet to make them, what the month
#                 contributed to the scores is taken out.
#            The functions are extracted with ast and run in isolation.
# USAGE    : python3 test/forecast_remeasured_test.py
#            (NFIT_FORECAST=<path> to test another copy)
# ==============================================================================
import ast
import contextlib
import copy
import io
import os
import sys
import unittest

from forecast_clipping import clipping_parts                                             # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
FORECAST = os.environ.get('NFIT_FORECAST') or os.path.abspath(os.path.join(HERE, '..', '..', 'nfit-forecast', 'nfit-forecast'))


def load():
    if not os.path.exists(FORECAST):
        return None
    with open(FORECAST, encoding='utf-8') as fh:
        text = fh.read()
    if 'observationsWithheld' not in text:
        return None                                                     # a release from before the option
    names = {'_zone2_number', '_iso_day', 'zone1_dates_agree', 'zone1_observations_usable', 'zone1_observed_results'}
    methods = {'process_backfill_queue', '_check_backfill_staleness', '_check_zone2_staleness'}
    tree = ast.parse(text)
    nodes = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in names]
    for n in tree.body:
        if isinstance(n, ast.ClassDef) and n.name == 'NFitForecast':
            nodes += [m for m in n.body if isinstance(m, ast.FunctionDef) and m.name in methods]
    ns = {'ZONE1_EVENT_CALENDAR': {}, 'ZONE1_NOT_READ': {}, 'ZONE1_OTHER_DATES': 'other dates', 'ZONE2_MIN_SEMANTICS_VERSION': 2, 'sys': sys}
    exec(compile(ast.Module(body=clipping_parts(tree, ns) + nodes, type_ignores=[]), FORECAST, 'exec'), ns)
    return ns


NS = load()
SNAPSHOT = {'eventName': 'sale', 'periodEndDate': '2026-02-27', 'generatedOn': 'then', 'results': {
    'HistoricPeak': {'a': {'G': 3}, 'b': {'G': 1}}, 'ClippingInfo': {'a': {}, 'b': {}}, 'PeakResidual': {},
    'OccurrencePeaks': [{'vm': 'a', 'raw_peak_value': 3}, {'vm': 'b', 'raw_peak_value': 1}]}}


@unittest.skipUnless(NS, 'nfit-forecast with this change unavailable')
class RemeasuredHistoryTests(unittest.TestCase):

    def setUp(self):
        NS['ZONE1_NOT_READ'].clear()

    def test_a_withheld_lpar_has_no_result(self):
        read = NS['zone1_observed_results']
        self.assertIs(read(SNAPSHOT), SNAPSHOT['results'])
        snapshot = dict(copy.deepcopy(SNAPSHOT), observationsWithheld={'a': {'reason': 'not staged'}})
        before = copy.deepcopy(snapshot)
        self.assertEqual(read(snapshot), {'HistoricPeak': {'b': {'G': 1}}, 'ClippingInfo': {'b': {}}, 'PeakResidual': {}, 'OccurrencePeaks': [{'vm': 'b', 'raw_peak_value': 1}]})
        self.assertEqual(snapshot, before)
        self.assertEqual(NS['ZONE1_NOT_READ'], {('sale', '2026-02-27'): 'measured from readings that were corrected since, for 1 LPAR(s): a; --remeasure-history with its days staged'})

    def test_forecasts_set_aside_are_to_be_made_again(self):
        history = {'2026-02': {'SeasonalEventSnapshots': {
            'chosen': {'results': {}, 'Superseded': [{'AdaptiveForecast': {'_meta': {'model_version': 99}}}]},
            'sale': dict(SNAPSHOT, Superseded=[{'ModelForecasts': {'multiplicative_seasonal': {}}}])}}}
        self.assertEqual(NS['_check_backfill_staleness'](None, '2026-02', 'chosen', {'model': 'adaptive_peak'}, history), (True, 'Missing (New event or never backfilled)'))
        self.assertEqual(NS['_check_zone2_staleness'](None, '2026-02', 'sale', {}, history), (True, 'ModelForecasts block absent (run nfit-profile --seasonal)'))

    def test_their_scores_are_taken_out(self):
        pruned = []

        class Ledger:
            def __init__(self, folder):
                pass

            def prune_month_contributions(self, month, event):
                pruned.append((month, event))

            def persist(self):
                pruned.append('written')

        class Run:
            log_messages = []

            def _get_history_dir(self):
                return ''
        NS['ScoreLedger'] = Ledger
        history = {'2026-02': {'SeasonalEventSnapshots': {'sale': {'Superseded': [{}]}, 'trend': {'results': {}}}}}
        queue = [{'month': '2026-02', 'event': event, 'mode': 'zone2_reprocess_required'} for event in ('sale', 'trend', 'gone')]
        with contextlib.redirect_stdout(io.StringIO()) as said:
            NS['process_backfill_queue'](Run(), queue, None, None, None, None, history)
        self.assertEqual(pruned, [('2026-02', 'sale'), 'written'])
        self.assertEqual(said.getvalue().count('[ACTION REQUIRED]'), 3)


if __name__ == '__main__':
    unittest.main(verbosity=2)
