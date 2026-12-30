#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/runq_percentile_options_test.py
# PURPOSE  : --runq-norm-percentiles and --runq-abs-percentiles (30 December
#            2026) were read and never used: a percentile that no profile requests
#            was accepted and not calculated.
#              1. it is refused before anything is analysed or written, by the
#                 standard analyses and by history updates, and so is a list that
#                 is no list of percentiles;
#              2. percentiles that every profile requests are accepted, and the
#                 plan, and what the engine is asked for, are those of a run
#                 without the options, fixed and matched.
# USAGE    : python3 test/runq_percentile_options_test.py
# ==============================================================================
import glob
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta

from event_date_changes_test import Site, perl_ready

NORM, ABS = '--runq-norm-percentiles', '--runq-abs-percentiles'


class SmallSite(Site):
    """Ten days of one LPAR, a reading every ten minutes."""

    def __init__(self, base):
        super().__init__(base)
        os.makedirs(os.path.join(self.dir, 'input'))
        with open(os.path.join(self.dir, 'input', 'app1.nmon'), 'w') as fh:
            fh.write('AAA,host,app1\nAAA,SerialNumber,SYNS001\nBBBL,04,VP,4\nBBBL,06,SMT,8\nBBBL,07,Capped,0\nBBBL,18,Pool,8\n')
            for i in range(10 * 144):
                t = datetime(2026, 3, 2) + timedelta(minutes=10 * i)
                fh.write(f'ZZZZ,T{i + 1:05d},{t:%H:%M:%S,%d-%b-%Y}\nLPAR,T{i + 1:05d},{0.43 + (i * 7 % 13) / 9:.4f},0,0,0,2\nPROC,T{i + 1:05d},{1 + i * 5 % 17}\n')
        self.run('./nfit-stage-nmon', '--srcdir', 'input')
        self.calendar('2026-03-05:2026-03-06')

    def nfit_profile(self, *flags):
        for path in glob.glob(os.path.join(self.dir, 'output', '*')):
            os.unlink(path)
        return subprocess.run(['./nfit-profile', '--nmondir', 'stage/SYNS001', *flags], cwd=self.dir, env=self.env, capture_output=True, text=True, timeout=300)

    def result(self):
        """The CSV of the last run, and the percentiles it asked the engine for."""
        path, = glob.glob(os.path.join(self.dir, 'output', '*.csv'))
        with open(path) as fh, open(os.path.join(self.dir, 'stage', 'SYNS001', '.nfit.engine.last_manifest')) as engine:
            return fh.read(), {k: v['profiles'] for k, v in json.load(engine).items() if isinstance(v, dict) and 'profiles' in v}


@unittest.skipUnless(perl_ready(), 'perl with JSON and List::MoreUtils needed')
class RunQPercentileTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix='runq-options-')
        cls.site = SmallSite(cls.tmp)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_what_no_profile_requests_is_refused(self):
        for flags, said in (((NORM, '50,87,90'), f'{NORM} 50,87,90: no profile requests P87.'), ((ABS, '87,90'), f'{ABS} 87,90: no profile requests P87.'),
                            ((ABS, '80'), 'do not request P80.'), ((ABS, '90', NORM, '50 99.9'), 'no profile requests P99.9.'),
                            ((ABS, '90,x'), "'90,x' is not a list of percentiles"), ((NORM, '101'), "'101' is not a list"), ((NORM, ','), "',' is not a list")):
            for run in (('--decay-over-states',), ('--update-history', '--force', '--min-history-days', '1')):
                with self.subTest(flags=flags, run=run):
                    r = self.site.nfit_profile(*run, *flags)
                    self.assertNotEqual(r.returncode, 0)
                    self.assertIn(said, r.stderr)
                    self.assertIn('Nothing was analysed.', r.stderr)
                    self.assertEqual((glob.glob(os.path.join(self.site.dir, 'output', '*')), glob.glob(os.path.join(self.site.dir, 'history', '*', 'nfit.hist*'))), ([], []))

    def test_what_every_profile_requests_changes_nothing(self):
        for behaviour in ('fixed', 'match'):
            for lists in ((NORM, '50,90'), (ABS, '90'), (NORM, '90.0, 25,75', ABS, '90')):
                with self.subTest(behaviour=behaviour, lists=lists):
                    results = []
                    for flags in ((), lists):
                        r = self.site.nfit_profile('--decay-over-states', f'--runq-perc-behavior={behaviour}', *flags)
                        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
                        results.append(self.site.result())
                    self.assertEqual(results[0], results[1])


if __name__ == '__main__':
    unittest.main(verbosity=2)
