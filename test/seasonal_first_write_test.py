#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/seasonal_first_write_test.py
# PURPOSE  : End to end (26 December 2026): the first seasonal analysis of a new
#            history. Two events of two occurrences each are measured by
#            --update-history and then forecast by --seasonal:
#              1. a first write leaves every measured occurrence as measured:
#                 none is marked as unverified (each was, because a lookup left
#                 an empty model record behind);
#              2. the forecast of the second month reads both occurrences;
#              3. a repeat finds every month unchanged;
#              4. a history that carries the marks set in error is repaired: the
#                 marks are cleared, nothing else of the months changes, and the
#                 forecasts made without those occurrences are made again;
#              5. a mark that cannot be disproved (no definitions stated) stays,
#                 and its occurrence is still not read.
# USAGE    : python3 test/seasonal_first_write_test.py
# ==============================================================================
import copy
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
MARK = 'a multiplicative_seasonal record from before the demand-quantity correction was stored here'
MODEL = 'multiplicative_seasonal'
PROFILE = 'O3-95W15'
EVENTS = '''[Global]
min_history_days = 21
seasonal_lookback_days = 29

[close]
model = multiplicative_seasonal
period = monthly
day_of_period = -1
duration_days = 7
baseline_period_days = 16
min_historical_periods = 2

[mid]
model = multiplicative_seasonal
dates = 2026-01-12:2026-01-14, 2026-02-12:2026-02-14, 2026-03-12:2026-03-14
baseline_period_days = 10
min_historical_periods = 2
'''


def perl_ready():
    if not shutil.which('perl'):
        return False
    return subprocess.run(['perl', '-MJSON', '-MList::MoreUtils', '-e', '1'], capture_output=True).returncode == 0


@unittest.skipUnless(perl_ready(), 'perl with JSON and List::MoreUtils needed')
class SeasonalFirstWriteTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix='seasonal-first-')
        for item in PROGRAMS:
            dest = os.path.join(cls.tmp, item)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            shutil.copy2(os.path.join(ROOT, item), dest)
        for name, text in (('nfit.seasonality.cfg', EVENTS), ('nfit.vms.cfg', '[GLOBAL]\ntimezone = UTC\n')):
            with open(os.path.join(cls.tmp, 'etc', name), 'w') as fh:
                fh.write(text)
        os.makedirs(os.path.join(cls.tmp, 'input'))
        with open(os.path.join(cls.tmp, 'input', 'app1.nmon'), 'w') as fh:
            fh.write('AAA,host,app1\nAAA,SerialNumber,SYNS001\nBBBL,04,VP,4\nBBBL,06,SMT,8\nBBBL,07,Capped,0\nBBBL,18,Pool,8\n')
            for sample in range(59 * 288):
                when = datetime(2026, 1, 1) + timedelta(minutes=5 * sample)
                key = f'T{sample + 1:05d}'
                busy = 9 <= when.hour < 15 and (when.day >= 25 or 12 <= when.day <= 14)
                fh.write(f'ZZZZ,{key},{when:%H:%M:%S,%d-%b-%Y}\nLPAR,{key},{1.2 if busy else 0.4},0,0,0,2\nPROC,{key},1\n')
        cls.env = dict({k: v for k, v in os.environ.items() if not k.startswith('NFIT_')}, TZ='UTC', LC_ALL='C')
        cls.run_program('./nfit-stage-nmon', '--srcdir', 'input')
        cls.history_dir = os.path.join(cls.tmp, 'history', 'SYNS001')
        for flags in (['--decay-over-states'], ['--enable-windowed-decay'], ['--update-history']):
            cls.profile(*flags)
        cls.measured = cls.history()
        cls.first_log = cls.seasonal()
        cls.first = cls.history()
        cls.repeat_log = cls.seasonal()

        # The same history as an affected build leaves it: marked in error, February forecast without January.
        damaged = copy.deepcopy(cls.first)
        for month in damaged:
            for event, snap in damaged[month]['SeasonalEventSnapshots'].items():
                snap['observationsUnverified'] = MARK
                if month == '2026-02':
                    snap['ModelForecasts'][MODEL]['_meta']['observationsNotUsed'] = {f'{event} 2026-01': 'marked'}
                    snap['ModelForecasts'][MODEL]['app1']['forecast'][PROFILE] = 9.0
        cls.write(damaged)
        cls.repair_log = cls.seasonal()
        cls.repaired = cls.history()

        # A mark that nothing disproves: the snapshot does not state its definitions.
        kept = copy.deepcopy(cls.first)
        snap = kept['2026-01']['SeasonalEventSnapshots']['close']
        snap['observationsUnverified'] = MARK
        del snap['definitions']
        cls.write(kept)
        cls.kept_log = cls.seasonal('--force')
        cls.kept = cls.history()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    @classmethod
    def run_program(cls, *cmd):
        r = subprocess.run(cmd, cwd=cls.tmp, env=cls.env, capture_output=True, text=True, timeout=600)
        if r.returncode != 0:
            raise AssertionError(' '.join(cmd) + '\n' + r.stdout[-1000:] + r.stderr[-3000:])
        return r.stdout + r.stderr

    @classmethod
    def profile(cls, *flags):
        return cls.run_program('./nfit-profile', '--nmondir', 'stage/SYNS001', '--runq-perc-behavior=match',
                               '--enddate-clamp', 'last-complete-month-end', *flags)

    @classmethod
    def seasonal(cls, *flags):
        return cls.profile('--seasonal', '--seasonal-scope', 'all', *flags)

    @classmethod
    def history(cls):
        out = {}
        for path in sorted(glob.glob(os.path.join(cls.history_dir, 'nfit.hist.*.json'))):
            with open(path) as fh:
                out.update(json.load(fh))
        return out

    @classmethod
    def write(cls, history):
        for month, data in history.items():
            with open(os.path.join(cls.history_dir, f'nfit.hist.{month}.json'), 'w') as fh:
                json.dump({month: data}, fh)

    @staticmethod
    def occurrences(history):
        return {(month, event): snap for month in history for event, snap in history[month]['SeasonalEventSnapshots'].items()}

    def forecast(self, history, event='close', month='2026-02'):
        return history[month]['SeasonalEventSnapshots'][event]['ModelForecasts'][MODEL]

    def test_a_first_write_leaves_the_measured_occurrences_readable(self):
        self.assertEqual(sorted(self.occurrences(self.measured)),
                         [('2026-01', 'close'), ('2026-01', 'mid'), ('2026-02', 'close'), ('2026-02', 'mid')])
        for key, snap in self.occurrences(self.first).items():
            self.assertIn(MODEL, snap['ModelForecasts'], key)
            self.assertNotIn('observationsUnverified', snap, key)
            self.assertEqual(snap['results'], self.occurrences(self.measured)[key]['results'], key)
        self.assertNotIn('not read as observations', self.first_log)

    def test_the_second_month_is_forecast_from_both_occurrences(self):
        for event in ('close', 'mid'):
            record = self.forecast(self.first, event)
            self.assertNotIn('observationsNotUsed', record['_meta'])
            self.assertGreater(record['app1']['forecast'][PROFILE], 1.5 * record['app1']['baseline'][PROFILE], event)

    def test_a_repeat_finds_every_month_unchanged(self):
        self.assertEqual(self.repeat_log.count('unchanged since last analysis'), 4)

    def test_marks_set_in_error_are_cleared_and_the_forecasts_made_again(self):
        self.assertIn('4 measured occurrence(s) had been marked as unverified in error', self.repair_log)
        for key, snap in self.occurrences(self.repaired).items():
            self.assertNotIn('observationsUnverified', snap, key)
            self.assertEqual(snap['results'], self.occurrences(self.first)[key]['results'], key)
        for month in self.first:
            self.assertEqual(self.repaired[month]['MonthlyWorkloadAnalysis'], self.first[month]['MonthlyWorkloadAnalysis'], month)
        for event in ('close', 'mid'):
            self.assertEqual(self.forecast(self.repaired, event)['app1']['forecast'], self.forecast(self.first, event)['app1']['forecast'], event)
        self.assertEqual(self.repair_log.count('unchanged since last analysis'), 2)       # January, which left nothing out

    def test_a_mark_nothing_disproves_stays(self):
        self.assertNotIn('marked as unverified in error', self.kept_log)
        self.assertEqual(self.kept['2026-01']['SeasonalEventSnapshots']['close']['observationsUnverified'], MARK)
        self.assertIn('close 2026-01', self.forecast(self.kept)['_meta']['observationsNotUsed'])


if __name__ == '__main__':
    unittest.main()
