#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/history_remeasure_test.py
# PURPOSE  : --remeasure-history end to end (29 December 2026): stored months
#            whose staged readings were corrected afterwards. January to March
#            2026, three LPARs, three events. The history is made from data with a
#            second recording in it, as nfit-stage-nmon wrote it before the overlap
#            correction (the rows are added to the staged file: no old program is
#            needed), then the data are staged as they should have been. The control
#            is a history made from the corrected data from the start.
#              1. an ordinary and a forced update keep the wrong days (the reason
#                 for the option, and their protection, unchanged);
#              2. the preview says what would change and writes nothing;
#              3. applied, months, coverage and occurrences are those of the control;
#                 other LPARs and months are as they were, a repeat changes nothing,
#                 and the forecasts made again are those of the control;
#              4. one LPAR named; run queues paired wrongly; a wrong clock; zeroes.
#            What is refused or withheld is tested in history_remeasure_refused_test.py;
#            interruption, undo and the scope of a repair in history_remeasure_scope_test.py.
# USAGE    : python3 test/history_remeasure_test.py
# ==============================================================================
import copy
import glob
import hashlib
import json
import os
import pathlib
import shutil
import subprocess
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

from event_date_changes_test import Site, perl_ready

FEB = '2026-02'
SYSTEM = 'SYNS001'
EVENTS = {      # model, dates: 'early' rests on days of the month before
    'sale': ('multiplicative_seasonal', '2026-01-28:2026-01-30, 2026-02-25:2026-02-27, 2026-03-25:2026-03-27, 2026-04-27:2026-04-29'),
    'trend': ('predictive_peak', '2026-01-28:2026-01-30, 2026-02-25:2026-02-27, 2026-03-25:2026-03-27, 2026-04-27:2026-04-29'),
    'early': ('multiplicative_seasonal', '2026-02-04:2026-02-05, 2026-03-04:2026-03-05, 2026-04-04:2026-04-05'),
}
BUSY = {f'2026-{d}' for d in ('01-28', '01-29', '01-30', '02-04', '02-05', '02-25', '02-26', '02-27', '03-04', '03-05', '03-25', '03-26', '03-27')}
TWICE = ('02-04', '02-10', '02-20', '02-25', '02-26')          # days of app1 with a second recording
AT = r'''our $REMEASURE_FAULT = sub { kill 'KILL', $$ if $_[0] eq $ENV{STEP} }; $0 = './nfit-profile'; do $0; die $@ if $@'''
TIME = '%Y-%m-%d %H:%M:%S'


def level(vm, t):
    if vm == 'app2' and f'{t:%m-%d}' in ('02-14', '02-15'):
        return 0.0                                                     # two days without any work: a measurement
    return round((1.2 if f'{t:%Y-%m-%d}' in BUSY else 0.4) + ((t.hour * 7 + t.minute // 30 * 3 + t.day) % 11) / 10, 2)


def rows(vms=('app1', 'app2', 'app3')):
    for i in range(90 * 48):
        t = datetime(2026, 1, 1) + timedelta(minutes=30 * i)
        for vm in vms:
            yield t, vm, level(vm, t), 1 + t.hour % 3


class RemeasureSite(Site):

    def calendar(self, exclude=''):
        with open(os.path.join(self.dir, 'etc', 'nfit.seasonality.cfg'), 'w') as fh:
            fh.write('[Global]\nmin_history_days = 21\nseasonal_lookback_days = 29\n')
            for event, (model, dates) in EVENTS.items():
                fh.write(f'\n[{event}]\nmodel = {model}\ndates = {dates}\nbaseline_period_days = 10\nmin_historical_periods = 1\nmin_historical_peaks = 2\n{exclude}')

    def put(self, data, **manifest):
        """The staged data as these rows, with a manifest that states no revision (or what is given)."""
        folder = pathlib.Path(self.dir, 'stage', SYSTEM)
        for name in ('.nfit.cache.idx', '.nfit.cache.results', '.nfit.engine.last_args', '.nfit.engine.last_manifest'):
            if (folder / name).exists():
                (folder / name).unlink()
        shutil.rmtree(folder / '.nfit.store', ignore_errors=True)
        (folder / '.nfit.cache.data').write_text('Timestamp,VMName,PhysC,RunQ\n' + ''.join(f'{t:{TIME}},{vm},{use},{"" if q is None else q}\n' for t, vm, use, q in sorted(data, key=lambda r: (r[0], r[1]))))
        text = ''.join(line for line in (folder / '.nfit.cache.manifest').read_text().splitlines(True) if '_revision' not in line and line.split(':')[0] not in manifest)
        (folder / '.nfit.cache.manifest').write_text(text + ''.join(f'{k}: {v}\n' for k, v in manifest.items()))
        states = json.loads((folder / '.nfit.cache.states').read_text())
        for vm, entries in states.items():
            times = [t for t, name, _, _ in data if name == vm]
            if not times:
                continue
            entries[0]['start_epoch'], entries[-1]['end_epoch'] = ((x - datetime(1970, 1, 1)).total_seconds() for x in (min(times), max(times)))
        (folder / '.nfit.cache.states').write_text(json.dumps(states))

    def measure(self, *flags):
        """Without the standard analyses before it: they add growth figures only, which are not compared."""
        return self.profile('--update-history', '--force', *flags)

    def history(self):
        return {p.name[10:17]: json.loads(p.read_text())[p.name[10:17]] for p in sorted(pathlib.Path(self.dir, 'history', SYSTEM).glob('nfit.hist.*.json'))}

    def files(self):
        root = pathlib.Path(self.dir, 'history', SYSTEM)
        return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(root.rglob('*')) if p.is_file() and p.name != '.nfit.history.lock'}

    def partitions(self):
        return {k: v for k, v in self.files().items() if k.startswith('nfit.hist.')}

    def remeasure(self, *flags, step=None, nmondir=f'stage/{SYSTEM}'):
        cmd = ['perl', '-e', AT, '--'] if step else ['./nfit-profile']
        return subprocess.run([*cmd, '--nmondir', nmondir, '--runq-perc-behavior=match', *flags], cwd=self.dir, env=dict(self.env, **({'STEP': step} if step else {})),
                              capture_output=True, text=True, timeout=600)

    def forecast(self):
        """Every seasonal forecast, made from the stored history: { event: its plan rows by LPAR }, and the rationale."""
        import csv
        for path in glob.glob(os.path.join(self.dir, 'output', '*')):
            os.unlink(path)
        out = {'log': self.profile('--seasonal')}
        for event in EVENTS:
            for kind, pattern in (('plan', f'*.{event}.capacity-plan.2026-03.*.csv'), ('row', f'*.{event}.2026-03.*.csv')):
                files = glob.glob(os.path.join(self.dir, 'output', pattern))
                if files:
                    with open(files[0]) as fh:
                        out[event, kind] = {next(v for k, v in row.items() if k in ('LPAR', 'VM')): row for row in csv.DictReader(fh)}
        return out


def measured(month):
    """What a month states of its measurements: without times of writing, notes, forecasts and growth figures."""
    month = copy.deepcopy(month)
    for name in ('_metadata', '_meta'):
        month.pop(name, None)
    for name in ('LastUpdated', 'Remeasured'):
        month['Metadata'].pop(name, None)
    for vm in month['MonthlyWorkloadAnalysis'].values():
        vm.pop('growthRationale', None), vm.pop('TacticalValues', None)
        for state in vm['Configuration']['Configuration_States']:       # the states' times follow the staged range
            for name in ('Start', 'End', 'DurationDays'):
                state.pop(name, None)
    for event in (month.get('SeasonalEventSnapshots') or {}).values():
        for name in ('generatedOn', 'remeasured', 'Superseded', 'ModelForecasts'):
            event.pop(name, None)
    return month


def differing(a, b, path=''):
    if isinstance(a, dict) and isinstance(b, dict):
        return [d for k in sorted(set(a) | set(b)) for d in (differing(a[k], b[k], f'{path}/{k}') if k in a and k in b else [f'{path}/{k}'])]
    return [] if a == b else [path]


@unittest.skipUnless(perl_ready(), 'perl with JSON and List::MoreUtils needed')
class RemeasureCase(unittest.TestCase):
    """The sites and the control the suites of --remeasure-history share. It has no tests itself."""

    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix='remeasure-')
        cls.good = list(rows())
        cls.wrong = list(cls.good)
        for t, vm, use, queue in cls.good:                             # a second recording, ten minutes later
            if vm == 'app1' and f'{t:%m-%d}' in TWICE and 6 <= t.hour < 18:
                cls.wrong.append((t + timedelta(minutes=10), vm, round(use + 0.35, 2), queue))
        base = RemeasureSite(cls.tmp)
        os.makedirs(os.path.join(base.dir, 'input'))
        for vm in ('app1', 'app2', 'app3'):
            with open(os.path.join(base.dir, 'input', f'{vm}.nmon'), 'w') as fh:
                fh.write(f'AAA,host,{vm}\nAAA,SerialNumber,{SYSTEM}\nBBBL,04,VP,4\nBBBL,06,SMT,8\nBBBL,07,Capped,0\nBBBL,18,Pool,8\n')
                for i, (t, _, use, queue) in enumerate(rows((vm,))):
                    fh.write(f'ZZZZ,T{i + 1:05d},{t:%H:%M:%S,%d-%b-%Y}\nLPAR,T{i + 1:05d},{use},0,0,0,2\nPROC,T{i + 1:05d},{queue}\n')
        base.run('./nfit-stage-nmon', '--srcdir', 'input')
        cls.stage = os.path.join(base.dir, 'stage')
        cls.old, cls.clean = cls.new(cls.wrong), cls.new(cls.good)
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(lambda site: site.measure(), (cls.old, cls.clean)))
            cls.control = cls.clean.history()
            _, cls.control_plan = pool.map(lambda site: site.forecast(), (cls.old, cls.clean))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    @classmethod
    def new(cls, data, history=None, **manifest):
        site = RemeasureSite(cls.tmp, cls.stage)
        site.calendar()
        site.put(data, **manifest)
        if history:
            shutil.copytree(os.path.join(history.dir, 'history'), os.path.join(site.dir, 'history'))
        return site

    def assertSame(self, a, b):
        self.assertEqual(differing(a, b), [])

    def corrected(self, *flags, status=0, data=None):
        site = self.new(self.good if data is None else data, self.old)
        r = site.remeasure('--remeasure-history', FEB, '--remeasure-apply', *flags)
        self.assertEqual(r.returncode, status, r.stdout + r.stderr[-2000:])
        return site, r.stdout


@unittest.skipUnless(perl_ready(), 'perl with JSON and List::MoreUtils needed')
class HistoryRemeasureTests(RemeasureCase):

    def test_an_ordinary_and_a_forced_update_keep_the_stored_days(self):
        site = self.new(self.good, self.old)
        before = site.history()[FEB]['MonthlyWorkloadAnalysis']['app1']
        for flags in (('--update-history',), ('--update-history', '--force')):
            if '--force' not in flags:
                for model in ('--decay-over-states', '--enable-windowed-decay'):
                    site.profile(model)
            site.profile(*flags)
            after = site.history()[FEB]['MonthlyWorkloadAnalysis']['app1']
            for block in ('DailyProfileSeries', 'DailyPeakSeries', 'DailyCrediblePeak', 'DailyCoverage'):
                self.assertSame(before[block], after[block])
                self.assertNotEqual(after[block], self.control[FEB]['MonthlyWorkloadAnalysis']['app1'][block], block)
        self.assertSame(after['ProfileValues'], self.control[FEB]['MonthlyWorkloadAnalysis']['app1']['ProfileValues'])

    def test_the_preview_writes_nothing(self):
        site = self.new(self.good, self.old)
        before = site.files()
        r = site.remeasure('--remeasure-history', FEB)
        self.assertEqual((r.returncode, site.files()), (0, before), r.stderr[-1500:])
        for text in (f'managed system {SYSTEM} (preview: nothing is written)', '2026-02 (staged 2026-02-01 to 2026-02-28):',
                     'app1: to be corrected: DailyProfileSeries on 5 days, DailyPeakSeries on 5 days, DailyCrediblePeak on 5 days, DailyCoverage on 5 days, ClippingInfo, ProfileValues, RunQMetrics',
                     '2 LPARs as the staged data have it: app2, app3', 'sale 2026-02: measured again for app1', 'early 2026-02: measured again for app1',
                     'sale 2026-03: multiplicative_seasonal', 'trend 2026-03: predictive_peak', 'run the same command with --remeasure-apply'):
            self.assertIn(text, r.stdout)

    def test_applied_the_history_is_that_of_a_clean_start(self):
        site, said = self.corrected()
        old, now = self.old.history(), site.history()
        for month in now:
            self.assertSame(measured(now[month]), measured(self.control[month]))
        # Other LPARs, months and records as they were; the forecasts set aside, not lost.
        self.assertSame(old[FEB]['MonthlyWorkloadAnalysis']['app2'], now[FEB]['MonthlyWorkloadAnalysis']['app2'])
        self.assertEqual(self.old.partitions()['nfit.hist.2026-01.json'], site.partitions()['nfit.hist.2026-01.json'])
        for event, model in (('sale', 'multiplicative_seasonal'), ('trend', 'predictive_peak'), ('early', 'multiplicative_seasonal')):
            was, record = old['2026-03']['SeasonalEventSnapshots'][event], now['2026-03']['SeasonalEventSnapshots'][event]
            self.assertNotIn('ModelForecasts', record)
            self.assertSame(record['Superseded'][0]['ModelForecasts'], {model: was['ModelForecasts'][model]})
        note, = now[FEB]['Metadata']['Remeasured']
        self.assertEqual(list(note['lpars']), ['app1'])
        saved = pathlib.Path(site.dir, 'history', SYSTEM, '.nfit-remeasured', note['id'])
        self.assertEqual({p.name for p in saved.iterdir()}, {'manifest.json', 'written.json', 'nfit.hist.2026-02.json', 'nfit.hist.2026-03.json'})
        for name in ('nfit.hist.2026-02.json', 'nfit.hist.2026-03.json'):
            self.assertEqual(hashlib.sha256((saved / name).read_bytes()).hexdigest(), self.old.partitions()[name])
        # A repeat has nothing to do, and an ordinary update leaves it all, the note included.
        before = site.files()
        r = site.remeasure('--remeasure-history', FEB, '--remeasure-apply')
        self.assertEqual((r.returncode, site.files()), (0, before))
        self.assertIn('Nothing to correct', r.stdout)
        for model in ('--decay-over-states', '--enable-windowed-decay'):
            site.profile(model)
        site.profile('--update-history')
        self.assertSame(measured(site.history()[FEB]), measured(self.control[FEB]))
        site.profile('--update-history', '--force')
        again = site.history()[FEB]
        self.assertSame(measured(again), measured(self.control[FEB]))
        self.assertEqual(again['Metadata']['Remeasured'], [note])
        self.assertEqual(again['_meta']['content_version'], 1)

    def test_the_forecasts_made_again_are_those_of_a_clean_history(self):
        site, _ = self.corrected()
        plan = site.forecast()
        for event in EVENTS:
            for vm in ('app1', 'app2', 'app3'):
                got, wanted = (p[event, 'plan'][vm] for p in (plan, self.control_plan))
                self.assertEqual([got[k] for k in ('Event EC', 'Event VP', 'Plan EC', 'Plan VP', 'Action', 'Unresolved')],
                                 [wanted[k] for k in ('Event EC', 'Event VP', 'Plan EC', 'Plan VP', 'Action', 'Unresolved')], (event, vm))
                self.assertEqual(plan[event, 'row'][vm]['Cycle EC'], self.control_plan[event, 'row'][vm]['Cycle EC'])
        # Without the remeasurement the forecasts of the wrong history count as up to date.
        self.assertEqual(self.new(self.good, self.old).forecast()['log'].count('unchanged since last analysis'), 3)

    def test_one_lpar_can_be_named(self):
        site = self.new(self.good, self.old)
        before = site.files()
        r = site.remeasure('--remeasure-history', FEB, '--vm', 'app2', '--remeasure-apply')
        self.assertEqual((r.returncode, site.files()), (0, before))
        self.assertIn('2 LPARs not named with --vm, not looked at: app1, app3', r.stdout)

    def test_run_queues_that_were_paired_wrongly(self):
        # The daily series hold no run queue: only the month's figures and the occurrences change.
        shifted = {}
        for t, vm, _, queue in self.good:
            shifted[t + timedelta(hours=5), vm] = queue * (9 if vm == 'app1' and t.hour == 3 else 1)
        old = self.new([(t, vm, use, shifted.get((t, vm), 1) if vm == 'app1' else q) for t, vm, use, q in self.good])
        old.measure()
        site = self.new(self.good, old)
        r = site.remeasure('--remeasure-history', FEB, '--remeasure-apply')
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        self.assertRegex(r.stdout, r'app1: corrected: [^\n]*RunQMetrics')
        self.assertNotIn('Daily', r.stdout)
        self.assertSame(measured(site.history()[FEB]), measured(self.control[FEB]))

    def test_a_wrong_clock(self):
        # Recorded in GMT and read as the time of a site two hours ahead; then stated as UTC.
        def at(site):
            path = pathlib.Path(site.dir, 'etc', 'nfit.vms.cfg')
            path.write_text('[GLOBAL]\ntimezone = Africa/Johannesburg\n')
            site.env['TZ'] = 'Africa/Johannesburg'
            return site
        old = at(self.new(self.good, timestamp_clock='host-local'))
        old.measure()
        clean = at(self.new(self.good, timestamp_clock='UTC'))
        clean.measure()
        site = at(self.new(self.good, old, timestamp_clock='UTC'))
        r = site.remeasure('--remeasure-history', FEB, '--remeasure-apply')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr[-1500:])
        self.assertEqual(r.stdout.count('the clock of its days'), 3)
        self.assertSame(measured(site.history()[FEB]), measured(clean.history()[FEB]))
        self.assertNotEqual(old.history()[FEB]['Metadata']['DateBasis'], site.history()[FEB]['Metadata']['DateBasis'])
        # One LPAR without its days: the month has one clock, so none is changed.
        site = at(self.new([r for r in self.good if not (r[1] == 'app3' and f'{r[0]:%m-%d}' == '02-12')], old, timestamp_clock='UTC'))
        before = site.files()
        r = site.remeasure('--remeasure-history', FEB, '--remeasure-apply')
        self.assertEqual((r.returncode, site.files()), (1, before), r.stderr[-1500:])
        self.assertIn('has to be for all of its LPARs together, and app3 cannot be measured again', r.stdout)


if __name__ == '__main__':
    unittest.main(verbosity=2)
