#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/partial_capture_test.py
# PURPOSE  : A cache that was staged for selected LPARs (cpu_scope of
#            nfit-stage-influxdb), in runs over whole managed systems (30 December
#            2026). Two synthetic managed systems of two LPARs, two months.
#            - a planning cycle, history updates, seasonal runs and nfit-forecast
#              refuse it before anything is written, with or without a list of
#              expected systems, directly and through the batch runner, whatever its
#              pool evidence says;
#            - a repair takes it, corrects the LPARs it holds and keeps the others;
#            - standard analyses outside a cycle take it, and give the same reports;
#            - a cache of a whole system, also with one LPAR, and one that does not
#              say what it holds are taken.
# USAGE    : python3 test/partial_capture_test.py
#            (NFIT_FORECAST=<path> to test another copy of nfit-forecast)
# ==============================================================================
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import unittest

import history_scope_test as scope
from history_scope_test import FORECAST, ONE, ROOT, SEASONAL, STANDARD, TWO, UPDATE, perl_ready

WHOLE, PART = 'cpu_scope: managed system\n', f'cpu_scope: hosts sha256:{"ab" * 32}; count=1\n'
CYCLE = ('--decay-over-states', '--cycle', 'cycle')
REPAIR = ('--remeasure-history', '2026-02', '--remeasure-apply')


@unittest.skipUnless(perl_ready(), 'perl with JSON and List::MoreUtils needed')
class PartialCaptureTests(unittest.TestCase):
    setUpClass = classmethod(scope.HistoryScopeTests.setUpClass.__func__)
    tearDownClass = classmethod(scope.HistoryScopeTests.tearDownClass.__func__)
    site = classmethod(scope.HistoryScopeTests.site.__func__)

    def say(self, site, system, line, where='stage'):
        """The manifest of a staged system with this line."""
        path = os.path.join(site.dir, where, system, '.nfit.cache.manifest')
        with open(path) as fh:
            kept = [text for text in fh if not text.startswith('cpu_scope:')]
        with open(path, 'w') as fh:
            fh.writelines([*kept, line])

    def refused(self, site, where, flags, run, end, names=ONE):
        before = site.everything()
        r = site.at(where, *flags)
        self.assertNotEqual(r.returncode, 0, flags)
        # The manifests here are of NMON caches, with a line of a selection.
        self.assertIn(f'[ERROR] The staged data of {names} hold selected LPARs only (nfit-stage-nmon --vms or --vm-list), and {run} covers whole managed systems. '
                      f'Stage the complete system with nfit-stage-nmon, in another directory (--stagedir) or in the place of these data (--mgsys {names} --cleanup). {end}', r.stderr)
        self.assertEqual(site.everything(), before, flags)

    def listed(self, site, *systems):
        with open(os.path.join(site.dir, 'expected'), 'w') as fh:
            fh.write('\n'.join(systems) + '\n')
        return ('--cycle-systems', 'expected')

    def only_app1(self, site, line, more=0.0):
        """The cache of the first system with app1 alone, its consumption raised by so much, and this line in its manifest."""
        folder = os.path.join(site.dir, 'stage', ONE)
        with open(os.path.join(folder, '.nfit.cache.data')) as fh:
            header, *rows = fh.read().splitlines()
        rows = [row.split(',') for row in rows if row.split(',')[1] == 'app1']
        with open(os.path.join(folder, '.nfit.cache.data'), 'w') as fh:
            fh.write('\n'.join([header, *(','.join([ts, vm, f'{float(physc) + more:.2f}', *rest]) for ts, vm, physc, *rest in rows)]) + '\n')
        with open(os.path.join(folder, '.nfit.cache.states')) as fh:
            states = json.load(fh)
        with open(os.path.join(folder, '.nfit.cache.states'), 'w') as fh:
            json.dump({'app1': states['app1']}, fh)
        with open(os.path.join(folder, '.nfit.cache.manifest'), 'w') as fh:
            fh.write('cache_build_status: success\nstaged_by: nfit-stage-nmon v10\ntimestamp_clock: host-local\n' + line)

    def test_a_whole_system_with_one_lpar(self):
        site = self.site()
        self.only_app1(site, WHOLE)
        r = site.at(f'stage/{ONE}', *CYCLE, *self.listed(site, ONE))
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        r = subprocess.run(['./nfit-profile', '--finalise-cycle', 'cycle'], cwd=site.dir, env=site.env, capture_output=True, text=True, timeout=600)
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        self.assertIn('Frames analysed: 1. Frames expected: 1.', r.stdout + r.stderr)
        self.assertEqual(site.at(f'stage/{ONE}', '--update-history', '--force').returncode, 0)
        self.assertEqual(site.systems(), [ONE])
        self.only_app1(site, PART)                                               # the same data, staged for app1
        self.refused(site, f'stage/{ONE}', ('--decay-over-states', '--cycle', 'other'), 'a planning cycle', 'Nothing was analysed or written.')

    def test_a_planning_cycle(self):
        site = self.site()
        listed = self.listed(site, ONE, TWO)
        self.say(site, ONE, PART + 'pool_capture_status: complete\npool_scope: managed system\n')
        for model in STANDARD:
            for more in ((), listed):
                self.refused(site, f'stage/{ONE}', (*model, '--cycle', 'cycle', *more), 'a planning cycle', 'Nothing was analysed or written.')
                self.refused(site, 'stage', (*model, '--cycle', 'cycle', *more), 'a planning cycle', 'Nothing was analysed or written.')
        self.assertFalse(os.path.exists(os.path.join(site.dir, 'cycle')))
        # The other system joins, and a cycle that is under way stays as it is.
        r = site.at('stage', '--mgsys', TWO, *CYCLE, *listed)
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        self.refused(site, f'stage/{ONE}', (*CYCLE, *listed), 'a planning cycle', 'Nothing was analysed or written.')
        # Staged as a whole, it joins too.
        self.say(site, ONE, WHOLE)
        self.assertEqual(site.at(f'stage/{ONE}', *CYCLE, *listed).returncode, 0)
        r = subprocess.run(['./nfit-profile', '--finalise-cycle', 'cycle'], cwd=site.dir, env=site.env, capture_output=True, text=True, timeout=600)
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])

    def test_history_and_seasonal_runs(self):
        for site in (self.site(history=True), self.site()):
            for system in (ONE, TWO):
                self.say(site, system, PART)
            for run in (*UPDATE, *SEASONAL):
                self.refused(site, f'stage/{ONE}', run, run[0], 'No history was changed.')
            self.refused(site, 'stage', UPDATE[0], '--update-history', 'No history was changed.', f'{ONE},{TWO}')
            self.refused(site, 'stage', (*UPDATE[0], '--mgsys', TWO), '--update-history', 'No history was changed.', TWO)

    def test_each_stager_has_its_own_remedy(self):
        site = self.site()
        for system in (ONE, TWO):
            self.say(site, system, PART)
        path = os.path.join(site.dir, 'stage', TWO, '.nfit.cache.manifest')
        with open(path) as fh:
            text = fh.read()
        with open(path, 'w') as fh:
            fh.write(re.sub(r'(?m)^staged_by: .*$', 'staged_by: nfit-stage-influxdb.py v10', text))
        r = site.at('stage', *CYCLE)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn(f'[ERROR] The staged data of {TWO} hold selected LPARs only (nfit-stage-influxdb --vms or --vmfile), the staged data of {ONE} hold selected LPARs only '
                      '(nfit-stage-nmon --vms or --vm-list), and a planning cycle covers whole managed systems. Stage the complete system with nfit-stage-influxdb, in another '
                      f'directory (--datadir) or in the place of these data (--mgsys {TWO} --cleanup). Stage the complete system with nfit-stage-nmon, in another directory '
                      f'(--stagedir) or in the place of these data (--mgsys {ONE} --cleanup). Nothing was analysed or written.', r.stderr)

    def test_a_directory_of_its_own_shares_the_history(self):
        """review/ stands beside stage/, so its history is that of the complete system."""
        site = self.site(history=True)
        shutil.copytree(os.path.join(site.dir, 'stage'), os.path.join(site.dir, 'review'))
        self.say(site, ONE, PART, 'review')
        self.refused(site, f'review/{ONE}', ('--update-history', '--force'), '--update-history', 'No history was changed.')
        self.say(site, ONE, WHOLE, 'review')
        before = site.files()
        self.assertEqual(site.at(f'review/{ONE}', '--update-history', '--force').returncode, 0)
        self.assertNotEqual(site.files(), before)

    def test_a_repair_takes_it(self):
        site = self.site(history=True)
        self.only_app1(site, PART, more=0.5)                                     # other readings than the history was measured from
        before = site.month(ONE)['MonthlyWorkloadAnalysis']
        r = subprocess.run(['./nfit-profile', '--nmondir', f'stage/{ONE}', *REPAIR], cwd=site.dir, env=site.env, capture_output=True, text=True, timeout=600)
        self.assertNotIn('hold selected LPARs only', r.stderr)
        after = site.month(ONE)['MonthlyWorkloadAnalysis']
        self.assertEqual((after['app2'], after['app1'] == before['app1']), (before['app2'], False), r.stdout[-1500:] + r.stderr[-800:])

    def test_standard_analyses_take_it(self):
        reports = []
        for line in ('', PART):
            site = self.site()
            if line:
                self.say(site, ONE, line)
            for model in STANDARD:
                r = site.at(f'stage/{ONE}', *model)
                self.assertEqual(r.returncode, 0, r.stderr[-1500:])
                r = site.at(f'stage/{ONE}', *model, '--vm', 'app1')
                self.assertEqual(r.returncode, 0, r.stderr[-1500:])
            found = {}
            for path in glob.glob(os.path.join(site.dir, 'output', '*.csv')):
                with open(path) as fh:
                    found[os.path.basename(path).split('.2')[0]] = fh.read()
            reports.append(found)
        self.assertTrue(reports[0])
        self.assertEqual(reports[0], reports[1])

    def test_what_says_nothing_or_is_whole_is_taken(self):
        for line in ('', WHOLE):
            site = self.site()
            for system in (ONE, TWO):
                self.say(site, system, line)
            r = site.at('stage', *CYCLE, *self.listed(site, ONE, TWO))
            self.assertEqual(r.returncode, 0, r.stderr[-1500:])
            self.assertEqual(site.at('stage', '--update-history', '--force').returncode, 0)

    def test_the_batch_runner(self):
        site = self.site()
        self.say(site, ONE, PART)
        os.makedirs(os.path.join(site.dir, 'scripts'))
        shutil.copy2(os.path.join(ROOT, 'scripts', 'run-nfit-cycle-parallel'), os.path.join(site.dir, 'scripts'))
        for name, more in (('one', ()), ('two', ('--cycle-systems', os.path.join(site.dir, self.listed(site, ONE, TWO)[1])))):
            cycle = os.path.join(site.dir, name)
            r = subprocess.run(['bash', 'scripts/run-nfit-cycle-parallel', '--stage', os.path.join(site.dir, 'stage'), '--cycle', cycle, '--jobs', '2',
                                '--update-history', *more], cwd=site.dir, env=site.env, capture_output=True, text=True, timeout=800)
            self.assertEqual(r.returncode, 1, r.stdout[-1500:] + r.stderr[-1500:])
            with open(f'{cycle}.logs/failed.txt') as fh:
                self.assertIn(f'{ONE}: analysis failed', fh.read())
            self.assertEqual([os.path.basename(p) for p in glob.glob(f'{cycle}/runs/*.json')], [f'{TWO}.hybrid-state-decay.json'])
            self.assertEqual(site.systems(), [])                                 # the runner writes no history after a failure

    @unittest.skipUnless(os.path.exists(FORECAST), 'nfit-forecast unavailable')
    def test_a_forecast(self):
        site = self.site(history=True)
        self.assertEqual(site.at(f'stage/{ONE}', '--apply-seasonality', 'sale').returncode, 0)
        shutil.copy2(FORECAST, os.path.join(site.dir, 'nfit-forecast'))
        before = site.files()

        def forecast():
            r = subprocess.run([sys.executable, './nfit-forecast', '--nmondir', f'stage/{ONE}', '--seasonal-event', 'ahead'], cwd=site.dir, env=site.env,
                               capture_output=True, text=True, timeout=300)
            if 'ModuleNotFoundError' in r.stderr:
                self.skipTest('the libraries of nfit-forecast are unavailable')
            return r
        self.say(site, ONE, PART)
        r = forecast()
        self.assertEqual((r.returncode, site.files()), (2, before), r.stdout[-1000:])
        self.assertIn('the staged data hold selected LPARs only (nfit-stage-nmon --vms or --vm-list)', r.stderr)
        self.assertIn('Stage the complete system with nfit-stage-nmon, and give its directory', r.stderr)
        self.assertIn('No history was changed.', r.stderr)
        for line in (WHOLE, ''):
            self.say(site, ONE, line)
            r = forecast()
            self.assertEqual(r.returncode, 0, r.stdout[-1500:] + r.stderr[-1500:])
            self.assertNotEqual(site.files(), before)


if __name__ == '__main__':
    unittest.main(verbosity=2)
