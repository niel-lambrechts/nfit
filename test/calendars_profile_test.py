#!/usr/bin/env python3
"""Calendars of the profile hours (v10 step 1b), end to end.

nfit-profile runs on the synthetic schema-2 fixture (UTC timestamps, site time zone Africa/Johannesburg) in scratch
application roots:
  - a profile with its own configured calendar gives the value dev/nfit-vm-trace recomputes on that calendar;
  - a configured calendar that admits exactly the standard online weekday hours behaves as the standard flags;
  - an LPAR's online_calendar and batch_calendar (a shift) replace its O and B hours, and no other LPAR's;
  - a managed-system default rebinds every LPAR without its own setting;
  - an invalid calendar setting stops the run before any analysis.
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
ZONE = 'Africa/Johannesburg'

with open(os.path.join(REPO, 'etc', 'nfit.profiles.cfg')) as fh:
    TRACKED = fh.read()
O1_FLAGS = re.search(r'^\[O1-99W5\]\s*\nnfit_flags\s*=\s*(.*)$', TRACKED, re.M).group(1)
PLAIN_FLAGS = re.sub(r'\s-(?:online|no-weekends)\b', '', O1_FLAGS)
EXTRA_PROFILES = """
[calendar:day7]
hours = 07:00-19:00
days  = mon-sun

[calendar:office]
hours = 08:00-17:00
days  = mon-fri

[Z1-99W5]
calendar   = day7
nfit_flags = %s

[Z2-99W5]
calendar   = office
nfit_flags = %s
""" % (PLAIN_FLAGS, PLAIN_FLAGS)


def base_value(profiles_text, vm, profile):
    """'Initial Base PhysC for Profile' of one profile of one LPAR in a profiles file."""
    m = re.search(r'^# (?:5\. LPAR Detail|Rationale for VM): %s\s*$' % re.escape(vm), profiles_text, re.M)
    part = re.split(r'^# (?:5\. LPAR Detail|Rationale for VM): ', profiles_text[m.end():], maxsplit=1, flags=re.M)[0]
    for b in part.split('Profile Processed'):
        if b.lstrip(' :').startswith(profile + '\n') or b.lstrip(' :').startswith(profile + ' '):
            v = re.search(r'Initial Base PhysC for Profile\s*:\s*([0-9.]+)', b)
            return float(v.group(1)) if v else None
    return None


def run_app(vms_cfg, profiles_extra=''):
    root = tempfile.mkdtemp(prefix='nfit-calendars-')
    for d in ('etc', 'stage', 'output', 'history'):
        os.makedirs(os.path.join(root, d), exist_ok=True)
    shutil.copy(PROFILE, os.path.join(root, 'nfit-profile'))
    shutil.copy(ENGINE, os.path.join(root, 'nfit'))
    with open(os.path.join(root, 'etc', 'nfit.profiles.cfg'), 'w') as fh:
        fh.write(TRACKED + profiles_extra)
    open(os.path.join(root, 'etc', 'nfit.seasonality.cfg'), 'w').close()
    with open(os.path.join(root, 'etc', 'nfit.vms.cfg'), 'w') as fh:
        fh.write('[GLOBAL]\ntimezone = %s\n' % ZONE + vms_cfg)
    stage = os.path.join(root, 'stage', 'SYN0001')
    shutil.copytree(FIXTURE, stage)
    with open(os.path.join(stage, '.nfit.cache.manifest'), 'a') as fh:
        fh.write('timestamp_clock: UTC\n')
    res = subprocess.run([os.path.join(root, 'nfit-profile'), '--nmondir', stage, '--runq-perc-behavior=match', '--decay-over-states'],
                         cwd=root, capture_output=True, text=True, timeout=170)
    out = os.path.join(root, 'output')
    profiles = [f for f in os.listdir(out) if f.endswith('.profiles.txt')]
    return {'rc': res.returncode, 'stderr': res.stderr, 'root': root, 'stage': stage,
            'profiles': open(os.path.join(out, profiles[0])).read() if profiles else ''}


def trace(stage, vm, profile, hours=None, days=None):
    args = [sys.executable, TRACE, '--stage', stage, '--vm', vm, '--profile', profile, '--tz', ZONE, '--local-hours']
    if hours:
        args += ['--hours', hours, '--days', days]
    out = subprocess.run(args, capture_output=True, text=True, timeout=170).stdout
    return float(re.search(r'State 1: \S+ = ([0-9.]+) cores', out).group(1))


class CalendarsProfileTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.runs = {
            'profiles': run_app('', EXTRA_PROFILES),
            'rebound': run_app('[CALENDAR:day7]\nhours = 07:00-19:00\ndays = mon-sun\n\n[CALENDAR:night]\nhours = 22:00-06:00\n'
                               'days = mon-fri\n\n[SYNTH_B]\nonline_calendar = day7\nbatch_calendar = night\n'),
            'default': run_app('online_calendar = day7\n\n[CALENDAR:day7]\nhours = 07:00-19:00\ndays = mon-sun\n'),
            'tracked': run_app('[SYNTH_B]\nonline_calendar = online-7day\n'),
        }

    @classmethod
    def tearDownClass(cls):
        for r in cls.runs.values():
            shutil.rmtree(r['root'], ignore_errors=True)

    def value(self, run, vm, profile):
        return base_value(self.runs[run]['profiles'], vm, profile)

    def test_runs(self):
        for name, r in self.runs.items():
            self.assertEqual(r['rc'], 0, name + ': ' + r['stderr'][-2000:])

    def test_a_profile_with_its_own_calendar_matches_the_trace(self):
        r = self.runs['profiles']
        self.assertAlmostEqual(self.value('profiles', 'SYNTH_B', 'Z1-99W5'),
                               trace(r['stage'], 'SYNTH_B', 'O1-99W5', '07:00-19:00', 'mon-sun'), places=4)

    def test_a_calendar_of_the_standard_hours_is_the_standard_profile(self):
        for vm in ('SYNTH_A', 'SYNTH_B'):
            self.assertEqual(self.value('profiles', vm, 'Z2-99W5'), self.value('profiles', vm, 'O1-99W5'), vm)

    def test_an_lpars_own_calendars_replace_its_online_and_batch_hours(self):
        r = self.runs['rebound']
        self.assertAlmostEqual(self.value('rebound', 'SYNTH_B', 'O1-99W5'),
                               trace(r['stage'], 'SYNTH_B', 'O1-99W5', '07:00-19:00', 'mon-sun'), places=4)
        self.assertAlmostEqual(self.value('rebound', 'SYNTH_B', 'B2-98W10'),
                               trace(r['stage'], 'SYNTH_B', 'B2-98W10', '22:00-06:00', 'mon-fri'), places=4)

    def test_other_lpars_and_all_hours_profiles_keep_their_hours(self):
        self.assertEqual(self.value('rebound', 'SYNTH_A', 'O1-99W5'), self.value('profiles', 'SYNTH_A', 'O1-99W5'))
        self.assertIsNotNone(self.value('rebound', 'SYNTH_B', 'G4-90W15'))
        self.assertEqual(self.value('rebound', 'SYNTH_B', 'G4-90W15'), self.value('profiles', 'SYNTH_B', 'G4-90W15'))

    def test_the_tracked_seven_day_online_calendar(self):
        # online-7day (nfit.profiles.cfg) is the standard online hours on every day: the -online flag without -no-weekends.
        r = self.runs['tracked']
        self.assertAlmostEqual(self.value('tracked', 'SYNTH_B', 'O1-99W5'),
                               trace(r['stage'], 'SYNTH_B', 'O1-99W5', '08:00-17:00', 'mon-sun'), places=4)
        self.assertRegex(re.sub(r'\s+', ' ', r['profiles']),
                         r"Profile Hours : online hours \(08:00-17:00 Africa/Johannesburg\) \(this LPAR's own; nfit\.vms\.cfg\)")

    def test_a_managed_system_default_rebinds_every_lpar(self):
        for vm in ('SYNTH_A', 'SYNTH_B'):
            self.assertEqual(self.value('default', vm, 'O1-99W5'), self.value('profiles', vm, 'Z1-99W5'), vm)


class CalendarErrorsTest(unittest.TestCase):
    """An invalid calendar setting stops the run with the setting named; nothing is analysed."""

    def refused(self, vms_cfg, profiles_extra, expect):
        r = run_app(vms_cfg, profiles_extra)
        try:
            self.assertEqual(r['rc'], 2, r['stderr'][-1500:])
            self.assertIn(expect, r['stderr'])
            self.assertEqual(r['profiles'], '')
        finally:
            shutil.rmtree(r['root'], ignore_errors=True)

    def test_errors(self):
        self.refused('[SYNTH_B]\nonline_calendar = nowhere\n', '', 'online_calendar = nowhere: the calendar is not defined')
        self.refused('', '\n[calendar:x]\nhours = 08:00-17:00\ndays = mon-fri\n\n[Z3-99W5]\ncalendar = x\nnfit_flags = %s\n' % O1_FLAGS,
                     'give its hours one way')
        self.refused('[CALENDAR:day7]\nhours = 07:00-19:00\ndays = mon-sun\n', EXTRA_PROFILES,
                     "calendar 'day7' is defined in both nfit.profiles.cfg and nfit.vms.cfg")
        self.refused('[CALENDAR:bad]\nhours = 08:00-25:00\ndays = mon-fri\n', '', "'08:00-25:00' is not a range of hours")
        self.refused('[CALENDAR:bad]\nhours = 08:00-12:00, 11:00-13:00\ndays = mon-fri\n', '', 'overlaps another range')


if __name__ == '__main__':
    unittest.main()
