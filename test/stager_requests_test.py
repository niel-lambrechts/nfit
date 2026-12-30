#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/stager_requests_test.py
# PURPOSE  : What nfit-stage-influxdb says and leaves where a requested system or
#            LPAR gave no readings (30 December 2026), through the complete
#            program, against a synthetic InfluxDB.
#            - it is named and the exit status is 1, whatever --pool-capture says;
#              the others are staged;
#            - its cache stays: configuration without readings makes no empty one;
#            - an append that finds nothing new still succeeds;
#            - data_start and data_end are those of each system, not of the run;
#            - a failed publication (4) and incomplete pool evidence (3) keep their
#              status.
# USAGE    : python3 test/stager_requests_test.py
# ==============================================================================
import os
import unittest
from unittest import mock

import stager_pool_test as pool
from fake_influxdb import Fault
from stager_selection_test import APPEND, FULL, StagerCase

GONE = "not staged: InfluxDB gave no usable readings and configuration for the period."


class RequestTests(StagerCase):

    def test_a_missing_system_is_named_and_the_others_are_staged(self):
        for capture in ('', ' --pool-capture required', ' --pool-capture off', ' --l1-schema 1'):
            with self.subTest(capture):
                stage = os.path.join(self.tmp, 'some' + capture.replace(' ', ''))
                _, err = self.stager(f'--mgsys S1,MISSING {FULL}{capture}', 1, stage)
                self.assertIn(f'ERROR: 1 requested managed system(s) {GONE}\n  - MISSING\n', err)
                self.assertEqual((self.rows('S1', stage), sorted(n for n in os.listdir(stage) if n[0] != '.')), ({'vmA': 120, 'vmB': 120, 'vmC': 120}, ['S1']))
                _, err = self.stager(f'--mgsys MISSING,NONE {FULL}{capture}', 1, stage)
                self.assertIn(f'ERROR: 2 requested managed system(s) {GONE}\n  - MISSING\n  - NONE\n', err)

    def test_configuration_without_readings_makes_no_empty_cache(self):
        self.stager(f'--mgsys S1,S2 {FULL}')
        self.fake.points = self.points('vmA', 'vmB', 'vmC') + self.points('vmA', hours=2)
        before = {name: digest for name, digest in self.tree().items() if name.startswith('S2')}
        for more in ('', ' --cleanup'):
            _, err = self.stager(f'--mgsys S1,S2 {FULL}{more}', 1)
            self.assertIn('  - S2: its cache is as it was and ends at 2026-10-01 01:59:12\n', err)
            self.assertEqual({name: digest for name, digest in self.tree().items() if name.startswith('S2')}, before)
        self.assertEqual(self.rows(), {'vmA': 240, 'vmB': 120, 'vmC': 120})
        # Only the run queue: nothing to size, so no cache either.
        self.fake.points += [p for p in self.points('vmD') if p['measurement'] == 'kernel']
        self.stager(f'--mgsys S1,S2 {FULL}', 1)
        self.assertEqual({name: digest for name, digest in self.tree().items() if name.startswith('S2')}, before)
        fresh = os.path.join(self.tmp, 'fresh')
        self.stager(f'--mgsys S1,S2 {FULL}', 1, fresh)
        self.assertFalse(os.path.exists(os.path.join(fresh, 'S2')))

    def test_a_missing_lpar(self):
        self.fake.points = self.points('vmA')
        _, err = self.stager(f'--vms vmA,vmB {FULL}', 1)
        self.assertIn(f'ERROR: 1 requested LPAR(s) {GONE}\n  - vmB\n', err)
        self.assertEqual(self.rows(), {'vmA': 120})
        # With readings and no configuration, the system is not staged at all: stager_configuration_gap_test.py.
        self.fake.points = self.points('vmA', 'vmB')
        with mock.patch.object(pool, 'SERIAL_OF', {'vmA': 'S1'}):
            _, err = self.stager(f'--vms vmA,vmB {FULL}', 1, os.path.join(self.tmp, 'other'))
        self.assertIn('  - S1: no usable configuration for vmB; so not staged either: vmA\n', err)

    def test_a_replacement_keeps_every_selected_lpar(self):
        self.stager(f'--vms vmA,vmB,vmD {FULL}')
        self.fake.points = self.points('vmA', 'vmD', hours=1)
        for more in ('', ' --cleanup'):
            self.refused(f'--vms vmA,vmB,vmD {FULL}{more}', 'S1: it holds vmB, without readings in the period, and would lose them')

    def test_appends_that_find_nothing_new(self):
        self.stager(f'--mgsys S1,S2 {FULL}')
        before = self.rows(), self.rows('S2')
        self.stager(f'--mgsys S1 {APPEND}')                                      # the day is read again, and holds no more
        out, _ = self.stager('--mgsys S1 --append --endd 2026-09-30')
        self.assertIn('Cache is already up to date', out)
        self.assertEqual((self.rows(), self.rows('S2')), before)
        self.refused('--mgsys S1,S9 --append --endd 2026-09-30', f'ERROR: 1 requested managed system(s) {GONE}\n  - S9\n')
        self.refused(f'--mgsys S9 {APPEND}', '  - S9\n')
        self.fake.points = self.points('vmA', 'vmB', 'vmC')                      # the source no longer has S2
        self.refused(f'--mgsys S2 {APPEND}', '  - S2: its cache is as it was and ends at 2026-10-01 01:59:12\n')

    def test_a_stopped_system_does_not_look_current(self):
        self.fake.points += self.points('vmD', hours=26)
        self.fake.points = [p for p in self.fake.points if p['tags']['host'] != 'vmD' or p['time_ns'] >= pool.DAY_NS + 86400 * pool.NS]
        self.stager('--mgsys S1,S2 --startd 2026-10-01 --endd 2026-10-02')
        window = lambda s: (self.manifest(s)['data_start'], self.manifest(s)['data_end'])
        self.assertEqual((window('S1'), window('S2')), (('2026-10-01', '2026-10-01 01:59:45'), ('2026-10-02', '2026-10-02 03:59:12')))
        self.fake.points += self.points('vmD', hours=28)
        self.stager('--mgsys S1,S2 --append --endd 2026-10-02')
        self.assertEqual((window('S1'), window('S2')), (('2026-10-01', '2026-10-01 01:59:45'), ('2026-10-02', '2026-10-02 05:59:12')))

    def test_the_other_statuses(self):
        self.fake.faults = [Fault(('SELECT', '"processor_pool"'), 'interrupt', after=0, times=None)]
        self.stager(f'--mgsys S1 {FULL} --pool-capture required', 3)
        self.stager(f'--mgsys S1,MISSING {FULL} --pool-capture required', 1)
        with mock.patch.object(self.st, 'publish_generation', side_effect=self.st.PublicationError('refused here')):
            self.stager(f'--mgsys S1,MISSING {FULL}', 4)

    def test_the_length_of_a_cache(self):
        self.fake.points += self.points('vmA', hours=72)
        run = '--mgsys S1 --startd 2026-10-01 --endd 2026-10-04 --max-cache-days'
        _, err = self.stager(f'{run} 2')
        self.assertIn('WARNING: Cache span for S1 is now 3 days, exceeding --max-cache-days=2.', err)
        for days in (3, 0):
            self.assertNotIn('Cache span', self.stager(f'{run} {days}')[1])

    def test_cache_info_lists_every_cache(self):
        self.stager(f'--mgsys S1,S2 {FULL}')
        out, _ = self.stager('--mgsys S1 --show-cache-info')
        self.assertTrue('\nS1 ' in out and '\nS2 ' in out)


if __name__ == '__main__':
    unittest.main(verbosity=2)
