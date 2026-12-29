#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/history_remeasure_scope_test.py
# PURPOSE  : --remeasure-history, recovery and scope (29 December 2026; the fixture is
#            that of history_remeasure_test.py):
#              1. a run killed at every step, a failed write, an interrupted update before
#                 it, and --remeasure-undo, also of two repairs one after the other;
#              2. a repair writes what it was asked for and no more: a managed system
#                 or LPAR that does not match, an undo limited to an LPAR, and options
#                 or words it would pass over are refused before anything is written.
# USAGE    : python3 test/history_remeasure_scope_test.py
# ==============================================================================
import hashlib
import json
import os
import pathlib
import shutil
import signal
import subprocess
import time
import unittest
from datetime import timedelta

from history_remeasure_test import FEB, SYSTEM, RemeasureCase, measured, perl_ready


@unittest.skipUnless(perl_ready(), 'perl with JSON and List::MoreUtils needed')
class HistoryRemeasureScopeTests(RemeasureCase):

    def rejected(self, site, text, *flags, **where):
        """Refused before anything is measured or written: partitions, saved copies and undo markers as they were."""
        before = site.files()
        r = site.remeasure(*flags, **where)
        self.assertNotEqual(r.returncode, 0, (flags, r.stdout))
        self.assertIn(text, r.stderr, flags)
        self.assertNotIn('Measuring', r.stderr, flags)
        self.assertEqual(site.files(), before, flags)

    def both(self):
        """A site where app1 and app3 are to be corrected, and one with the history it had."""
        old = self.new(self.wrong + [(t + timedelta(minutes=10), vm, round(use + 0.35, 2), q) for t, vm, use, q in self.good if vm == 'app3' and f'{t:%m-%d}' in ('02-20', '02-25')])
        old.measure()
        return self.new(self.good, old), old

    def test_killed_at_every_step(self):
        for step, changed in (('measured', False), ('saved', False), ('published', True)):
            with self.subTest(step):
                site = self.new(self.good, self.old)
                before = site.partitions()
                r = site.remeasure('--remeasure-history', FEB, '--remeasure-apply', step=step)
                self.assertEqual(r.returncode, -signal.SIGKILL, r.stderr[-1500:])
                self.assertEqual(site.partitions() != before, changed)
                if not changed:
                    self.assertSame(measured(site.history()[FEB]), measured(self.old.history()[FEB]))
                r = site.remeasure('--remeasure-undo')
                if step == 'measured':
                    self.assertNotEqual(r.returncode, 0)
                    self.assertIn('has no remeasurement to undo', r.stderr)
                else:
                    self.assertEqual(r.returncode, 0, r.stderr[-1500:])
                    self.assertSame(measured(site.history()[FEB]), measured(self.old.history()[FEB]))
                r = site.remeasure('--remeasure-history', FEB, '--remeasure-apply')
                self.assertEqual(r.returncode, 0, r.stderr[-1500:])
                self.assertSame(measured(site.history()[FEB]), measured(self.control[FEB]))

    def test_an_update_that_was_interrupted_before(self):
        site = self.new(self.good, self.old)
        pending = pathlib.Path(site.dir, 'history', SYSTEM, '.nfit-rollback', 'pending')
        os.makedirs(pending)
        live = pathlib.Path(site.dir, 'history', SYSTEM, 'nfit.hist.2026-02.json')
        shutil.copy2(live, pending / live.name)
        was, half = live.read_bytes(), live.read_bytes().replace(b'"Hint"', b'"Hint"  ')
        (pending / 'manifest.json').write_text(json.dumps({live.name: {'before': hashlib.sha256(was).hexdigest(), 'after': hashlib.sha256(half).hexdigest(), 'reason': 'test'}}))
        live.write_bytes(half)
        before = site.files()
        r = site.remeasure('--remeasure-history', FEB)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('An earlier history update was interrupted. The preview writes nothing', r.stderr)
        self.assertEqual(site.files(), before)
        r = site.remeasure('--remeasure-history', FEB, '--remeasure-apply')
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        self.assertSame(measured(site.history()[FEB]), measured(self.control[FEB]))

    def test_a_write_that_fails(self):
        site = self.new(self.good, self.old)
        before = site.partitions()
        blocked = pathlib.Path(site.dir, 'history', SYSTEM, '.nfit-remeasured')
        blocked.write_text('')                                          # no directory can be made there
        r = site.remeasure('--remeasure-history', FEB, '--remeasure-apply')
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(site.partitions(), before)

    def test_undo(self):
        site, _ = self.corrected()
        r = site.remeasure('--remeasure-undo')
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        self.assertRegex(r.stdout, r'Repair \d{8}T\d{6}Z of managed system SYNS001 undone: months 2026-02, 2026-03 are as they were before it, for all LPARs')
        old, now = self.old.history(), site.history()
        for month in old:
            for data in (old[month], now[month]):
                data.pop('_metadata')
            self.assertSame(old[month], now[month])                     # forecasts included
        r = site.remeasure('--remeasure-undo')
        self.assertNotEqual(r.returncode, 0)
        # Not where something was written since.
        site, _ = self.corrected()
        site.forecast()
        before = site.files()
        r = site.remeasure('--remeasure-undo')
        self.assertNotEqual(r.returncode, 0)
        self.assertRegex(r.stderr, r'Repair \d{8}T\d{6}Z of managed system SYNS001 cannot be undone \(months 2026-02, 2026-03\): 2026-03 has been written since the remeasurement')
        self.assertEqual(site.files(), before)

    def test_what_the_options_refuse(self):
        site = self.new(self.good, self.old)
        before = site.files()
        for flags, text in ((('--remeasure-history', '2026-2'), 'takes the months to measure again'), (('--remeasure-apply',), 'takes the months to measure again'),
                            (('--remeasure-history', FEB, '--force'), 'are runs of their own'), (('--remeasure-history', FEB, '--seasonal'), 'are runs of their own'),
                            (('--remeasure-undo', '--remeasure-apply'), 'takes back the latest remeasurement')):
            r = site.remeasure(*flags)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn(text, r.stderr)
        shutil.copytree(os.path.join(site.dir, 'stage', SYSTEM), os.path.join(site.dir, 'stage', 'SYNS002'))
        r = subprocess.run(['./nfit-profile', '--nmondir', 'stage', '--remeasure-history', FEB, '--remeasure-apply'], cwd=site.dir, env=site.env, capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('takes one managed system', r.stderr)
        self.assertEqual(site.files(), before)

    def test_a_managed_system_that_does_not_match(self):
        site = self.new(self.good, self.old)
        shutil.copytree(os.path.join(site.dir, 'stage', SYSTEM), os.path.join(site.dir, 'stage', 'SYNS002'))
        shutil.copytree(os.path.join(site.dir, 'history', SYSTEM), os.path.join(site.dir, 'history', 'SYNS002'))
        repair = ('--remeasure-history', FEB)
        for run in (repair, (*repair, '--remeasure-apply'), ('--remeasure-undo',)):
            for name in ('--mgsys', '--system', '--serial', '--host'):
                self.rejected(site, f'--mgsys names OTHER, and --nmondir is the staging directory of {SYSTEM}', *run, name, 'OTHER')
            self.rejected(site, f'--mgsys names SYNS002, and --nmondir is the staging directory of {SYSTEM}', *run, '--mgsys', 'SYNS002')
            for where in (f'stage/{SYSTEM}', 'stage'):
                self.rejected(site, f'takes one managed system, and --mgsys names 2: OTHER, {SYSTEM}', *run, '--mgsys', f'{SYSTEM},OTHER', nmondir=where)
                self.rejected(site, '--mgsys was given more than once, with different values', *run, '--mgsys', 'OTHER', '--serial', SYSTEM, nmondir=where)
                self.rejected(site, '--mgsys was given without a name', *run, '--mgsys', '', nmondir=where)
                for value in (f'{SYSTEM},', f',{SYSTEM}', f'{SYSTEM}, SYNS002'):
                    self.rejected(site, f"--mgsys '{value}' is not a list of managed systems", *run, '--mgsys', value, nmondir=where)
            self.rejected(site, 'No target managed systems', *run, '--mgsys', 'OTHER', nmondir='stage')
            self.rejected(site, 'takes one managed system: name it with --mgsys', *run, nmondir='stage')
        # An LPAR does not name the managed system for a repair, even where only one holds it.
        self.rejected(site, 'takes one managed system: name it with --mgsys', *repair, '--remeasure-apply', '--vm', 'app1', nmondir='stage')
        # Named rightly, in either form: that system is repaired and undone, and no other.
        other = pathlib.Path(site.dir, 'history', 'SYNS002')
        was = {p.name: p.read_bytes() for p in other.glob('nfit.hist.*')}
        r = site.remeasure(*repair, '--remeasure-apply', '--serial', f'{SYSTEM},{SYSTEM}', nmondir='stage')
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        self.assertSame(measured(site.history()[FEB]), measured(self.control[FEB]))
        self.assertRegex(r.stdout, r'Written: repair \d{8}T\d{6}Z of managed system SYNS001, months 2026-02, 2026-03\.')
        self.rejected(site, '--mgsys names OTHER', '--remeasure-undo', '--mgsys', 'OTHER')
        r = site.remeasure('--remeasure-undo', '--mgsys', SYSTEM, nmondir=f'stage/{SYSTEM}/')
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        self.assertSame(measured(site.history()[FEB]), measured(self.old.history()[FEB]))
        self.assertEqual({p.name: p.read_bytes() for p in other.glob('nfit.hist.*')}, was)
        self.assertFalse((other / '.nfit-remeasured').exists())

    def test_an_lpar_that_history_does_not_hold(self):
        site = self.new(self.good, self.old)
        for run in (('--remeasure-history', FEB), ('--remeasure-history', FEB, '--remeasure-apply')):
            self.rejected(site, 'does not hold in 2026-02. Nothing was measured or changed', *run, '--vm', 'absent')
            self.rejected(site, '--vm names absent, which the stored history', *run, '--lpar', 'app1, absent')
            self.rejected(site, '--vm was given without a name', *run, '--vm', ' ,')
            self.rejected(site, '--vm was given more than once, with different values', *run, '--vm', 'app1', '--lpar', 'app2')
        # A month without an analysis is refused as a month, whoever is named.
        r = site.remeasure('--remeasure-history', '2025-12', '--vm', 'absent')
        self.assertEqual(r.returncode, 1, r.stderr[-1500:])
        self.assertIn('2025-12: refused: history holds no analysis of it', r.stdout)
        # An LPAR that history holds is refused by its days, and one that is not staged at all is too where it was named.
        gap = self.new([r for r in self.good if r[1] == 'app2' or (r[1] == 'app1' and f'{r[0]:%m-%d}' != '02-12')], self.old)
        before = gap.files()
        r = gap.remeasure('--remeasure-history', FEB, '--remeasure-apply', '--vm', 'app1,app3')
        self.assertEqual((r.returncode, gap.files()), (1, before), r.stderr[-1500:])
        self.assertIn('app1: refused, kept as stored: 2026-02-11 has', r.stdout)
        self.assertIn('app3: refused, kept as stored: it has no readings in the staged data', r.stdout)

    def test_a_repair_of_the_named_lpar_leaves_the_others(self):
        site, old = self.both()
        r = site.remeasure('--remeasure-history', FEB, '--remeasure-apply', '--vm', 'app1')
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        self.assertIn('2 LPARs not named with --vm, not looked at: app2, app3', r.stdout)
        was, now = old.history(), site.history()
        for month in was:
            for vm in ('app1', 'app2', 'app3'):
                source = self.control if vm == 'app1' else was
                self.assertSame(measured(source[month])['MonthlyWorkloadAnalysis'][vm], measured(now[month])['MonthlyWorkloadAnalysis'][vm])
                for event, snapshot in (was[month].get('SeasonalEventSnapshots') or {}).items():
                    wanted, got = (s[month]['SeasonalEventSnapshots'][event]['results'] for s in (source, now))
                    for block in wanted:
                        self.assertSame(*([row for row in part[block] if row['vm'] == vm] if isinstance(part[block], list) else part[block].get(vm) for part in (wanted, got)))
        self.assertNotEqual(was[FEB]['MonthlyWorkloadAnalysis']['app3'], self.control[FEB]['MonthlyWorkloadAnalysis']['app3'])
        # The other one is repaired by itself afterwards: that is a second repair, and each is undone whole, the later first.
        half = site.partitions()
        time.sleep(1.1)                                                 # a repair is named by the second
        r = site.remeasure('--remeasure-history', FEB, '--remeasure-apply', '--vm', 'app2, app3')
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        for month in was:
            self.assertSame(measured(site.history()[month]), measured(self.control[month]))
        for vm in ('app1', 'app3', 'absent'):
            for name in ('--vm', '--lpar'):
                self.rejected(site, 'it takes no --vm. Nothing was changed', '--remeasure-undo', name, vm)
        r = site.remeasure('--remeasure-undo')
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        for name in half:
            self.assertSame(measured(site.history()[name[10:17]])['MonthlyWorkloadAnalysis'], measured(now[name[10:17]])['MonthlyWorkloadAnalysis'])
        # Cut off before it was noted as undone: the same command completes it, and does not go on to the one before.
        for mark in pathlib.Path(site.dir, 'history', SYSTEM, '.nfit-remeasured').glob('*/undone'):
            mark.unlink()
        r = site.remeasure('--remeasure-undo')
        self.assertEqual((r.returncode, 'nothing had been written' in r.stdout), (0, True), r.stderr[-1500:])
        r = site.remeasure('--remeasure-undo')
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        for month in was:
            self.assertSame(measured(site.history()[month]), measured(was[month]))
        self.rejected(site, 'has no remeasurement to undo', '--remeasure-undo')

    def test_what_a_repair_would_pass_over_is_refused(self):
        site = self.new(self.good, self.old)
        repair = ('--remeasure-history', FEB, '--remeasure-apply')
        for name, *value in (('startdate', '2026-02-10'), ('enddate', '2026-02-20'), ('enddate-clamp', 'last-complete-month-end'), ('analysis-reference-date', '2026-02-20'),
                             ('seasonal-scope', 'all'), ('min-history-days', '5'), ('decay-over-states',), ('normal-plan', 'state-based')):
            for run in (repair, ('--remeasure-undo',)):
                self.rejected(site, f'does not read --{name}: ', *run, f'--{name}', *value)
        self.rejected(site, 'does not read --startdate: ', *repair, '-s', '2026-02-10')
        self.rejected(site, "These words belong to no option: 'app2'", *repair, '--vm', 'app1', 'app2')
        self.rejected(site, "These words belong to no option: '2026-03'", '--remeasure-history', FEB, '2026-03')
        self.rejected(site, '--remeasure-history was given more than once, with different values', *repair, '--remeasure-history', '2026-03')
        self.rejected(site, '--nmondir was given more than once, with different values', *repair, '--nmondir', 'stage')
        self.rejected(site, '--reset-seasonal-cache is not implemented: nothing was removed', '--reset-seasonal-cache')


if __name__ == '__main__':
    unittest.main(verbosity=2)
