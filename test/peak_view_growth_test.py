#!/usr/bin/env python3
"""The credible-peak views take no growth (v10, 9 December 2026).

The Peak_P-99W1 profile is a measurement: the engine applies no growth to it. Its views on other hours
(Peak_P-99W1@<hours>, v10 step 3) are the same measurement, but the engine matched the name exactly and so added the
growth of a rising trend to them: on the v10-set acceptance cycle a batch view stood up to 25% above every reading of
its hours. On a series that rises day by day, a profile with the same flags takes growth, the views take none, and a
view's value is its base value. The results cache format moves to 8, so that no value stored the old way is served.
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
FIXTURE = os.path.join(HERE, 'fixtures', 'stage-schema2', 'SYN0001')
ENGINE = os.environ.get('NFIT_ENGINE', os.path.join(REPO, 'nfit'))
FLAGS = ['-p', '99.75', '-w', '1', '--filter-above-perc', '30', '--decay', 'high', '--decay-over-states',
         '--enable-growth-prediction', '--max-growth-inflation-percent', '15']
DAYS = 42


def rising_stage(root):
    """One LPAR for 42 days at one-minute intervals: a level rising 2% a day, highest in the evening."""
    stage = os.path.join(root, 'SYN0001')
    os.makedirs(stage)
    for name in ('.nfit.cache.manifest', '.nfit_stage_id'):
        shutil.copy(os.path.join(FIXTURE, name), stage)
    start = datetime(2026, 9, 7, tzinfo=timezone.utc)
    with open(os.path.join(stage, '.nfit.cache.data'), 'w') as fh:
        fh.write('Timestamp,VMName,PhysC,RunQ,PhysB,FreqPct\n')
        for minute in range(DAYS * 1440):
            t = start + timedelta(minutes=minute)
            day, hour = minute // 1440, t.hour
            level = (2.0 + (1.5 if 18 <= hour or hour < 4 else 0.0)) * (1 + 0.02 * day) + 0.05 * ((minute * 7919) % 13) / 13
            fh.write('%s,VMG,%.4f,%.2f,%.4f,100.0\n' % (t.strftime('%Y-%m-%d %H:%M:%S'), level, level * 1.5, level * 0.4))
    with open(os.path.join(FIXTURE, '.nfit.cache.states')) as fh:
        state = json.load(fh)['SYNTH_A'][0]
    state = dict(state, start_epoch=int(start.timestamp()), end_epoch=int((start + timedelta(days=DAYS)).timestamp()) - 1, duration_days=DAYS)
    with open(os.path.join(stage, '.nfit.cache.states'), 'w') as fh:
        json.dump({'VMG': [state]}, fh)
    return stage


def engine(stage, label, extra=()):
    res = subprocess.run([ENGINE, '-k', '--nmondir', stage, '--profile-label', label, '--vm', 'VMG'] + FLAGS + list(extra),
                         capture_output=True, text=True, timeout=170, env=dict(os.environ, NFIT_SAMPLE_STORE='0'))
    assert res.returncode == 0, res.stderr[-1500:]
    obj, _ = json.JSONDecoder().raw_decode(res.stdout.strip())
    return obj['metrics']['physc'][label]


class PeakViewGrowthTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.root = tempfile.mkdtemp(prefix='nfit-view-growth-')
        cls.stage = rising_stage(cls.root)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.root, ignore_errors=True)

    def test_a_profile_on_the_same_hours_takes_growth(self):
        got = engine(self.stage, 'B1-99W5', ['-batch'])
        self.assertGreater(float(got['GrowthAdj']), 0.01, 'the series rises: a profile with these flags takes growth')

    def test_the_views_take_no_growth(self):
        for label, extra in (('Peak_P-99W1@batch', ['-batch']), ('Peak_P-99W1@online+no-weekends', ['-online', '-no-weekends'])):
            got = engine(self.stage, label, extra)
            self.assertEqual(float(got['GrowthAdj']), 0.0, label)
            self.assertAlmostEqual(float(got['FinalValue']), float(got['BaseValue']), places=4, msg=label)

    def test_nor_does_the_peak_profile(self):
        got = engine(self.stage, 'Peak_P-99W1')
        self.assertEqual(float(got['GrowthAdj']), 0.0)

    def test_no_result_stored_before_the_change_is_served(self):
        with open(os.path.join(REPO, 'nfit')) as fh:
            version = int(re.search(r'^my \$L2_CACHE_FORMAT_VERSION = (\d+);', fh.read(), re.M).group(1))
        self.assertGreaterEqual(version, 8)


if __name__ == '__main__':
    unittest.main()
