#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/seasonal_anchor_test.py
# PURPOSE  : End to end (22 December 2026): automatic seasonal analysis of a
#            capture that starts after the last completed month-end. That
#            month-end has no data; it used to reach the engine as an empty
#            date range and stop the run ("--enddate cannot be before
#            --startdate"). It is now named and skipped, and the month-ends the
#            data covers are analysed. Three captures, with the shipped
#            seasonality sample:
#              before : 10-20 January 2026, analysis end 20 January (no
#                       completed month-end in the data);
#              on     : 25-31 January, analysis end 31 January (the month-end
#                       itself);
#              after  : 25 January-5 February, analysis end 5 February.
# USAGE    : python3 test/seasonal_anchor_test.py
# ==============================================================================
import os
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..'))
PROGRAMS = ('nfit', 'nfit-profile', 'nfit-stage-nmon', 'etc/nfit.profiles.cfg')
CAPTURES = {
    'before': ('SYNS001', 'app1', datetime(2026, 1, 10), 11, '2026-01-20'),
    'on':     ('SYNS002', 'app2', datetime(2026, 1, 25), 7, '2026-01-31'),
    'after':  ('SYNS003', 'app3', datetime(2026, 1, 25), 12, '2026-02-05'),
}
EVENT = 'month-end-operational'


def perl_ready():
    if not shutil.which('perl'):
        return False
    return subprocess.run(['perl', '-MJSON', '-MList::MoreUtils', '-e', '1'], capture_output=True).returncode == 0


def write_capture(path, serial, host, start, days):
    with open(path, 'w') as fh:
        fh.write(f'AAA,host,{host}\nAAA,SerialNumber,{serial}\n')
        fh.write('BBBL,04,VP,4\nBBBL,06,SMT,8\nBBBL,07,Capped,0\nBBBL,18,Pool,8\n')
        for minute in range(days * 1440):
            when = start + timedelta(minutes=minute)
            key = f'T{minute + 1:05d}'
            load = 1.4 if when.day >= 28 and 9 <= when.hour < 12 else 0.4
            fh.write(f'ZZZZ,{key},{when:%H:%M:%S,%d-%b-%Y}\nLPAR,{key},{load},0,0,0,2\nPROC,{key},1\n')


@unittest.skipUnless(perl_ready(), 'perl with JSON and List::MoreUtils needed')
class SeasonalAnchorTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix='seasonal-anchor-')
        for item in PROGRAMS:
            dest = os.path.join(cls.tmp, item)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            shutil.copy2(os.path.join(ROOT, item), dest)
        shutil.copy2(os.path.join(ROOT, 'etc', 'nfit.seasonality.cfg.sample'), os.path.join(cls.tmp, 'etc', 'nfit.seasonality.cfg'))
        with open(os.path.join(cls.tmp, 'etc', 'nfit.vms.cfg'), 'w') as fh:
            fh.write('[GLOBAL]\ntimezone = UTC\n')
        os.makedirs(os.path.join(cls.tmp, 'input'))
        for serial, host, start, days, _ in CAPTURES.values():
            write_capture(os.path.join(cls.tmp, 'input', f'{host}.nmon'), serial, host, start, days)
        env = dict(os.environ, TZ='UTC', LC_ALL='C')
        r = subprocess.run(['./nfit-stage-nmon', '--srcdir', 'input'], cwd=cls.tmp, env=env, capture_output=True, text=True, timeout=300)
        if r.returncode != 0:
            raise AssertionError(r.stdout + r.stderr)
        cls.runs = {}
        for label, (serial, _, _, _, end) in CAPTURES.items():
            cls.runs[label] = subprocess.run(
                ['./nfit-profile', '--nmondir', f'stage/{serial}', '--enddate', end, '--runq-perc-behavior=match',
                 '--seasonal', '--seasonal-scope', 'all'],
                cwd=cls.tmp, env=env, capture_output=True, text=True, timeout=600)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def check_completes(self, label):
        """The whole run completes; returns the section of the month-end event (other events have other occurrences)."""
        r = self.runs[label]
        self.assertEqual(r.returncode, 0, label + '\n' + r.stderr[-3000:])
        self.assertNotIn('cannot be before --startdate', r.stderr)
        self.assertNotIn('Single Pass Engine execution failed', r.stderr)
        self.assertIn('Completed Automatic Seasonal Discovery', r.stderr)
        marker = f'Executing seasonal forecast for event {EVENT}\n'
        self.assertIn(marker, r.stderr, label)
        section = r.stderr.split(marker, 1)[1]
        return section.split('Executing seasonal forecast for event ', 1)[0].split('Completed Automatic Seasonal Discovery', 1)[0]

    def test_a_capture_without_a_completed_month_end_gives_an_insufficient_history_outcome(self):
        err = self.check_completes('before')
        self.assertIn(f'{EVENT}, month 2025-12: not assessed: the occurrence ends 2025-12-31, before the analysed data begins (2026-01-10)', err)
        self.assertIn(f'No occurrence of {EVENT} lies within the analysed data: no seasonal forecast for it (insufficient history', err)
        self.assertNotIn('History month 2026-01', err)

    def test_a_capture_ending_on_the_month_end_analyses_that_month_end(self):
        err = self.check_completes('on')
        self.assertIn(f'{EVENT}, month 2025-12: not assessed: the occurrence ends 2025-12-31, before the analysed data begins (2026-01-25)', err)
        self.assertIn('History month 2026-01: anchored to reference date 2026-01-31', err)
        self.assertNotIn(f'No occurrence of {EVENT} lies within the analysed data', err)

    def test_a_capture_past_the_month_end_analyses_it_without_skipping(self):
        err = self.check_completes('after')
        self.assertIn('History month 2026-01: anchored to reference date 2026-01-31', err)
        self.assertNotIn('not assessed: the occurrence ends', err)
        self.assertNotIn('History month 2026-02', err)


if __name__ == '__main__':
    unittest.main()
