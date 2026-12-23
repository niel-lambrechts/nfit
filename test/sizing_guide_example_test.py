#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/sizing_guide_example_test.py
# PURPOSE  : The worked example of "nFit - How nFit Sizes LPARs, Pools and the
#            Estate" (ledger01, 22 December 2026), as a regression test. The
#            generator below is the guide's "Reproduce the example" block
#            (RunQ 9 during the two events, 1 otherwise); when the guide's
#            generator changes, change it here too. Self-contained: it needs no
#            documentation directory at run time.
#            Checked for the three standard models: the credible peaks, the
#            Current, Cycle and Target pairs, the profile pairs the guides
#            quote, the governing mechanisms (recurring served work, CAUTION,
#            the staging guard, the conditional target) and the description of
#            how the peak percentile was taken. The capture has one
#            configuration state, so the state-based model (each state, no
#            growth; 23 December 2026) agrees with the hybrid one.
# USAGE    : python3 test/sizing_guide_example_test.py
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

# The guide's generator, verbatim apart from the shell quoting.
GENERATOR = r'''
  print "AAA,host,ledger01\nAAA,SerialNumber,LAB001\n";
  print "BBBL,04,VP,12\nBBBL,06,SMT,8\nBBBL,07,Capped,0\nBBBL,18,Pool,16\n";
  for (0 .. 31*1440-1) {
    $t = sprintf "T%05d", $_+1;
    $when = strftime "%H:%M:%S,%d-%b-%Y", gmtime(1767225600+60*$_);
    $cpu = $when =~ /^10:[01]\d:00,(06|20)-/ ? 7.2 : 0.8;
    $rq = $cpu > 1 ? 9 : 1;
    print "ZZZZ,$t,$when\nLPAR,$t,$cpu,0,0,0,4\nPROC,$t,$rq\n";
  }'''

# Published figures per model: CSV Credible Peak, online credible peak (rationale), P-99W1 pair.
MODELS = {
    'hybrid':   ('hybrid-state-decay', '0.82', '5.1775', '0.8161', ('5.05', '8')),
    'state':    ('state-based',        '0.82', '5.1775', '0.8161', ('5.05', '8')),
    'windowed': ('windowed-decay',     '1.41', '2.7570', '1.4078', ('2.50', '8')),
}


def perl_ready():
    if not shutil.which('perl'):
        return False
    return subprocess.run(['perl', '-MJSON', '-MList::MoreUtils', '-e', '1'], capture_output=True).returncode == 0


def flat(text):
    return ' '.join(text.split())


@unittest.skipUnless(perl_ready(), 'perl with JSON and List::MoreUtils needed')
class SizingGuideExampleTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix='sizing-guide-')
        for item in PROGRAMS:
            dest = os.path.join(cls.tmp, item)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            shutil.copy2(os.path.join(ROOT, item), dest)
        with open(os.path.join(cls.tmp, 'etc', 'nfit.vms.cfg'), 'w') as fh:
            fh.write('[GLOBAL]\ntimezone = UTC\n[ledger01]\ntier = O3\n')
        os.makedirs(os.path.join(cls.tmp, 'input'))
        env = dict(os.environ, TZ='UTC', LC_ALL='C')
        env.pop('NFIT_RATIONALE_TITLES', None)          # the published titles, as a planner reads them
        with open(os.path.join(cls.tmp, 'input', 'ledger01.nmon'), 'w') as fh:
            subprocess.run(['perl', '-MPOSIX=strftime', '-e', GENERATOR], stdout=fh, check=True, env=env)
        cls.run_tool(['./nfit-stage-nmon', '--srcdir', 'input'], env)
        cls.status = {}
        for model in MODELS:
            cls.run_tool(['scripts/run-nfit-cycle-parallel', '--stage', 'stage', '--cycle', 'cycles/january', '--model', model], env)
        with open(os.path.join(cls.tmp, 'cycles', 'january', 'cycle-status.txt')) as fh:
            cls.status = fh.read()
        cls.reports = {}
        for model, (name, *_rest) in MODELS.items():
            base = os.path.join(cls.tmp, 'output', f'nfit-profile.LAB001.{name}.')
            csv_path = [p for p in glob.glob(base + '*.csv') if re.search(r'\.\d{8}(-\d+)?\.csv$', p)][0]
            with open(csv_path, newline='') as fh:
                row = next(r for r in csv.DictReader(fh) if r['VM'] == 'ledger01')
            with open(glob.glob(base + '*[0-9].log')[0], encoding='utf-8') as fh:
                log = fh.read()
            with open(glob.glob(base + '*.profiles.txt')[0], encoding='utf-8') as fh:
                profiles = fh.read()
            cls.reports[model] = (row, log, profiles)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    @classmethod
    def run_tool(cls, args, env):
        r = subprocess.run(args, cwd=cls.tmp, env=env, capture_output=True, text=True, timeout=600)
        if r.returncode != 0:
            raise AssertionError(' '.join(args) + '\n' + r.stdout + r.stderr)
        return r

    def test_the_cycle_covers_the_three_models(self):
        self.assertRegex(self.status, r'^Planning cycle \S+: finalised\n')
        self.assertIn('Analysis end 2026-01-31', self.status)
        for name in ('hybrid-state-decay', 'state-based', 'windowed-decay'):
            self.assertIn(f'{name}: 1 frame final', self.status)

    def test_the_pairs_are_the_same_in_every_model(self):
        for model, (row, _, _) in self.reports.items():
            got = tuple(row[c] for c in ('Current EC', 'Current VP', 'Cycle EC', 'Cycle VP', 'Target EC', 'Target VP'))
            self.assertEqual(got, ('4.00', '12', '3.34', '11', '0.80', '8'), model)
            self.assertEqual((row['Planning Profile'], row['Peak PhysC']), ('O3-95W15', '7.20'), model)
            self.assertIn('The 0.80 target is conditional: at 7.20 cores it borrows 6.40 processors, 89% of the room above it', row['Action'], model)

    def test_the_credible_peaks_and_the_p_pair_of_each_model(self):
        for model, (name, csv_peak, online, all_hours, p_pair) in MODELS.items():
            row, log, _ = self.reports[model]
            self.assertEqual(row['Credible Peak'], csv_peak, model)
            self.assertEqual((row['P-99W1 EC'], row['P-99W1 VP']), p_pair, model)
            self.assertRegex(flat(log), r'Credible Peak of the Profile Hours : %s cores on online hours \(08:00-17:00 the host\'s local time\), '
                                        r'weekdays only \(all hours %s cores\)' % (re.escape(online), re.escape(all_hours)), model)

    def test_the_hybrid_derivation_of_the_guide(self):
        row, log, profiles = self.reports['hybrid']
        text = flat(log)
        self.assertIn('Base Planning Demand : 0.8000 cores', text)
        self.assertIn('Yield-Adjusted Peak Demand : 4.3199 cores', text)
        self.assertIn('Final rVCPU = max(1, 5, 1, 8) = 8', text)
        self.assertIn('Recurring served work: 7.20 cores held for 15 consecutive minutes on at least 2 days', text)
        self.assertIn('VP reduction safety : CAUTION', text)
        self.assertIn('This cycle : limited by the staging guard', text)
        self.assertIn('PLANNER NOTE [High PhysC / Low runnable density]: runnable density 0.16 (about 1.25 runnable threads per consumed core', text)
        self.assertRegex(flat(profiles), r'Peak used for sizing : 5\.1775 cores, online hours')

    def test_the_method_is_described_as_the_engine_applies_it(self):
        method = ('PhysC is smoothed by an exponential moving average (decay high: each new one-minute reading weighs 15%, adjusted for '
                  'other sampling intervals); readings below the 30th percentile of their {bin} are left out; the 99.75th percentile of '
                  'the rest is taken, interpolating between neighbouring readings, in each {each}, and the {plural} are combined by '
                  'recency weight (half-life 30 days).')
        expected = {
            'hybrid': method.format(bin='configuration state', each='configuration state', plural='states'),
            'state': method.format(bin='configuration state', each='configuration state', plural='states')
                     .replace('and the states are combined by recency weight (half-life 30 days)', 'and several states are averaged with equal weight'),
            'windowed': method.format(bin='window', each='1-week window from the start of the period', plural='windows'),
        }
        for model, (_, log, profiles) in self.reports.items():
            self.assertIn(expected[model], flat(log), model + ': the terminology')
            self.assertIn(expected[model], flat(profiles), model + ': the peak measurement in the profiles report')
            for text in (log, profiles):
                self.assertNotIn('1-min SMA', text, model)
                self.assertNotIn('unfiltered historical data', text, model)
        self.assertIn('Aggregation Method : the percentile of the one configuration state', flat(self.reports['hybrid'][2]))
        self.assertIn('Aggregation Method : recency-weighted average of the percentile of each 1-week window from the start of the period',
                      flat(self.reports['windowed'][2]))
        state = flat(self.reports['state'][2])
        self.assertIn('State 1, 2026-01-01 to 2026-01-31 : Ent=4.00, MaxCPU=12.00, VPs=12, SMT=8, P99.75=', state)
        self.assertIn('Aggregation Method : the percentile of the one configuration state - Growth Prediction : not applied', state)


if __name__ == '__main__':
    unittest.main()
