#!/usr/bin/env python3
"""Credible peak per calendar (v10 step 3), end to end.

nfit-profile runs on the synthetic fixture with the site's time zone. For each LPAR the profiles file must state, in
every O and B block, the credible peak of the profile's own hours, equal to dev/nfit-vm-trace's independent
recomputation (--peak-windows: online weekdays, batch hours), with the all-hours peak beside it; the CSV's Credible
Peak stays the all-hours value; the rationale names the hours of the peak-throughput floor; and the saved plan holds
every view's peak per LPAR and, per profile, the view its entitlement read and the hours that set its VP floor.
"""
import csv
import glob
import json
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
        plans = glob.glob(os.path.join(out, '*.proposal.*.json'))
        cls.plan = json.load(open(plans[0])) if plans else {}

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

    def test_the_peak_coverage_basis_names_the_peak_the_floor_started_from(self):
        # The yield-aware floor starts from the credible peak of the profile's own hours: the statement names that
        # peak (the one the throughput basis reads), and its hours where they are not all hours.
        pairs = re.findall(r'Peak coverage basis: [0-9.]+ cores \(yield-aware active-core floor from a Credible Measured '
                           r'Peak of ([0-9.]+) cores(\)\.|\n\s+on [^\n]+\)\.)\n\s+Throughput basis: [0-9.]+ threads/core at a '
                           r'([0-9.]+)-core peak', self.profiles)
        self.assertTrue(pairs, 'no peak coverage statement')
        for stated, hours, used in pairs:
            self.assertEqual(stated, used)
        self.assertTrue(any('online hours' in hours for _, hours, _ in pairs), 'an online profile names its hours')

    def test_the_saved_plan_holds_every_view_per_lpar(self):
        views = {'Peak_P-99W1': ('all', 'none', 'all hours'),
                 'Peak_P-99W1@online+no-weekends': ('online', 'online+no-weekends', 'online hours'),
                 'Peak_P-99W1@batch': ('batch', 'batch', 'batch hours')}
        for vm in ('SYNTH_A', 'SYNTH_B'):
            want = self.windows(vm)
            got = {v['view']: v for v in self.plan['members'][vm]['crediblePeaks']}
            self.assertEqual(sorted(got), sorted(views), vm)
            for key, (hours, calendar, label) in views.items():
                self.assertAlmostEqual(got[key]['value'], want[hours], places=4, msg='%s %s' % (vm, key))
                self.assertEqual(got[key]['calendar'], calendar)
                self.assertTrue(got[key]['hours'].startswith(label), got[key]['hours'])

    def test_the_saved_plan_names_the_peak_each_profile_read(self):
        for vm in ('SYNTH_A', 'SYNTH_B'):
            member = self.plan['members'][vm]
            peaks = {v['view']: v['value'] for v in member['crediblePeaks']}
            for name, profile in member['profiles'].items():
                record = profile.get('peakHours')
                self.assertIsNotNone(record, '%s %s' % (vm, name))
                view = {'O': 'Peak_P-99W1@online+no-weekends', 'B': 'Peak_P-99W1@batch'}.get(name[0], 'Peak_P-99W1')
                if name == 'P-99W1':
                    view = profile['peakSelection']['selected']['view']        # the peak P is sized on (%P_PEAK_RULE)
                self.assertEqual(record['entitlement']['view'], view, '%s %s' % (vm, name))
                self.assertAlmostEqual(record['entitlement']['value'], peaks[view], places=4)
                if name[0] in 'OB' or view != 'Peak_P-99W1':
                    floor = record['vpFloor']
                    self.assertEqual(floor['governing'], 'all hours' if floor['allHoursVPs'] > floor['profileHoursVPs'] else 'profile hours')
                else:
                    self.assertNotIn('vpFloor', record, '%s %s: all hours is its own hours' % (vm, name))

    def test_p_is_sized_on_the_highest_eligible_peak(self):
        # %P_PEAK_RULE: the all-hours peak, or the highest view above it whose hours are covered and held at or above it
        # on two operating days. On the fixture online wins for SYNTH_A and batch for SYNTH_B (see the trace's windows).
        for vm, expected in (('SYNTH_A', 'Peak_P-99W1@online+no-weekends'), ('SYNTH_B', 'Peak_P-99W1@batch')):
            want = self.windows(vm)
            selection = self.plan['members'][vm]['profiles']['P-99W1']['peakSelection']
            self.assertAlmostEqual(selection['allHours'], want['all'], places=4)
            eligible = [c for c in selection['candidates'] if c['eligible'] and c['higher']]
            best = max(eligible, key=lambda c: c['value'])
            self.assertEqual(best['view'], expected, vm)
            self.assertEqual(selection['selected']['view'], expected, vm)
            hours = 'online' if 'online' in expected else 'batch'
            self.assertAlmostEqual(selection['selected']['value'], want[hours], places=4)
            for c in selection['candidates']:
                self.assertEqual(c['higher'], round(c['value'], 4) > round(want['all'], 4))
                if c['eligible']:
                    self.assertGreaterEqual(c['daysAtOrAbove'], 2)
                    self.assertGreaterEqual(c['daysAtPeak'], 2)          # p-peak-2: the peak itself reached twice
                    self.assertGreaterEqual(c['coverage'], 0.9)
            text = self.section(vm)
            used = re.search(r'Peak used for sizing : ([0-9.]+) cores, (\w+) hours', text)
            self.assertTrue(used, vm)
            self.assertAlmostEqual(float(used.group(1)), want[hours], places=4)
            self.assertEqual(used.group(2), hours)
            self.assertRegex(text, r'All-hours peak : %.4f cores' % want['all'])
            self.assertRegex(text, r'Eligibility : \d+ days, \d+% of its minutes sampled; at or above the all-hours peak for 5 minutes on \d+ operating '
                                   r'days, and a reading at or above its peak on \d+ \(2 needed for each\)')
            # The CSV keeps the all-hours credible peak (test_the_csv_keeps_the_all_hours_credible_peak).
            self.assertAlmostEqual(float(self.csv[vm]['Credible Peak']), want['all'], places=2)

    def test_the_saved_plan_states_how_each_base_was_reached(self):
        for vm in ('SYNTH_A', 'SYNTH_B'):
            for name, profile in self.plan['members'][vm]['profiles'].items():
                a = profile['baseAnalysis']
                self.assertIsInstance(a['preGrowthBase'], float, name)
                self.assertIsInstance(a['growth']['applied'], (int, float))
                self.assertTrue(a['growth']['method'])
                self.assertTrue(a['hours']['text'])
            o1 = self.plan['members'][vm]['profiles']['O1-99W5']['baseAnalysis']
            self.assertEqual(o1['hours']['calendar'], 'online+no-weekends')
            self.assertTrue(o1['hours']['text'].startswith('online hours (08:00-17:00 Africa/Johannesburg)'))
            self.assertIn('operatingDays', o1['growth'])


if __name__ == '__main__':
    unittest.main()
