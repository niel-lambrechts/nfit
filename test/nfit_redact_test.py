#!/usr/bin/env python3
# ==============================================================================
# Unit test for the vocabulary cache of dev/nfit-redact: a run that can read
# stage/ saves the vocabulary (mode 0600); a later run that cannot read stage/
# still redacts the saved system names, and a run with neither source warns.
# Synthetic data only.
# ==============================================================================
import json
import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
REDACT = os.path.abspath(os.path.join(HERE, '..', 'dev', 'nfit-redact'))
SYSTEM = 'Server-9999-ZZZ-SNQ7TEST1'


def run(root, text, secret):
    return subprocess.run(['python3', REDACT, '--root', str(root), '--secret-file', str(secret), '--allow-empty'],
                          input=text, capture_output=True, text=True)


class VocabularyCache(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.root = self.tmp / 'app'
        (self.root / 'stage' / SYSTEM).mkdir(parents=True)
        (self.root / 'stage' / SYSTEM / '.nfit.cache.states').write_text(json.dumps({'lparq1': []}))
        self.secret = self.tmp / 'priv' / 'redact.secret'

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_managed_system_name_and_group_are_redacted(self):
        # A [MGSYS:<serial>] stanza of nfit.vms.cfg: the serial and its name are system terms, the group a group term.
        (self.root / 'etc').mkdir()
        (self.root / 'etc' / 'nfit.vms.cfg').write_text('[GLOBAL]\ngroup_name = Site  North\n[MGSYS:Server-8888-YYY-SNQ7TEST2]\n'
                                                       'name = PRD9-E1080-SNQ7T2\ngroup_name = DC Kestrel\n[lparq1]\ntier = G3\n')
        text = 'frame PRD9-E1080-SNQ7T2 (Server-8888-YYY-SNQ7TEST2) in DC Kestrel; default Site North; LPAR lparq1\n'
        out = run(self.root, text, self.secret).stdout
        for term in ('PRD9-E1080-SNQ7T2', 'Server-8888-YYY-SNQ7TEST2', 'DC Kestrel', 'Site North', 'lparq1'):
            self.assertNotIn(term, out)
        self.assertRegex(out, r'^frame sys_[0-9a-f]{6} \(sys_[0-9a-f]{6}\) in grp_[0-9a-f]{6}; default grp_[0-9a-f]{6}; LPAR vm_[0-9a-f]{6}$')
        self.assertNotIn('MGSYS', out)

    def test_the_nfit_version_stamp_is_not_an_address(self):
        # "nFit 9.26.219.0" is the program's version; the same dotted quad elsewhere is still an address.
        quad = '.'.join(('9', '26', '219', '0'))    # built here, so that the audit of this file finds no address
        out = run(self.root, 'Analysis end 2026-10-31; nFit %s.\n  - nfit-profile Version   : %s\nhost at %s\n' % (quad, quad, quad), self.secret).stdout
        self.assertIn('nFit %s.' % quad, out)
        self.assertIn('nfit-profile Version   : %s' % quad, out)
        self.assertRegex(out, r'host at ip_[0-9a-f]{6}')

    def test_pool_names_of_the_vm_configuration_are_redacted(self):
        # procpool_name of config-all*.csv: shown by nfit-profile beside the pool ID; the default pool's name stays readable.
        (self.root / 'config-all.csv').write_text('hostname,serial,procpool_id,procpool_name\nlparq2,X,6,KESTREL_SAP_PRD\nlparq3,X,0,DefaultPool\n')
        out = run(self.root, 'Pool 6 (KESTREL_SAP_PRD): trial increase; Pool 0 (DefaultPool)\n', self.secret).stdout
        self.assertNotIn('KESTREL_SAP_PRD', out)
        self.assertRegex(out, r'^Pool 6 \(pool_[0-9a-f]{6}\): trial increase; Pool 0 \(DefaultPool\)$')

    def test_cache_written_and_used_when_stage_is_unreadable(self):
        first = run(self.root, f'path /x/{SYSTEM}/y\n', self.secret)
        self.assertNotIn(SYSTEM, first.stdout)
        cache = self.secret.parent / 'redact.vocab.json'
        self.assertTrue(cache.is_file())
        self.assertEqual(stat.S_IMODE(cache.stat().st_mode), 0o600)
        shutil.rmtree(self.root / 'stage')
        second = run(self.root, f'path /x/{SYSTEM}/y\n', self.secret)
        self.assertNotIn(SYSTEM, second.stdout)
        self.assertEqual(first.stdout, second.stdout)
        self.assertNotIn('WARNING', second.stderr)

    def test_warns_without_stage_or_cache(self):
        shutil.rmtree(self.root / 'stage')
        res = run(self.root, 'nothing here\n', self.secret)
        self.assertIn('stage/ is not readable', res.stderr)


if __name__ == '__main__':
    unittest.main()
