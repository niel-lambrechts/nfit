#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/seasonal_formula_test.py
# PURPOSE  : End to end (27 December 2026): the calculation the seasonal rationale
#            prints gives the forecast it prints. Each printed formula is evaluated
#            on the figures printed above it, for every profile and month, with a
#            residual above zero and an amplification factor other than 1:
#              - multiplicative: the residual is not in the result;
#              - predictive peak: the factor applies to the higher of the baseline
#                and the prediction, also where the baseline is the higher;
#              - predictive peak without a projection: the baseline and the factor.
# USAGE    : python3 test/seasonal_formula_test.py
# ==============================================================================
import glob
import os
import re
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta

from event_date_changes_test import Site, perl_ready

FACTOR = 1.25
CLOSE = 'dates = 2026-01-30:2026-01-31, 2026-02-27:2026-02-28, 2026-03-30:2026-03-31, 2026-04-29:2026-04-30\n'
QUIET = 'dates = 2026-01-13:2026-01-14, 2026-02-10:2026-02-11, 2026-03-10:2026-03-11, 2026-04-14:2026-04-15\n'
EVENTS = {'ratio': ('multiplicative_seasonal', CLOSE, 3), 'trend': ('predictive_peak', CLOSE, 2),
          'fall': ('predictive_peak', QUIET, 2), 'few': ('predictive_peak', CLOSE, 9)}
# The name in the formula, and the label of its figure.
NAMES = {'Baseline': ('Current Baseline Value', '1. Non-Peak Baseline (Floor)', '1. Non-Peak Baseline'),
         'Multiplier': ('Historical Multiplier',), 'Buffer': ('Volatility Buffer',),
         'Predicted Peak': ('2. Predicted Peak',),
         'Residual': ('Forecasted Peak Residual',), 'Predicted Residual': ('3. Predicted Peak Residual',),
         'Amplification': ('Peak Amplification Factor', '4. Peak Amplification Factor', '2. Peak Amplification Factor')}
RESULTS = ('Final Forecasted Value', 'Final Recommendation')
NOTE = "The residual is the gap between this profile and the event's residual_peak_profile."


def forecasts(rationale):
    """Per profile block of the rationale with a calculation: event, figures by label, formula, text."""
    found = []
    for block in re.split(r'(?m)^(?=Profile Processed )', rationale)[1:]:
        formula = re.search(r'(?m)^[ -]*Calculation : (.*)$', block)
        event = re.search(r'CPU Forecasting Model: .*\((\w+)\)', block) or re.search(r'\(Event: (\w+)\)', block)
        figures = {label.strip(): float(value) for label, value in re.findall(r'(?m)^ +(\S.*?) +: (-?\d+\.\d+)', block)}
        found.append((event and event[1], figures, formula and formula[1], block))
    return found


def value_of(formula, figures):
    """The formula with the printed figures put in."""
    text = formula.replace('MAX(', 'max(')
    for name in sorted(NAMES, key=len, reverse=True):
        for label in NAMES[name]:
            if label in figures:
                text = re.sub(r'\b%s\b' % name, repr(figures[label]), text)
    if not re.fullmatch(r'(?:max|[\d.,()+* e-])+', text):
        raise AssertionError(f'{formula}: {text}')
    return eval(text, {'__builtins__': {}, 'max': max})


@unittest.skipUnless(perl_ready(), 'perl with JSON and List::MoreUtils needed')
class SeasonalFormulaTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix='seasonal-formula-')
        site = Site(cls.tmp)
        os.makedirs(os.path.join(site.dir, 'input'))
        with open(os.path.join(site.dir, 'input', 'app1.nmon'), 'w') as fh:
            fh.write('AAA,host,app1\nAAA,SerialNumber,SYNS001\nBBBL,04,VP,4\nBBBL,06,SMT,8\nBBBL,07,Capped,0\nBBBL,18,Pool,8\n')
            for sample in range(90 * 288):
                when = datetime(2026, 1, 1) + timedelta(minutes=5 * sample)
                day = f'{when:%Y-%m-%d}'
                load = 0.8
                if day in CLOSE:
                    # A higher level each month, with twenty minutes far above it: a residual above zero.
                    load = 3.9 if when.hour == 10 and when.minute < 20 else 1.2 + 0.4 * when.month
                elif day in QUIET:
                    load = 0.7 - 0.1 * when.month
                key = f'T{sample + 1:05d}'
                fh.write(f'ZZZZ,{key},{when:%H:%M:%S,%d-%b-%Y}\nLPAR,{key},{load:.2f},0,0,0,2\nPROC,{key},1\n')
        with open(os.path.join(site.dir, 'etc', 'nfit.seasonality.cfg'), 'w') as fh:
            fh.write('[Global]\nmin_history_days = 21\nseasonal_lookback_days = 29\n')
            for event, (model, dates, needed) in EVENTS.items():
                fh.write(f'\n[{event}]\nmodel = {model}\n{dates}baseline_period_days = 10\nmin_historical_periods = 1\n'
                         f'min_historical_peaks = {needed}\npeak_amplification_factor = {FACTOR}\n'
                         'residual_peak_profile = "-p 99.9 -w 1 --filter-above-perc 70"\n')
        site.run('./nfit-stage-nmon', '--srcdir', 'input')
        site.measure()
        site.profile('--seasonal', '--seasonal-scope', 'all')
        cls.rationale = ''
        for path in glob.glob(os.path.join(site.dir, 'output', '*seasonal*.log')):
            with open(path) as fh:
                cls.rationale += fh.read()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def of(self, wanted):
        """The forecasts of one kind that print a calculation."""
        return [entry for entry in forecasts(self.rationale) if entry[2] and wanted(entry[1], entry[3])]

    def check(self, entries):
        self.assertTrue(entries)
        for _, figures, formula, block in entries:
            result = next(figures[label] for label in RESULTS if label in figures)
            # Four decimals are printed: the product of the rounded figures can differ in the last places.
            self.assertAlmostEqual(value_of(formula, figures), result, delta=0.0006, msg=block[:1800])

    def test_multiplicative(self):
        entries = self.of(lambda f, b: 'Historical Multiplier' in f)
        self.check(entries)
        self.assertTrue(any(f['Forecasted Peak Residual'] > 0.1 for _, f, _, _ in entries))
        self.assertEqual({f['Peak Amplification Factor'] for _, f, _, _ in entries}, {FACTOR})

    def test_predictive(self):
        entries = self.of(lambda f, b: '2. Predicted Peak' in f)
        self.check(entries)
        self.assertTrue(any(f['3. Predicted Peak Residual'] > 0.1 for _, f, _, _ in entries))
        for source in ('PeakPrediction', 'TrueBaseline'):
            with self.subTest(source=source):
                self.assertTrue(any(f'(Source: {source})' in b for _, _, _, b in entries))

    def test_predictive_without_projection(self):
        entries = self.of(lambda f, b: 'Final Recommendation' in f)
        self.check(entries)
        self.assertEqual({f['2. Peak Amplification Factor'] for _, f, _, _ in entries}, {FACTOR})

    def test_residual_is_said_to_be_left_out(self):
        seen = set()
        for _, figures, formula, block in forecasts(self.rationale):
            for label in ('Forecasted Peak Residual', '3. Predicted Peak Residual'):
                if label in figures:
                    self.assertIn('cores (reported only, not in the calculation)', block)
                    self.assertNotIn('Residual', formula)
                    self.assertEqual(NOTE in block, figures[label] > 0, block[:1800])
                    seen.add(figures[label] > 0)
        self.assertEqual(seen, {True, False})


if __name__ == '__main__':
    unittest.main()
