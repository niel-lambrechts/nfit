#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/history_scope_test.py
# PURPOSE  : The scope of a run (29 December 2026): the managed systems and LPARs
#            it is given are those it processes, or it is refused. A history update and a seasonal run cover whole managed systems. They
#            passed over --vm, and over a --mgsys that contradicted --nmondir,
#            and wrote every LPAR of the staged system with exit status 0. Standard
#            analyses passed over such a --mgsys too, and joined a planning cycle. Two
#            synthetic managed systems of two LPARs, two months, one event.
#              1. refused before anything is written, under every alias, with and
#                 without --force: --vm with a known and an unknown LPAR; another
#                 managed system; a list with one that is not staged; an option
#                 given twice with different values; an empty name;
#              2. as before: no selector, the matching name, a parent directory with
#                 all, one or both of its systems;
#              3. the batch runner, with its history and seasonal steps;
#              4. no script gives a selector to a run that writes history;
#              5. nfit-forecast: --vm belongs to its queries, not to a forecast run;
#              6. any run: words that belong to no option (the rest of a list written
#                 with spaces), and lists with an empty place or a space;
#              7. standard analyses of the three models, alone and in a planning cycle:
#                 refused before a report, proposal or registration is written.
# USAGE    : python3 test/history_scope_test.py
#            (NFIT_FORECAST=<path> to test another copy of nfit-forecast)
# ==============================================================================
import glob
import hashlib
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta

from event_date_changes_test import ROOT, Site, perl_ready

ONE, TWO = 'DEMO001', 'DEMO002'
LPARS = {ONE: ['app1', 'app2'], TWO: ['app3', 'app4']}
FORECAST = os.environ.get('NFIT_FORECAST') or os.path.abspath(os.path.join(ROOT, '..', 'nfit-forecast', 'nfit-forecast'))
UPDATE = (('--update-history',), ('--update-history', '--force'), ('--update-history', '--backfill-ceiling-evidence'))
STANDARD = ((), ('--decay-over-states',), ('--enable-windowed-decay',))
SEASONAL = (('--seasonal',), ('--seasonal', '--seasonal-scope', 'all', '--force'), ('--apply-seasonality', 'sale'))


class ScopeSite(Site):

    def at(self, nmondir, *flags):
        return subprocess.run(['./nfit-profile', '--nmondir', nmondir, '--runq-perc-behavior=match', '--enddate-clamp', 'last-complete-month-end', *flags],
                              cwd=self.dir, env=self.env, capture_output=True, text=True, timeout=600)

    def files(self):
        """Everything under history, its lock files included."""
        root = pathlib.Path(self.dir, 'history')
        return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(root.rglob('*')) if p.is_file()}

    def everything(self):
        """Every file of the site: history, reports, staged data with their proposals and locks, planning cycles."""
        root = pathlib.Path(self.dir)
        return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(root.rglob('*')) if p.is_file()}

    def month(self, system, month='2026-02'):
        path = pathlib.Path(self.dir, 'history', system, f'nfit.hist.{month}.json')
        return json.loads(path.read_text())[month] if path.exists() else {}

    def systems(self):
        return sorted({name.split('/')[0] for name in self.files() if '/nfit.hist.' in name})


@unittest.skipUnless(perl_ready(), 'perl with JSON and List::MoreUtils needed')
class HistoryScopeTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix='scope-')
        base = ScopeSite(cls.tmp)
        for system in (ONE, TWO):
            source = os.path.join(base.dir, 'input', system)
            os.makedirs(source)
            for n, vm in enumerate(LPARS[system]):
                with open(os.path.join(source, f'{vm}.nmon'), 'w') as fh:
                    fh.write(f'AAA,host,{vm}\nAAA,SerialNumber,{system}\nBBBL,04,VP,4\nBBBL,06,SMT,8\nBBBL,07,Capped,0\nBBBL,18,Pool,8\n')
                    for i in range(59 * 48):
                        t = datetime(2026, 1, 1) + timedelta(minutes=30 * i)
                        busy = 1.2 if f'{t:%m-%d}' in ('01-28', '01-29', '01-30', '02-25', '02-26', '02-27') else 0.4
                        use = round(busy + n / 10 + ((t.hour * 7 + t.minute // 30 * 3 + t.day) % 11) / 10, 2)
                        fh.write(f'ZZZZ,T{i + 1:05d},{t:%H:%M:%S,%d-%b-%Y}\nLPAR,T{i + 1:05d},{use},0,0,0,2\nPROC,T{i + 1:05d},{1 + t.hour % 3}\n')
        base.run('./nfit-stage-nmon', '--srcdir', 'input')
        cls.stage = os.path.join(base.dir, 'stage')
        # The history that a refusal has to leave as it is.
        cls.held = cls.site()
        for system in (ONE, TWO):
            r = cls.held.at(f'stage/{system}', '--update-history', '--force')
            assert r.returncode == 0, r.stderr[-3000:]

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    @classmethod
    def site(cls, history=False):
        site = ScopeSite(cls.tmp, cls.stage)
        with open(os.path.join(site.dir, 'etc', 'nfit.seasonality.cfg'), 'w') as fh:
            fh.write('[Global]\nmin_history_days = 21\nseasonal_lookback_days = 29\n\n[sale]\nmodel = multiplicative_seasonal\n'
                     'dates = 2026-01-28:2026-01-30, 2026-02-25:2026-02-27, 2026-03-25:2026-03-27\nbaseline_period_days = 10\nmin_historical_periods = 1\n'
                     '\n[ahead]\nmodel = adaptive_peak\nsource_event = sale\npriority = 20\nmin_historical_peaks = 1\n')
        if history:
            shutil.copytree(os.path.join(cls.held.dir, 'history'), os.path.join(site.dir, 'history'))
        return site

    def refused(self, site, where, flags, *texts):
        before = site.files()
        r = site.at(where, *flags)
        self.assertNotEqual(r.returncode, 0, (where, flags))
        for text in (*texts, 'No history was changed.'):
            self.assertIn(text, r.stderr, (where, flags))
        self.assertEqual(site.files(), before, (where, flags))

    # -- refused ----------------------------------------------------------------------
    def test_an_lpar_cannot_be_named(self):
        # Where there is history, and where there is none: none is begun.
        for site in (self.site(history=True), self.site()):
            for run in (*UPDATE, *SEASONAL):
                said = f'--vm (or --lpar) cannot be used with {run[0]}: ' + (
                    'an ordinary history update processes the whole managed system' if run in UPDATE else 'a seasonal run forecasts all LPARs of the managed system')
                for option, name in (('--vm', 'app1'), ('--lpar', 'app1'), ('--vm', 'absent'), ('--lpar', 'app1,absent'), ('--vm', '')):
                    for where in (f'stage/{ONE}', 'stage'):
                        self.refused(site, where, (*run, option, name), said)
                self.refused(site, 'stage', (*run, '--mgsys', ONE, '--vm', 'app1'), said)

    def test_a_managed_system_that_does_not_match(self):
        site = self.site(history=True)
        for run in (*UPDATE, *SEASONAL):
            for option in ('--mgsys', '--system', '--serial', '--host'):
                self.refused(site, f'stage/{ONE}', (*run, option, 'OTHER'), f'--mgsys names OTHER, and --nmondir is the staging directory of {ONE}')
            self.refused(site, f'stage/{ONE}/', (*run, '--mgsys', TWO), f'--mgsys names {TWO}, and --nmondir is the staging directory of {ONE}')
            self.refused(site, f'stage/{ONE}', (*run, '--mgsys', f'{ONE},{TWO}'), f'--mgsys names {TWO}, and --nmondir is')
            self.refused(site, 'stage', (*run, '--mgsys', 'OTHER'), '--mgsys names OTHER, which the staging directory does not hold')
            self.refused(site, 'stage', (*run, '--mgsys', f'{ONE},OTHER'), '--mgsys names OTHER, which the staging directory does not hold')
            for where in (f'stage/{ONE}', 'stage'):
                self.refused(site, where, (*run, '--mgsys', 'OTHER', '--serial', ONE), f'--mgsys was given more than once, with different values ({ONE}; OTHER)')
                self.refused(site, where, (*run, '--mgsys', ''), '--mgsys was given without a name')
            self.refused(site, f'stage/{ONE}', (*run, '--nmondir', f'stage/{TWO}'), '--nmondir was given more than once, with different values')

    def untouched(self, site, where, flags, *texts):
        before = site.everything()
        r = site.at(where, *flags)
        self.assertNotEqual(r.returncode, 0, (where, flags))
        for text in texts:
            self.assertIn(text, r.stderr, (where, flags))
        self.assertEqual(site.everything(), before, (where, flags))

    def test_words_that_belong_to_no_option(self):
        site = self.site(history=True)
        said = ('Nothing was analysed or written.', 'A list is written with commas and no spaces')
        for run in (*STANDARD, *UPDATE, *SEASONAL, ('--decay-over-states', '--cycle', 'cycle')):
            self.untouched(site, 'stage', (*run, '--mgsys', f'{ONE},', TWO), f"These words belong to no option: '{TWO}'", *said)
            self.untouched(site, f'stage/{ONE}', (*run, f'stage/{TWO}', 'more'), f"These words belong to no option: 'stage/{TWO}' 'more'", *said)
        self.untouched(site, f'stage/{ONE}', ('--decay-over-states', '--vm', 'app1,', 'app2'), "These words belong to no option: 'app2'", *said)
        r = subprocess.run(['./nfit-profile', '--finalise-cycle', 'cycle', 'more'], cwd=site.dir, env=site.env, capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("These words belong to no option: 'more'", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(site.dir, 'cycle')))

    def malformed(self, site, run):
        for value in (f'{ONE},', f',{ONE}', f'{ONE},,{TWO}', f'{ONE}, {TWO}', f' {ONE}'):
            for where in (f'stage/{ONE}', 'stage'):
                self.untouched(site, where, (*run, '--mgsys', value), f"--mgsys '{value}' is not a list of managed systems: write the names with commas")
        for value in ('', ' ', ','):
            self.untouched(site, 'stage', (*run, '--mgsys', value), '--mgsys was given without a name')

    def test_malformed_lists_of_managed_systems(self):
        site = self.site(history=True)
        for run in (*UPDATE, *SEASONAL):
            self.malformed(site, run)

    # -- standard analyses and planning cycles ----------------------------------------
    def test_standard_analyses_of_a_managed_system_that_does_not_match(self):
        # A site with reports, proposals, history and a finalised cycle of one system, and one with none of them.
        used, bare = self.site(history=True), self.site()
        r = used.at(f'stage/{ONE}', '--decay-over-states', '--cycle', 'cycle')
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        used.run('./nfit-profile', '--finalise-cycle', 'cycle')
        self.assertTrue(any('/proposals/' in name for name in used.everything()))
        nothing = 'Nothing was analysed or written.'
        for site in (used, bare):
            for model in STANDARD:
                for run in (model, (*model, '--cycle', 'cycle'), (*model, '--vm', 'app1')):
                    single = f'and --nmondir is the staging directory of {ONE}'
                    self.untouched(site, f'stage/{ONE}', (*run, '--mgsys', 'OTHER'), f'--mgsys names OTHER, {single}', nothing)
                    self.untouched(site, f'stage/{ONE}', (*run, '--serial', f'{ONE},{TWO}'), f'--mgsys names {TWO}, {single}', nothing)
                    self.untouched(site, 'stage', (*run, '--host', f'{ONE},OTHER'), '--mgsys names OTHER, which the staging directory does not hold', nothing)
                    self.untouched(site, 'stage', (*run, '--system', 'OTHER'), '--mgsys names OTHER, which the staging directory does not hold', nothing)
                    self.untouched(site, 'stage', (*run, '--mgsys', ONE, '--serial', TWO), '--mgsys was given more than once, with different values', nothing)
        self.malformed(used, ('--decay-over-states', '--cycle', 'cycle'))
        self.assertFalse(os.path.exists(os.path.join(bare.dir, 'cycle')))

    def reports(self, site):
        """The LPARs of every report, by managed system."""
        out = {}
        for path in glob.glob(os.path.join(site.dir, 'output', '*.csv')):
            with open(path) as fh:
                out[os.path.basename(path).split('.')[1]] = [line.split(',')[0].strip('"') for line in fh][1:]
        return out

    def test_standard_analyses_of_the_systems_named(self):
        one, two = {ONE: LPARS[ONE]}, {TWO: LPARS[TWO]}
        for model in STANDARD:
            for where, flags, wanted in ((f'stage/{ONE}', (), one), (f'stage/{ONE}/', ('--mgsys', ONE), one), ('stage', ('--serial', TWO), two),
                                         ('stage', ('--mgsys', f'{ONE},{TWO}'), {**one, **two}), ('stage', (), {**one, **two}),
                                         (f'stage/{ONE}', ('--mgsys', ONE, '--vm', 'app2'), {ONE: ['app2']}), ('stage', ('--vm', 'app3'), {TWO: ['app3']}),
                                         ('stage', ('--mgsys', f'{ONE},{TWO}', '--lpar', 'app1'), {ONE: ['app1']})):
                with self.subTest(model=model, where=where, flags=flags):
                    site = self.site()
                    r = site.at(where, *model, *flags)
                    self.assertEqual(r.returncode, 0, r.stderr[-1500:])
                    self.assertEqual(self.reports(site), wanted)

    def test_a_planning_cycle_of_the_systems_named(self):
        site = self.site()
        for where, flags in ((f'stage/{ONE}', ('--mgsys', ONE)), ('stage', ('--mgsys', TWO))):
            r = site.at(where, '--decay-over-states', '--cycle', 'cycle', *flags)
            self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        site.run('./nfit-profile', '--finalise-cycle', 'cycle')
        with open(os.path.join(site.dir, 'cycle', 'cycle-summary.csv')) as fh:
            summary = fh.read()
        self.assertTrue(ONE in summary and TWO in summary, summary)

    # -- as before --------------------------------------------------------------------
    def whole(self, site, *systems):
        """These systems have history, each with both of its LPARs."""
        self.assertEqual(site.systems(), sorted(systems))
        for system in systems:
            self.assertEqual(sorted(site.month(system)['MonthlyWorkloadAnalysis']), LPARS[system])

    def test_updates_of_whole_managed_systems(self):
        for where, flags, systems in ((f'stage/{ONE}', (), (ONE,)), (f'stage/{ONE}', ('--mgsys', ONE), (ONE,)), (f'stage/{ONE}/', ('--serial', ONE), (ONE,)),
                                      ('stage', (), (ONE, TWO)), ('stage', ('--mgsys', TWO), (TWO,)), ('stage', ('--host', f'{TWO},{ONE}'), (ONE, TWO)),
                                      ('stage', ('--mgsys', ONE, '--system', ONE), (ONE,))):
            with self.subTest(where=where, flags=flags):
                site = self.site()
                r = site.at(where, '--update-history', '--force', *flags)
                self.assertEqual(r.returncode, 0, r.stderr[-1500:])
                self.whole(site, *systems)

    def test_seasonal_runs_of_whole_managed_systems(self):
        def forecast(site, system):
            return sorted(k for k in site.month(system)['SeasonalEventSnapshots']['sale'].get('ModelForecasts', {}).get('multiplicative_seasonal', {}) if k != '_meta')
        for where, flags, systems in ((f'stage/{ONE}', ('--seasonal', '--mgsys', ONE), (ONE,)), ('stage', ('--seasonal',), (ONE, TWO)),
                                      ('stage', ('--apply-seasonality', 'sale', '--serial', TWO), (TWO,))):
            with self.subTest(where=where, flags=flags):
                site = self.site(history=True)
                r = site.at(where, *flags)
                self.assertEqual(r.returncode, 0, r.stderr[-1500:])
                for system in (ONE, TWO):
                    self.assertEqual(forecast(site, system), LPARS[system] if system in systems else [])

    def test_a_standard_analysis_still_takes_one_lpar(self):
        site = self.site(history=True)
        before = site.files()
        r = site.at(f'stage/{ONE}', '--decay-over-states', '--vm', 'app1')
        self.assertEqual((r.returncode, site.files()), (0, before), r.stderr[-1500:])
        with open(glob.glob(os.path.join(site.dir, 'output', '*.csv'))[0]) as fh:
            self.assertEqual([line.split(',')[0].strip('"') for line in fh][1:], ['app1'])

    # -- the batch runner -------------------------------------------------------------
    def test_the_batch_runner(self):
        site = self.site()
        os.makedirs(os.path.join(site.dir, 'scripts'))
        shutil.copy2(os.path.join(ROOT, 'scripts', 'run-nfit-cycle-parallel'), os.path.join(site.dir, 'scripts'))
        r = subprocess.run(['bash', 'scripts/run-nfit-cycle-parallel', '--stage', os.path.join(site.dir, 'stage'), '--cycle', os.path.join(site.dir, 'cycle'),
                            '--jobs', '2', '--update-history', '--seasonal'], cwd=site.dir, env=site.env, capture_output=True, text=True, timeout=800)
        self.assertEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr[-2000:])
        self.whole(site, ONE, TWO)
        for system in (ONE, TWO):
            for month in ('2026-01', '2026-02'):
                self.assertIn('multiplicative_seasonal', site.month(system, month)['SeasonalEventSnapshots']['sale']['ModelForecasts'], (system, month))

    def test_no_script_gives_a_selector_to_a_run_that_writes_history(self):
        seen = 0
        for path in glob.glob(os.path.join(ROOT, 'scripts', '*')):
            with open(path, encoding='utf-8') as fh:
                text = re.sub(r'(?m)^\s*#.*$', '', fh.read()).replace('\\\n', ' ')
            for line in text.splitlines():
                if re.search(r'PROFILE_CMD', line) and re.search(r'--(update-history|seasonal|apply-seasonality)\b', line):
                    seen += 1
                    self.assertNotRegex(line, r'--(vm|lpar|mgsys|system|serial|host)\b', os.path.basename(path))
        self.assertGreaterEqual(seen, 2)                                # the history and seasonal steps of the batch runner

    # -- nfit-forecast ----------------------------------------------------------------
    @unittest.skipUnless(os.path.exists(FORECAST), 'nfit-forecast unavailable')
    def test_a_forecast_run_takes_no_lpar(self):
        site = self.site(history=True)
        r = site.at(f'stage/{ONE}', '--apply-seasonality', 'sale')
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        shutil.copy2(FORECAST, os.path.join(site.dir, 'nfit-forecast'))
        before = site.files()

        def forecast(*flags):
            r = subprocess.run([sys.executable, './nfit-forecast', '--nmondir', f'stage/{ONE}', '--seasonal-event', 'ahead', *flags], cwd=site.dir, env=site.env,
                               capture_output=True, text=True, timeout=300)
            if 'ModuleNotFoundError' in r.stderr:
                self.skipTest('the libraries of nfit-forecast are unavailable')
            return r
        for name in ('app1', 'absent', ''):
            r = forecast('--vm', name)
            self.assertEqual(site.files(), before, name)
            self.assertNotEqual(r.returncode, 0, r.stdout[-1000:])
            self.assertIn('a forecast run covers the whole managed system', r.stderr)
            self.assertIn('No history was changed.', r.stderr)
        # Without it the forecast is made, for both LPARs.
        r = forecast()
        self.assertEqual(r.returncode, 0, r.stdout[-1500:] + r.stderr[-1500:])
        self.assertNotEqual(site.files(), before)
        self.assertEqual({vm for vm in LPARS[ONE] if vm in json.dumps(site.month(ONE)['SeasonalEventSnapshots']['ahead'])}, set(LPARS[ONE]))


if __name__ == '__main__':
    unittest.main(verbosity=2)
