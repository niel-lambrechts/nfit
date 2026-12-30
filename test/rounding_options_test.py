#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/rounding_options_test.py
# PURPOSE  : --round (-r) and --roundup (-u) of nfit-profile and nfit (30 December
#            2026). Without a value they were read as 0 and the engine refused it.
#              1. without a value they round to 0.05, as with =0.05, in every form
#                 the help names; -r=0.05 was an unknown option to nfit-profile;
#              2. another increment is used as given;
#              3. zero, a negative number, text, and both options are refused, by
#                 nfit-profile before anything is analysed.
# USAGE    : python3 test/rounding_options_test.py
# ==============================================================================
import glob
import json
import os
import shutil
import subprocess
import tempfile
import unittest

from event_date_changes_test import perl_ready
from runq_percentile_options_test import SmallSite


@unittest.skipUnless(perl_ready(), 'perl with JSON and List::MoreUtils needed')
class RoundingTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix='rounding-')
        cls.site = SmallSite(cls.tmp)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def plan(self, *flags):
        r = self.site.nfit_profile('--decay-over-states', *flags)
        self.assertEqual(r.returncode, 0, f'{flags}: {r.stderr[-1500:]}')
        return self.site.result()[0], [line for line in r.stderr.splitlines() if 'rounding' in line and 'nearest' in line]

    def engine(self, *flags):
        return subprocess.run(['./nfit', '--nmondir', 'stage/SYNS001', '-p', '95', '--profile-label', 'G3-95W15', *flags], cwd=self.site.dir, env=self.site.env,
                              capture_output=True, text=True, timeout=300)

    def value(self, *flags):
        r = self.engine(*flags)
        self.assertEqual(r.returncode, 0, f'{flags}: {r.stderr}')
        found = json.loads(next(line for line in r.stdout.splitlines() if line.startswith('{')))
        return float(found['metrics']['physc']['G3-95W15']['P95'])

    def test_without_a_value(self):
        plain = self.plan()
        self.assertEqual(plain[1], [])
        for bare, given, word in ((('--round',), '--round=0.05', 'standard'), (('-r',), '--round=0.05', 'standard'), (('-r=0.05',), '--round=0.05', 'standard'),
                                  (('--round', '--vm', 'app1'), '--round=0.05', 'standard'),
                                  (('--roundup',), '--roundup=0.05', 'ceiling'), (('-u',), '--roundup=0.05', 'ceiling'), (('-u=0.05',), '--roundup=0.05', 'ceiling')):
            with self.subTest(bare=bare):
                got = self.plan(*bare)
                self.assertEqual(got, self.plan(given))
                self.assertTrue(got[1] and all(f'Applying {word} rounding' in line and line.endswith('nearest 0.05') for line in got[1]))

    def test_another_increment(self):
        for flags in (('--roundup=0.5',), ('--roundup', '0.5'), ('-u', '0.5'), ('-u0.5',), ('-u=.5',)):
            with self.subTest(flags=flags):
                self.assertEqual(self.plan(*flags)[0], self.plan('--roundup=0.50')[0])

    def test_the_engine(self):
        value = self.value()
        self.assertEqual({self.value(f) for f in ('-r', '--round', '-r=0.05', '--round=0.05')}, {round(round(value / 0.05) * 0.05, 2)})
        self.assertEqual({self.value(f) for f in ('-u', '--roundup', '-u=0.05')}, {round(-(-value // 0.05) * 0.05, 2)})
        self.assertNotEqual(value, self.value('-r'))

    def test_what_is_refused(self):
        for value in ('0', '0.00', '-0.05', 'x', '1e-1', '0.0.5'):
            for option in ('--round', '--roundup'):
                with self.subTest(value=value, option=option):
                    r = self.site.nfit_profile('--decay-over-states', f'{option}={value}')
                    self.assertNotEqual(r.returncode, 0)
                    self.assertIn(f"takes a positive increment in processing units, such as 0.10, or no value for 0.05; '{value}' is not one. Nothing was analysed.", r.stderr)
                    self.assertEqual(glob.glob(os.path.join(self.site.dir, 'output', '*')), [])
                    r = self.engine(f'{option}={value}')
                    self.assertNotEqual(r.returncode, 0)
                    self.assertIn(f"or no value for 0.05; '{value}' is not one.", r.stderr)
        for flags in (('--round', '--roundup'), ('-r', '-u'), ('--round=0.05', '-u')):
            r = self.site.nfit_profile('--decay-over-states', *flags)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn('mutually exclusive', r.stderr)
            self.assertIn('mutually exclusive', self.engine(*flags).stderr)


if __name__ == '__main__':
    unittest.main(verbosity=2)
