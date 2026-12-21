#!/usr/bin/env python3
"""Smoothing warm-up (v10 step 2b): the history use case in the engine.

A monthly pass (window from 1 October) and a longer run (from 25 September) over the same staged readings must
publish the same daily values (DailySeries) for every day of October, exactly and at the four decimals history
stores; the warm-up day itself publishes nothing in the monthly pass. Checked for an all-hours profile (G1-99W5) and
a batch profile whose session crosses midnight into the window's first day (B2-98W10), in both engine passes, at
the fixture's one-minute cadence (the usual collection interval) and in a copy thinned to 15 minutes. A run whose window
starts on the first day of data starts cold and still runs.
"""
import json
import os
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
FIXTURE = os.path.join(HERE, 'fixtures', 'stage-schema2', 'SYN0001')
ENGINE = os.environ.get('NFIT_ENGINE', os.path.join(REPO, 'nfit'))
VM = 'SYNTH_B'
PROFILES = {
    'G1-99W5':  ['-p', '99', '-w', '5', '--decay', 'medium', '--filter-above-perc', '30'],
    'B2-98W10': ['-p', '98', '-w', '10', '-batch', '--decay', 'medium', '--filter-above-perc', '25'],
}


def daily_series(stage, profile, start, end, store):
    """The engine's DailySeries {date: value} for one profile and window, in one pass (store '1' or '0')."""
    work = tempfile.mkdtemp(prefix='nfit-warmup-run-')
    try:
        shutil.copytree(stage, os.path.join(work, 'SYN0001'))
        res = subprocess.run([ENGINE, '-k', '--nmondir', os.path.join(work, 'SYN0001'), '--profile-label', profile, '--vm', VM,
                              '-s', start, '-ed', end] + PROFILES[profile], capture_output=True, text=True, timeout=170,
                             env=dict(os.environ, NFIT_SAMPLE_STORE=store))
        assert res.returncode == 0, res.stderr[-1500:]
        out = json.loads(res.stdout)
        return out['metrics']['physc'][profile]['DailySeries']
    finally:
        shutil.rmtree(work, ignore_errors=True)


class SmoothingWarmupTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.root = tempfile.mkdtemp(prefix='nfit-warmup-')
        cls.thin = os.path.join(cls.root, 'thin', 'SYN0001')
        shutil.copytree(FIXTURE, cls.thin)
        with open(os.path.join(FIXTURE, '.nfit.cache.data')) as src, open(os.path.join(cls.thin, '.nfit.cache.data'), 'w') as dst:
            for n, line in enumerate(src):
                if n == 0 or int(line[14:16]) % 15 == 0:      # the header and the readings at :00, :15, :30, :45
                    dst.write(line)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.root, ignore_errors=True)

    def check(self, stage, profile, store):
        month = daily_series(stage, profile, '2026-10-01', '2026-10-31', store)
        longer = daily_series(stage, profile, '2026-09-25', '2026-10-31', store)
        self.assertNotIn('2026-09-30', month, 'the warm-up day publishes nothing')
        self.assertTrue(month)
        for day, value in month.items():
            self.assertEqual(value, longer[day], '%s %s pass %s: exact' % (profile, day, store))
            self.assertEqual(round(value, 4), round(longer[day], 4))
        return month

    def test_one_minute_both_passes(self):
        for profile in PROFILES:
            columnar = self.check(FIXTURE, profile, '1')
            self.assertEqual(columnar, self.check(FIXTURE, profile, '0'), profile + ': the two passes agree')

    def test_fifteen_minutes(self):
        self.check(self.thin, 'G1-99W5', '1')

    def test_cold_start_on_the_first_day_of_data(self):
        first = daily_series(FIXTURE, 'G1-99W5', '2026-09-20', '2026-09-25', '1')
        self.assertIn('2026-09-21', first)


if __name__ == '__main__':
    unittest.main()
