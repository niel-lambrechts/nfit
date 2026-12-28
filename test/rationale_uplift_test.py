#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/rationale_uplift_test.py
# PURPOSE  : End to end (27 December 2026): in the run-queue uplift section of the
#            rationale, "PhysC after Upsizing" is the PhysC after growth plus the
#            additive CPU stated there, and the figure that enters the entitlement
#            section, for every profile; not the entitlement the guarantee checks
#            arrive at later. Two LPARs for 31 days: one with short peaks and no
#            queue, one with a queue near its limit.
# USAGE    : python3 test/rationale_uplift_test.py
# ==============================================================================
import glob
import os
import re
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta

from event_date_changes_test import Site, perl_ready


@unittest.skipUnless(perl_ready(), 'perl with JSON and List::MoreUtils needed')
class RationaleUpliftTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix='uplift-')
        site = Site(cls.tmp)
        os.makedirs(os.path.join(site.dir, 'input'))
        for name in ('quiet', 'queued'):
            with open(os.path.join(site.dir, 'input', f'{name}.nmon'), 'w') as fh:
                fh.write(f'AAA,host,{name}\nAAA,SerialNumber,SYNS001\nBBBL,04,VP,4\nBBBL,06,SMT,8\nBBBL,07,Capped,0\nBBBL,18,Pool,8\n')
                for sample in range(31 * 288):
                    when = datetime(2026, 1, 1) + timedelta(minutes=5 * sample)
                    load, queue = (2.8 if when.day >= 30 and when.hour == 10 else 0.8, 1) if name == 'quiet' else (3.8, 90)
                    key = f'T{sample + 1:05d}'
                    fh.write(f'ZZZZ,{key},{when:%H:%M:%S,%d-%b-%Y}\nLPAR,{key},{load},0,0,0,2\nPROC,{key},{queue}\n')
        site.run('./nfit-stage-nmon', '--srcdir', 'input')
        site.profile('--decay-over-states')
        cls.blocks = []
        for path in glob.glob(os.path.join(site.dir, 'output', '*hybrid*')):
            if path.endswith(('.log', '.profiles.txt')):
                with open(path) as fh:
                    cls.blocks += re.split(r'(?m)^(?=Profile Processed )', fh.read())[1:]

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_the_subtotal_is_growth_and_additive_cpu(self):
        def figure(block, label):
            found = re.search(r'(?m)^[ =>-]*%s *: (\d+\.\d+)' % re.escape(label), block)
            return float(found[1]) if found else None

        checked = uplifted = raised_later = 0
        for block in self.blocks:
            after = figure(block, 'PhysC after Upsizing')
            if after is None:
                continue
            checked += 1
            additive = figure(block, 'Final Additive CPU') or 0
            self.assertAlmostEqual(after, figure(block, 'PhysC after growth') + additive, delta=0.0002, msg=block[:3000])
            base = figure(block, 'Base Planning Demand')
            if base is not None:
                self.assertEqual(after, base)
            uplifted += additive > 0
            raised_later += figure(block, 'Recommended entitlement') > after + 0.05
        self.assertTrue(checked and uplifted and raised_later, (checked, uplifted, raised_later))


if __name__ == '__main__':
    unittest.main()
