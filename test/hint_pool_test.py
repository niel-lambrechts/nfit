#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/hint_pool_test.py
# PURPOSE  : End to end (22 December 2026): the pool line of the tier hint
#            evidence (5.6) for three LPARs of one synthetic NMON capture: one
#            reporting no Shared Processor Pool ID, one in the default pool
#            (ID 0) and one in user-defined pool 3. The unknown pool stays
#            unknown in 5.6 and in the CSV; the reported pools are shown as
#            reported. No sizing figure depends on the line.
# USAGE    : python3 test/hint_pool_test.py
# ==============================================================================
import csv
import glob
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..'))
PROGRAMS = ('nfit', 'nfit-profile', 'nfit-stage-nmon', 'etc/nfit.profiles.cfg')
LPARS = (('nopool', None), ('defpool', 0), ('userpool', 3))


def perl_ready():
    if not shutil.which('perl'):
        return False
    return subprocess.run(['perl', '-MJSON', '-MList::MoreUtils', '-e', '1'], capture_output=True).returncode == 0


def write_capture(path, host, pool_id):
    """Seven days of one-minute readings from 25 January 2026 on managed system SYNP001."""
    start = datetime(2026, 1, 25)
    with open(path, 'w') as fh:
        fh.write(f'AAA,host,{host}\nAAA,SerialNumber,SYNP001\n')
        fh.write('BBBL,04,VP,4\nBBBL,06,SMT,8\nBBBL,07,Capped,0\nBBBL,18,Pool,8\n')
        if pool_id is not None:
            fh.write(f'BBBP,001,lparstat -i,"Shared Pool ID : {pool_id}"\n')
        for minute in range(7 * 1440):
            when = start + timedelta(minutes=minute)
            key = f'T{minute + 1:05d}'
            load = 1.2 if minute % 1440 < 120 else 0.3
            fh.write(f'ZZZZ,{key},{when:%H:%M:%S,%d-%b-%Y}\nLPAR,{key},{load},0,0,0,2\nPROC,{key},1\n')


@unittest.skipUnless(perl_ready(), 'perl with JSON and List::MoreUtils needed')
class HintPoolTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix='hint-pool-')
        for item in PROGRAMS:
            dest = os.path.join(cls.tmp, item)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            shutil.copy2(os.path.join(ROOT, item), dest)
        with open(os.path.join(cls.tmp, 'etc', 'nfit.vms.cfg'), 'w') as fh:
            fh.write('[GLOBAL]\ntimezone = UTC\n' + ''.join(f'[{h}]\ntier = G3\n' for h, _ in LPARS))
        os.makedirs(os.path.join(cls.tmp, 'input'))
        for host, pool_id in LPARS:
            write_capture(os.path.join(cls.tmp, 'input', f'{host}.nmon'), host, pool_id)
        env = dict(os.environ, TZ='UTC', LC_ALL='C')
        env.pop('NFIT_RATIONALE_TITLES', None)          # the published titles, as a planner reads them
        for args in (['./nfit-stage-nmon', '--srcdir', 'input'],
                     ['./nfit-profile', '--nmondir', 'stage/SYNP001', '--enddate', '2026-01-31']):
            r = subprocess.run(args, cwd=cls.tmp, env=env, capture_output=True, text=True, timeout=600)
            if r.returncode != 0:
                raise AssertionError(' '.join(args) + '\n' + r.stdout + r.stderr)
        output = os.path.join(cls.tmp, 'output')
        with open(glob.glob(os.path.join(output, 'nfit-profile.SYNP001.state-based.*.log'))[0], encoding='utf-8') as fh:
            cls.log = fh.read()
        with open(glob.glob(os.path.join(output, 'nfit-profile.SYNP001.state-based.*[0-9].csv'))[0], newline='') as fh:
            cls.rows = {r['VM']: r for r in csv.DictReader(fh)}

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def pool_line(self, host):
        detail = self.log.split(f'5. LPAR Detail: {host}', 1)[1]
        hint = detail.split('5.6 Tier Hint Evidence', 1)[1]
        return re.search(r'^  Pool\s+: (.*)$', hint, re.M).group(1).strip()

    def test_an_absent_pool_id_stays_unknown(self):
        self.assertEqual(self.pool_line('nopool'), 'not known (no Shared Processor Pool ID reported)')
        self.assertEqual(self.rows['nopool']['Pool ID'], '')

    def test_a_reported_zero_is_the_default_pool(self):
        self.assertEqual(self.pool_line('defpool'), '0 (default pool)')
        self.assertEqual(self.rows['defpool']['Pool ID'], '0')

    def test_a_user_defined_pool_is_shown_as_reported(self):
        self.assertEqual(self.pool_line('userpool'), '3')
        self.assertEqual(self.rows['userpool']['Pool ID'], '3')

    def test_the_pool_changes_no_sizing_figure(self):
        figures = {h: tuple(self.rows[h][c] for c in ('Cycle EC', 'Cycle VP', 'Target EC', 'Target VP')) for h, _ in LPARS}
        self.assertEqual(len(set(figures.values())), 1, figures)


if __name__ == '__main__':
    unittest.main()
