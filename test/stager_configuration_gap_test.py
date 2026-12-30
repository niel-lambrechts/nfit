#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/stager_configuration_gap_test.py
# PURPOSE  : nfit-stage-influxdb where InfluxDB has readings of an LPAR and its
#            configuration is not there for a while (30 December 2026), through the
#            complete program, against a synthetic InfluxDB.
#            - no configuration: the systems of the LPAR are left as they are, with
#              status 1, and the next append gets every reading; the other systems
#              are staged; a first capture makes no cache of a part;
#            - configuration that does not name the system, or names it late: the
#              readings name it;
#            - a single system: nothing is assumed over a configuration the cache
#              knows; --config, and LPARs that never had one, are as before;
#            - one setting that is not there keeps its last value in an append;
#            - an LPAR that moved, where the configuration names the old system only;
#            - LPARs that no longer report are no reason to stop.
# USAGE    : python3 test/stager_configuration_gap_test.py
# ==============================================================================
import json
import os
import unittest

import stager_pool_test as pool
from stager_selection_test import APPEND, FULL, StagerCase

EVERY = {'S1': {'vmA': 240, 'vmB': 240, 'vmC': 240}, 'S2': {'vmD': 240}}


class GapCase(StagerCase):

    def lose(self, *hosts, fields=None, late=0):
        """InfluxDB no longer gives these fields of the configuration of these LPARs (None: any), or gives them so much later."""
        def events(*args, **kwargs):
            found = {}
            for field, rows in pool.config_events(*args, **kwargs).items():
                lost = [r for r in rows if r['host'] in hosts and (fields is None or field in fields)]
                found[field] = [r for r in rows if r not in lost] + ([dict(r, ts=r['ts'] + late) for r in lost] if late else [])
            return found
        self.st.get_config_events_by_measurement = events

    def restore(self):
        self.st.get_config_events_by_measurement = pool.config_events

    def system(self, serial):
        """Its files, as digests."""
        return {name: digest for name, digest in self.tree().items() if name.startswith(serial + os.sep)}

    def states(self, vm, serial='S1'):
        with open(self.path(serial, '.nfit.cache.states')) as fh:
            return [s['metadata'] for s in json.load(fh).get(vm, [])]

    def caches(self):
        return sorted(name for name in os.listdir(self.stage) if name[0] != '.') if os.path.isdir(self.stage) else []

    def begin(self, target, *flags):
        self.tearDown()
        self.setUp()
        self.stager(f'{target} {FULL} {" ".join(flags)}')
        self.fake.points += self.points('vmA', 'vmB', 'vmC', 'vmD', hours=2)


class GapTests(GapCase):

    def test_the_system_is_left_alone_and_loses_nothing(self):
        for target, systems, others in (('--vms vmA,vmB', ['S1'], '; so not staged either: vmA'), ('--vms vmA,vmB,vmD', ['S1', 'S2'], '; so not staged either: vmA'),
                                        ('--mgsys S1,S2', ['S1', 'S2'], '; so not staged either: vmA, vmC'), ('--mgsys S1', ['S1'], '; so not staged either: vmA, vmC')):
            more = (f'{FULL} --cleanup', f'{FULL} --pool-capture required', f'{APPEND} --l1-schema 1') if target == '--mgsys S1,S2' else ()
            for how in (APPEND, FULL, *more):
                with self.subTest(target=target, how=how):
                    layout = '--l1-schema 1' if 'schema 1' in how else ''
                    self.begin(target, layout)
                    before = self.system('S1')
                    self.assertTrue(any('pool.observations' in name for name in before))
                    self.lose('vmB')
                    _, err = self.stager(f'{target} {how}', 1)
                    self.assertIn('ERROR: 1 managed system(s) not staged: InfluxDB has readings of an LPAR and no usable configuration for it.', err)
                    self.assertIn(f'  - S1: no usable configuration for vmB{others}. Its cache is as it was and ends at 2026-10-01 01:59:', err)
                    self.assertNotIn('requested', err)
                    self.assertEqual(self.system('S1'), before)
                    if 'S2' in systems:                                          # not concerned
                        self.assertEqual(self.rows('S2'), {'vmD': 240})
                    self.restore()
                    self.stager(f'{target} {APPEND} {layout}')
                    wanted = {s: {vm: n for vm, n in EVERY[s].items() if '--mgsys' in target or vm in target} for s in systems}
                    self.assertEqual({s: self.rows(s) for s in systems}, wanted)
                    self.stager(f'{target} {FULL} {layout}', stage=os.path.join(self.tmp, 'control'))
                    self.assertEqual({s: self.rows(s, os.path.join(self.tmp, 'control')) for s in systems}, wanted)
                    self.assertEqual(len(self.states('vmB')), 1)
                    self.assertEqual(self.caches(), systems)

    def test_a_first_capture_makes_no_cache_of_a_part(self):
        for target, staged in (('--vms vmA,vmB', []), ('--vms vmB', []), ('--mgsys S1,S2', ['S2'])):
            self.tearDown()
            self.setUp()
            self.lose('vmB')
            _, err = self.stager(f'{target} {FULL}', 1)
            self.assertIn('  - S1: no usable configuration for vmB', err)
            self.assertEqual(self.caches(), staged)
            self.restore()
            self.stager(f'{target} {FULL}')
            self.assertEqual(self.rows()['vmB'], 120)

    def test_no_configuration_at_all(self):
        self.begin('--mgsys S1,S2')
        before = self.tree()
        self.lose('vmA', 'vmB', 'vmC', 'vmD')
        _, err = self.stager(f'--mgsys S1,S2 {APPEND}', 1)
        self.assertIn('ERROR: 2 managed system(s) not staged', err)
        self.assertEqual(self.tree(), before)

    def test_an_lpar_that_moved_concerns_both_systems(self):
        self.stager(f'--mgsys S1,S2 {FULL}')
        self.fake.points += self.points('vmA', 'vmC', 'vmD', hours=2) + self.points('vmB', hours=2, serial='S2')
        before = self.tree()
        self.lose('vmB')
        _, err = self.stager(f'--mgsys S1,S2 {APPEND}', 1)
        self.assertIn('  - S1: no usable configuration for vmB; so not staged either: vmA, vmC.', err)
        self.assertIn('  - S2: no usable configuration for vmB; so not staged either: vmD.', err)
        self.assertEqual(self.tree(), before)

    def test_a_move_before_the_configuration_of_the_new_system(self):
        """vmB reads on S2 for two hours, and its configuration still names S1 only."""
        moved = pool.config_events
        for target, both in (('--mgsys S1,S2', True), ('--vms vmA,vmB,vmD', True), ('--mgsys S1', False)):
            for how in (APPEND, FULL):
                with self.subTest(target=target, how=how):
                    self.tearDown()
                    self.setUp()
                    self.stager(f'{target} {FULL}')
                    self.fake.points += self.points('vmA', 'vmC', 'vmD', hours=2) + self.points('vmB', hours=2, serial='S2')
                    before = self.tree()
                    if not both:                                                 # S1 alone: the readings of S2 are not asked for
                        self.stager(f'{target} {how}')
                        self.assertEqual(self.rows(), {'vmA': 240, 'vmB': 120, 'vmC': 240})
                        continue
                    _, err = self.stager(f'{target} {how}', 1)
                    self.assertIn('  - S1: no usable configuration for vmB; so not staged either: vmA', err)
                    self.assertIn('  - S2: no usable configuration for vmB; so not staged either: vmD', err)
                    self.assertEqual(self.tree(), before)
                    self.st.get_config_events_by_measurement = lambda *a, **k: {
                        f: rows + [{'ts': pool.DAY_NS // pool.NS + 7200, 'host': 'vmB', 'value': 'S2'}] * (f == 'serial_no') for f, rows in moved(*a, **k).items()}
                    self.stager(f'{target} {APPEND}')
                    self.assertEqual((self.rows()['vmB'], self.rows('S2')), (120, {'vmB': 120, 'vmD': 240}))

    def test_readings_that_name_no_system(self):
        self.begin('--vms vmA,vmB,vmD')
        for p in self.fake.points:
            if p['tags']['host'] == 'vmB':
                p['tags'].pop('serial_no', None)
        self.lose('vmB')
        self.refused(f'--vms vmA,vmB,vmD {APPEND}', 'no configuration that does: vmB. Any system can be theirs. Nothing was changed.')

    def test_the_readings_name_the_system(self):
        """The serial number is not among the configuration, or comes an hour late."""
        for target, systems in (('--mgsys S1', ['S1']), ('--mgsys S1,S2', ['S1', 'S2']), ('--vms vmA,vmB', ['S1'])):
            for late in (0, 3600):
                for how in (APPEND, FULL):
                    with self.subTest(target=target, late=late, how=how):
                        self.begin(target)
                        self.lose('vmB', fields=('serial_no',), late=late)
                        self.stager(f'{target} {how}')
                        self.assertEqual((self.rows()['vmB'], self.rows()['vmA'], self.caches()), (240, 240, systems))
                        self.assertEqual([m['serial_number'] for m in self.states('vmB')], ['S1'])

    def test_lpars_that_no_longer_report(self):
        for target in ('--mgsys S1', '--mgsys S1,S2'):
            self.tearDown()
            self.setUp()
            self.stager(f'{target} {FULL}')
            self.fake.points = [p for p in self.fake.points if p['tags']['host'] != 'vmB'] + self.points('vmA', 'vmC', 'vmD', hours=2)
            self.lose('vmB')
            self.stager(f'{target} {APPEND}')
            self.assertEqual((self.rows(), len(self.states('vmB'))), ({'vmA': 240, 'vmB': 120, 'vmC': 240}, 1))


class SingleSystemTests(GapCase):

    def test_what_may_still_be_assumed(self):
        site = os.path.join(self.tmp, 'site.csv')
        self.lose('vmB')                                                         # it never had one: assumed, and assumed again
        self.stager(f'--mgsys S1 {FULL}')
        self.fake.points += self.points('vmA', 'vmB', 'vmC', hours=2)
        _, err = self.stager(f'--mgsys S1 {APPEND}')
        self.assertIn('  - vmB: all settings', err)
        self.assertEqual((self.rows(), [m['entitlement'] for m in self.states('vmB')]), (EVERY['S1'], [0.1]))
        with open(site, 'w') as fh:
            fh.write('hostname,entitledcpu,smt,maxcpu,capped\nvmB,2.50,8,4,0\n')
        _, err = self.stager(f'--mgsys S1 {APPEND} --config {site}')               # nothing to add: the states of these readings stay
        self.assertIn("WARNING: the cache holds every reading of 'vmB' already", err)
        self.assertEqual([m['entitlement'] for m in self.states('vmB')], [0.1])
        self.stager(f'--mgsys S1 {FULL} --config {site}')
        self.assertEqual([m['entitlement'] for m in self.states('vmB')], [2.5])
        before = self.tree()
        self.stager(f'--mgsys S1 {APPEND}', 1)                                   # now the cache knows one
        self.assertEqual(self.tree(), before)
        self.stager(f'--mgsys S1 {APPEND} --config {site}')

    def test_a_known_configuration_and_a_file(self):
        self.begin('--mgsys S1')
        site = os.path.join(self.tmp, 'site.csv')
        with open(site, 'w') as fh:
            fh.write('hostname,entitledcpu,smt,maxcpu,capped\nvmB,2.50,8,4,0\n')
        self.lose('vmB')
        self.stager(f'--mgsys S1 {APPEND} --config {site}')                      # said by the operator
        self.assertEqual((self.rows(), [m['entitlement'] for m in self.states('vmB')]), (EVERY['S1'], [1.0, 2.5]))

    def test_one_setting_that_is_not_there(self):
        for target in ('--mgsys S1', '--mgsys S1,S2', '--vms vmA,vmB'):
            with self.subTest(target):
                self.begin(target)
                known = self.states('vmB')
                self.lose('vmB', fields=('entitlement', 'capped'))
                _, err = self.stager(f'{target} {APPEND}')
                self.assertIn("WARNING: InfluxDB gives no capped, entitlement for 'vmB'. The last known value is kept.", err)
                self.assertEqual((self.states('vmB'), self.rows()['vmB']), (known, 240))

    def test_pool_only_says_what_the_cpu_data_hold(self):
        said = 'NOTE: the CPU data of S1 hold selected LPARs only.'
        self.stager(f'--vms vmC {FULL}')
        self.assertIn(said, self.stager('--mgsys S1 --pool-only')[0])
        self.stager(f'--mgsys S1 {FULL} --cleanup')
        self.assertNotIn(said, self.stager('--mgsys S1 --pool-only')[0])


if __name__ == '__main__':
    unittest.main(verbosity=2)
