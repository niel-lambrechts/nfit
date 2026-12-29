#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/history_recovery_test.py
# PURPOSE  : An update that finds an interrupted one (29 December 2026): the
#            complete program restores the history and goes on. It used to restore
#            it and then wait for ever for the lock it had taken to do so.
# USAGE    : python3 test/history_recovery_test.py
# ==============================================================================
import hashlib
import json
import os
import pathlib
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta

from event_date_changes_test import DATES, Site, perl_ready


@unittest.skipUnless(perl_ready(), 'perl with JSON and List::MoreUtils needed')
class HistoryRecoveryTests(unittest.TestCase):

    def test_the_next_update_restores_the_history_and_goes_on(self):
        tmp = tempfile.mkdtemp(prefix='recovery-')
        self.addCleanup(shutil.rmtree, tmp, True)
        site = Site(tmp)
        os.makedirs(os.path.join(site.dir, 'input'))
        with open(os.path.join(site.dir, 'input', 'app1.nmon'), 'w') as fh:
            fh.write('AAA,host,app1\nAAA,SerialNumber,SYNS001\nBBBL,04,VP,4\nBBBL,06,SMT,8\nBBBL,07,Capped,0\nBBBL,18,Pool,8\n')
            for i in range(28 * 24):
                when = datetime(2026, 2, 1) + timedelta(hours=i)
                fh.write(f'ZZZZ,T{i + 1:04d},{when:%H:%M:%S,%d-%b-%Y}\nLPAR,T{i + 1:04d},{0.5 + when.hour / 24:.2f},0,0,0,2\nPROC,T{i + 1:04d},1\n')
        site.run('./nfit-stage-nmon', '--srcdir', 'input')
        site.calendar(DATES)
        site.profile('--update-history', '--force')
        folder = pathlib.Path(site.dir, 'history', 'SYNS001')
        live, pending = folder / 'nfit.hist.2026-02.json', folder / '.nfit-rollback' / 'pending'
        # As a run leaves it that was killed after it had replaced the month, and before it had finished.
        was = live.read_bytes()
        half = json.dumps(dict(json.loads(was), note='half')).encode()
        os.makedirs(pending)
        (pending / live.name).write_bytes(was)
        (pending / 'manifest.json').write_text(json.dumps({live.name: {'before': hashlib.sha256(was).hexdigest(), 'after': hashlib.sha256(half).hexdigest(), 'reason': 'test'}}))
        live.write_bytes(half)
        r = subprocess.run(['./nfit-profile', '--nmondir', 'stage/SYNS001', '--update-history', '--force'], cwd=site.dir, env=site.env, capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        self.assertIn('Recovered interrupted history update (1 partition(s) restored)', r.stderr)
        self.assertFalse(pending.exists())
        self.assertNotIn('note', json.loads(live.read_text()))


if __name__ == '__main__':
    unittest.main(verbosity=2)
