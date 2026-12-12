#!/usr/bin/env python3
"""Profile hours on the site's local clock (v10 QA-1), end to end.

nfit-profile is run on the synthetic schema-2 fixture (UTC timestamps) in a
scratch application root, with and without `timezone` in nfit.vms.cfg. The
O1-99W5 value before growth must equal the independent recomputation of
dev/nfit-vm-trace on the same clock; all-hours profiles must not move; the
rationale header states the clock; a cache without a clock marker keeps its
hours as recorded.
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


def base_value(profiles_text, vm, profile):
    """'Initial Base PhysC for Profile' of one profile of one LPAR in a profiles file."""
    # The LPAR's section, under either set of rationale titles (published or working).
    m = re.search(r'^# (?:5\. LPAR Detail|Rationale for VM): %s\s*$' % re.escape(vm), profiles_text, re.M)
    part = re.split(r'^# (?:5\. LPAR Detail|Rationale for VM): ', profiles_text[m.end():], maxsplit=1, flags=re.M)[0]
    block = part.split('Profile Processed')
    for b in block:
        if b.lstrip(' :').startswith(profile):
            m = re.search(r'Initial Base PhysC for Profile\s*:\s*([0-9.]+)', b)
            return float(m.group(1)) if m else None
    return None


class LocalHoursProfileTest(unittest.TestCase):

    @classmethod
    def run_profile(cls, vms_cfg, marker):
        root = tempfile.mkdtemp(prefix='nfit-local-hours-')
        for d in ('etc', 'stage', 'output', 'history'):
            os.makedirs(os.path.join(root, d), exist_ok=True)
        shutil.copy(PROFILE, os.path.join(root, 'nfit-profile'))
        shutil.copy(ENGINE, os.path.join(root, 'nfit'))
        shutil.copy(os.path.join(REPO, 'etc', 'nfit.profiles.cfg'), os.path.join(root, 'etc'))
        # This clock test has no seasonal events and needs no site calendar.
        open(os.path.join(root, 'etc', 'nfit.seasonality.cfg'), 'w').close()
        if vms_cfg is not None:
            with open(os.path.join(root, 'etc', 'nfit.vms.cfg'), 'w') as fh:
                fh.write(vms_cfg)
        stage = os.path.join(root, 'stage', 'SYN0001')
        shutil.copytree(FIXTURE, stage)
        if marker:
            with open(os.path.join(stage, '.nfit.cache.manifest'), 'a') as fh:
                fh.write('timestamp_clock: UTC\n')
        res = subprocess.run([os.path.join(root, 'nfit-profile'), '--nmondir', stage, '--runq-perc-behavior=match',
                              '--decay-over-states'], cwd=root, capture_output=True, text=True, timeout=170)
        out = os.path.join(root, 'output')
        logs = [f for f in os.listdir(out) if f.endswith('.log')]
        profiles = [f for f in os.listdir(out) if f.endswith('.profiles.txt')]
        text = {'rc': res.returncode, 'stderr': res.stderr,
                'log': open(os.path.join(out, logs[0])).read() if logs else '',
                'profiles': open(os.path.join(out, profiles[0])).read() if profiles else '',
                'stage': stage, 'root': root}
        return text

    @classmethod
    def setUpClass(cls):
        cls.local = cls.run_profile('[GLOBAL]\ntimezone = Africa/Johannesburg\n', marker=True)
        cls.utc = cls.run_profile(None, marker=True)
        cls.unmarked = cls.run_profile('[GLOBAL]\ntimezone = Africa/Johannesburg\n', marker=False)

    @classmethod
    def tearDownClass(cls):
        for r in (cls.local, cls.utc, cls.unmarked):
            shutil.rmtree(r['root'], ignore_errors=True)

    def trace(self, stage, profile, local):
        args = [sys.executable, TRACE, '--stage', stage, '--vm', 'SYNTH_B', '--profile', profile, '--tz', 'Africa/Johannesburg']
        if local:
            args.append('--local-hours')
        out = subprocess.run(args, capture_output=True, text=True, timeout=170).stdout
        return float(re.search(r'State 1: \S+ = ([0-9.]+) cores', out).group(1))

    def test_runs(self):
        for r in (self.local, self.utc, self.unmarked):
            self.assertEqual(r['rc'], 0, r['stderr'][-2000:])

    def test_header_states_the_clock(self):
        pad = '\n' + ' ' * 29
        self.assertIn('Profile Hours          : local time, Africa/Johannesburg (nfit.vms.cfg [GLOBAL])' + pad
                      + "the staged times are UTC (the staged data's manifest)\n", self.local['log'])
        self.assertIn('Profile Hours          : UTC: no time zone is set (timezone in nfit.vms.cfg)' + pad
                      + "the staged times are UTC (the staged data's manifest)\n", self.utc['log'])
        self.assertIn('Profile Hours          : as recorded: the clock of the staged times is not established' + pad
                      + '(set cache_clock in nfit.vms.cfg)\n', self.unmarked['log'])

    def test_online_profile_on_local_hours_matches_the_independent_trace(self):
        got = base_value(self.local['profiles'], 'SYNTH_B', 'O1-99W5')
        self.assertAlmostEqual(got, self.trace(self.local['stage'], 'O1-99W5', True), places=4)

    def test_without_a_zone_or_marker_the_hours_are_unchanged(self):
        want = self.trace(self.utc['stage'], 'O1-99W5', False)
        self.assertAlmostEqual(base_value(self.utc['profiles'], 'SYNTH_B', 'O1-99W5'), want, places=4)
        self.assertAlmostEqual(base_value(self.unmarked['profiles'], 'SYNTH_B', 'O1-99W5'), want, places=4)

    def test_all_hours_profiles_do_not_move(self):
        # The planning profile (G3-95W15) is derived in the log, not the profiles file: another all-hours profile.
        value = base_value(self.local['profiles'], 'SYNTH_B', 'G4-90W15')
        self.assertIsNotNone(value)
        self.assertEqual(value, base_value(self.utc['profiles'], 'SYNTH_B', 'G4-90W15'))


if __name__ == '__main__':
    unittest.main()
