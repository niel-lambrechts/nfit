#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/pressure_detail_test.py
# PURPOSE  : End to end (31 December 2026): two LPARs of one synthetic NMON capture
#            with the same CPU use (1.80 cores on 4 VPs, SMT 8) and a run queue of 2
#            and of 32 threads. NormRunQ of the second is 32 / (1.80 x 8) = 2.22; its
#            run queue per installed VP is 32 / 4 = 8. Pressure Detail in the CSV and
#            the Result line of the tier hint evidence (5.6) name 2.22 as the
#            normalised run queue. The sizing figures are those of before, with and
#            without the sample store.
# USAGE    : python3 test/pressure_detail_test.py
# ==============================================================================
import csv
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from event_date_changes_test import ROOT, perl_ready

SYSTEM = 'SYNR001'
PHYSC, VPS, SMT = 1.8, 4, 8
QUEUES = {'smallq': 2, 'largeq': 32}
DETAIL = 'normalised run queue high (P90 2.22, Peak_P-99W1) (RunQNorm)'
FIGURES = ('Current EC', 'Current VP', 'Peak PhysC', 'Credible Peak', 'Cycle EC', 'Cycle VP', 'Target EC', 'Target VP', 'Pressure')
EXPECTED = {'smallq': ('2.00', '4', '1.80', '1.80', '1.80', '2', '1.80', '2', 'False'),
            'largeq': ('2.00', '4', '1.80', '1.80', '1.80', '4', '1.80', '4', 'True')}


@unittest.skipUnless(perl_ready(), 'perl with JSON and List::MoreUtils needed')
class PressureDetailTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix='pressure-detail-'))
        cls.runs = {}
        for store in ('1', '0'):
            site = cls.tmp / f'store{store}'
            for folder in ('input', 'etc'):
                (site / folder).mkdir(parents=True)
            for name in ('nfit', 'nfit-profile', 'nfit-stage-nmon', 'etc/nfit.profiles.cfg'):
                source = os.environ.get('NFIT_PROFILE', os.path.join(ROOT, name)) if name == 'nfit-profile' else os.path.join(ROOT, name)
                shutil.copy2(source, site / name)
            (site / 'etc' / 'nfit.vms.cfg').write_text('[GLOBAL]\ntimezone = UTC\n' + ''.join(f'[{name}]\ntier = G3\n' for name in QUEUES))
            for name, queue in QUEUES.items():
                with open(site / 'input' / f'{name}.nmon', 'w') as fh:
                    fh.write(f'AAA,host,{name}\nAAA,SerialNumber,{SYSTEM}\nBBBL,04,VP,{VPS}\nBBBL,06,SMT,{SMT}\nBBBL,07,Capped,0\nBBBL,18,Pool,8\n')
                    for i in range(30 * 288):
                        when = datetime(2026, 1, 1) + timedelta(minutes=5 * i)
                        fh.write(f'ZZZZ,T{i + 1:05d},{when:%H:%M:%S,%d-%b-%Y}\nLPAR,T{i + 1:05d},{PHYSC},0,0,0,2\nPROC,T{i + 1:05d},{queue}\n')
            env = dict({k: v for k, v in os.environ.items() if not k.startswith('NFIT_')}, TZ='UTC', LC_ALL='C', NFIT_SAMPLE_STORE=store)
            for args in (('./nfit-stage-nmon', '--srcdir', 'input'),
                         ('./nfit-profile', '--mgsys', SYSTEM, '--decay-over-states', '--runq-perc-behavior=match')):
                r = subprocess.run(args, cwd=site, env=env, capture_output=True, encoding='utf-8', errors='replace', timeout=600)
                assert r.returncode == 0, r.stderr[-2500:]
            report, = (site / 'output').glob('*.csv')
            with open(report, newline='') as fh:
                cls.runs[store] = {row['VM']: row for row in csv.DictReader(fh)}, report.with_suffix('.log').read_text()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    @staticmethod
    def hint_result(log, name):
        hint = log.split(f'5. LPAR Detail: {name}', 1)[1].split('5.6 Tier Hint Evidence', 1)[1]
        return re.search(r'^  Result\s+: (.*(?:\n {4,}\S.*)*)', hint, re.M).group(1)

    def test_the_measure_is_the_normalised_run_queue(self):
        normalised, per_vp = QUEUES['largeq'] / (PHYSC * SMT), QUEUES['largeq'] / VPS
        self.assertEqual((f'{normalised:.2f}', f'{per_vp:.2f}'), ('2.22', '8.00'))
        for store, (rows, log) in self.runs.items():
            with self.subTest(store=store):
                self.assertEqual(rows['largeq']['Pressure Detail'], DETAIL)
                self.assertEqual(re.sub(r'\s+', ' ', self.hint_result(log, 'largeq')), 'Pressure: ' + DETAIL)
                self.assertEqual(rows['smallq']['Pressure Detail'], 'None')
                self.assertNotIn('run queue per VP', log)

    def test_the_sizing_figures_are_those_of_before(self):
        for store, (rows, log) in self.runs.items():
            for name, expected in EXPECTED.items():
                with self.subTest(store=store, name=name):
                    self.assertEqual(tuple(rows[name][field] for field in FIGURES), expected)


if __name__ == '__main__':
    unittest.main(verbosity=2)
