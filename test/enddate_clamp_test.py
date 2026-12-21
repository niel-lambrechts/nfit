#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/enddate_clamp_test.py
# PURPOSE  : --enddate-clamp last-complete-month-end end to end, on a synthetic
#            capture whose last reading is 2026-01-31 23:59 (v10 release check
#            of 21 December 2026). The analysis must end on 2026-01-31: the
#            month is complete. Before the correction the last reading was
#            compared with midnight and January was dropped (2025-12-31). An
#            --enddate after the data is clamped from the data's end, so the
#            analysis does not end inside a month.
# USAGE    : python3 enddate_clamp_test.py      (from test/; or via dev/run-tests)
# ==============================================================================
import calendar
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import powerha_roles_test as H

REPO = H.REPO
PROFILE = os.environ.get('NFIT_PROFILE', os.path.join(REPO, 'nfit-profile'))
ENGINE = os.environ.get('NFIT_ENGINE', os.path.join(REPO, 'nfit'))
FIRST = calendar.timegm((2026, 1, 1, 0, 0, 0))
LAST = calendar.timegm((2026, 1, 31, 23, 59, 0))


def build(root):
    """A synthetic one-LPAR capture of January 2026 at one-minute samples, ending 2026-01-31 23:59."""
    os.makedirs(os.path.join(root, 'etc'))
    os.makedirs(os.path.join(root, 'output'))
    shutil.copy(PROFILE, os.path.join(root, 'nfit-profile'))
    shutil.copy(ENGINE, os.path.join(root, 'nfit'))
    for name in H.TRACKED_ETC:
        src = os.path.join(REPO, 'etc', name)
        if os.path.exists(src):
            shutil.copy(src, os.path.join(root, 'etc', name))
    open(os.path.join(root, 'etc', 'nfit.seasonality.cfg'), 'w').close()
    with open(os.path.join(root, 'etc', 'nfit.vms.cfg'), 'w') as fh:
        fh.write('[synvm1]\ntier = G3\n')
    cache = os.path.join(root, 'stage', 'SYN0001')
    os.makedirs(cache)
    rows = ['Timestamp,VMName,PhysC,RunQ']
    for e in range(FIRST, LAST + 60, 60):
        c = 0.6 + 0.2 * ((e // 3600) % 24 >= 8 and (e // 3600) % 24 < 17)
        rows.append('%s,synvm1,%.4f,%.4f' % (time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime(e)), c, c * 2))
    with open(os.path.join(cache, '.nfit.cache.data'), 'w') as fh:
        fh.write('\n'.join(rows) + '\n')
    with open(os.path.join(cache, '.nfit.cache.manifest'), 'w') as fh:
        fh.write('cache_build_status: success\ndata_start: 2026-01-01\ndata_end: 2026-01-31 23:59:00\n')
    states = {'synvm1': [{'start_epoch': FIRST, 'end_epoch': LAST, 'duration_days': 31,
                          'metadata': {'proc_clock': '3800MHz', 'serial_number': 'SYN0001', 'proc_type': 'PowerPC_POWER10',
                                       'proc_version': '2.0', 'max_cpu': 4, 'pool_id': 0, 'smt': 8, 'pool_cpu': 16,
                                       'entitlement': 1.0, 'capped': 0, 'virtual_cpus': 2}}]}
    with open(os.path.join(cache, '.nfit.cache.states'), 'w') as fh:
        json.dump(states, fh)
    with open(os.path.join(cache, '.nfit_stage_id'), 'w') as fh:
        fh.write('synthetic\n')
    return cache


def run(extra):
    root = tempfile.mkdtemp(prefix='nfit-clamp-')
    try:
        cache = build(root)
        res = subprocess.run(['perl', os.path.join(root, 'nfit-profile'), '--runq-perc-behavior=match', '--nmondir', cache,
                              '--enddate-clamp', 'last-complete-month-end'] + extra,
                             cwd=root, capture_output=True, text=True, timeout=600)
        m = re.search(r'--enddate-clamp last-complete-month-end: effective end \S+ (\d{4}-\d\d-\d\d)', res.stderr)
        return res, (m.group(1) if m else None)
    finally:
        shutil.rmtree(root, ignore_errors=True)


@unittest.skipUnless(H.perl_ready(), 'perl with JSON and List::MoreUtils needed')
class EnddateClampTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        # The two analyses run side by side.
        cls.out = {}
        cases = {'cache': [], 'later': ['--enddate', '2026-03-31']}
        threads = [threading.Thread(target=lambda k, a: cls.out.__setitem__(k, run(a)), args=(k, a)) for k, a in cases.items()]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

    def test_a_capture_ending_late_on_the_last_day_keeps_its_month(self):
        res, end = self.out['cache']
        self.assertEqual(res.returncode, 0, res.stderr[-800:])
        self.assertEqual(end, '2026-01-31', res.stderr[-800:])

    def test_an_end_date_after_the_data_is_clamped_from_the_data(self):
        res, end = self.out['later']
        self.assertEqual(end, '2026-01-31', res.stderr[-800:])


if __name__ == '__main__':
    unittest.main()
