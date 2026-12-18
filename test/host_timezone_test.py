#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/host_timezone_test.py
# PURPOSE  : The figures do not depend on the time zone of the host. With no
#            site time zone (nfit.vms.cfg timezone), every time is read on its
#            recorded clock; the engine's day boundaries followed the host's
#            local midnight before (release check of 19 December 2026: a
#            standby's credible peak 0.80 in UTC, 0.79 on a host at UTC+2).
#            The same synthetic analysis is run with the host at UTC and at
#            UTC+2 and the CSVs must agree.
# USAGE    : python3 host_timezone_test.py      (from test/; or via dev/run-tests)
# ==============================================================================
import os
import re
import shutil
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import powerha_roles_test as H


@unittest.skipUnless(H.perl_ready(), 'perl with JSON and List::MoreUtils needed')
class HostTimezoneTest(unittest.TestCase):

    def test_the_figures_do_not_depend_on_the_zone_of_the_host(self):
        saved = os.environ.get('TZ')
        csv = {}
        try:
            for zone in ('UTC', 'Etc/GMT-2'):        # Etc/GMT-2 is UTC+2
                os.environ['TZ'] = zone
                result = H.run(True)
                self.assertEqual(result['proc'].returncode, 0, result['proc'].stderr[-600:])
                csv[zone] = re.sub(r'\b20\d{6}\b', 'DATE', result['csv'])     # the run date in names
                shutil.rmtree(result['root'], ignore_errors=True)
        finally:
            if saved is None:
                os.environ.pop('TZ', None)
            else:
                os.environ['TZ'] = saved
        self.assertTrue(csv['UTC'])
        self.assertEqual(csv['UTC'], csv['Etc/GMT-2'])


if __name__ == '__main__':
    unittest.main()
