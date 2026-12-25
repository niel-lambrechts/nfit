#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/growth_persistence_test.py
# PURPOSE  : The growth persistence advisory (25 December 2026), end to end in
#            the three models: eight LPARs of one synthetic system, five-minute
#            readings from 1 January to 31 March 2026 (EC 5, 12 VPs, SMT 8,
#            RunQ 1), O3 planning profile (64 weekdays). The rationale and the
#            saved plan state where in the period an applied allowance was
#            measured:
#            - a steady rise, also with one day's spike: both halves;
#            - a lasting step at the middle: a possible change in level;
#            - a rise that stopped at the middle: weaker recent growth;
#            - a rise with ten days without readings: the missing days;
#            - a rise over January alone: slopes, no description;
#            - falling demand and a slow rise below the growth threshold: no
#              allowance, so no assessment;
#            - the state-based model, which applies no growth: none.
#            Every applied allowance carries the planner's check (26 December
#            2026), whatever its persistence; no other LPAR does.
#            A second run, from the results cache, reports the same.
#            The rules themselves: test/growth_persistence.t.
# USAGE    : python3 test/growth_persistence_test.py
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
MODELS = {'windowed': ['--enable-windowed-decay'], 'hybrid': ['--decay-over-states'], 'state': []}
SERIAL = 'LAB701'

# $d is the day (0 = 1 January); a day whose expression is not a number has no readings. Day 46 is 16 February, the
# 33rd weekday of 64.
CAPTURES = {
    'steady01': '2 + 0.02 * $d',
    'spike02': '2 + 0.02 * $d + ($d == 20 ? 2 : 0)',
    'step03': '$d < 46 ? 2 : 3',
    'stopped04': '2 + 0.03 * ($d < 46 ? $d : 46)',
    'gaps05': '($d >= 12 && $d < 22) ? "none" : 2 + 0.02 * $d',
    'short06': '$d < 59 ? "none" : 2 + 0.03 * ($d - 59)',
    'falling07': '4 - 0.02 * $d',
    'slow08': '2 + 0.005 * $d',
}
GENERATOR = r'''
  my ($host, $serial, $expr) = @ARGV;
  print "AAA,host,$host\nAAA,SerialNumber,$serial\nBBBL,04,VP,12\nBBBL,06,SMT,8\nBBBL,07,Capped,0\nBBBL,18,Pool,16\n";
  my $n = 0;
  for (my $m = 0; $m < 90 * 1440; $m += 5) {
    my $d = int($m / 1440);
    my $cpu = eval $expr;
    next if ($cpu eq "none");
    $cpu += 0.03 * sin(2.3 * $d);
    my $t = sprintf "T%05d", ++$n;
    my $when = strftime "%H:%M:%S,%d-%b-%Y", gmtime(1767225600 + 60 * $m);
    print "ZZZZ,$t,$when\nLPAR,$t,$cpu,0,0,0,5\nPROC,$t,1\n";
  }'''


def perl_ready():
    if not shutil.which('perl'):
        return False
    return subprocess.run(['perl', '-MJSON', '-MList::MoreUtils', '-e', '1'], capture_output=True).returncode == 0


@unittest.skipUnless(perl_ready(), 'perl with JSON and List::MoreUtils needed')
class GrowthPersistenceTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix='growth-persistence-')
        cls.env = dict(os.environ, TZ='UTC', LC_ALL='C')
        cls.env.pop('NFIT_RATIONALE_TITLES', None)          # the published titles, as a planner reads them
        for item in PROGRAMS:
            dest = os.path.join(cls.tmp, item)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            shutil.copy2(os.path.join(ROOT, item), dest)
        with open(os.path.join(cls.tmp, 'etc', 'nfit.vms.cfg'), 'w') as fh:
            fh.write('[GLOBAL]\ntimezone = UTC\n' + ''.join(f'[{host}]\ntier = O3\n' for host in CAPTURES))
        os.makedirs(os.path.join(cls.tmp, 'input'))
        for host, expr in CAPTURES.items():
            with open(os.path.join(cls.tmp, 'input', host + '.nmon'), 'w') as fh:
                subprocess.run(['perl', '-MPOSIX=strftime', '-e', GENERATOR, host, SERIAL, expr], stdout=fh, check=True, env=cls.env)
        cls.run_tool(['./nfit-stage-nmon', '--srcdir', 'input'])
        cls.results = {model: cls.analyse(model, flags) for model, flags in MODELS.items()}
        cls.cached = cls.analyse('hybrid-again', MODELS['hybrid'])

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
    def analyse(cls, name, flags):
        """One analysis, its reports moved apart: {host: (CSV row, growth of the saved plan, growth section of the rationale)}."""
        cls.run_tool(['./nfit-profile', '--runq-perc-behavior=match', '--enddate-clamp', 'last-complete-month-end', *flags,
                      '--nmondir', os.path.join('stage', SERIAL)])
        out = os.path.join(cls.tmp, 'out', name)
        os.makedirs(out)
        for item in os.listdir(os.path.join(cls.tmp, 'output')):
            shutil.move(os.path.join(cls.tmp, 'output', item), os.path.join(out, item))
        dated = lambda ext: [p for p in glob.glob(os.path.join(out, '*' + ext)) if re.search(r'(?<!proposal)\.\d{8}(-\d+)?\.\w+$', p)]
        csv_path, = dated('.csv')
        log_path, = dated('.log')
        plan_path, = glob.glob(os.path.join(out, '*.proposal.*.json'))
        with open(csv_path, newline='') as fh:
            rows = {r['VM']: r for r in csv.DictReader(fh)}
        with open(plan_path) as fh:
            members = json.load(fh)['members']
        with open(log_path, encoding='utf-8') as fh:
            text = fh.read()
        result = {}
        for host in CAPTURES:
            # The state-based model has no base analysis in the plan: it projects nothing.
            growth = (members[host]['profiles']['O3-95W15'].get('baseAnalysis') or {}).get('growth') or {}
            result[host] = (rows[host], growth)
        result['log'] = ' '.join(text.split())
        result['text'] = text
        return result

    def persistence(self, host, model):
        return self.results[model][host][1].get('persistence')

    def test_each_pattern_is_described(self):
        for model in ('hybrid', 'windowed'):
            for host, want in (('steady01', 'both_halves'), ('spike02', 'both_halves'), ('step03', 'level_change'),
                               ('stopped04', 'weaker_recent'), ('gaps05', 'both_halves'), ('short06', 'slopes_only')):
                growth = self.results[model][host][1]
                self.assertGreater(growth['applied'], 0, (model, host))
                self.assertEqual(growth['persistence']['description'], want, (model, host))
                self.assertEqual(growth['persistence']['version'], 1)

    def test_the_halves_hold_the_operating_days(self):
        p = self.persistence('steady01', 'hybrid')
        self.assertEqual([p[h]['days'] for h in ('earlier', 'recent')], [32, 32])
        self.assertEqual([p[h][k] for h in ('earlier', 'recent') for k in ('from', 'to')],
                         ['2026-01-01', '2026-02-13', '2026-02-16', '2026-03-31'])
        self.assertEqual([p[h]['missingDays'] for h in ('earlier', 'recent')], [0, 0])
        self.assertAlmostEqual(p['earlier']['slope'], 0.02, delta=0.003)
        gaps = self.persistence('gaps05', 'hybrid')
        self.assertEqual(gaps['earlier']['missingDays'] + gaps['recent']['missingDays'], 8)     # weekdays of 13 to 22 January
        short = self.persistence('short06', 'hybrid')
        self.assertEqual([short[h]['days'] for h in ('earlier', 'recent')], [11, 11])

    def test_no_allowance_no_assessment(self):
        for model in ('hybrid', 'windowed'):
            for host in ('falling07', 'slow08'):
                growth = self.results[model][host][1]
                self.assertEqual(growth['applied'], 0, (model, host))
                self.assertNotIn('persistence', growth, (model, host))
        for host in CAPTURES:
            self.assertNotIn('persistence', self.results['state'][host][1], host)
        self.assertNotIn('Growth Persistence :', self.results['state']['log'])

    def test_the_rationale_states_it_and_flags_do_not(self):
        log = self.results['hybrid']['log']
        self.assertIn('Growth Persistence : Possible change in operating level: neither half grows on its own (O3-95W15; '
                      'historical behaviour, not a forecast)', log)
        self.assertIn('Growth Persistence : Weaker recent growth (O3-95W15; historical behaviour, not a forecast)', log)
        self.assertRegex(log, r'Earlier half : [+-]0\.\d{4} cores/day \(32 operating days, 2026-01-01 to 2026-02-13\)')
        self.assertIn('Growth persistence Where in the period an applied growth allowance was measured', log)
        for host in CAPTURES:
            self.assertNotIn('GROWTH', self.results['hybrid'][host][0]['Flags'], host)

    def test_every_applied_allowance_asks_the_planner_to_confirm_it(self):
        check = re.compile(r'- Check : Is demand expected to keep rising\? The growth allowance of (\+\d+\.\d{4}) cores assumes that the '
                           r'observed increase will continue\. Confirm this assumption against known changes in workload and '
                           r'business activity\. -')
        for model in ('hybrid', 'windowed'):
            applied = sorted('%+.4f' % self.results[model][host][1]['applied'] for host in CAPTURES if self.results[model][host][1]['applied'] > 0)
            self.assertEqual(len(applied), 6, model)
            self.assertEqual(sorted(check.findall(self.results[model]['log'])), applied, model)
        self.assertNotIn('Is demand expected to keep rising?', self.results['state']['log'])

    def test_the_check_stands_as_written(self):
        lines = self.results['hybrid']['text'].splitlines()
        at = next(i for i, line in enumerate(lines) if re.search(r'- Check\s+: Is demand expected to keep rising\?$', line))
        column = lines[at].index('Is demand')
        self.assertRegex(lines[at + 1][column:], r'^The growth allowance of \+\d+\.\d{4} cores assumes$')
        self.assertEqual([line[column:] for line in lines[at + 2:at + 5]],
                         ['that the observed increase will continue.', 'Confirm this assumption against known changes',
                          'in workload and business activity.'])
        self.assertTrue(all(line[:column].strip() == '' for line in lines[at + 1:at + 5]))

    def test_the_saved_plan_holds_the_evidence_of_the_test(self):
        step = self.results['hybrid']['step03'][1]
        self.assertGreater(step['autocorrelationFactor'], 1)
        self.assertEqual(step['significanceTest'], 2)
        self.assertGreaterEqual(step['slope'], 0.01)
        slow = self.results['hybrid']['slow08'][1]
        self.assertAlmostEqual(slow['slope'], 0.005, delta=0.0005)

    def test_the_results_cache_gives_the_same(self):
        for host in CAPTURES:
            self.assertEqual(self.cached[host], self.results['hybrid'][host], host)
        self.assertEqual(self.cached['log'].count('Is demand expected to keep rising?'), 6)


if __name__ == '__main__':
    unittest.main()
