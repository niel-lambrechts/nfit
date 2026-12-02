#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/forecast_basis_csv_test.py
# PURPOSE  : nfit-forecast's CSV states the basis of the forecast it reports
#            (D-054). Where a selection replaces <profile>_Forecast,
#            <profile>_ForecastBasis comes from the same resolved selection:
#              - bootstrap: "Bootstrap median of N eligible forecasts", N the
#                candidates of that LPAR and profile;
#              - a named model: the model, as a tournament selection or an
#                unopposed one;
#              - nothing to choose from: "No eligible forecast".
#            The multiplier path's explanation stays with the multiplier result
#            (<profile>_MultiplierBasis). The median and the multiplier forecast
#            differ in the fixture, so a stale label would be seen; the forecast
#            values, the intervals and the multiplier columns are unchanged.
#            The report is written by the program's own _generate_csv_report.
# USAGE    : python3 test/forecast_basis_csv_test.py   (NFIT_FORECAST=<path> to test another copy)
# ==============================================================================
import csv
import glob
import importlib.machinery
import importlib.util
import io
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
FORECAST = os.environ.get('NFIT_FORECAST') or os.path.abspath(os.path.join(HERE, '..', '..', 'nfit-forecast', 'nfit-forecast'))

P = 'G3-95W15'
MULTIPLIER_TEXT = ('Baseline-plus-uplift: projected baseline x recency-weighted event multiplier. '
                   'Multiplier estimated from 3 occurrence(s).')


def load():
    """The whole program as a module, or None where it or its libraries are not here."""
    if not os.path.exists(FORECAST):
        return None
    try:
        loader = importlib.machinery.SourceFileLoader('nfit_forecast_basis_csv', FORECAST)
        spec = importlib.util.spec_from_loader(loader.name, loader)
        module = importlib.util.module_from_spec(spec)
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            loader.exec_module(module)
        return module
    except ImportError:
        return None


F = load()

# The pool of each LPAR for the occurrence ahead. lp_median is the worked case of gate 7: five near-identical
# adapted forecasts and the multiplier's; the median (8.649254) differs from this run's multiplier forecast (8.1372).
POOL = {'pool': {
    'lp_median': {P: {'arima_event': {'forecast': 8.649444764395298, 'pi_lower': 8.0999, 'pi_upper': 9.1989},
                      'event_multiplier': {'forecast': 8.26953121800451, 'pi_lower': 7.4523, 'pi_upper': 9.0868},
                      'holt_event': {'forecast': 8.651177857253332, 'pi_lower': 8.1016, 'pi_upper': 9.2008},
                      'huber_event': {'forecast': 8.649064168192306, 'pi_lower': 8.0996, 'pi_upper': 9.1985},
                      'poly_svr_event': {'forecast': 8.648363313437008, 'pi_lower': 8.0990, 'pi_upper': 9.1978},
                      'statespace_event': {'forecast': 8.651222873947027, 'pi_lower': 8.1016, 'pi_upper': 9.2008}}},
    'lp_tournament': {P: {'holt_event': {'forecast': 5.25, 'pi_lower': 4.75, 'pi_upper': 5.75},
                          'event_multiplier': {'forecast': 6.0, 'pi_lower': 5.0, 'pi_upper': 7.0},
                          'arima_event': {'forecast': 5.5}}},
    'lp_unopposed': {P: {'event_multiplier': {'forecast': 3.5, 'pi_lower': 3.0, 'pi_upper': 4.0},
                         'holt_event': {'forecast': 3.25}}},
    'lp_three': {P: {'a': 1.0, 'b': 3.0, 'c': 10.0}}}}
SELECTIONS = {'lp_median': ('bootstrap', 'ensemble_median'), 'lp_three': ('bootstrap', 'ensemble_median'),
              'lp_tournament': ('tournament', 'holt_event'), 'lp_unopposed': ('unopposed', 'event_multiplier'),
              'lp_none': ('bootstrap', 'ensemble_median')}
# This run's own multiplier result of each LPAR (what the multiplier columns report).
MULTIPLIER = {'lp_median': (8.1372, 7.3366, 8.9379), 'lp_tournament': (6.1, 5.1, 7.1), 'lp_unopposed': (3.4, 2.9, 3.9),
              'lp_three': (2.0, 1.5, 2.5), 'lp_none': (4.4, 4.0, 4.8)}


def select(vm, profile, names, penalty):
    mode, model = SELECTIONS[vm]
    return {'selection_mode': mode, 'chosen_model': model, 'confidence_score': 0, 'observations': 0, 'rationale': 'r'}


@unittest.skipUnless(F is not None, 'nfit-forecast or its libraries unavailable')
class ForecastBasisInTheCsv(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        resolved = F.resolve_pool_selections(POOL, select, pairs=[('lp_none', P)])
        cls.resolved = resolved
        program = object.__new__(F.NFitForecast)
        program.script_dir = cls.tmp.name
        program.args = SimpleNamespace(nmondir=os.path.join(cls.tmp.name, 'stage', 'sysA'), apply_seasonality='ev')
        program._resolved_selections = resolved
        program._scoring_target_stats = {}
        program._get_clip_obs_fraction = lambda vm, profile: (None, 'UNKNOWN')
        program._log_tournament_selection = lambda *a, **k: None
        forecasts = {}
        for vm, (forecast, low, high) in MULTIPLIER.items():
            # The run's own figures before the selection: the multiplier path's forecast and its explanation.
            forecasts[vm] = {P: {'forecast': forecast, 'pi_lower': low, 'pi_upper': high,
                                 'multiplier_forecast': forecast, 'multiplier_pi_lower': low, 'multiplier_pi_upper': high,
                                 'multiplier_estimate': 1.208, 'multiplier_n': 3, 'forecast_basis': MULTIPLIER_TEXT}}
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            program._generate_csv_report(forecasts, {}, {}, [P], {}, 0.95, score_ledger=object())
        made = glob.glob(os.path.join(cls.tmp.name, '*', 'nfit-forecast.*.ev.*.csv'))
        assert len(made) == 1, made
        with open(made[0], newline='') as fh:
            cls.rows = {r['VM']: r for r in csv.DictReader(fh)}

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def cell(self, vm, column):
        return self.rows[vm][f'{P}_{column}']

    def test_the_basis_is_that_of_the_selected_forecast(self):
        self.assertEqual(self.cell('lp_median', 'ForecastBasis'), 'Bootstrap median of 6 eligible forecasts')
        self.assertEqual(self.cell('lp_three', 'ForecastBasis'), 'Bootstrap median of 3 eligible forecasts')
        self.assertEqual(self.cell('lp_tournament', 'ForecastBasis'), 'Tournament selection: holt_event (3 eligible forecasts)')
        self.assertEqual(self.cell('lp_unopposed', 'ForecastBasis'),
                         'Unopposed selection: event_multiplier, the only qualified model (2 eligible forecasts)')
        self.assertEqual(self.cell('lp_none', 'ForecastBasis'), 'No eligible forecast')
        for vm in self.rows:
            self.assertNotIn('Baseline-plus-uplift', self.cell(vm, 'ForecastBasis'), f'{vm}: the multiplier text is not the selection basis')

    def test_the_multiplier_explanation_stays_with_the_multiplier_result(self):
        for vm, (forecast, low, high) in MULTIPLIER.items():
            self.assertEqual(self.cell(vm, 'MultiplierBasis'), MULTIPLIER_TEXT)
            self.assertEqual((self.cell(vm, 'MultiplierForecast'), self.cell(vm, 'Multiplier_PI_Lower'), self.cell(vm, 'Multiplier_PI_Upper')),
                             tuple('%.4f' % v for v in (forecast, low, high)))
        header = list(self.rows['lp_median'])
        self.assertLess(header.index(f'{P}_MultiplierN'), header.index(f'{P}_MultiplierBasis'))
        self.assertLess(header.index(f'{P}_MultiplierBasis'), header.index(f'{P}_ForecastBasis'))

    def test_forecasts_and_intervals_are_unchanged(self):
        # The median of the gate 7 pool, by hand: (8.649064168 + 8.649444764) / 2.
        self.assertEqual(self.cell('lp_median', 'Forecast'), '8.6493')
        self.assertNotEqual(self.cell('lp_median', 'Forecast'), self.cell('lp_median', 'MultiplierForecast'))
        for vm, by_profile in self.resolved.items():
            r = by_profile[P]['resolved']
            got = tuple(self.cell(vm, c) for c in ('Forecast', 'PI_Lower', 'PI_Upper', 'Model', 'Mode'))
            want = tuple('' if v is None else '%.4f' % v for v in (r['forecast'], r['pi_lower'], r['pi_upper'])) + (r['model'] or '', r['mode'])
            self.assertEqual(got, want, vm)
        self.assertEqual((self.cell('lp_tournament', 'PI_Lower'), self.cell('lp_tournament', 'PI_Upper')), ('4.7500', '5.7500'),
                         "a chosen model's own interval")
        self.assertEqual((self.cell('lp_median', 'PI_Lower'), self.cell('lp_median', 'PI_Upper')), ('', ''), 'a median has no interval')
        self.assertEqual(self.cell('lp_none', 'Forecast'), '')


if __name__ == '__main__':
    unittest.main(verbosity=2)
