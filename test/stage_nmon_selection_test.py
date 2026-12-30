#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/stage_nmon_selection_test.py
# PURPOSE  : Which systems and LPARs a command of nfit-stage-nmon stages (30
#            December 2026), through the complete program, on synthetic captures.
#            - a command that does not say one thing is refused before anything is
#              written: systems together with LPARs, words that belong to no
#              option, malformed lists, options without a value, a choice given
#              twice, a time window that is none;
#            - systems alone, LPARs alone and both sources of LPAR names together
#              stage what they name, on a first run and with --cleanup;
#            - an LPAR in no recording is said, and stops a replacement;
#            - 0 is a name, and never stands for an option that was not given;
#            - a replacement holds every LPAR that was asked for: it is refused if
#              one of them has no recording in the time window, on any system;
#            - an LPAR whose recordings hold no readings keeps the cache;
#            - --startd and --endd take whole days of the host the program runs on.
# USAGE    : python3 test/stage_nmon_selection_test.py
# ==============================================================================
import os
import shutil
import subprocess
import time
import unittest
from datetime import datetime
from unittest import mock

from stage_nmon_discovery_test import DiscoveryCase, recording

BOTH = '--mgsys cannot be used with --vms or --vm-list: choose whole managed systems or single LPARs.'
LIST = 'is not a list of names: write them with commas, without spaces and without empty places (NAME1,NAME2).'
STRAY = "These words belong to no option: 'DEMO002'. A list is written with commas and no spaces (DEMO001,DEMO002)."


class SelectionCase(DiscoveryCase):

    def setUp(self):
        super().setUp()
        for host, serial in (('app1', 'DEMO001'), ('app2', 'DEMO001'), ('app3', 'DEMO002')):
            self.write(recording(host, 1, serial), f'{host}.nmon')
        self.names('app1\n')

    def names(self, text):
        with open(os.path.join(self.dir, 'hosts'), 'w') as fh:
            fh.write(text)

    def staged_lpars(self):
        root = os.path.join(self.dir, 'stage')
        return {name: sorted(vm for vm, _ in self.rows(name)) for name in sorted(os.listdir(root)) if name.startswith('DEMO')}


class SelectionTests(SelectionCase):

    def test_commands_that_do_not_say_one_thing(self):
        cases = [
            (('--mgsys', 'DEMO001', '--vms', 'app3'), BOTH), (('--serial', 'DEMO001', '--vm-list', 'hosts'), BOTH), (('--host', 'DEMO001', '-l', 'hosts'), BOTH),
            (('--mgsys', 'DEMO001', '--vms', 'app1'), BOTH),
            (('--mgsys', 'DEMO001,', 'DEMO002'), STRAY), (('--system', 'DEMO001', 'DEMO002'), STRAY), (('--vms', 'app1', '--', 'DEMO002'), STRAY), (('DEMO002',), STRAY),
            (('--mgsys', 'DEMO001,DEMO001', '--host', 'DEMO002'), "--mgsys was given more than once, with different values: 'DEMO001,DEMO001' and 'DEMO002'."),
            (('--vms', 'app1', '--vms', 'app2'), "--vms was given more than once, with different values: 'app1' and 'app2'."),
            (('--vm-list', 'hosts', '-l', 'more'), "--vm-list was given more than once, with different values: 'hosts' and 'more'."),
            (('--srcdir', 'other'), "--srcdir was given more than once, with different values: 'demo' and 'other'."),
            (('--days', '9', '--days', '90'), "--days was given more than once, with different values: '9' and '90'."),
            (('--days', '0'), '--days must be 1 or more.'), (('--days', '-7'), '--days must be 1 or more.'),
            (('--startd', '2026-02-31'), "--startd '2026-02-31' is not a date (YYYY-MM-DD)."), (('--end-date', '2026-02-01T10:00'), "--endd '2026-02-01T10:00' is not a date (YYYY-MM-DD)."),
            (('--startd', 'yesterday'), "--startd 'yesterday' is not a date (YYYY-MM-DD)."),
            (('--startd', '2026-06-02', '--endd', '2026-06-01'), "--startd '2026-06-02' is after --endd '2026-06-01'.")]
        cases += [((option, value), LIST) for option in ('--mgsys', '--host', '--vms') for value in ('A,', ',A', 'A,,B', 'A, B', ' A', 'A B')]
        cases += [((option, value), 'was given without a value.') for option in ('--mgsys', '--vms', '--vm-list', '--startd', '--endd', '--stagedir') for value in ('', ' ')]
        for fresh in (True, False):
            before = self.cache()
            for flags, said in cases:
                for more in ((), ('--cleanup',)):
                    with self.subTest(flags=flags, more=more, fresh=fresh):
                        r = self.stage(*more, *flags)
                        self.assertEqual((r.returncode, self.cache(), os.path.isdir(os.path.join(self.dir, 'stage'))), (2, before, not fresh), r.stdout + r.stderr)
                        self.assertIn(f'{said} Nothing was staged.', r.stderr)
            self.good()

    def test_what_a_selection_stages(self):
        self.names('# the review\n\n  app1   # the first\napp3\n')
        whole = {'DEMO001': ['app1', 'app2'], 'DEMO002': ['app3']}
        for flags, expected in (((), whole), (('--mgsys', 'DEMO001'), {'DEMO001': ['app1', 'app2']}), (('--serial', 'DEMO001,DEMO002'), whole),
                                (('--host', 'DEMO001', '--mgsys', 'DEMO001'), {'DEMO001': ['app1', 'app2']}), (('--vms', 'app1'), {'DEMO001': ['app1']}),
                                (('--vms', 'app1,app3'), {'DEMO001': ['app1'], 'DEMO002': ['app3']}), (('-l', 'hosts'), {'DEMO001': ['app1'], 'DEMO002': ['app3']}),
                                (('--vm-list', 'hosts', '--vms', 'app2'), whole), (('--startd', '2001-1-1', '--endd', '2099-12-31'), whole)):
            with self.subTest(flags):
                shutil.rmtree(os.path.join(self.dir, 'stage'), True)
                self.good(*flags)
                self.assertEqual(self.staged_lpars(), expected)
                self.good('--cleanup')
                r = self.good('--cleanup', *flags)                                      # systems that are not named stay
                self.assertEqual((self.staged_lpars(), r.stderr), ({**whole, **expected}, ''))

    def test_names_that_are_in_no_recording(self):
        said = 'No recording under --srcdir names these LPARs'
        r = self.good('--vms', 'app1,ap2')
        self.assertIn(f'Warning: {said}, and they are left out: ap2.', r.stderr)
        self.assertEqual(self.staged_lpars(), {'DEMO001': ['app1']})
        self.good('--cleanup')
        before = self.cache()
        self.names('app1\nap2\nap9\n')
        for flags, names in ((('--vms', 'app1,ap2'), 'ap2'), (('--vm-list', 'hosts'), 'ap2, ap9')):
            r = self.stage('--cleanup', *flags)
            self.assertEqual((r.returncode, self.cache()), (2, before), r.stderr)
            self.assertIn(f'{said}: {names}. A cache replaced with --cleanup would be without them. Nothing was staged.', r.stderr)
        self.names('# none\n')
        for flags in (('--vms', 'ap2'), ('--vm-list', 'hosts')):
            self.assertEqual((self.stage(*flags).returncode, self.cache()), (2, before))
        # A system without a recording fails by itself; the others are staged.
        self.write(recording('app1', 2), 'new.nmon')
        r = self.stage('--cleanup', '--mgsys', 'DEMO001,DEMO009')
        self.assertEqual((r.returncode, ('app1', 2) in self.rows(), sorted(self.staged_lpars())), (1, True, ['DEMO001', 'DEMO002']), r.stderr)
        self.assertIn('Error: DEMO009 was not staged: No NMON file of this system is in the selected period.', r.stderr)


class ZeroTests(SelectionCase):
    """0 is a name like any other. It never stands for an option that was not given."""

    def setUp(self):
        super().setUp()
        self.good('--mgsys', 'DEMO001')
        self.write(recording('app1', 2), 'new.nmon')                                    # a replacement would show

    def test_a_zero_that_names_nothing_changes_nothing(self):
        self.names('0\n')
        before = self.cache()
        for flags, code, said in ([((name, '0'), 1, 'Error: 0 was not staged: No NMON file of this system is in the selected period.') for name in ('--mgsys', '--system', '--serial', '--host')] +
                                  [(('--vms', '0'), 2, 'No recording under --srcdir names these LPARs: 0.'), (('--vm-list', 'hosts'), 2, 'No recording under --srcdir names these LPARs: 0.'),
                                   (('--vm-list', '0'), None, "VM list file (--vm-list) '0' not found or not readable."), (('-l', '0'), None, "VM list file (--vm-list) '0' not found or not readable.")]):
            for form in (flags, (f'{flags[0]}={flags[1]}',)) if flags[0] != '-l' else (flags,):
                with self.subTest(form):
                    r = self.stage('--cleanup', *form)
                    self.assertIn(r.returncode, (code,) if code else range(2, 256), r.stderr)
                    self.assertIn(said, r.stderr)
                    self.assertEqual((self.cache(), self.systems()), (before, ['DEMO001']))
        self.assertIn('0', self.stage('--vms', 'app1,0').stderr)                        # beside a name that is recorded

    def test_a_zero_that_names_something_selects_it(self):
        self.write(recording('0', 1), 'zero.nmon')
        self.write(recording('app9', 1, '0'), 'system.nmon')
        self.names('0\n')
        with open(os.path.join(self.dir, '0'), 'w') as fh:
            fh.write('app3\n')
        for flags, expected in ((('--mgsys', '0'), {'0': ['app9']}), (('--vms', '0'), {'DEMO001': ['0']}), (('--vm-list', 'hosts'), {'DEMO001': ['0']}), (('--vm-list', '0'), {'DEMO002': ['app3']}),
                                (('--vms', '0', '-l', '0'), {'DEMO001': ['0'], 'DEMO002': ['app3']})):
            with self.subTest(flags):
                shutil.rmtree(os.path.join(self.dir, 'stage'))
                self.good(*flags)
                self.assertEqual({name: sorted(vm for vm, _ in self.rows(name)) for name in self.systems()}, expected)

    def test_a_source_named_zero(self):
        def run(*flags):
            return subprocess.run(['./nfit-stage-nmon', *flags], cwd=self.dir, capture_output=True, text=True, timeout=300)
        with open(os.path.join(self.dir, 'physc.csv'), 'w') as fh:
            fh.write('Timestamp,app1\n2026-06-01 09:00:00,0.60\n')
        before = self.cache()
        for flags in (('--srcdir', '0', '--physc-data', 'physc.csv'), ('--srcdir', 'demo', '--physc-data', '0', '--cleanup')):
            r = run(*flags)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn('--srcdir and --physc-data are mutually exclusive.', r.stderr)
            self.assertEqual((self.cache(), self.systems()), (before, ['DEMO001']))
        os.rename(os.path.join(self.dir, 'demo'), os.path.join(self.dir, '0'))
        r = run('--srcdir', '0', '--cleanup')
        self.assertEqual((r.returncode, self.staged_lpars()), (0, {'DEMO001': ['app1', 'app1', 'app2'], 'DEMO002': ['app3']}), r.stderr)

    def systems(self):
        return sorted(name for name in os.listdir(os.path.join(self.dir, 'stage')) if not name.startswith('.'))


class PeriodTests(SelectionCase):
    """LPARs asked for by name, and the time window. Each LPAR has one recording, of a file modified on the day given."""

    def setUp(self):
        super().setUp()
        self.names('app1\napp2\n')
        self.good()

    def modified(self, name, moment):
        stamp = moment.timestamp() if isinstance(moment, datetime) else moment
        os.utime(os.path.join(self.dir, 'demo', name), (stamp, stamp))

    def test_a_replacement_holds_every_lpar_that_was_asked_for(self):
        now = time.time()
        before = self.cache()
        for period, inside, outside in ((('--startd', '2026-02-01', '--endd', '2026-02-28'), datetime(2026, 2, 10), datetime(2026, 1, 9)),
                                        (('--startd', '2026-02-01'), datetime(2026, 2, 10), datetime(2026, 1, 9)), (('--endd', '2026-02-28'), datetime(2026, 2, 10), datetime(2026, 3, 1, 12)),
                                        (('--days', '7'), now - 86400, now - 40 * 86400)):
            for names in (('--vms', 'app1,app2'), ('--vm-list', 'hosts'), ('-l', 'hosts', '--vms', 'app1,app3')):
                with self.subTest(period=period, names=names):
                    self.modified('app1.nmon', inside)
                    self.modified('app2.nmon', outside)
                    self.modified('app3.nmon', inside)
                    r = self.stage('--cleanup', *names, *period)
                    self.assertEqual((r.returncode, self.cache()), (2, before), r.stderr)
                    where = f'No recording modified in the selected period ({" ".join(period)}) names these LPARs'
                    self.assertIn(f'Error: {where}: app2. A cache replaced with --cleanup would be without them. Nothing was staged.', r.stderr)
                    r = self.stage('--cleanup', *period, '--vms', 'app2,ap9')
                    self.assertIn(f'Error: No recording under --srcdir names these LPARs: ap9. {where}: app2. A cache', r.stderr)
                    r = self.good('--stagedir', 'fresh', *names, *period)               # a first run says what it leaves out
                    self.assertIn(f'Warning: {where}, and they are left out: app2.', r.stderr)
                    shutil.rmtree(os.path.join(self.dir, 'fresh'))
                    self.modified('app2.nmon', inside)
                    r = self.good('--cleanup', *names, *period)
                    self.assertEqual((self.staged_lpars(), r.stderr), ({'DEMO001': ['app1', 'app2'], 'DEMO002': ['app3']}, ''))
                    self.good('--cleanup')
                    before = self.cache()

    def test_whole_systems_take_what_the_period_holds(self):
        for name, day in (('app1', datetime(2026, 2, 10)), ('app2', datetime(2026, 1, 9)), ('app3', datetime(2026, 2, 10))):
            self.modified(f'{name}.nmon', day)
        for flags in ((), ('--mgsys', 'DEMO001')):
            r = self.good('--cleanup', '--startd', '2026-02-01', *flags)
            self.assertEqual((self.staged_lpars(), r.stderr), ({'DEMO001': ['app1'], 'DEMO002': ['app3']}, ''))
            self.good('--cleanup')

    def test_an_lpar_that_moved_counts_wherever_it_is_recorded(self):
        self.write(recording('app1', 5, 'DEMO002'), 'moved.nmon')
        self.modified('app1.nmon', datetime(2026, 1, 9))
        for name in ('app2', 'app3', 'moved'):
            self.modified(f'{name}.nmon', datetime(2026, 2, 10))
        r = self.good('--cleanup', '--vms', 'app1,app2,app3', '--startd', '2026-02-01')
        self.assertEqual((self.staged_lpars(), r.stderr), ({'DEMO001': ['app2'], 'DEMO002': ['app1', 'app3']}, ''))
        self.good('--cleanup', '--vms', 'app1,app2,app3')
        self.assertEqual(self.staged_lpars(), {'DEMO001': ['app1', 'app2'], 'DEMO002': ['app1', 'app3']})

    def test_a_rolling_window_does_not_move_during_the_run(self):
        """gzip takes four seconds here: app2 was in the window when the run began, and would not be when it is staged."""
        os.unlink(os.path.join(self.dir, 'demo', 'app1.nmon'))
        self.write(recording('app1', 1), 'app1.nmon.gz')
        program = os.path.join(self.dir, 'bin', 'gzip')
        os.mkdir(os.path.dirname(program))
        with open(program, 'w') as fh:
            fh.write(f'#!/bin/sh\nsleep 4\nexec {shutil.which("gzip")} "$@"\n')
        os.chmod(program, 0o755)
        with mock.patch.dict(os.environ, PATH=os.path.dirname(program) + ':' + os.environ['PATH']):
            self.modified('app2.nmon', time.time() - 86400 + 3)
            self.good('--cleanup', '--vms', 'app1,app2', '--days', '1')
        self.assertEqual(self.staged_lpars()['DEMO001'], ['app1', 'app2'])


class ReadingTests(SelectionCase):

    def test_a_recording_without_readings(self):
        """It names its LPAR and stages nothing of it."""
        self.names('app1\napp2\n')
        self.good()
        before = self.rows()
        self.write(recording('app2', 1, readings=0), 'app2.nmon')
        self.write(recording('app3', 2, 'DEMO002'), 'app3.nmon')
        for flags in (('--vms', 'app1,app2,app3'), ('--vm-list', 'hosts', '--vms', 'app3')):
            r = self.stage('--cleanup', *flags)                                         # known only once it is read: the other system is staged
            self.assertEqual((r.returncode, self.rows(), sorted(self.rows('DEMO002'))), (1, before, [('app3', 2)]), r.stderr)
            self.assertIn('Error: DEMO001 was not staged: The selected recordings hold no readings of these LPARs: app2. The new cache would be without them.\n       Its cache is as it was.', r.stderr)
        said = 'Warning: The selected recordings hold no readings of these LPARs, and they are left out: app2.'
        self.assertIn(said, self.good('--stagedir', 'fresh', '--vms', 'app1,app2').stderr)
        for flags in (('--mgsys', 'DEMO001'), ()):
            self.assertIn(said, self.good('--cleanup', *flags).stderr)
            self.assertEqual(self.staged_lpars(), {'DEMO001': ['app1'], 'DEMO002': ['app3']})
        self.write(recording('app2', 3), 'more.nmon')                                   # another recording has readings
        self.assertEqual(self.good('--cleanup', '--vms', 'app1,app2').stderr, '')
        self.assertEqual(sorted(self.rows()), [('app1', 1), ('app2', 3)])

    def test_a_dedicated_lpar_stays_in_the_cache(self):
        """nmon writes no LPAR records for it. Its run queue is staged, as before."""
        text = '\n'.join(line for line in recording('app2', 1).splitlines() if not line.startswith('LPAR,')) + '\n'
        self.write(text, 'app2.nmon')
        self.good()
        r = self.good('--cleanup', '--vms', 'app1,app2')
        self.assertEqual(sorted(self.rows()), [('app1', 1), ('app2', 1)])
        self.assertIn('Warning: app2: 1 of 1 files have no LPAR records', r.stderr)


class DayTests(DiscoveryCase):

    def test_the_days_of_a_window_are_those_of_this_host(self):
        self.addCleanup(time.tzset)
        for zone in ('America/New_York', 'Africa/Johannesburg', 'UTC', 'Europe/London'):
            for first, last, after in (((2026, 2, 1), (2026, 2, 28), (2026, 3, 1)), ((2026, 3, 8), (2026, 3, 29), (2026, 3, 30))):      # clocks change on 8 and 29 March
                with self.subTest(zone=zone, first=first), mock.patch.dict(os.environ, TZ=zone):
                    time.tzset()
                    shutil.rmtree(os.path.join(self.dir, 'stage'), True)
                    for name, moment in (('before', datetime(*first).timestamp() - 1), ('first', datetime(*first).timestamp()), ('last', datetime(*after).timestamp() - 1), ('after', datetime(*after).timestamp())):
                        self.write(recording(name, 1), f'{name}.nmon')
                        os.utime(os.path.join(self.dir, 'demo', f'{name}.nmon'), (moment, moment))
                    for flags, expected in ((('--startd', '{}-{:02}-{:02}'.format(*first), '--endd', '{}-{:02}-{:02}'.format(*last)), ['first', 'last']),
                                            (('--startd', '{}-{}-{}'.format(*first)), ['after', 'first', 'last']), (('--endd', '{}-{:02}-{:02}'.format(*last)), ['before', 'first', 'last'])):
                        r = self.in_zone(zone, '--cleanup', *flags)
                        self.assertEqual((r.returncode, sorted(vm for vm, _ in self.rows())), (0, expected), r.stderr)

    def in_zone(self, zone, *flags):
        return subprocess.run(['./nfit-stage-nmon', '--srcdir', 'demo', *flags], cwd=self.dir, env=dict(os.environ, TZ=zone), capture_output=True, text=True, timeout=300)


if __name__ == '__main__':
    unittest.main(verbosity=2)
