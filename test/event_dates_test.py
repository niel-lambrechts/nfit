#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/event_dates_test.py
# PURPOSE  : End to end (26 December 2026): the history update measures every
#            form of an event's dates that seasonal discovery finds, on a
#            synthetic capture of 1 January to 28 February 2026:
#              1. a single date is stored exactly as the pair of equal dates is;
#              2. a range across a month end is stored whole, in the month it
#                 ends in, and one that begins before the staged data is not
#                 measured in part;
#              3. several dates in one month: the first listed is stored and the
#                 run says how many are not;
#              4. exclude_dates on two lines: both exclusions reach the
#                 measurement, as on one line.
# USAGE    : python3 test/event_dates_test.py
# ==============================================================================
import glob
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..'))
PROGRAMS = ('nfit', 'nfit-profile', 'nfit-stage-nmon', 'etc/nfit.profiles.cfg')
PROFILE = 'P-99W1'
EVENTS = {
    'single':    'dates = 2026-01-14',
    'pair':      'dates = 2026-01-14:2026-01-14',
    'across':    'dates = 2026-01-30:2026-02-02',
    'before':    'dates = 2025-12-30:2026-01-02',
    'several':   'dates = 2026-02-04, 2026-02-11, 2026-02-18',
    # A high day at each end of the event: with both left out, the days between them are measured.
    'all-days':  'dates = 2026-02-20:2026-02-23',
    'two-lines': 'dates = 2026-02-20:2026-02-23\nexclude_dates = app1:2026-02-20:2026-02-20\nexclude_dates = *:2026-02-23',
    'one-line':  'dates = 2026-02-20:2026-02-23\nexclude_dates = app1:2026-02-20:2026-02-20, *:2026-02-23',
}
LOADS = {'2026-01-14': 1.0, '2026-01-31': 1.1, '2026-02-02': 1.2, '2026-02-20': 1.5, '2026-02-23': 1.6}


def perl_ready():
    if not shutil.which('perl'):
        return False
    return subprocess.run(['perl', '-MJSON', '-MList::MoreUtils', '-e', '1'], capture_output=True).returncode == 0


@unittest.skipUnless(perl_ready(), 'perl with JSON and List::MoreUtils needed')
class EventDatesTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix='event-dates-')
        for item in PROGRAMS:
            dest = os.path.join(cls.tmp, item)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            shutil.copy2(os.path.join(ROOT, item), dest)
        config = '[Global]\nmin_history_days = 21\n' + ''.join(
            f'\n[{name}]\nmodel = multiplicative_seasonal\nbaseline_period_days = 5\n{dates}\n' for name, dates in EVENTS.items())
        for name, text in (('nfit.seasonality.cfg', config), ('nfit.vms.cfg', '[GLOBAL]\ntimezone = UTC\n')):
            with open(os.path.join(cls.tmp, 'etc', name), 'w') as fh:
                fh.write(text)
        os.makedirs(os.path.join(cls.tmp, 'input'))
        with open(os.path.join(cls.tmp, 'input', 'app1.nmon'), 'w') as fh:
            fh.write('AAA,host,app1\nAAA,SerialNumber,SYNS001\nBBBL,04,VP,4\nBBBL,06,SMT,8\nBBBL,07,Capped,0\nBBBL,18,Pool,8\n')
            for sample in range(59 * 144):
                when = datetime(2026, 1, 1) + timedelta(minutes=10 * sample)
                key = f'T{sample + 1:05d}'
                load = LOADS.get(f'{when:%Y-%m-%d}', 0.4)
                fh.write(f'ZZZZ,{key},{when:%H:%M:%S,%d-%b-%Y}\nLPAR,{key},{load},0,0,0,2\nPROC,{key},1\n')
        env = dict({k: v for k, v in os.environ.items() if not k.startswith('NFIT_')}, TZ='UTC', LC_ALL='C')
        cls.output = ''
        for cmd in (['./nfit-stage-nmon', '--srcdir', 'input'],
                    ['./nfit-profile', '--nmondir', 'stage/SYNS001', '--decay-over-states', '--runq-perc-behavior=match'],
                    ['./nfit-profile', '--nmondir', 'stage/SYNS001', '--enable-windowed-decay', '--runq-perc-behavior=match'],
                    ['./nfit-profile', '--nmondir', 'stage/SYNS001', '--update-history']):
            r = subprocess.run(cmd, cwd=cls.tmp, env=env, capture_output=True, text=True, timeout=600)
            if r.returncode != 0:
                raise AssertionError(' '.join(cmd) + '\n' + r.stdout[-1000:] + r.stderr[-3000:])
            cls.output = r.stdout + r.stderr
        cls.stored = {}
        for path in glob.glob(os.path.join(cls.tmp, 'history', 'SYNS001', 'nfit.hist.*.json')):
            with open(path) as fh:
                for month, data in json.load(fh).items():
                    for event, snap in (data.get('SeasonalEventSnapshots') or {}).items():
                        cls.stored.setdefault(event, {})[month] = snap

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def window(self, event):
        return {month: (snap['periodStartDate'], snap['periodEndDate']) for month, snap in self.stored.get(event, {}).items()}

    def peak(self, event, month='2026-02'):
        return float(self.stored[event][month]['results']['HistoricPeak']['app1'][PROFILE])

    def test_a_single_date_is_measured_as_the_pair_of_equal_dates_is(self):
        self.assertEqual(self.window('single'), {'2026-01': ('2026-01-14', '2026-01-14')})
        self.assertEqual(self.stored['single']['2026-01']['results'], self.stored['pair']['2026-01']['results'])
        self.assertAlmostEqual(self.peak('single', '2026-01'), 1.0, places=2)

    def test_a_range_across_a_month_end_is_measured_whole_in_the_month_it_ends_in(self):
        self.assertEqual(self.window('across'), {'2026-02': ('2026-01-30', '2026-02-02')})
        self.assertAlmostEqual(self.peak('across'), 1.2, places=2)
        occurrence = next(o for o in self.stored['across']['2026-02']['results']['OccurrencePeaks'] if o['profile'] == PROFILE)
        self.assertEqual((occurrence['occurrence_start'], occurrence['occurrence_end']), ('2026-01-30', '2026-02-02'))
        self.assertAlmostEqual(occurrence['raw_peak_value'], 1.2, places=2)

    def test_a_range_that_begins_before_the_staged_data_is_not_measured_in_part(self):
        self.assertNotIn('before', self.stored)
        self.assertIn("'before' 2025-12-30 to 2026-01-02 begins before the staged data: not measured", self.output)

    def test_several_dates_in_a_month_store_the_first_and_say_so(self):
        self.assertEqual(self.window('several'), {'2026-02': ('2026-02-04', '2026-02-04')})
        self.assertIn("'several' has 2 other occurrence(s) ending in 2026-02", self.output)

    def test_exclusions_on_two_lines_both_reach_the_measurement(self):
        self.assertAlmostEqual(self.peak('all-days'), 1.6, places=2)
        self.assertAlmostEqual(self.peak('one-line'), 0.4, places=2)
        self.assertEqual(self.stored['two-lines']['2026-02']['results'], self.stored['one-line']['2026-02']['results'])


if __name__ == '__main__':
    unittest.main()
