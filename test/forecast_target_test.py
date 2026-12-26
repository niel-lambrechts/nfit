#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/forecast_target_test.py
# PURPOSE  : What nfit-forecast's published peak forecast is a forecast of (forecast contract FCT-6):
#            - a fit over the event's occurrences, stepped once, names the calendar occurrence after its last
#              training occurrence, and is dated only where that is the occurrence ahead of the data;
#            - an irregular annual event gets its actual dates;
#            - a missing intervening occurrence cannot relabel a one-step fit as a forecast of the occurrence ahead:
#              the date is withheld with the reason; so too where the named occurrence is under way at the data end,
#              or the dates or the data end are unknown;
#            - the censored fit and the ensemble over event values use the rule; a forecast trained on the weekly
#              background series states that it forecasts the next week, not an event occurrence;
#            - the stored payload carries the event target; the baseline's 90-day horizon is no longer stamped on it.
#            Functions are extracted from nfit-forecast with ast (pandas only).
# USAGE    : python3 test/forecast_target_test.py   (NFIT_FORECAST=<path> to test another copy)
# ==============================================================================
import ast
import os
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
FORECAST = os.environ.get('NFIT_FORECAST') or os.path.abspath(os.path.join(HERE, '..', '..', 'nfit-forecast', 'nfit-forecast'))

try:
    import pandas as pd
except ImportError:
    pd = None


def load():
    if pd is None or not os.path.exists(FORECAST):
        return None
    with open(FORECAST, encoding='utf-8') as fh:
        tree = ast.parse(fh.read())
    names = {'_iso_day', 'explicit_event_windows', 'next_occurrence_after', 'ordinal_occurrence_target'}
    nodes = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in names]
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            nodes += [n for n in node.body if isinstance(n, ast.FunctionDef) and n.name == '_published_event_target']
    ns = {'pd': pd}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), FORECAST, 'exec'), ns)
    return ns if 'ordinal_occurrence_target' in ns else None


NS = load()
MONTH_END = {'period': 'monthly', 'day_of_period': '-1', 'duration_days': '7'}
EASTER = {'dates': '2025-04-14:2025-04-21,2026-03-30:2026-04-06,2027-03-22:2027-03-29'}


@unittest.skipUnless(NS, 'nfit-forecast or pandas unavailable')
class OrdinalTarget(unittest.TestCase):

    def target(self, timing, last, end):
        return NS['ordinal_occurrence_target'](timing, last, end)

    def test_the_occurrence_ahead_is_dated(self):
        got = self.target(MONTH_END, '2026-09-30', '2026-10-05')
        self.assertTrue(got['dated'])
        self.assertEqual((got['targetStart'], got['targetDate']), ('2026-10-25', '2026-10-31'))
        self.assertIsNone(got['reason'])

    def test_an_irregular_annual_event_gets_its_actual_dates(self):
        got = self.target(EASTER, '2026-04-06', '2026-11-30')
        self.assertEqual((got['targetStart'], got['targetDate']), ('2027-03-22', '2027-03-29'))

    def test_a_missing_intervening_occurrence_withholds_the_date(self):
        got = self.target(EASTER, '2025-04-21', '2026-11-30')
        self.assertFalse(got['dated'])
        self.assertEqual((got['namedStart'], got['namedEnd']), ('2026-03-30', '2026-04-06'), 'the one-step fit is still named')
        self.assertIsNone(got['targetDate'], 'not relabelled as the occurrence ahead')
        self.assertIn('ended by the data end', got['reason'])
        stale = self.target(MONTH_END, '2026-08-31', '2026-10-05')
        self.assertFalse(stale['dated'])
        self.assertEqual(stale['namedEnd'], '2026-09-30')

    def test_under_way_and_unknown(self):
        self.assertIn('under way', self.target(MONTH_END, '2026-09-30', '2026-10-28')['reason'])
        self.assertEqual(self.target({}, '2026-09-30', '2026-10-05')['reason'], 'event dates after the last training occurrence unknown')
        self.assertIn('data end unknown', self.target(MONTH_END, '2026-09-30', None)['reason'])
        self.assertEqual(self.target(MONTH_END, None, '2026-10-05')['reason'], 'last training occurrence unknown')


class Engine:
    def __init__(self, seasonality):
        self.seasonality_config = seasonality


@unittest.skipUnless(NS, 'nfit-forecast or pandas unavailable')
class PublishedTarget(unittest.TestCase):

    DAILY = None

    def setUp(self):
        days = pd.date_range('2026-09-01', '2026-10-05', freq='D')
        self.daily = pd.DataFrame({('a', 'P'): [1.0] * len(days)}, index=days)
        self.daily.columns = pd.MultiIndex.from_tuples(self.daily.columns)
        self.engine = Engine({'month_end': MONTH_END})
        self.config = {'source_event': 'month_end'}

    def published(self, final, series, source):
        return NS['_published_event_target'](self.engine, final, series, source, self.daily, 'a', 'P', self.config)

    def test_the_censored_fit(self):
        final = {'meta': {'model': 'CensoredProjection', 'censoredInputs': {'lastTrainedOccurrence': '2026-09-30'}}}
        got = self.published(final, None, 'DailyPeakSeries_weekly_max')
        self.assertEqual((got['fit'], got['targetDate'], got['dataEnd']), ('censored fit over the occurrences', '2026-10-31', '2026-10-05'),
                         "the source event's timing and the LPAR's data end")

    def test_the_ensemble_over_event_values(self):
        series = pd.Series([1.0, 2.0], index=pd.to_datetime(['2026-07-31', '2026-08-31']))
        got = self.published({}, series, 'MonthlyPeakValue')
        self.assertFalse(got['dated'], 'the September occurrence lies between')
        self.assertEqual(got['fit'], 'ensemble over the event values')

    def test_the_weekly_background(self):
        got = self.published({}, pd.Series([1.0]), 'DailyPeakSeries_weekly_max')
        self.assertFalse(got['dated'])
        self.assertIn('not an event occurrence', got['reason'])

    def test_the_payload_no_longer_takes_the_baseline_horizon(self):
        with open(FORECAST, encoding='utf-8') as fh:
            source = fh.read()
        self.assertNotIn('_calc_horizon_date', source)
        self.assertIn("'forecast_target_withheld': None if target.get('dated') else target.get('reason'),", source)


if __name__ == '__main__':
    unittest.main()
