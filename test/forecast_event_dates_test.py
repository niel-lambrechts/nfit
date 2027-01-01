#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/forecast_event_dates_test.py
# PURPOSE  : nfit-forecast reads an event's dates and exclusions from the
#            seasonality file as nfit-profile does (26 December 2026):
#              1. a single date, a range, and a single date with duration_days;
#              2. the occurrence of a month is the one that ends in it, whole;
#              3. the next occurrence can be a single date;
#              4. exclude_dates on several lines of a section all count, in
#                 every reader of the file; any other repeated key is still
#                 refused by the run's own reader;
#              5. the days nfit-profile and nfit-forecast read from one 'dates'
#                 value are the same.
#              6. results measured over dates the calendar no longer gives are not
#                 read as observations, as in nfit-profile; what proves nothing
#                 (no calendar, a future date, an unknown start) leaves them read.
#              7. of several occurrences in a month, the one read is the one stored:
#                 the first listed.
#            The functions are extracted with ast and run in isolation.
# USAGE    : python3 test/forecast_event_dates_test.py
#            (NFIT_FORECAST=<path> to test another copy)
# ==============================================================================
import ast
import calendar
import configparser
import itertools
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from datetime import date, timedelta

from forecast_clipping import clipping_parts                                             # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
FORECAST = os.environ.get('NFIT_FORECAST') or os.path.abspath(os.path.join(HERE, '..', '..', 'nfit-forecast', 'nfit-forecast'))
PROFILE = os.environ.get('NFIT_PROFILE') or os.path.join(HERE, '..', 'nfit-profile')


def load():
    if not os.path.exists(FORECAST):
        return None
    with open(FORECAST, encoding='utf-8') as fh:
        tree = ast.parse(fh.read())
    names = {'_iso_day', 'explicit_event_windows', 'read_seasonality_file', 'next_occurrence_after', '_zone2_number',
             'zone1_dates_agree', 'zone1_observations_usable', 'zone1_observed_results'}
    nodes = [n for n in tree.body if (isinstance(n, ast.FunctionDef) and n.name in names)
             or (isinstance(n, ast.ClassDef) and n.name == 'SeasonalityUtils')]
    ns = {'date': date, 'timedelta': timedelta, 'calendar': calendar, 'ZONE1_EVENT_CALENDAR': {}, 'ZONE1_NOT_READ': {},
          'ZONE1_OTHER_DATES': 'other dates', 'ZONE2_MIN_SEMANTICS_VERSION': 2}
    exec(compile(ast.Module(body=clipping_parts(tree, ns) + nodes, type_ignores=[]), FORECAST, 'exec'), ns)
    return ns


NS = load()


def text(windows):
    return ' '.join(f'{start}:{end}' for start, end in windows)


@unittest.skipUnless(NS, 'nfit-forecast unavailable')
class EventDatesTests(unittest.TestCase):

    def read(self, body, **options):
        with tempfile.NamedTemporaryFile('w', suffix='.cfg', delete=False) as fh:
            fh.write(body)
        self.addCleanup(os.unlink, fh.name)
        parser = configparser.ConfigParser(**options)
        NS['read_seasonality_file'](parser, fh.name)
        return parser

    def test_single_dates_and_ranges(self):
        windows = NS['explicit_event_windows']
        self.assertEqual(text(windows({'dates': '2026-01-29'})), '2026-01-29:2026-01-29')
        self.assertEqual(text(windows({'dates': '2026-01-29', 'duration_days': '3'})), '2026-01-29:2026-01-31')
        self.assertEqual(text(windows({'dates': '2026-01-30:2026-02-02', 'duration_days': '9'})), '2026-01-30:2026-02-02')
        self.assertEqual(text(windows({'dates': 'soon, 2026-02-03:2026-02-01, 2026-02-05'})), '2026-02-05:2026-02-05')
        self.assertEqual(windows({}), [])

    def test_the_occurrence_of_a_month_ends_in_it_and_is_whole(self):
        period = NS['SeasonalityUtils'].determine_event_period
        event = {'dates': '2026-01-14, 2026-01-30:2026-02-02'}
        self.assertEqual(text([period(event, date(2026, 1, 1))]), '2026-01-14:2026-01-14')
        self.assertEqual(text([period(event, date(2026, 2, 1))]), '2026-01-30:2026-02-02')
        self.assertIsNone(period({'dates': '2026-01-30:2026-02-02'}, date(2026, 1, 1)))
        self.assertIsNone(period(event, date(2026, 3, 1)))

    def test_the_next_occurrence_can_be_a_single_date(self):
        event = {'dates': '2026-01-14, 2026-02-11, 2026-03-10:2026-03-12'}
        self.assertEqual(NS['next_occurrence_after'](event, '2026-01-14'), ('2026-02-11', '2026-02-11'))
        self.assertEqual(NS['next_occurrence_after'](event, '2026-02-11'), ('2026-03-10', '2026-03-12'))

    def test_every_line_of_exclusions_counts(self):
        body = ('[Global]\nmin_history_days = 21\n[sale]\nmodel = x\nexclude_dates = app1:2026-01-29   ; a test\npriority = 1\n'
                '# exclude_dates = app9:2026-01-01\nexclude_dates = *:2026-02-26\n[other]\nmodel = y\nexclude_dates = app2:2026-03-01\n')
        for options in ({}, {'interpolation': None}, {'interpolation': None, 'strict': False, 'inline_comment_prefixes': ('#', ';')}):
            parser = self.read(body, **options)
            self.assertEqual(parser.get('sale', 'exclude_dates'), 'app1:2026-01-29, *:2026-02-26', options)
            self.assertEqual(parser.get('other', 'exclude_dates'), 'app2:2026-03-01', options)
            self.assertEqual(parser.get('sale', 'priority'), '1', options)

    def test_another_repeated_key_is_still_refused(self):
        with self.assertRaises(configparser.DuplicateOptionError):
            self.read('[sale]\npriority = 1\npriority = 2\n')

    def test_results_measured_over_other_dates_are_not_read(self):
        results = {'HistoricPeak': {'app1': {'P': 1.0}}}

        def read(config, **snapshot):
            NS['ZONE1_EVENT_CALENDAR'].clear()
            NS['ZONE1_NOT_READ'].clear()
            if config:
                NS['ZONE1_EVENT_CALENDAR']['sale'] = config
            whole = dict({'generatedOn': 'x', 'periodStartDate': '2026-03-25', 'periodEndDate': '2026-03-27', 'results': results}, **snapshot)
            return NS['zone1_observed_results'](whole, 'sale') == whole['results']
        self.addCleanup(NS['ZONE1_EVENT_CALENDAR'].clear)
        dates = '2026-02-25:2026-02-27, 2026-03-25:2026-03-27'
        self.assertTrue(read(None))                                                     # no calendar to compare with
        self.assertTrue(read({'dates': dates}))
        self.assertTrue(read({'dates': dates + ', 2026-04-27:2026-04-29'}))             # a date added for the future
        self.assertFalse(read({'dates': dates.replace('03-25', '03-26')}))              # corrected
        self.assertEqual(NS['ZONE1_NOT_READ'], {('sale', '2026-03-27'): 'other dates'})
        self.assertFalse(read({'dates': '2026-02-25:2026-02-27'}))                      # taken off the calendar
        # One observation per month, of the first occurrence listed that ends in it.
        both = dates.replace('2026-03-25', '2026-03-16:2026-03-18, 2026-03-25')
        self.assertFalse(read({'dates': both}))                                         # still listed, no longer first
        self.assertFalse(read({'dates': both}, periodStartDate=None))
        self.assertTrue(read({'dates': both}, periodStartDate='2026-03-16', periodEndDate='2026-03-18'))
        self.assertTrue(read({'dates': dates + ', 2026-03-16:2026-03-18'}))             # listed after it
        self.assertTrue(read({'dates': ', '.join(reversed(dates.split(', ')))}))        # the months in another order
        self.assertTrue(read({'dates': '2026-02-25:2026-02-27'}, periodStartDate=None))     # its window is unknown
        self.assertFalse(read({'dates': dates.replace('03-27', '03-28')}, periodStartDate=None))
        peaks = {'OccurrencePeaks': [{'occurrence_start': '2026-03-25', 'occurrence_end': '2026-03-27'}]}
        self.assertFalse(read({'dates': dates.replace('03-25', '03-26')}, periodStartDate=None, results=peaks))
        month_end = {'period': 'monthly', 'day_of_period': '-1', 'duration_days': '7'}
        self.assertTrue(read(month_end, periodEndDate='2026-03-31'))
        self.assertFalse(read(dict(month_end, duration_days='5'), periodEndDate='2026-03-31'))
        self.assertTrue(read({'period': 'weekly'}))

    def test_what_is_read_is_the_occurrence_history_would_store(self):
        agree, period = NS['zone1_dates_agree'], NS['SeasonalityUtils'].determine_event_period
        self.addCleanup(NS['ZONE1_EVENT_CALENDAR'].clear)
        windows = ['2026-03-16:2026-03-18', '2026-03-25:2026-03-27', '2026-02-27:2026-03-02', '2026-02-10']
        for order in itertools.permutations(windows):
            config = {'dates': ', '.join(order)}
            NS['ZONE1_EVENT_CALENDAR']['sale'] = config
            stored = {text([period(config, date(2026, month, 1))]) for month in (2, 3)}
            read = {text([w]) for w in NS['explicit_event_windows'](config)
                    if agree({'periodStartDate': w[0].isoformat(), 'periodEndDate': w[1].isoformat(), 'results': {}}, 'sale')}
            self.assertEqual(read, stored, order)

    @unittest.skipUnless(shutil.which('perl') and os.path.exists(PROFILE), 'perl and nfit-profile needed')
    def test_nfit_profile_reads_the_same_days(self):
        with open(PROFILE, encoding='utf-8') as fh:
            sub = re.search(r'^sub _explicit_event_windows\n\{.*?^\}', fh.read(), re.M | re.S).group(0)
        for event in ({'dates': '2026-01-14, 2026-01-30:2026-02-02,2026-02-05'}, {'dates': '2026-01-31', 'duration_days': '3'},
                      {'dates': ' 2026-02-03:2026-02-01 , x, 2026-12-30 : 2027-01-02'}):
            config = ', '.join(f"{k} => '{v}'" for k, v in event.items())
            r = subprocess.run(['perl', '-MTime::Piece', '-MTime::Seconds', '-MScalar::Util=looks_like_number', '-e',
                                f"{sub}\nprint join(' ', map {{ $_->[0]->ymd . ':' . $_->[1]->ymd }} _explicit_event_windows({{ {config} }}));"],
                               capture_output=True, text=True)
            self.assertEqual(r.stdout, text(NS['explicit_event_windows'](event)), r.stderr)


if __name__ == '__main__':
    unittest.main()
