#!/usr/bin/env python3
"""Credible peak per calendar (v10 step 3), end to end.

nfit-profile runs on the synthetic fixture with the site's time zone. For each LPAR the profiles file must state, in
every O and B block, the credible peak of the profile's own hours, equal to dev/nfit-vm-trace's independent
recomputation (--peak-windows: online weekdays, batch hours), with the all-hours peak beside it; the CSV's Credible
Peak stays the all-hours value; and the rationale names the hours of the peak-throughput floor.
"""
import csv
import glob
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


class CrediblePeakViewsTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.root = tempfile.mkdtemp(prefix='nfit-peak-views-')
        for d in ('etc', 'stage', 'output', 'history'):
            os.makedirs(os.path.join(cls.root, d))
        shutil.copy(PROFILE, os.path.join(cls.root, 'nfit-profile'))
        shutil.copy(ENGINE, os.path.join(cls.root, 'nfit'))
        shutil.copy(os.path.join(REPO, 'etc', 'nfit.profiles.cfg'), os.path.join(cls.root, 'etc'))
        open(os.path.join(cls.root, 'etc', 'nfit.seasonality.cfg'), 'w').close()
        with open(os.path.join(cls.root, 'etc', 'nfit.vms.cfg'), 'w') as fh:
            fh.write('[GLOBAL]\ntimezone = %s\n' % ZONE)
        cls.stage = os.path.join(cls.root, 'stage', 'SYN0001')
        shutil.copytree(FIXTURE, cls.stage)
        with open(os.path.join(cls.stage, '.nfit.cache.manifest'), 'a') as fh:
            fh.write('timestamp_clock: UTC\n')
        res = subprocess.run([os.path.join(cls.root, 'nfit-profile'), '--nmondir', cls.stage, '--runq-perc-behavior=match',
                              '--decay-over-states'], cwd=cls.root, capture_output=True, text=True, timeout=170)
        cls.rc, cls.stderr = res.returncode, res.stderr
        out = os.path.join(cls.root, 'output')
        cls.profiles = ''.join(open(f).read() for f in glob.glob(os.path.join(out, '*.profiles.txt')))
        sized = [f for f in glob.glob(os.path.join(out, '*.csv')) if '.capacity-plan.' not in f and 'footprint' not in f]
        cls.csv = {r['VM']: r for r in csv.DictReader(open(sized[0]))} if sized else {}

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.root, ignore_errors=True)

    def windows(self, vm):
        out = subprocess.run([sys.executable, TRACE, '--stage', self.stage, '--vm', vm, '--profile', 'O1-99W5', '--tz', ZONE,
                              '--local-hours', '--peak-windows'], capture_output=True, text=True, timeout=170).stdout
        get = lambda label: float(re.search(r'^  %s.*?: state 1 ([0-9.]+)' % label, out, re.M).group(1))
        return {'all': get('all hours'), 'online': get('online weekdays'), 'batch': get('batch hours')}

    def section(self, vm):
        part = re.split(r'^# (?:5\. LPAR Detail|Rationale for VM): ', self.profiles, flags=re.M)
        return re.sub(r'\s+', ' ', next(p for p in part if p.startswith(vm + '\n')))

    def test_runs(self):
        self.assertEqual(self.rc, 0, self.stderr[-1500:])

    def test_each_profile_states_the_credible_peak_of_its_own_hours(self):
        for vm in ('SYNTH_A', 'SYNTH_B'):
            want, text = self.windows(vm), self.section(vm)
            for hours, label in (('online', r'online hours \(08:00-17:00 Africa/Johannesburg\), weekdays only'),
                                 ('batch', r'batch hours \(18:00-06:00 Africa/Johannesburg\)')):
                found = re.findall(r'Credible Peak of the Profile Hours : ([0-9.]+) cores on %s \(all hours ([0-9.]+) cores\)' % label, text)
                self.assertTrue(found, '%s %s' % (vm, hours))
                for own, all_hours in found:
                    self.assertAlmostEqual(float(own), want[hours], places=4, msg='%s %s' % (vm, hours))
                    self.assertAlmostEqual(float(all_hours), want['all'], places=4)

    def test_the_csv_keeps_the_all_hours_credible_peak(self):
        for vm in ('SYNTH_A', 'SYNTH_B'):
            self.assertAlmostEqual(float(self.csv[vm]['Credible Peak']), self.windows(vm)['all'], places=2)

    def test_the_peak_throughput_floor_names_its_hours(self):
        text = self.section('SYNTH_B')
        self.assertRegex(text, r'Peak-throughput protection: credible peak [0-9.]+ cores on online hours')
        self.assertRegex(text, r'On all hours \(credible peak [0-9.]+ cores\) the floor is \d+ VPs')


if __name__ == '__main__':
    unittest.main()
