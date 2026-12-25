#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/growth_method_test.py
# PURPOSE  : How the reports name a trend (23 December 2026), end to end, in
#            the windowed and hybrid models. Synthetic one-minute January
#            captures (RunQ 1, EC 5, 12 VPs, SMT 8), O3 planning profile:
#            - a step from 1.00 to 3.00 cores on 11 January, then a plateau: its
#              days are autocorrelated, so the corrected Mann-Kendall test fails
#              (p=0.0695; uncorrected it passed): "Trend not significant", no
#              allowance;
#            - 1.00 and 1.20 cores on alternate days: the test fails: "Trend
#              not significant", p-value 0.7427, no allowance;
#            - 1.00 core rising by 0.03 a day: a material trend: "Trend
#              applied", increasing, a positive (capped) allowance;
#            - 1.00 core rising by 0.005 a day: significant, below the growth
#              threshold: no confidence and no trend in the CSV, a Growth
#              Status that says nothing is added, and the rationale states what
#              the threshold held back (+0.1500 cores over 30 days, 13.1% of
#              the 1.1450 base; limit +0.1718). The saved plan keeps it.
# USAGE    : python3 test/growth_method_test.py
# ==============================================================================
import csv
import glob
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..'))
PROGRAMS = ('nfit', 'nfit-profile', 'nfit-stage-nmon', 'etc/nfit.profiles.cfg')
MODELS = {'windowed': ['--enable-windowed-decay'], 'hybrid': ['--decay-over-states']}

# One-minute January capture of one LPAR; $d is the day (0 = 1 January).
GENERATOR = r'''
  my ($host, $serial, $expr) = @ARGV;
  print "AAA,host,$host\nAAA,SerialNumber,$serial\nBBBL,04,VP,12\nBBBL,06,SMT,8\nBBBL,07,Capped,0\nBBBL,18,Pool,16\n";
  for (0 .. 31*1440-1) {
    my $d = int($_ / 1440);
    my $cpu = eval $expr;
    my $t = sprintf "T%05d", $_+1;
    my $when = strftime "%H:%M:%S,%d-%b-%Y", gmtime(1767225600+60*$_);
    print "ZZZZ,$t,$when\nLPAR,$t,$cpu,0,0,0,5\nPROC,$t,1\n";
  }'''

CAPTURES = {
    'LAB401': ('step01', '($d < 10 ? 1 : 3)'),
    'LAB402': ('flat02', '($d % 2 ? 1.2 : 1.0)'),
    'LAB403': ('rise03', '(1 + 0.03 * $d)'),
    'LAB404': ('slow04', '(1 + 0.005 * $d)'),
}


def perl_ready():
    if not shutil.which('perl'):
        return False
    return subprocess.run(['perl', '-MJSON', '-MList::MoreUtils', '-e', '1'], capture_output=True).returncode == 0


@unittest.skipUnless(perl_ready(), 'perl with JSON and List::MoreUtils needed')
class GrowthMethodTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix='growth-method-')
        cls.env = dict(os.environ, TZ='UTC', LC_ALL='C')
        cls.env.pop('NFIT_RATIONALE_TITLES', None)          # the published titles, as a planner reads them
        for item in PROGRAMS:
            dest = os.path.join(cls.tmp, item)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            shutil.copy2(os.path.join(ROOT, item), dest)
        with open(os.path.join(cls.tmp, 'etc', 'nfit.vms.cfg'), 'w') as fh:
            fh.write('[GLOBAL]\ntimezone = UTC\n' + ''.join(f'[{host}]\ntier = O3\n' for host, _ in CAPTURES.values()))
        os.makedirs(os.path.join(cls.tmp, 'input'))
        for serial, (host, expr) in CAPTURES.items():
            with open(os.path.join(cls.tmp, 'input', host + '.nmon'), 'w') as fh:
                subprocess.run(['perl', '-MPOSIX=strftime', '-e', GENERATOR, host, serial, expr], stdout=fh, check=True, env=cls.env)
        cls.run_tool(['./nfit-stage-nmon', '--srcdir', 'input'])
        cls.results = {}
        cls.logs = {}
        cls.growth = {}
        for serial in CAPTURES:
            for model, flags in MODELS.items():
                cls.results[(serial, model)] = cls.analyse(serial, model, flags)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    @classmethod
    def run_tool(cls, args):
        r = subprocess.run(args, cwd=cls.tmp, env=cls.env, capture_output=True, text=True, timeout=600)
        if r.returncode != 0:
            raise AssertionError(' '.join(args) + '\n' + r.stdout + r.stderr)
        return r

    @classmethod
    def analyse(cls, serial, model, flags):
        """One analysis, its reports moved apart: (CSV row, the planning profile's Growth Status)."""
        cls.run_tool(['./nfit-profile', '--runq-perc-behavior=match', '--enddate-clamp', 'last-complete-month-end', *flags,
                      '--nmondir', os.path.join('stage', serial)])
        out = os.path.join(cls.tmp, 'out', f'{serial}-{model}')
        os.makedirs(out)
        for item in os.listdir(os.path.join(cls.tmp, 'output')):
            shutil.move(os.path.join(cls.tmp, 'output', item), os.path.join(out, item))
        csv_path, = [p for p in glob.glob(os.path.join(out, '*.csv')) if re.search(r'\.\d{8}(-\d+)?\.csv$', p)]
        plan_path, = glob.glob(os.path.join(out, '*.proposal.*.json'))
        with open(plan_path) as fh:
            cls.growth[(serial, model)] = json.load(fh)['members'][CAPTURES[serial][0]]['profiles']['O3-95W15']['baseAnalysis']['growth']
        with open(csv_path, newline='') as fh:
            row = next(r for r in csv.DictReader(fh) if r['VM'] == CAPTURES[serial][0])
        log, = [p for p in glob.glob(os.path.join(out, '*.log')) if re.search(r'\.\d{8}(-\d+)?\.log$', p)]
        with open(log, encoding='utf-8') as fh:
            text = fh.read()
        status = re.search(r'^\s*- Growth Status\s*: (.*?)\n(?!\s{20,}\S)', text, re.M | re.S)
        cls.logs[(serial, model)] = text
        return row, (' '.join(status.group(1).split()) if status else None)

    def fields(self, row):
        return (row['Growth Method'], row['Growth Confidence'], row['Growth Trend'], row['Growth Significance'])

    def test_a_step_is_not_a_significant_trend(self):
        for model in MODELS:
            row, status = self.results[('LAB401', model)]
            self.assertEqual(self.fields(row), ('Trend not significant (sen_slope_not_significant)', '', '', '0.0695'), model)
            self.assertEqual(row['Growth Adj'], '0.00', model)
            self.assertEqual(status, 'Skipped (Trend not significant (p=0.0695 > alpha=0.05))', model)

    def test_a_failed_significance_test_is_not_significant(self):
        for model in MODELS:
            row, status = self.results[('LAB402', model)]
            self.assertEqual(self.fields(row), ('Trend not significant (sen_slope_not_significant)', '', '', '0.7427'), model)
            self.assertEqual(row['Growth Adj'], '0.00', model)
            self.assertEqual(status, 'Skipped (Trend not significant (p=0.7427 > alpha=0.05))', model)

    def test_what_the_threshold_held_back_is_stated(self):
        for model in MODELS:
            row, status = self.results[('LAB404', model)]
            self.assertEqual(self.fields(row), ('Below growth threshold (sen_slope_too_small)', '', '', '0.0000'), model)
            self.assertEqual(row['Growth Adj'], '0.00', model)
            self.assertEqual(status, 'Below the growth threshold: significant (p=0.0000), but the median slope (+0.005000 '
                                     'cores/day) is under the minimum of 0.010000 cores/day; nothing is added', model)
            text = ' '.join(self.logs[('LAB404', model)].split())
            self.assertRegex(text, r'Unrestricted Projection : \+0\.1500 cores over 30 days \(\+1[0-9]\.\d% of the base\) - Growth Limit : '
                                   r'\+0\.1\d{3} cores \(15% of the base\) - Allowance Applied : \+0\.0000 cores: the threshold is a configured rule',
                             model)
        hybrid = ' '.join(self.logs[('LAB404', 'hybrid')].split())
        self.assertIn('Initial Base PhysC for Profile : 1.1450 cores', hybrid)
        self.assertIn('Unrestricted Projection : +0.1500 cores over 30 days (+13.1% of the base) - Growth Limit : +0.1718 cores', hybrid)
        for serial in ('LAB401', 'LAB402', 'LAB403'):
            self.assertNotIn('Unrestricted Projection', self.logs[(serial, 'windowed')], serial)

    def test_the_saved_plan_keeps_what_was_held_back(self):
        slow = self.growth[('LAB404', 'hybrid')]
        self.assertEqual((slow['applied'], slow['projected'], slow['unrestrictedProjection']), (0, 0, 0.15))
        self.assertEqual(slow['limit'], {'cores': 0.1718, 'percent': 15, 'reached': False})
        rise = self.growth[('LAB403', 'hybrid')]
        self.assertEqual(rise['unrestrictedProjection'], 0.9)
        self.assertTrue(rise['limit']['reached'])
        self.assertAlmostEqual(rise['applied'], rise['limit']['cores'], places=4)
        for serial in ('LAB401', 'LAB402'):                 # no significant trend: nothing to project
            self.assertNotIn('unrestrictedProjection', self.growth[(serial, 'hybrid')], serial)
        self.assertEqual(self.growth[('LAB401', 'hybrid')]['pValue'], 0.0695)

    def test_a_material_positive_trend_is_applied(self):
        for model in MODELS:
            row, status = self.results[('LAB403', model)]
            self.assertEqual(self.fields(row)[:3], ('Trend applied (sen_slope)', 'high', 'increasing'), model)
            self.assertGreater(float(row['Growth Adj']), 0, model)
            self.assertLess(float(row['Growth Significance']), 0.05, model)
            self.assertRegex(status or '', r'^Increasing \(\+0\.0\d{3} cores/day\)$', model)


if __name__ == '__main__':
    unittest.main()
