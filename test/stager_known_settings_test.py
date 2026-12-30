#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/stager_known_settings_test.py
# PURPOSE  : nfit-stage-influxdb, and the entitlement, virtual processors, SMT and
#            capped setting that a cache knows (30 December 2026), through the
#            complete program, against a synthetic InfluxDB. InfluxDB gives none of
#            them, or not all, for a while.
#            - a row of --config that leaves settings out: an append keeps the known
#              ones, a full capture is refused; what the row gives counts, 0 too;
#            - a setting that InfluxDB alone does not give: the same;
#            - a refused run leaves the cache and the point of the next append, and
#              the same command later gives what a clean capture gives;
#            - an append adds no state for the time that the cache holds already, and a
#              full capture has no setting for a time at which there was another;
#            - a first capture is made, and names what is missing or assumed.
# USAGE    : python3 test/stager_known_settings_test.py
# ==============================================================================
import json
import os
import unittest

import stager_pool_test as pool
from stager_configuration_gap_test import EVERY, GapCase
from stager_selection_test import APPEND, FULL

SIZING = ('entitlement', 'virtual_cpus', 'smt', 'capped')
FIELD = {'entitlement': 'entitlement', 'virtual_cpus': 'desired_vcpus', 'smt': 'smtthreads', 'capped': 'capped'}
HEAD = 'hostname,serial,entitledcpu,smt,maxcpu,capped\n'
START = pool.DAY_NS // pool.NS


class KnownCase(GapCase):

    def row(self, text):
        path = os.path.join(self.tmp, 'site.csv')
        with open(path, 'w') as fh:
            fh.write(HEAD + text + '\n')
        return f'--config {path}'

    def timeline(self, vm='vmB', serial='S1'):
        """[(first and last minute of the day, the four settings)]"""
        with open(self.path(serial, '.nfit.cache.states')) as fh:
            return [((s['start_epoch'] - START) // 60, (s['end_epoch'] - START) // 60, tuple(s['metadata'].get(k) for k in SIZING)) for s in json.load(fh)[vm]]

    def configured(self, *changes, lost=()):
        """The configuration of vmB as InfluxDB has it: its values, and changes [(minute, {setting: value})]; without the lost settings."""
        def events(*args, **kwargs):
            found = pool.config_events(*args, **kwargs)
            for minute, values in changes:
                for key, value in values.items():
                    if FIELD[key] in found:                                                 # the program asks for some fields at a time
                        others = [r for r in found[FIELD[key]] if r['host'] != 'vmB' or minute]
                        found[FIELD[key]] = others + [{'ts': START + minute * 60, 'host': 'vmB', 'value': value}]
            return {f: [r for r in rows if r['host'] != 'vmB' or f not in {FIELD[k] for k in lost}] for f, rows in found.items()}
        self.st.get_config_events_by_measurement = events

    def held(self, line, *said):
        """Refused, with nothing of S1 changed."""
        before = self.system('S1')
        _, err = self.stager(line, 1)
        for text in (*said, 'Its cache is as it was and ends at 2026-10-01 01:59:'):
            self.assertIn(text, err)
        self.assertEqual(self.system('S1'), before, line)

    def same_as_clean(self, target='--mgsys S1'):
        control = os.path.join(self.tmp, 'control')
        self.stager(f'{target} {FULL}', stage=control)
        self.assertEqual(self.rows(), self.rows(stage=control))
        with open(self.path('S1', '.nfit.cache.states', control)) as fh:
            clean = json.load(fh)
        with open(self.path('S1', '.nfit.cache.states')) as fh:
            self.assertEqual(json.load(fh), clean)


class RowTests(KnownCase):

    def test_a_row_that_leaves_settings_out(self):
        for row, missing in (('vmB,S1,,8,,', 'entitledcpu, maxcpu'), ('vmB,,,,,', 'entitledcpu, maxcpu'), ('vmB,S1,1.00,8,,0', 'maxcpu'), ('vmB,S1,,8,2,0', 'entitledcpu')):
            for more in ('', ' --cleanup') if row == 'vmB,S1,,8,,' else ('',):
                with self.subTest(row=row, more=more):
                    self.begin('--mgsys S1')
                    self.lose('vmB')
                    self.held(f'--mgsys S1 {FULL}{more} {self.row(row)}', f'  - S1: no {missing} in --config, which the cache has, for vmB; so not staged either: vmA, vmC.',
                              'A new cache would not have settings that the present one has.', 'give the complete configuration of these LPARs with --config.', '--append continues it')
                    self.restore()
                    self.stager(f'--mgsys S1 {FULL}{more}')
                    self.assertEqual(self.rows(), EVERY['S1'])
                    self.same_as_clean()
            with self.subTest(row=row, how='append'):
                self.begin('--mgsys S1')
                self.lose('vmB')
                _, err = self.stager(f'--mgsys S1 {APPEND} {self.row(row)}')
                self.assertRegex(err, r"WARNING: Configuration for 'vmB' not in InfluxDB\. Using fallback from --config; the cache's last value kept, as the file gives none: .*" + missing.split(', ')[0])
                self.assertNotIn('is assumed', err)
                self.assertEqual((self.rows(), self.timeline()), (EVERY['S1'], [(0, 239, (1.0, 2, 8, 0))]))
                self.restore()
                self.stager(f'--mgsys S1 {APPEND}')
                self.same_as_clean()

    def test_what_the_row_gives_counts(self):
        for how in (APPEND, FULL):
            with self.subTest(how):
                self.tearDown()
                self.setUp()
                self.configured((0, {'capped': 1}))
                self.stager(f'--mgsys S1 {FULL}')
                self.fake.points += self.points('vmA', 'vmB', 'vmC', hours=2)
                self.lose('vmB')
                self.stager(f'--mgsys S1 {how} {self.row("vmB,S1,2.50,4,3,0")}')         # capped 0 is a value
                given = (2.5, 3, 4, 0)
                self.assertEqual(self.timeline(), [(0, 239, given)] if how == FULL else [(0, 119, (1.0, 2, 8, 1)), (119, 239, given)])
        # In an append the row and the cache together.
        self.begin('--mgsys S1')
        self.lose('vmB')
        self.stager(f'--mgsys S1 {APPEND} {self.row("vmB,S1,2.50,,,")}')
        self.assertEqual(self.timeline(), [(0, 119, (1.0, 2, 8, 0)), (119, 239, (2.5, 2, 8, 0))])

    def test_a_row_in_the_place_of_several_states(self):
        self.configured((60, {'entitlement': 3.0}))
        self.stager(f'--mgsys S1 {FULL}')
        self.assertEqual(self.timeline(), [(0, 59, (1.0, 2, 8, 0)), (60, 119, (3.0, 2, 8, 0))])
        self.lose('vmB')
        _, err = self.stager(f'--mgsys S1 {FULL} {self.row("vmB,S1,2.00,8,2,0")}')
        self.assertIn("WARNING: the cache has 2 configuration states for 'vmB'. The row of --config takes their place for the whole period.", err)
        self.assertEqual(self.timeline(), [(0, 119, (2.0, 2, 8, 0))])

    def test_the_same_incomplete_row_again(self):
        """Nothing is known but what was assumed: the command stays repeatable."""
        self.lose('vmB')
        for how in (FULL, FULL, APPEND, FULL):
            _, err = self.stager(f'--mgsys S1 {how} {self.row("vmB,S1,2.50,,4,")}')
            self.assertEqual(self.timeline(), [(0, 119, (2.5, 4, 8, 0))])
        self.assertIn('  - vmB: smt, capped, ', err)
        for how in (FULL, APPEND):                                                      # nor does a cache with assumed settings only stand in the way of a row
            self.tearDown()
            self.setUp()
            self.lose('vmB')
            self.stager(f'--mgsys S1 {FULL}')
            self.fake.points += self.points('vmA', 'vmB', 'vmC', hours=2)
            _, err = self.stager(f'--mgsys S1 {how} {self.row("vmB,S1,2.50,,4,")}')
            self.assertEqual(self.timeline()[-1][2], (2.5, 4, 8, 0))
            self.assertIn('  - vmB: smt, capped, ', err)

    def test_an_earlier_state_is_known_too(self):
        """The last state was assumed by an earlier build, over a known one."""
        self.stager(f'--mgsys S1 {FULL}')
        path = self.path('S1', '.nfit.cache.states')
        with open(path) as fh:
            states = json.load(fh)
        assumed, _ = self.st.fallback_metadata(None, 'S1')
        states['vmB'].append({'start_epoch': START + 7200, 'end_epoch': START + 7300, 'metadata': assumed})
        with open(path, 'w') as fh:
            json.dump(states, fh)
        self.lose('vmB')
        self.held(f'--mgsys S1 {FULL}', '  - S1: no usable configuration for vmB')
        self.held(f'--mgsys S1 {FULL} {self.row("vmB,S1,,8,2,0")}', '  - S1: no entitledcpu in --config, which the cache has, for vmB')


class SourceTests(KnownCase):

    def test_a_setting_that_influxdb_does_not_give(self):
        for target, others in (('--mgsys S1', 'vmA, vmC'), ('--mgsys S1,S2', 'vmA, vmC'), ('--vms vmA,vmB', 'vmA')):
            for lost in (('entitlement', 'capped'), ('virtual_cpus',), ('smt',)) if target == '--mgsys S1' else (('capped',),):
                with self.subTest(target=target, lost=lost):
                    self.begin(target)
                    self.lose('vmB', fields=[FIELD[key] for key in lost])
                    for more in ('', ' --cleanup') if target == '--mgsys S1' else ('',):
                        self.held(f'{target} {FULL}{more}', f"  - S1: no {', '.join(sorted(lost))} in InfluxDB, which the cache has, for vmB; so not staged either: {others}.",
                                  'Run the same command again when InfluxDB has the configuration.\n', '--append continues it and keeps their last values.')
                    if 'S2' in target:
                        self.assertEqual(self.rows('S2'), {'vmD': 240})
                    self.stager(f'{target} {APPEND}')                                    # as the message says
                    self.assertEqual((self.rows()['vmB'], self.timeline()), (240, [(0, 239, (1.0, 2, 8, 0))]))
                    self.restore()
                    self.stager(f'{target} {FULL}')
                    self.same_as_clean(target)

    def test_a_first_capture_names_what_is_missing(self):
        self.lose('vmB', fields=['entitlement', 'capped'])
        _, err = self.stager(f'--mgsys S1 {FULL}')
        said = 'WARNING: InfluxDB gives no complete configuration for 1 LPAR(s). Confirm it before their sizing is used:\n  - vmB: no entitlement, capped\n'
        self.assertIn(said, err)
        self.assertEqual(self.timeline(), [(0, 119, (None, 2, 8, None))])
        for how in (APPEND, FULL):                                                      # the cache knows none either
            self.assertIn(said, self.stager(f'--mgsys S1 {how}')[1])
        self.restore()
        self.assertNotIn('no complete configuration', self.stager(f'--mgsys S1 {FULL}')[1])
        self.assertEqual(self.timeline(), [(0, 119, (1.0, 2, 8, 0))])

    def test_a_setting_that_came_later(self):
        """A new LPAR whose entitlement InfluxDB has from its second hour on: repeating the capture loses nothing."""
        self.configured((60, {'entitlement': 3.0}))
        late = self.st.get_config_events_by_measurement
        self.st.get_config_events_by_measurement = lambda *a, **k: {
            f: [r for r in rows if not (f == 'entitlement' and r['host'] == 'vmB' and r['ts'] == START)] for f, rows in late(*a, **k).items()}
        for _ in range(2):
            self.stager(f'--mgsys S1 {FULL}')
            self.assertEqual(self.timeline(), [(0, 59, (None, 2, 8, 0)), (60, 119, (3.0, 2, 8, 0))])
        self.lose('vmB', fields=['entitlement'])
        self.held(f'--mgsys S1 {FULL}', 'no entitlement in InfluxDB, which the cache has, for vmB')

    def test_nothing_is_said_of_an_earlier_time(self):
        """The entitlement was 1.0 for an hour, then 3.0. An append reads the day again."""
        for lost, change in (((), None), ((), (180, {'smt': 4})), (('entitlement',), (180, {'smt': 4})), (('entitlement',), None), (('smt', 'capped'), (180, {'virtual_cpus': 4}))):
            with self.subTest(lost=lost, change=change):
                self.tearDown()
                self.setUp()
                first = (60, {'entitlement': 3.0})
                self.configured(first)
                self.stager(f'--mgsys S1 {FULL}')
                self.fake.points += self.points('vmA', 'vmB', 'vmC', hours=2)
                self.configured(first, *([change] if change else []), lost=lost)
                self.stager(f'--mgsys S1 {APPEND}')
                known = (3.0, 2, 8, 0)
                now = tuple(dict(zip(SIZING, known), **(change or (0, {}))[1])[key] for key in SIZING)
                self.assertEqual(self.timeline(), [(0, 59, (1.0, 2, 8, 0))] + ([(60, 179, known), (180, 239, now)] if change else [(60, 239, known)]))
                if not lost:
                    self.same_as_clean()
                self.held_full(first)

    def test_no_reading_since_the_last_run(self):
        """vmB ran in the first hours of the day only, and its configuration is gone: an append leaves what the cache has."""
        for lost, row in ((None, 'vmB,S1,,8,,'), (None, 'vmB,S1,2.50,4,3,1'), (['entitlement'], None)):
            with self.subTest(lost=lost, row=row):
                self.tearDown()
                self.setUp()
                self.stager(f'--mgsys S1 {FULL}')
                self.fake.points += self.points('vmA', 'vmC', hours=2)
                self.lose('vmB', fields=lost)
                _, err = self.stager(f'--mgsys S1 {APPEND} {self.row(row) if row else ""}')
                self.assertEqual('The row of --config is not used; a full capture applies it' in err, row == 'vmB,S1,2.50,4,3,1')
                self.assertEqual((self.rows(), self.timeline()), ({'vmA': 240, 'vmB': 120, 'vmC': 240}, [(0, 119, (1.0, 2, 8, 0))]))

    def held_full(self, first):
        before = self.system('S1')
        self.configured(first, lost=('entitlement',))
        self.stager(f'--mgsys S1 {FULL}', 1)
        self.assertEqual(self.system('S1'), before)


if __name__ == '__main__':
    unittest.main(verbosity=2)
