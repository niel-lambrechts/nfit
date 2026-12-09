#!/usr/bin/env python3
"""History runs on operating days (v10 step 6, engine part).

With --operating-day-bounds the engine reads a month by the operating days of the site clock: the warm-up before local
00:00 of the first day, the tail of the last day's night shift, and nothing of another month's days. Each daily value
carries its coverage (observed readings, expected readings, state). Checked on the synthetic fixture:

  - both engine passes give identical daily values, raw daily peaks and coverage (all hours, batch, weekday online);
  - without a time zone, all-hours and online daily values equal today's recorded-date series;
  - month end: a peak at 01:30 local on 1 November belongs to the batch night of 31 October and to the all-hours day of
    1 November, in a monthly run and in a longer run, with the same values;
  - an interrupted month: a day open at the data's end is provisional even with 95% of its readings, and the
    closed days equal the full run's;
  - a cold start: an all-hours day whose smoothing starts at its first reading is complete-seeded; with the warm-up,
    complete.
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
ZONE = ['--local-timezone', 'Africa/Johannesburg']
VM = 'SYNTH_B'
PROFILES = {
    'all':    ['-p', '99', '-w', '5', '--decay', 'medium'],
    'batch':  ['-p', '98', '-w', '10', '-batch', '--decay', 'medium'],
    'online': ['-p', '99', '-w', '5', '-online', '-no-weekends', '--decay', 'medium'],
}


def staged(root, name, keep=None, spike=None):
    """A copy of the fixture; keep(timestamp) selects SYNTH_B's lines, spike = (timestamp, PhysC) replaces one reading."""
    stage = os.path.join(root, name, 'SYN0001')
    shutil.copytree(FIXTURE, stage)
    with open(os.path.join(stage, '.nfit.cache.manifest'), 'a') as fh:
        fh.write('timestamp_clock: UTC\n')
    if keep or spike:
        with open(os.path.join(FIXTURE, '.nfit.cache.data')) as src, open(os.path.join(stage, '.nfit.cache.data'), 'w') as dst:
            dst.write(next(src))
            for line in src:
                f = line.rstrip('\n').split(',')
                if f[1] == VM and keep and not keep(f[0]):
                    continue
                if f[1] == VM and spike and f[0][:16] == spike[0]:
                    f[2] = '%.4f' % spike[1]
                    f[4] = ''
                dst.write(','.join(f) + '\n')
    return stage


def run(stage, view, start, end, store='1', zone=True, bounds=True):
    work = tempfile.mkdtemp(prefix='nfit-opday-run-')
    try:
        shutil.copytree(stage, os.path.join(work, 'SYN0001'))
        res = subprocess.run([ENGINE, '-k', '--nmondir', os.path.join(work, 'SYN0001'), '--vm', VM, '--profile-label', 'X',
                              '-s', start, '-ed', end] + PROFILES[view] + (ZONE if zone else [])
                             + (['--operating-day-bounds'] if bounds else []),
                             capture_output=True, text=True, timeout=170, env=dict(os.environ, NFIT_SAMPLE_STORE=store))
        assert res.returncode == 0, res.stderr[-1500:]
        out = json.loads(res.stdout)
        out = out if isinstance(out, dict) else out[-1]
        m = out['metrics']['physc']['X']
        return {'daily': m.get('DailySeries', {}), 'peak': {x['date']: x['raw_peak_value'] for x in m.get('DailyPeakSeries', [])},
                'coverage': m.get('DailyCoverage', {})}
    finally:
        shutil.rmtree(work, ignore_errors=True)


class OperatingDaysTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.root = tempfile.mkdtemp(prefix='nfit-opday-')
        cls.plain = staged(cls.root, 'plain')
        # 01:30 local on 1 November is 23:30 UTC on 31 October.
        cls.spike = staged(cls.root, 'spike', spike=('2026-10-31 23:30', 15.5))
        # Data to 16:33 local on 15 October (14:33 UTC): 95% of the online day, before its close.
        cls.cut = staged(cls.root, 'cut', keep=lambda ts: ts < '2026-10-15 14:33')
        # Data from 00:00 local on 21 September (22:00 UTC on the 20th): no warm-up before it.
        cls.cold = staged(cls.root, 'cold', keep=lambda ts: ts >= '2026-09-20 22:00')

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.root, ignore_errors=True)

    def test_both_passes_and_complete_days(self):
        for view, days in (('all', 31), ('batch', 31), ('online', 22)):
            columnar = run(self.plain, view, '2026-10-01', '2026-10-31', '1')
            text = run(self.plain, view, '2026-10-01', '2026-10-31', '0')
            self.assertEqual(columnar, text, view + ': the two passes agree')
            self.assertEqual(len(columnar['daily']), days, view)
            self.assertEqual(sorted(columnar['daily']), sorted(columnar['coverage']))
            self.assertEqual({v[2] for v in columnar['coverage'].values()}, {'complete'}, view)
            expected = {'all': 1440, 'batch': 720, 'online': 540}[view]
            self.assertTrue(all(v[:2] == [expected, expected] for v in columnar['coverage'].values()), view)

    def test_without_a_time_zone_the_daily_values_are_unchanged(self):
        for view in ('all', 'online'):
            new = run(self.plain, view, '2026-10-01', '2026-10-31', zone=False)
            old = run(self.plain, view, '2026-10-01', '2026-10-31', zone=False, bounds=False)
            for day in new['daily']:
                self.assertEqual(new['daily'][day], old['daily'][day], '%s %s' % (view, day))
                self.assertEqual(new['peak'][day], old['peak'][day])
            self.assertEqual(old['coverage'], {}, 'no coverage without the bounds')

    def test_month_end(self):
        october = {v: run(self.spike, v, '2026-10-01', '2026-10-31') for v in ('all', 'batch')}
        november = {v: run(self.spike, v, '2026-11-01', '2026-11-30') for v in ('all', 'batch')}
        longer = {v: run(self.spike, v, '2026-10-01', '2026-11-30') for v in ('all', 'batch')}
        self.assertAlmostEqual(october['batch']['peak']['2026-10-31'], 15.5, places=3, msg='the night of the 31st holds it')
        self.assertNotIn('2026-11-01', october['batch']['peak'])
        self.assertLess(october['all']['peak']['2026-10-31'], 15.5, 'the all-hours 31st does not')
        self.assertAlmostEqual(november['all']['peak']['2026-11-01'], 15.5, places=3, msg='the all-hours 1st does')
        self.assertLess(november['batch']['peak']['2026-11-01'], 15.5, 'the night of the 1st does not')
        self.assertNotIn('2026-10-31', november['batch']['daily'])
        for view in ('all', 'batch'):
            for month in (october, november):
                for key in ('daily', 'peak', 'coverage'):
                    for day, value in month[view][key].items():
                        self.assertEqual(value, longer[view][key][day], '%s %s %s: monthly = longer run' % (view, key, day))

    def test_an_interrupted_month(self):
        full = {v: run(self.plain, v, '2026-10-01', '2026-10-31') for v in PROFILES}
        for store in ('1', '0'):
            cut = {v: run(self.cut, v, '2026-10-01', '2026-10-31', store) for v in PROFILES}
            self.assertEqual(cut['online']['coverage']['2026-10-15'][2], 'provisional', 'open online day')
            self.assertEqual(cut['all']['coverage']['2026-10-15'][2], 'provisional', 'open all-hours day')
            self.assertEqual(cut['batch']['coverage']['2026-10-14'][2], 'complete', 'the night of the 14th closed at 06:00')
            self.assertGreaterEqual(cut['online']['coverage']['2026-10-15'][0], 0.95 * 540,
                                    'the open online day has 95% of its readings')
            for view in PROFILES:
                closed = [d for d, c in cut[view]['coverage'].items() if c[2] != 'provisional']
                self.assertTrue(closed)
                for day in closed:
                    self.assertEqual(cut[view]['daily'][day], full[view]['daily'][day], '%s %s' % (view, day))
                    self.assertEqual(cut[view]['coverage'][day], full[view]['coverage'][day])

    def test_a_cold_start(self):
        cold = run(self.cold, 'all', '2026-09-21', '2026-09-30')
        warm = run(self.plain, 'all', '2026-09-21', '2026-09-30')
        self.assertEqual(cold['coverage']['2026-09-21'][2], 'complete-seeded')
        self.assertEqual(warm['coverage']['2026-09-21'][2], 'complete')
        self.assertEqual(cold['coverage']['2026-09-22'][2], 'complete')
        batch = run(self.cold, 'batch', '2026-09-21', '2026-09-30')
        self.assertEqual(batch['coverage']['2026-09-21'][2], 'complete', 'a session view opens at 18:00')


if __name__ == '__main__':
    unittest.main()
