#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/state_based_model_test.py
# PURPOSE  : The state-based model end to end (23 December 2026). An analysis
#            without a model flag measures each configuration state on its own,
#            averages the states with equal weight and projects no growth, also
#            for profiles that request it; the hybrid and windowed models are
#            unchanged. Synthetic one-minute January captures, RunQ 1, SMT 8,
#            12 VPs:
#            - two states: 1.00 core on EC 4.00 for 1-10 January, then 3.00
#              cores on EC 5.00 (and the same reversed);
#            - three states, the middle one a weekend only (no online hours);
#            checked: the O3 base (state-based 2.0000; with the growth
#            directives removed hybrid 2.2380 and windowed 2.7094), each state's
#            evidence in Base Demand, the states with a value counted, Peak
#            PhysC as the highest reading, the runner's --model state equal to
#            a direct call, profiles with and without growth side by side, and
#            a cycle with the history update.
# USAGE    : python3 test/state_based_model_test.py
# ==============================================================================
import csv
import glob
import os
import re
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..'))
PROGRAMS = ('nfit', 'nfit-profile', 'nfit-stage-nmon', 'scripts/run-nfit-cycle-parallel', 'etc/nfit.profiles.cfg')
# Tracked samples, installed under the name the program reads (a site's own file is never used).
SAMPLES = {'etc/nfit.seasonality.cfg.sample': 'etc/nfit.seasonality.cfg'}

# One-minute January capture; STATES is a Perl list of [first day, PhysC, EC] (day 0 is 1 January).
GENERATOR = r'''
  my @states = (%s);
  print "AAA,host,%s\nAAA,SerialNumber,%s\n";
  print "BBBL,04,VP,12\nBBBL,06,SMT,8\nBBBL,07,Capped,0\nBBBL,18,Pool,16\n";
  for my $i (0 .. 31*1440-1) {
    my $t = sprintf "T%%05d", $i+1;
    my $when = strftime "%%H:%%M:%%S,%%d-%%b-%%Y", gmtime(1767225600+60*$i);
    my ($s) = grep { int($i/1440) >= $_->[0] } reverse @states;
    print "ZZZZ,$t,$when\nLPAR,$t,$s->[1],0,0,0,$s->[2]\nPROC,$t,1\n";
  }'''

# One LPAR per frame (the stager places each LPAR on one frame).
CAPTURES = {
    'LAB101': ('ledger01', '[0, 1, 4], [10, 3, 5]'),
    'LAB102': ('ledger02', '[0, 3, 5], [10, 1, 4]'),
    'LAB103': ('ledger03', '[0, 1, 4], [2, 2, 6], [4, 3, 5]'),
}


def perl_ready():
    if not shutil.which('perl'):
        return False
    return subprocess.run(['perl', '-MJSON', '-MList::MoreUtils', '-e', '1'], capture_output=True).returncode == 0


def flat(text):
    return ' '.join(text.split())


def strip_growth(text, keep=()):
    out = []
    for block in re.split(r'(?m)^(?=\[)', text):
        name = block.split(']', 1)[0].lstrip('[')
        if name not in keep:
            block = re.sub(r' --enable-growth-prediction| --max-growth-inflation-percent \d+', '', block)
        out.append(block)
    return ''.join(out)


@unittest.skipUnless(perl_ready(), 'perl with JSON and List::MoreUtils needed')
class StateBasedModelTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix='state-based-')
        cls.env = dict(os.environ, TZ='UTC', LC_ALL='C')
        cls.env.pop('NFIT_RATIONALE_TITLES', None)          # the published titles, as a planner reads them
        cls.roots = {}
        for name in ('direct', 'runner'):
            cls.roots[name] = cls.make_root(name)
        root = cls.roots['direct']
        with open(os.path.join(root, 'etc', 'nfit.profiles.cfg')) as fh:
            supplied = fh.read()
        with open(os.path.join(root, 'etc', 'nogrowth.cfg'), 'w') as fh:
            fh.write(strip_growth(supplied))
        with open(os.path.join(root, 'etc', 'mixed.cfg'), 'w') as fh:
            fh.write(strip_growth(supplied, keep=('O3-95W15',)))

    @classmethod
    def make_root(cls, name):
        root = os.path.join(cls.tmp, name)
        for item in PROGRAMS:
            dest = os.path.join(root, item)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            shutil.copy2(os.path.join(ROOT, item), dest)
        for sample, name in SAMPLES.items():
            shutil.copy2(os.path.join(ROOT, sample), os.path.join(root, name))
        with open(os.path.join(root, 'etc', 'nfit.vms.cfg'), 'w') as fh:
            fh.write('[GLOBAL]\ntimezone = UTC\n' + ''.join(f'[{host}]\ntier = O3\n' for host, _ in CAPTURES.values()))
        os.makedirs(os.path.join(root, 'input'))
        for serial, (host, states) in CAPTURES.items():
            with open(os.path.join(root, 'input', f'{serial}.nmon'), 'w') as fh:
                subprocess.run(['perl', '-MPOSIX=strftime', '-e', GENERATOR % (states, host, serial)], stdout=fh, check=True, env=cls.env)
        cls.run_tool(root, ['./nfit-stage-nmon', '--srcdir', 'input'])
        return root

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    @classmethod
    def run_tool(cls, root, args):
        r = subprocess.run(args, cwd=root, env=cls.env, capture_output=True, text=True, timeout=600)
        if r.returncode != 0:
            raise AssertionError(' '.join(args) + '\n' + r.stdout + r.stderr)
        return r

    @classmethod
    def analyse(cls, serial, *flags, out=None):
        """One analysis in the direct root: (stderr, log, profiles report, CSV row of its LPAR)."""
        root = cls.roots['direct']
        out = out or os.path.join('out', serial + '-' + ('-'.join(f.strip('-').replace('/', '_') for f in flags) or 'none'))
        env_out = os.path.join(root, out)
        os.makedirs(env_out, exist_ok=True)
        r = cls.run_tool(root, ['./nfit-profile', '--runq-perc-behavior=match', '--enddate-clamp', 'last-complete-month-end',
                                *flags, '--nmondir', os.path.join('stage', serial)])
        # The reports of each analysis apart (nfit-profile writes them to output/).
        for name in os.listdir(os.path.join(root, 'output')):
            shutil.move(os.path.join(root, 'output', name), os.path.join(env_out, name))
        return (r.stderr,) + cls.reports(env_out, CAPTURES[serial][0])

    @staticmethod
    def reports(directory, host):
        log, = [p for p in glob.glob(os.path.join(directory, '*.log')) if re.search(r'\.\d{8}(-\d+)?\.log$', p)]
        profiles, = glob.glob(os.path.join(directory, '*.profiles.txt'))
        csv_path, = [p for p in glob.glob(os.path.join(directory, '*.csv')) if re.search(r'\.\d{8}(-\d+)?\.csv$', p)]
        with open(log, encoding='utf-8') as fh:
            log_text = fh.read()
        with open(profiles, encoding='utf-8') as fh:
            profiles_text = fh.read()
        with open(csv_path, newline='') as fh:
            row = next(r for r in csv.DictReader(fh) if r['VM'] == host)
        return log_text, profiles_text, row

    @staticmethod
    def base(log):
        return re.search(r'Initial Base PhysC for Profile\s*: ([0-9.]+) cores', log).group(1)

    def test_two_states_weighted_equally_without_growth(self):
        err, log, _, row = self.analyse('LAB101')
        self.assertEqual(self.base(log), '2.0000')
        text = flat(log)
        self.assertIn('State 1, 2026-01-01 to 2026-01-10 : Ent=4.00, MaxCPU=12.00, VPs=12, SMT=8, P95=1.0000', text)
        self.assertIn('State 2, 2026-01-11 to 2026-01-31 : Ent=5.00, MaxCPU=12.00, VPs=12, SMT=8, P95=3.0000', text)
        self.assertIn('Aggregation Method : the mean of the percentiles of 2 configuration states, each weighted equally - Growth Prediction : '
                      'not applied: the state-based model compares configuration states', text)
        self.assertIn('Analysis Mode : State-Based (configuration states weighted equally; no growth prediction)', text)
        self.assertIn('No adjustment : growth (not applied in the state-based model)', text)
        self.assertNotIn('5.3.2 Workload Growth', log)
        self.assertNotIn('Ent=0.00', log)
        self.assertIn('State-based model: growth prediction is not applied', err)
        self.assertNotIn('Auto-enabling windowed-decay', err)
        self.assertEqual(row['Peak PhysC'], '3.00', 'the highest reading')

    def test_the_order_of_the_states_does_not_matter(self):
        _, log, _, _ = self.analyse('LAB102')
        self.assertEqual(self.base(log), '2.0000')

    def test_a_state_without_readings_in_the_profile_hours(self):
        _, log, profiles, _ = self.analyse('LAB103')
        self.assertEqual(self.base(log), '2.0000', 'O3: the mean of the two states with online hours')
        text = flat(log)
        self.assertIn('State 2, 2026-01-03 to 2026-01-04 : Ent=6.00, MaxCPU=12.00, VPs=12, SMT=8, P95=not measured in this state', text)
        self.assertIn('the mean of the percentiles of 2 configuration states, each weighted equally (2 of 3 states have a value)', text)
        self.assertIn('the mean of the percentiles of 3 configuration states, each weighted equally - Growth', flat(profiles),
                      'an all-hours profile has a value in every state')

    def test_the_other_models_are_unchanged(self):
        _, hybrid, _, _ = self.analyse('LAB101', '--profiles-config', 'etc/nogrowth.cfg', '--decay-over-states')
        _, windowed, _, _ = self.analyse('LAB101', '--profiles-config', 'etc/nogrowth.cfg', '--enable-windowed-decay')
        _, state, _, _ = self.analyse('LAB101', '--profiles-config', 'etc/nogrowth.cfg')
        self.assertEqual((self.base(state), self.base(hybrid), self.base(windowed)), ('2.0000', '2.2380', '2.7094'))

    def test_profiles_with_and_without_growth(self):
        err, state, state_profiles, _ = self.analyse('LAB101', '--profiles-config', 'etc/mixed.cfg')
        self.assertIn('growth prediction is not applied (1 profile(s) request it', err)
        self.assertNotIn('5.3.2 Workload Growth', state + state_profiles)
        _, windowed, windowed_profiles, _ = self.analyse('LAB101', '--profiles-config', 'etc/mixed.cfg', '--enable-windowed-decay')
        self.assertIn('5.3.2 Workload Growth', windowed, 'O3, the planning profile, requests growth')
        g3 = windowed_profiles.split('G3-95W15', 1)[1].split('O1-99W5', 1)[0]
        self.assertNotIn('5.3.2 Workload Growth', g3, 'G3 does not')

    def test_the_runner_and_a_direct_call_agree(self):
        root = self.roots['runner']
        self.run_tool(root, ['scripts/run-nfit-cycle-parallel', '--stage', 'stage', '--cycle', 'cycles/january', '--model', 'state',
                             '--systems', 'LAB101', '--update-history'])
        with open(os.path.join(root, 'cycles', 'january', 'cycle-status.txt')) as fh:
            status = fh.read()
        self.assertRegex(status, r'^Planning cycle \S+: finalised\n')
        self.assertIn('state-based: 1 frame final', status)
        self.assertTrue(glob.glob(os.path.join(root, 'history', 'LAB101', 'nfit.hist.2026-01.json')), 'the history update ran')
        csv_path, = [p for p in glob.glob(os.path.join(root, 'output', 'nfit-profile.LAB101.state-based.*.csv'))
                     if re.search(r'\.\d{8}(-\d+)?\.csv$', p)]
        with open(csv_path, newline='') as fh:
            runner_row = next(r for r in csv.DictReader(fh) if r['VM'] == 'ledger01')
        _, log, _, direct_row = self.analyse('LAB101', out=os.path.join('out', 'equivalence'))
        self.assertEqual(self.base(log), '2.0000')
        differs = {k: (direct_row[k], runner_row.get(k)) for k in direct_row if direct_row[k] != runner_row.get(k)}
        self.assertEqual({k: v for k, v in differs.items() if k not in ('Action', 'Flags')}, {}, 'the CSV figures agree')
        self.assertEqual((runner_row['Target EC'], runner_row['Target VP']), (direct_row['Target EC'], direct_row['Target VP']))


if __name__ == '__main__':
    unittest.main()
