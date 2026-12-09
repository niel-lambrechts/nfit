#!/usr/bin/env python3
"""Growth on operating days (v10 step 5), end to end in the engine.

The growth trend takes one value per operating day on the site's clock (a batch night on the date it started), a day
kept where it holds at least 75% of the readings its calendar expects. On the synthetic fixture with the site's time
zone, the number of days kept and left out must equal an independent count from the staged readings, for all hours,
batch and weekday online hours, in both engine passes. Copies of the fixture with a falling and a rising load check
the rules of the adjustment: a falling trend is reported and not applied; a rising one is capped at 15%.
"""
import collections
import datetime
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
FIXTURE = os.path.join(HERE, 'fixtures', 'stage-schema2', 'SYN0001')
ENGINE = os.environ.get('NFIT_ENGINE', os.path.join(REPO, 'nfit'))
ZONE = 'Africa/Johannesburg'
VM = 'SYNTH_B'
WINDOW = 10
PROFILES = {
    'G1': ['-p', '99', '-w', str(WINDOW), '--decay', 'medium'],
    'B2': ['-p', '98', '-w', str(WINDOW), '-batch', '--decay', 'medium'],
    'O1': ['-p', '99', '-w', str(WINDOW), '-online', '-no-weekends', '--decay', 'medium'],
}
GROWTH = ['--decay-over-states', '--enable-growth-prediction', '--max-growth-inflation-percent', '15']


def staged(root, name, factor):
    """A copy of the fixture with SYNTH_B's PhysC and PhysB scaled by factor(t), t from 0 to 1 over the data."""
    stage = os.path.join(root, name, 'SYN0001')
    shutil.copytree(FIXTURE, stage)
    with open(os.path.join(stage, '.nfit.cache.manifest'), 'a') as fh:
        fh.write('timestamp_clock: UTC\n')
    if factor is None:
        return stage
    first, last = datetime.datetime(2026, 9, 20, 21, 7), datetime.datetime(2026, 11, 4, 21, 7)
    span = (last - first).total_seconds()
    with open(os.path.join(FIXTURE, '.nfit.cache.data')) as src, open(os.path.join(stage, '.nfit.cache.data'), 'w') as dst:
        dst.write(next(src))
        for line in src:
            f = line.rstrip('\n').split(',')
            if f[1] == VM:
                k = factor((datetime.datetime.strptime(f[0], '%Y-%m-%d %H:%M:%S') - first).total_seconds() / span)
                f[2] = '%.4f' % (float(f[2]) * k)
                if f[4]:
                    f[4] = '%.4f' % (float(f[4]) * k)
            dst.write(','.join(f) + '\n')
    return stage


def growth(stage, profile, store):
    work = tempfile.mkdtemp(prefix='nfit-growth-run-')
    try:
        shutil.copytree(stage, os.path.join(work, 'SYN0001'))
        res = subprocess.run([ENGINE, '-k', '--nmondir', os.path.join(work, 'SYN0001'), '--profile-label', profile, '--vm', VM,
                              '--local-timezone', ZONE] + PROFILES[profile] + GROWTH,
                             capture_output=True, text=True, timeout=170, env=dict(os.environ, NFIT_SAMPLE_STORE=store))
        assert res.returncode == 0, res.stderr[-1500:]
        m = json.loads(res.stdout)['metrics']['physc'][profile]
        return float(m['GrowthAdj']), float(m['BaseValue']), m['growthRationale']
    finally:
        shutil.rmtree(work, ignore_errors=True)


def operating_days(profile):
    """(kept, dropped): readings per operating day, less the smoothing seed of each session, against 75% of the day."""
    zone = ZoneInfo(ZONE)
    count, sessions, last = collections.Counter(), collections.Counter(), None
    with open(os.path.join(FIXTURE, '.nfit.cache.data')) as fh:
        next(fh)
        for line in fh:
            f = line.split(',')
            if f[1] != VM:
                continue
            utc = datetime.datetime.strptime(f[0], '%Y-%m-%d %H:%M:%S').replace(tzinfo=datetime.timezone.utc)
            local = utc.astimezone(zone)
            minute = local.hour * 60 + local.minute
            day = local.date()
            if profile == 'B2':
                if 360 <= minute < 1080:
                    continue
                if minute < 360:
                    day -= datetime.timedelta(days=1)
            elif profile == 'O1' and (not 480 <= minute < 1020 or local.weekday() >= 5):
                continue
            if last is None or (utc - last).total_seconds() > 150:
                sessions[day] += 1
            count[day] += 1
            last = utc
    expected = {'G1': 1440, 'B2': 720, 'O1': 540}[profile]
    kept = sum(1 for d in count if count[d] - sessions[d] * (WINDOW - 1) >= int(expected * 0.75))
    return kept, len(count) - kept


class GrowthOperatingDaysTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.root = tempfile.mkdtemp(prefix='nfit-growth-')
        cls.plain = staged(cls.root, 'plain', None)
        cls.falling = staged(cls.root, 'falling', lambda t: 1.15 - 0.30 * t)
        cls.rising = staged(cls.root, 'rising', lambda t: 0.85 + 0.30 * t)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.root, ignore_errors=True)

    def test_days_kept_on_the_local_clock_both_passes(self):
        for profile in PROFILES:
            kept, dropped = operating_days(profile)
            results = [growth(self.plain, profile, store) for store in ('1', '0')]
            for adj, base, r in results:
                self.assertEqual(r['day_basis'], 'operating')
                self.assertEqual((r['days_kept'], r['days_dropped']), (kept, dropped), profile)
                self.assertEqual(r['sample_points'], kept)
            self.assertEqual(results[0], results[1], profile + ': the two passes agree')

    def test_a_falling_trend_is_reported_not_applied(self):
        for store in ('1', '0'):
            adj, base, r = growth(self.falling, 'G1', store)
            self.assertEqual(r['sen_trend'], 'decreasing')
            self.assertEqual(r['method_used'], 'sen_slope_falling')
            self.assertEqual(adj, 0.0)
            self.assertLess(r['falling_growth_adj'], -0.01)
            self.assertIn('reported and not applied', r['skip_reason'])

    def test_a_rising_trend_is_capped(self):
        adj, base, r = growth(self.rising, 'G1', '1')
        self.assertEqual(r['sen_trend'], 'increasing')
        self.assertEqual(r['method_used'], 'sen_slope')
        self.assertGreater(adj, 0)
        self.assertLessEqual(adj, round(base * 0.15, 4) + 1e-4)


if __name__ == '__main__':
    unittest.main()
