#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/stage_nmon_scope_test.py
# PURPOSE  : The selection that nfit-stage-nmon records in its manifest (cpu_scope,
#            30 December 2026), and what the other programs make of its caches. Two
#            synthetic managed systems of two LPARs, staged with the program itself.
#            - --vms and --vm-list record a digest of the names, the same as
#              nfit-stage-influxdb, whatever their order and also if every LPAR was
#              named; whole systems are recorded as such; no name or path is written;
#            - a cache of selected LPARs is refused by planning cycles, the batch
#              runner, history updates, seasonal runs and nfit-forecast, with the
#              options of this program in the message; the complete system, staged
#              as it says, is taken;
#            - standard analyses and repairs take it; so are a system with one LPAR
#              and caches of earlier versions, that record nothing, by every run;
#            - an export records nothing.
# USAGE    : python3 test/stage_nmon_scope_test.py
#            (NFIT_FORECAST=<path> to test another copy of nfit-forecast)
# ==============================================================================
import glob
import hashlib
import os
import shutil
import subprocess
import sys
import unittest

import history_scope_test as scope
from history_scope_test import FORECAST, ONE, ROOT, SEASONAL, STANDARD, TWO, UPDATE, perl_ready

CYCLE = ('--decay-over-states', '--cycle', 'cycle', '--cycle-systems', 'expected')


def hosts(*names):
    digest = hashlib.sha256('\n'.join(sorted(set(names))).encode()).hexdigest()
    return f'hosts sha256:{digest}; count={len(set(names))}'


@unittest.skipUnless(perl_ready(), 'perl with JSON and List::MoreUtils needed')
class NmonScopeTests(unittest.TestCase):
    setUpClass = classmethod(scope.HistoryScopeTests.setUpClass.__func__)
    tearDownClass = classmethod(scope.HistoryScopeTests.tearDownClass.__func__)
    site = classmethod(scope.HistoryScopeTests.site.__func__)

    def new(self, *flags, history=False, where='stage'):
        """A site whose staging directory this program made with these options."""
        site = self.site(history=history)
        shutil.copy2(os.path.join(ROOT, 'nfit-stage-nmon'), site.dir)
        self.source, = glob.glob(os.path.join(self.tmp, '*', 'input'))
        shutil.rmtree(os.path.join(site.dir, 'stage'))
        with open(os.path.join(site.dir, 'hosts'), 'w') as fh:
            fh.write('# the review\napp1\n')
        with open(os.path.join(site.dir, 'expected'), 'w') as fh:
            fh.write(f'{ONE}\n')
        self.staged(site, *flags, '--stagedir', where)
        return site

    def staged(self, site, *flags):
        r = subprocess.run(['./nfit-stage-nmon', '--srcdir', self.source, *flags], cwd=site.dir, env=site.env, capture_output=True, text=True, timeout=300)
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        return r

    def recorded(self, site, system=ONE, where='stage'):
        with open(os.path.join(site.dir, where, system, '.nfit.cache.manifest')) as fh:
            text = fh.read()
        self.assertNotIn('app', text)
        self.assertNotIn(self.tmp, text)
        found = [line.split(': ', 1)[1] for line in text.splitlines() if line.startswith('cpu_scope: ')]
        self.assertLessEqual(len(found), 1)
        return found[0] if found else None

    def finalise(self, site):
        r = subprocess.run(['./nfit-profile', '--finalise-cycle', 'cycle'], cwd=site.dir, env=site.env, capture_output=True, text=True, timeout=600)
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        return r.stdout + r.stderr

    def refused(self, site, where, flags, run, end):
        before = site.everything()
        r = site.at(where, *flags)
        self.assertNotEqual(r.returncode, 0, flags)
        self.assertIn(f'[ERROR] The staged data of {ONE} hold selected LPARs only (nfit-stage-nmon --vms or --vm-list), and {run} covers whole managed systems. '
                      f'Stage the complete system with nfit-stage-nmon, in another directory (--stagedir) or in the place of these data (--mgsys {ONE} --cleanup). {end}', r.stderr)
        self.assertEqual(site.everything(), before, flags)

    def test_what_is_recorded(self):
        for flags, expected in (((), {ONE: 'managed system', TWO: 'managed system'}), (('--mgsys', ONE), {ONE: 'managed system'}), (('--serial', f'{ONE},{TWO}', '--days', '99999'), {ONE: 'managed system', TWO: 'managed system'}),
                                (('--vms', 'app1'), {ONE: hosts('app1')}), (('--vm-list', 'hosts'), {ONE: hosts('app1')}), (('-l', 'hosts', '--vms', 'app2,app1'), {ONE: hosts('app1', 'app2')}),
                                (('--vms', 'app1,app2'), {ONE: hosts('app2', 'app1')}), (('--vms', 'app2,app1,app2'), {ONE: hosts('app1', 'app2')}),
                                (('--vms', 'app1,app3'), {ONE: hosts('app1', 'app3'), TWO: hosts('app1', 'app3')})):
            with self.subTest(flags):
                site = self.new(*flags)
                self.assertEqual({name: self.recorded(site, name) for name in sorted(os.listdir(os.path.join(site.dir, 'stage'))) if name[0] != '.'}, expected)

    def test_replacement_records_the_new_selection(self):
        site = self.new()
        self.assertIn('already exists', self.staged(site, '--vms', 'app1').stderr)      # kept, and so is what it says
        self.assertEqual(self.recorded(site), 'managed system')
        self.staged(site, '--vms', 'app1', '--cleanup')
        self.assertEqual((self.recorded(site), self.recorded(site, TWO)), (hosts('app1'), 'managed system'))
        self.staged(site, '--mgsys', ONE)
        self.assertEqual(self.recorded(site), hosts('app1'))
        self.staged(site, '--mgsys', ONE, '--cleanup')
        self.assertEqual(self.recorded(site), 'managed system')

    def test_an_export_records_nothing(self):
        site = self.new('--mgsys', ONE)
        with open(os.path.join(site.dir, 'physc.csv'), 'w') as fh:
            fh.write('Timestamp,app1\n2026-01-01 09:00:00,0.60\n')
        r = subprocess.run(['./nfit-stage-nmon', '--physc-data', 'physc.csv'], cwd=site.dir, env=site.env, capture_output=True, text=True)
        self.assertEqual((r.returncode, self.recorded(site, 'csv_analysis')), (0, None), r.stderr)

    def test_whole_system_runs_refuse_selected_lpars(self):
        for flags in (('--vms', 'app1'), ('--vm-list', 'hosts'), ('--vms', 'app1,app2')):
            site = self.new(*flags, history=flags[0] == '--vms')
            for where in (f'stage/{ONE}', 'stage'):
                self.refused(site, where, CYCLE, 'a planning cycle', 'Nothing was analysed or written.')
                self.refused(site, where, CYCLE[:3], 'a planning cycle', 'Nothing was analysed or written.')
            for run in (*UPDATE, *SEASONAL):
                self.refused(site, f'stage/{ONE}', run, run[0], 'No history was changed.')
            self.assertFalse(os.path.exists(os.path.join(site.dir, 'cycle')))
        self.staged(site, '--mgsys', ONE, '--cleanup')                                  # as the message says
        self.assertEqual(site.at(f'stage/{ONE}', *CYCLE).returncode, 0)
        self.assertIn('Frames analysed: 1. Frames expected: 1.', self.finalise(site))
        self.assertEqual(site.at(f'stage/{ONE}', '--update-history', '--force').returncode, 0)

    def test_the_batch_runner(self):
        site = self.new('--vms', 'app1')
        os.makedirs(os.path.join(site.dir, 'scripts'))
        shutil.copy2(os.path.join(ROOT, 'scripts', 'run-nfit-cycle-parallel'), os.path.join(site.dir, 'scripts'))
        cycle = os.path.join(site.dir, 'cycle')
        r = subprocess.run(['bash', 'scripts/run-nfit-cycle-parallel', '--stage', os.path.join(site.dir, 'stage'), '--cycle', cycle, '--cycle-systems', os.path.join(site.dir, 'expected'),
                            '--update-history'], cwd=site.dir, env=site.env, capture_output=True, text=True, timeout=800)
        self.assertEqual((r.returncode, os.path.exists(cycle), site.systems()), (1, False, []), r.stdout[-1500:] + r.stderr[-1500:])
        with open(f'{cycle}.logs/failed.txt') as fh:
            self.assertIn(f'{ONE}: analysis failed', fh.read())

    def test_whole_systems_and_earlier_caches_are_taken(self):
        for case in ('two LPARs', 'one LPAR', 'an earlier version'):
            with self.subTest(case):
                site = self.new('--mgsys', ONE)
                if case == 'one LPAR':
                    only = os.path.join(site.dir, 'only')
                    os.makedirs(only)
                    shutil.copy2(os.path.join(self.source, ONE, 'app1.nmon'), only)
                    self.source = only
                    self.staged(site, '--cleanup')
                    self.assertEqual(self.recorded(site), 'managed system')
                if case == 'an earlier version':
                    path = os.path.join(site.dir, 'stage', ONE, '.nfit.cache.manifest')
                    with open(path) as fh:
                        kept = [line for line in fh if not line.startswith('cpu_scope:')]
                    with open(path, 'w') as fh:
                        fh.writelines(kept)
                self.assertEqual(site.at(f'stage/{ONE}', *CYCLE).returncode, 0)
                self.assertIn('Frames analysed: 1. Frames expected: 1.', self.finalise(site))
                self.assertEqual(site.at(f'stage/{ONE}', '--update-history', '--force').returncode, 0)

    def test_investigations_and_repairs_take_selected_lpars(self):
        site = self.new('--vms', 'app1', history=True)
        for model in STANDARD:
            for more in ((), ('--vm', 'app1')):
                r = site.at(f'stage/{ONE}', *model, *more)
                self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        # app1 recorded again with other readings, staged alone, and repaired: app2 keeps its history.
        again = os.path.join(site.dir, 'again')
        os.makedirs(again)
        with open(os.path.join(self.source, ONE, 'app1.nmon')) as fh:
            lines = fh.readlines()
        for i, line in enumerate(lines):
            if line.startswith('LPAR,T'):
                name, number, physc, *rest = line.split(',')
                lines[i] = ','.join([name, number, f'{float(physc) + 0.5:.2f}', *rest])
        with open(os.path.join(again, 'app1.nmon'), 'w') as fh:
            fh.writelines(lines)
        self.source = again
        self.staged(site, '--vms', 'app1', '--stagedir', 'fix')
        before = site.month(ONE)['MonthlyWorkloadAnalysis']
        r = subprocess.run(['./nfit-profile', '--nmondir', f'fix/{ONE}', '--remeasure-history', '2026-02', '--remeasure-apply'], cwd=site.dir, env=site.env, capture_output=True, text=True, timeout=600)
        after = site.month(ONE)['MonthlyWorkloadAnalysis']
        self.assertEqual((after['app2'], after['app1'] == before['app1']), (before['app2'], False), r.stdout[-1500:] + r.stderr[-800:])

    @unittest.skipUnless(os.path.exists(FORECAST), 'nfit-forecast unavailable')
    def test_a_forecast(self):
        for flags, code in ((('--vms', 'app1'), 2), (('--mgsys', ONE), 0)):
            site = self.new('--mgsys', ONE, history=True)
            self.assertEqual(site.at(f'stage/{ONE}', '--apply-seasonality', 'sale').returncode, 0)
            shutil.copy2(FORECAST, os.path.join(site.dir, 'nfit-forecast'))
            self.staged(site, *flags, '--cleanup')
            before = site.files()
            r = subprocess.run([sys.executable, './nfit-forecast', '--nmondir', f'stage/{ONE}', '--seasonal-event', 'ahead'], cwd=site.dir, env=site.env, capture_output=True, text=True, timeout=300)
            if 'ModuleNotFoundError' in r.stderr:
                self.skipTest('the libraries of nfit-forecast are unavailable')
            self.assertEqual((r.returncode, site.files() == before), (code, code == 2), r.stdout[-1500:] + r.stderr[-1500:])
            if code:
                self.assertIn('the staged data hold selected LPARs only (nfit-stage-nmon --vms or --vm-list), and a forecast run covers the whole managed system. No history was changed. '
                              'Stage the complete system with nfit-stage-nmon, and give its directory', ' '.join(r.stderr.split()))


if __name__ == '__main__':
    unittest.main(verbosity=2)
