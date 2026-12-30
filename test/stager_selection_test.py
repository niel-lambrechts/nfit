#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/stager_selection_test.py
# PURPOSE  : A cache of nfit-stage-influxdb is continued or replaced only with the
#            selection it was staged with (30 December 2026), through the complete
#            program, against a synthetic InfluxDB.
#            - after any accepted sequence of runs, each LPAR has the readings of a
#              fresh capture;
#            - a run for some LPARs neither continues nor replaces the cache of a
#              whole system, nor one of other LPARs; a refused run changes nothing,
#              on any system;
#            - a cache of before v10 that names no selection is continued, unless
#              InfluxDB holds earlier readings that it lacks;
#            - LPARs that left, are new or moved do not get in the way.
# USAGE    : python3 test/stager_selection_test.py
# ==============================================================================
import copy
import csv
import hashlib
import os
import unittest
from collections import Counter
from unittest import mock

import stager_pool_test as pool
from stager_pool_test import DAY_NS, NS

FULL = '--startd 2026-10-01 --endd 2026-10-01'
APPEND = '--append --endd 2026-10-01'
REFUSED = 'ERROR: the selection does not fit the existing cache. Nothing was changed.'


@unittest.skipUnless(pool.HAVE_CLIENT, 'influxdb client package not installed')
class StagerCase(unittest.TestCase):
    """The synthetic InfluxDB of the pool tests: vmA, vmB and vmC on S1, vmD on S2, two hours of readings a minute apart."""
    setUpClass = classmethod(pool.PoolCaptureTests.setUpClass.__func__)
    tearDownClass = classmethod(pool.PoolCaptureTests.tearDownClass.__func__)
    tearDown = pool.PoolCaptureTests.tearDown
    run_main, path, manifest = pool.PoolCaptureTests.run_main, pool.PoolCaptureTests.path, pool.PoolCaptureTests.manifest
    ALL = pool.build_dataset()

    def setUp(self):
        pool.PoolCaptureTests.setUp(self)
        self.st.get_config_events_by_measurement = pool.config_events
        self.fake.points = copy.deepcopy(self.ALL)

    def points(self, *hosts, hours=0, serial=None):
        """The two hours of readings of these LPARs, moved by so many hours."""
        found = [copy.deepcopy(p) for p in self.ALL if p['tags']['host'] in hosts]
        for p in found:
            p['time_ns'] += int(hours * 3600) * NS
            p['tags']['serial_no'] = serial or p['tags']['serial_no']
        return found

    def stager(self, line, code=0, stage=None):
        rc, out, err = self.run_main(*line.split(), stage=stage)
        self.assertEqual(rc, code, f'{line}: {err[-600:]}')
        return out, err

    def rows(self, serial='S1', stage=None):
        with open(self.path(serial, '.nfit.cache.data', stage)) as fh:
            return dict(sorted(Counter(row['VMName'] for row in csv.DictReader(fh)).items()))

    def tree(self):
        found = {}
        for folder, _, names in os.walk(self.stage):
            for name in names:
                if not name.endswith('.lock'):
                    with open(os.path.join(folder, name), 'rb') as fh:
                        found[os.path.relpath(os.path.join(folder, name), self.stage)] = hashlib.sha256(fh.read()).hexdigest()
        return found

    def refused(self, line, *texts, code=1):
        before = self.tree()
        _, err = self.stager(line, code)
        for text in texts:
            self.assertIn(text, err)
        self.assertEqual(self.tree(), before, line)

    def forget_selection(self, serial='S1'):
        """As a build before v10 recorded it left the manifest."""
        path = self.path(serial, '.nfit.cache.manifest')
        with open(path) as fh:
            lines = [line for line in fh if not line.startswith('cpu_scope:')]
        with open(path, 'w') as fh:
            fh.writelines(lines)


class SelectionTests(StagerCase):

    def setUp(self):
        super().setUp()
        self.vmfile = os.path.join(self.tmp, 'hosts')
        with open(self.vmfile, 'w') as fh:
            fh.write('vmC\n\n')

    def test_some_lpars_never_touch_a_whole_system(self):
        self.stager(f'--mgsys S1,S2 {FULL}')
        self.assertEqual(self.manifest('S1')['cpu_scope'], 'managed system')
        self.fake.points += self.points('vmA', 'vmB', 'vmC', 'vmD', hours=2)
        for known in (True, False):                                              # and where the cache names no selection
            for lpars in ('--vms vmC', f'--vmfile {self.vmfile}', '--vms vmA,vmD'):
                for how in (APPEND, FULL, f'{FULL} --cleanup', f'{FULL} --pool-capture off'):
                    with self.subTest(lpars=lpars, how=how, known=known):
                        self.refused(f'{lpars} {how}', REFUSED, 'stage into another directory (--datadir).',
                                     'S1: it holds the whole system, and this run selects LPARs' if known else 'S1: it holds LPARs that this run does not select')
            self.forget_selection()
        self.stager(f'--mgsys S1 {APPEND}')
        self.stager(f'--mgsys S1 {FULL}', stage=os.path.join(self.tmp, 'control'))
        self.assertEqual(self.rows(), {'vmA': 240, 'vmB': 240, 'vmC': 240})
        self.assertEqual(self.rows(), self.rows(stage=os.path.join(self.tmp, 'control')))
        self.assertEqual(self.manifest('S1')['cpu_scope'], 'managed system')

    def test_a_selection_continues_and_replaces_its_own_cache(self):
        self.stager(f'--vms vmA,vmC {FULL}')
        self.assertRegex(self.manifest('S1')['cpu_scope'], r'^hosts sha256:[0-9a-f]{64}; count=2$')
        self.fake.points += self.points('vmA', 'vmB', 'vmC', hours=2)
        self.stager(f'--vms vmC,vmA,vmA {APPEND}')                               # the order does not matter
        self.assertEqual(self.rows(), {'vmA': 240, 'vmC': 240})
        self.stager(f'--vms vmA,vmC {FULL}')
        for lpars in ('--vms vmA', '--vms vmA,vmB,vmC', f'--vmfile {self.vmfile}'):
            self.refused(f'{lpars} {APPEND}', REFUSED, 'S1: it was staged with another list of LPARs\n')
            self.refused(f'{lpars} {FULL}', REFUSED, 'S1: it was staged with another list of LPARs (--cleanup replaces it)')
        self.refused(f'--mgsys S1 {APPEND}', REFUSED, 'S1: it holds selected LPARs only, and this run is for the whole system\n')
        self.refused(f'--mgsys S1 {FULL}', REFUSED, 'S1: it holds selected LPARs only, and this run is for the whole system (--cleanup replaces it)')
        self.stager(f'--vms vmB,vmC {FULL} --cleanup')
        self.assertEqual(self.rows(), {'vmB': 240, 'vmC': 240})
        self.stager(f'--mgsys S1 {FULL} --cleanup')
        self.assertEqual((self.rows(), self.manifest('S1')['cpu_scope']), ({'vmA': 240, 'vmB': 240, 'vmC': 240}, 'managed system'))

    def test_a_system_that_shows_only_during_the_run_stops_it_too(self):
        """vmA has moved to S2, whose cache does not know it. S1 would have been written first."""
        self.stager(f'--mgsys S2 {FULL}')
        self.fake.points += self.points('vmA', hours=2, serial='S2')
        events = pool.config_events
        self.st.get_config_events_by_measurement = lambda *a, **k: {
            f: found + [{'ts': DAY_NS // NS + 7200, 'host': 'vmA', 'value': 'S2'}] * (f == 'serial_no') for f, found in events(*a, **k).items()}
        self.refused(f'--vms vmA {FULL}', REFUSED, 'S2: it holds the whole system')
        self.assertFalse(os.path.exists(os.path.join(self.stage, 'S1')))
        self.stager(f'--vms vmA {FULL}', stage=os.path.join(self.tmp, 'own'))
        self.assertEqual([self.rows(s, os.path.join(self.tmp, 'own')) for s in ('S1', 'S2')], [{'vmA': 120}, {'vmA': 120}])


class EarlierCacheTests(StagerCase):
    """Caches that do not name their selection."""

    def test_a_whole_system_is_continued(self):
        """vmB leaves, vmC comes late in the day: neither is a reason to refuse."""
        self.fake.points = self.points('vmA') + self.points('vmA', hours=2) + self.points('vmB')
        self.stager(f'--mgsys S1 {FULL}')
        self.forget_selection()
        self.fake.points += self.points('vmA', hours=4) + self.points('vmC', hours=4)
        self.stager(f'--mgsys S1 {APPEND}')
        self.assertEqual((self.rows(), self.manifest('S1')['cpu_scope']), ({'vmA': 360, 'vmB': 120, 'vmC': 120}, 'managed system'))
        self.forget_selection()
        self.stager(f'--mgsys S1 {FULL}')                                        # a full capture replaces it, as before
        self.assertEqual(self.manifest('S1')['cpu_scope'], 'managed system')

    def test_skipped_readings_refuse_an_append(self):
        for how in ('continued', 'replaced'):
            with self.subTest(how):
                self.tearDown()
                self.setUp()
                self.fake.points = self.points('vmA', 'vmC')
                self.stager(f'--mgsys S1 {FULL}')
                self.fake.points += self.points('vmA', 'vmC', hours=2) + self.points('vmA', 'vmC', hours=4)
                # What an earlier build made of --vms vmC on the cache of the system.
                with mock.patch.object(self.st, 'scope_conflict', lambda *a: None):
                    self.stager(f'--vms vmC {APPEND if how == "continued" else FULL}')
                self.assertEqual(self.rows(), {'vmA': 120, 'vmC': 360} if how == 'continued' else {'vmC': 360})
                self.forget_selection()
                self.fake.points += self.points('vmA', 'vmC', hours=6)
                self.refused(f'--mgsys S1 {APPEND}', REFUSED, 'S1: earlier readings of vmA are in InfluxDB and not in the cache')
                self.stager(f'--mgsys S1 {FULL}')
                self.assertEqual(self.rows(), {'vmA': 480, 'vmC': 480})

    def test_selected_lpars_are_continued_with_the_same_ones(self):
        self.stager(f'--vms vmA,vmB {FULL}')
        self.forget_selection()
        self.fake.points += self.points('vmA', 'vmB', 'vmC', hours=2)
        self.refused(f'--vms vmA {APPEND}', REFUSED, 'S1: it holds LPARs that this run does not select')
        self.refused(f'--vms vmA,vmB,vmC {APPEND}', REFUSED, 'S1: earlier readings of vmC are in InfluxDB and not in the cache')
        self.stager(f'--vms vmA,vmB {APPEND}')
        self.assertEqual(self.rows(), {'vmA': 240, 'vmB': 240})


class TargetTests(StagerCase):

    def test_a_target_without_a_name(self):
        empty = os.path.join(self.tmp, 'empty')
        open(empty, 'w').close()
        for target in ('--mgsys ,', '--vms ,', f'--vmfile {empty}'):
            self.refused(f'{target} {FULL}', 'the target option names no managed system or LPAR.', code=2)
        self.refused(f'--vmfile {empty}.none {FULL}', 'cannot be read', code=2)
        self.stager(f'--mgsys S1,,S1 {FULL}')
        self.assertEqual(self.rows(), {'vmA': 120, 'vmB': 120, 'vmC': 120})


if __name__ == '__main__':
    unittest.main(verbosity=2)
