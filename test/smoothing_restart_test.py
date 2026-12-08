#!/usr/bin/env python3
"""Smoothing continuity (v10 step 2), end to end.

The synthetic schema-2 fixture is copied with readings of one LPAR removed: one missing reading (bridged), two missing
readings (the smoothing restarts), four hours sampled every 15 minutes (a coarser stretch, read at its own cadence)
and a 90-minute outage. nfit-profile then runs in both engine passes (sample store and text); every profile value must
agree between them, and the LPAR's O1, G4 and B2 values must equal dev/nfit-vm-trace's independent recomputation.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
FIXTURE = os.path.join(HERE, 'fixtures', 'stage-schema2', 'SYN0001')
PROFILE = os.environ.get('NFIT_PROFILE', os.path.join(REPO, 'nfit-profile'))
ENGINE = os.environ.get('NFIT_ENGINE', os.path.join(REPO, 'nfit'))
TRACE = os.path.join(REPO, 'dev', 'nfit-vm-trace')
VM = 'SYNTH_B'


def removed(ts):
    """Whether a reading of the LPAR is taken out of the copy (minute of the timestamp)."""
    day, hhmm = ts[:10], ts[11:16]
    if day == '2026-10-06':
        return hhmm == '10:30'                                   # one missing reading: bridged
    if day == '2026-10-07':
        return hhmm in ('10:30', '10:31')                        # two missing readings: restarts
    if day == '2026-10-08':
        return '09:00' <= hhmm < '13:00' and int(hhmm[3:]) % 15 != 0   # a 15-minute stretch
    if day == '2026-10-09':
        return '11:00' <= hhmm < '12:30'                         # an outage
    return False


def values(profiles_text):
    """{(lpar, profile): Initial Base PhysC for Profile} of a profiles file."""
    out = {}
    for part in re.split(r'^# (?:5\. LPAR Detail|Rationale for VM): ', profiles_text, flags=re.M)[1:]:
        vm = part.split('\n', 1)[0].strip()
        for block in part.split('Profile Processed')[1:]:
            name = block.lstrip(' :').split()[0]
            v = re.search(r'Initial Base PhysC for Profile\s*:\s*([0-9.]+)', block)
            if v:
                out[(vm, name)] = float(v.group(1))
    return out


class SmoothingRestartTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.root = tempfile.mkdtemp(prefix='nfit-smoothing-')
        cls.stage = os.path.join(cls.root, 'SYN0001')
        shutil.copytree(FIXTURE, cls.stage)
        with open(os.path.join(FIXTURE, '.nfit.cache.data')) as src, open(os.path.join(cls.stage, '.nfit.cache.data'), 'w') as dst:
            for line in src:
                f = line.split(',', 2)
                if len(f) > 1 and f[1] == VM and removed(f[0]):
                    continue
                dst.write(line)
        cls.runs = {store: cls.run_app(store) for store in ('1', '0')}

    @classmethod
    def run_app(cls, store):
        app = os.path.join(cls.root, 'app' + store)
        for d in ('etc', 'stage', 'output', 'history'):
            os.makedirs(os.path.join(app, d))
        shutil.copy(PROFILE, os.path.join(app, 'nfit-profile'))
        shutil.copy(ENGINE, os.path.join(app, 'nfit'))
        shutil.copy(os.path.join(REPO, 'etc', 'nfit.profiles.cfg'), os.path.join(app, 'etc'))
        open(os.path.join(app, 'etc', 'nfit.seasonality.cfg'), 'w').close()
        shutil.copytree(cls.stage, os.path.join(app, 'stage', 'SYN0001'))
        res = subprocess.run([os.path.join(app, 'nfit-profile'), '--nmondir', os.path.join(app, 'stage', 'SYN0001'),
                              '--runq-perc-behavior=match', '--decay-over-states'], cwd=app, capture_output=True, text=True,
                             timeout=170, env=dict(os.environ, NFIT_SAMPLE_STORE=store))
        out = os.path.join(app, 'output')
        profiles = [f for f in os.listdir(out) if f.endswith('.profiles.txt')]
        return {'rc': res.returncode, 'stderr': res.stderr, 'values': values(open(os.path.join(out, profiles[0])).read()) if profiles else {}}

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.root, ignore_errors=True)

    def trace(self, profile):
        out = subprocess.run([sys.executable, TRACE, '--stage', self.stage, '--vm', VM, '--profile', profile],
                             capture_output=True, text=True, timeout=170).stdout
        return float(re.search(r'State 1: \S+ = ([0-9.]+) cores', out).group(1))

    def test_runs(self):
        for store, r in self.runs.items():
            self.assertEqual(r['rc'], 0, store + ': ' + r['stderr'][-1500:])
            self.assertTrue(r['values'])

    def test_both_passes_agree(self):
        self.assertEqual(self.runs['1']['values'], self.runs['0']['values'])

    def test_the_engine_matches_the_independent_trace(self):
        for profile in ('O1-99W5', 'G4-90W15', 'B2-98W10'):
            self.assertAlmostEqual(self.runs['1']['values'][(VM, profile)], self.trace(profile), places=4, msg=profile)


if __name__ == '__main__':
    unittest.main()
