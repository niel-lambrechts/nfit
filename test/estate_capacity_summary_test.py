#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/estate_capacity_summary_test.py
# PURPOSE  : End to end (defect of 21 December 2026): a planning cycle over
#            synthetic NMON captures, which report no shared processor
#            capacity, must not tell the planner that every managed system holds
#            its plan. The estate summary of cycle-footprint.txt states how many
#            managed systems were not assessed, in agreement with the frame
#            table and cycle-footprint.csv; a cycle of one frame, then of both,
#            then a repeated finalisation, all keep that statement.
# USAGE    : python3 test/estate_capacity_summary_test.py
# ==============================================================================
import csv
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..'))
PROGRAMS = ('nfit', 'nfit-profile', 'nfit-stage-nmon', 'scripts/run-nfit-cycle-parallel', 'etc/nfit.profiles.cfg')
ASSURANCE = 'None: every managed system holds its plan'


def perl_ready():
    if not shutil.which('perl'):
        return False
    return subprocess.run(['perl', '-MJSON', '-MList::MoreUtils', '-e', '1'], capture_output=True).returncode == 0


def write_capture(path, serial, host, ec, vp, busy, quiet):
    """Seven days of one-minute readings from 25 January 2026: busy for the first two hours of each day."""
    start = datetime(2026, 1, 25)
    with open(path, 'w') as fh:
        fh.write(f'AAA,host,{host}\nAAA,SerialNumber,{serial}\n')
        fh.write(f'BBBL,04,VP,{vp}\nBBBL,06,SMT,8\nBBBL,07,Capped,0\nBBBL,18,Pool,8\n')
        for minute in range(7 * 1440):
            when = start + timedelta(minutes=minute)
            key = f'T{minute + 1:05d}'
            load = busy if minute % 1440 < 120 else quiet
            fh.write(f'ZZZZ,{key},{when:%H:%M:%S,%d-%b-%Y}\nLPAR,{key},{load},0,0,0,{ec}\nPROC,{key},1\n')


def attention_block(text):
    """Each model's lines under 'Capacity requiring attention', whitespace collapsed."""
    return [' '.join(b.split()) for b in re.findall(r'\nCapacity requiring attention\n(.*?)\n\n', text, re.S)]


@unittest.skipUnless(perl_ready(), 'perl with JSON and List::MoreUtils needed')
class EstateCapacitySummaryTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix='estate-capacity-')
        for item in PROGRAMS:
            dest = os.path.join(cls.tmp, item)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            shutil.copy2(os.path.join(ROOT, item), dest)
        with open(os.path.join(cls.tmp, 'etc', 'nfit.vms.cfg'), 'w') as fh:
            fh.write('[GLOBAL]\ntimezone = UTC\n[app-a]\ntier = G3\n[app-b]\ntier = G3\n')
        os.makedirs(os.path.join(cls.tmp, 'input'))
        write_capture(os.path.join(cls.tmp, 'input', 'a.nmon'), 'SYNA001', 'app-a', 2, 4, 1.6, 0.4)
        write_capture(os.path.join(cls.tmp, 'input', 'b.nmon'), 'SYNB002', 'app-b', 1, 2, 0.8, 0.2)
        cls.env = dict(os.environ, TZ='UTC', LC_ALL='C')
        cls.run_tool(['./nfit-stage-nmon', '--srcdir', 'input'])
        cls.partial = cls.run_cycle('partial', '--systems', 'SYNA001')
        cls.complete = cls.run_cycle('complete', '--verify-repeat')
        # The runner's expected-system list (22 December 2026): two of three expected systems run in another cycle.
        with open(os.path.join(cls.tmp, 'expected.txt'), 'w') as fh:
            fh.write('SYNA001\nSYNB002\nSYNC003\n')
        cls.partial_estate = cls.run_cycle('expected', '--cycle-systems', 'expected.txt', '--systems', 'SYNA001 SYNB002',
                                           cycle='cycles/expected')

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
    def run_cycle(cls, label, *options, cycle='cycles/january'):
        """Runs the cycle, then keeps a copy of its files as they stand after this step."""
        r = cls.run_tool(['scripts/run-nfit-cycle-parallel', '--stage', 'stage', '--cycle', cycle, *options])
        cycle = os.path.join(cls.tmp, cycle)
        files = {}
        for name in ('cycle-status.txt', 'cycle-footprint.txt', 'cycle-footprint.csv'):
            with open(os.path.join(cycle, name), encoding='utf-8') as fh:
                files[name] = fh.read()
        files['log'] = r.stdout + r.stderr
        return files

    def test_a_cycle_of_one_frame_states_it_was_not_assessed(self):
        blocks = attention_block(self.partial['cycle-footprint.txt'])
        self.assertTrue(blocks)
        self.assertIn('One managed system could not be assessed against its shared processor capacity', blocks[0])
        self.assertNotIn(ASSURANCE, self.partial['cycle-footprint.txt'])

    def test_the_complete_cycle_gives_no_unjustified_assurance(self):
        text = self.complete['cycle-footprint.txt']
        self.assertRegex(self.complete['cycle-status.txt'], r'^Planning cycle \S+: finalised\n')
        self.assertNotIn(ASSURANCE, text)
        blocks = attention_block(text)
        self.assertTrue(blocks)
        for block in blocks:
            self.assertEqual(block, '2 managed systems could not be assessed against their shared processor capacity (2.1 gives the reason): '
                                    'confirm their available shared capacity before accepting the plan.')

    def test_the_summary_agrees_with_the_frame_table_and_the_csv(self):
        text = self.complete['cycle-footprint.txt']
        model = text.split('Model: hybrid-state-decay', 1)[1]
        table = re.search(r'Recommended Managed System Actions:\n(.*?)\n  This cycle: EC net', model, re.S).group(1)
        self.assertEqual(table.count('shared capacity not assessed'), 2)
        rows = list(csv.DictReader(self.complete['cycle-footprint.csv'].splitlines()))
        self.assertEqual(sorted(r['System'] for r in rows), ['SYNA001', 'SYNB002'])
        self.assertTrue(all(r['Shared Capacity Check'] == 'not reported' for r in rows))
        self.assertTrue(all(r['Assessment'].startswith('not assessed') for r in rows))

    def test_an_expected_system_not_run_is_reported_and_blocks_the_assurance(self):
        status = self.partial_estate['cycle-status.txt']
        self.assertRegex(status, r'^Planning cycle \S+: INCOMPLETE\n')
        self.assertIn('Frames expected: 3.', status)
        self.assertIn('expected and not analysed: SYNC003', status)
        text = self.partial_estate['cycle-footprint.txt']
        self.assertNotIn(ASSURANCE, text)
        self.assertIn('One managed system is not final in this cycle.', attention_block(text)[0])
        self.assertNotIn('SYNC003', self.partial_estate['log'])                 # the terminal names no system
        self.assertIn('expected and not analysed: 1 (named in cycle-status.txt)', self.partial_estate['log'])

    def test_a_repeated_finalisation_changes_nothing(self):
        self.assertIn('Second finalisation: cycle files unchanged', self.complete['log'])


if __name__ == '__main__':
    unittest.main()
