#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/process_window_test.py
# PURPOSE  : The processing window of the windowed decay model (23 December
#            2026): --process-window-unit and --process-window-size reach the
#            engine and the reports name the window used. On the sizing guide's
#            January example (ledger01):
#            - the default and an explicit one-week window agree in every CSV
#              field;
#            - two-day windows: credible peak 1.43, Target EC 0.84, P-99W1 EC
#              1.44 (one week: 1.41, 0.80, 2.50), the reports naming 2-day
#              windows;
#            - two-week windows (the last one, 29-31 January, shorter) are
#              named as such and change the figures;
#            - a window given to the hybrid or state-based model is refused;
#            - a planning cycle refuses a windowed analysis of another window;
#            - the history update leaves out an analysis of another window.
# USAGE    : python3 test/process_window_test.py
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
PROGRAMS = ('nfit', 'nfit-profile', 'nfit-stage-nmon', 'etc/nfit.profiles.cfg', 'etc/nfit.seasonality.cfg')

# The sizing guide's generator (test/sizing_guide_example_test.py).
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

BASE = ['./nfit-profile', '--runq-perc-behavior=match', '--enddate-clamp', 'last-complete-month-end']


def perl_ready():
    if not shutil.which('perl'):
        return False
    return subprocess.run(['perl', '-MJSON', '-MList::MoreUtils', '-e', '1'], capture_output=True).returncode == 0


def flat(text):
    return ' '.join(text.split())


@unittest.skipUnless(perl_ready(), 'perl with JSON and List::MoreUtils needed')
class ProcessWindowTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix='process-window-')
        for item in PROGRAMS:
            dest = os.path.join(cls.tmp, item)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            shutil.copy2(os.path.join(ROOT, item), dest)
        with open(os.path.join(cls.tmp, 'etc', 'nfit.vms.cfg'), 'w') as fh:
            fh.write('[GLOBAL]\ntimezone = UTC\n[ledger01]\ntier = O3\n')
        os.makedirs(os.path.join(cls.tmp, 'input'))
        cls.env = dict(os.environ, TZ='UTC', LC_ALL='C')
        cls.env.pop('NFIT_RATIONALE_TITLES', None)          # the published titles, as a planner reads them
        with open(os.path.join(cls.tmp, 'input', 'ledger01.nmon'), 'w') as fh:
            subprocess.run(['perl', '-MPOSIX=strftime', '-e', GENERATOR], stdout=fh, check=True, env=cls.env)
        cls.run_tool(['./nfit-stage-nmon', '--srcdir', 'input'])
        cls.results = {}
        for name, window in (('default', []), ('one-week', ['--process-window-unit', 'weeks', '--process-window-size', '1']),
                             ('two-day', ['--process-window-unit', 'days', '--process-window-size', '2']),
                             ('two-week', ['--process-window-unit', 'weeks', '--process-window-size', '2'])):
            cls.results[name] = cls.analyse(name, '--enable-windowed-decay', *window)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    @classmethod
    def run_tool(cls, args, check=True):
        r = subprocess.run(args, cwd=cls.tmp, env=cls.env, capture_output=True, text=True, timeout=600)
        if check and r.returncode != 0:
            raise AssertionError(' '.join(args) + '\n' + r.stdout + r.stderr)
        return r

    @classmethod
    def analyse(cls, name, *flags):
        """One analysis, its reports moved apart: (CSV row of ledger01, log, profiles report)."""
        cls.run_tool(BASE + list(flags) + ['--nmondir', 'stage/LAB001'])
        out = os.path.join(cls.tmp, 'out', name)
        os.makedirs(out)
        for item in os.listdir(os.path.join(cls.tmp, 'output')):
            shutil.move(os.path.join(cls.tmp, 'output', item), os.path.join(out, item))
        csv_path, = [p for p in glob.glob(os.path.join(out, '*.csv')) if re.search(r'\.\d{8}(-\d+)?\.csv$', p)]
        with open(csv_path, newline='') as fh:
            row = next(r for r in csv.DictReader(fh) if r['VM'] == 'ledger01')
        log, = [p for p in glob.glob(os.path.join(out, '*.log')) if re.search(r'\.\d{8}(-\d+)?\.log$', p)]
        profiles, = glob.glob(os.path.join(out, '*.profiles.txt'))
        with open(log, encoding='utf-8') as fh:
            log_text = fh.read()
        with open(profiles, encoding='utf-8') as fh:
            profiles_text = fh.read()
        return row, log_text, profiles_text

    def figures(self, name):
        row = self.results[name][0]
        return (row['Credible Peak'], row['Target EC'], row['P-99W1 EC'])

    def test_the_default_is_one_week(self):
        self.assertEqual(self.results['default'][0], self.results['one-week'][0], 'every CSV field')
        self.assertEqual(self.figures('default'), ('1.41', '0.80', '2.50'))
        self.assertIn('recency-weighted average of the percentile of each 1-week window from the start of the period',
                      flat(self.results['default'][2]))

    def test_two_day_windows_reach_the_engine(self):
        self.assertEqual(self.figures('two-day'), ('1.43', '0.84', '1.44'))
        _, log, profiles = self.results['two-day']
        self.assertIn('recency-weighted average of the percentile of each 2-day window from the start of the period', flat(profiles))
        self.assertIn('in each 2-day window from the start of the period, and the windows are combined by recency weight', flat(log))
        self.assertNotIn('1-week window', log + profiles)

    def test_two_week_windows_with_a_shorter_last_window(self):
        self.assertNotEqual(self.figures('two-week'), self.figures('default'))
        self.assertIn('each 2-week window from the start of the period', flat(self.results['two-week'][2]))

    def test_another_model_refuses_a_window(self):
        for model in (['--decay-over-states'], []):
            r = self.run_tool(BASE + model + ['--process-window-unit', 'days', '--process-window-size', '2', '--nmondir', 'stage/LAB001'],
                              check=False)
            self.assertNotEqual(r.returncode, 0, model)
            self.assertIn('set the time windows of the windowed decay model: add --enable-windowed-decay', r.stderr, model)

    def test_a_cycle_refuses_another_window(self):
        self.run_tool(BASE + ['--enable-windowed-decay', '--cycle', 'cycles/window', '--nmondir', 'stage/LAB001'])
        r = self.run_tool(BASE + ['--enable-windowed-decay', '--process-window-unit', 'days', '--process-window-size', '2',
                                  '--cycle', 'cycles/window', '--nmondir', 'stage/LAB001'], check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertRegex(flat(r.stderr), r"its options differ from the cycle's windowed-decay runs: .*--process-window-")

    def test_the_history_keeps_the_standard_window(self):
        # The engine results cache holds the windowed analyses of one and two weeks and two days (setUpClass); the history
        # needs the hybrid one beside them.
        self.run_tool(BASE + ['--decay-over-states', '--nmondir', 'stage/LAB001'])
        r = self.run_tool(['./nfit-profile', '--nmondir', 'stage/LAB001', '--enddate-clamp', 'last-complete-month-end', '--update-history'])
        self.assertIn('2 windowed analysis(es) of a processing window other than 1 weeks written nowhere', r.stdout + r.stderr)
        self.assertTrue(glob.glob(os.path.join(self.tmp, 'history', 'LAB001', 'nfit.hist.2026-01.json')))


if __name__ == '__main__':
    unittest.main()
