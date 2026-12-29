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
#              4. what cannot be shown is refused by name: days without readings, cut
#                 off, or without the hours after midnight or the day before; months
#                 staged for fewer or more days, or not stored; other definitions;
#              5. an occurrence that cannot be measured again is withheld, with its
#                 recommendation, until its days are staged;
#              6. run queues paired wrongly, a wrong clock, zeroes, excluded days;
#              7. a run killed at every step, a failed write, and --remeasure-undo;
#              8. a repair writes what it was asked for and no more: a managed system
#                 or LPAR that does not match, an undo limited to an LPAR, and options
#                 or words it would pass over are refused before anything is written.
# USAGE    : python3 test/history_remeasure_test.py
# ==============================================================================
import copy
import glob
import hashlib
import json
import os
import pathlib
import shutil
import signal
import subprocess
import tempfile
import time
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
class HistoryRemeasureTests(unittest.TestCase):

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

    # -- the defect, and the protection that stays ------------------------------------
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

    # -- the preview ------------------------------------------------------------------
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

    # -- applied ----------------------------------------------------------------------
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

    # -- what cannot be shown ---------------------------------------------------------
    def refused(self, data, *texts, months=FEB):
        site = self.new(data, self.old)
        before = site.files()
        r = site.remeasure('--remeasure-history', months, '--remeasure-apply')
        self.assertEqual((r.returncode, site.files()), (1, before), r.stdout + r.stderr[-1500:])
        for text in texts:
            self.assertIn(text, r.stdout)
        self.assertNotIn('delete', r.stdout)

    def test_days_that_are_missing_or_cut_off(self):
        def without(what):
            return [r for r in self.good if not (r[1] == 'app1' and what(r[0]))]
        self.refused(without(lambda t: f'{t:%m-%d}' == '02-12'), 'app1: refused, kept as stored: 2026-02-11 has 12 of 24 readings now (stored: complete); 2026-02-12 has no readings now; 2026-02-13 needs the readings of the day before it',
                     'Nothing else to correct: the history stays as it is.')
        self.refused(without(lambda t: f'{t:%m-%d}' == '02-12' and t.hour >= 9), 'app1: refused, kept as stored: 2026-02-12 has 2 of 18 readings now (stored: complete); 2026-02-13 needs')
        self.refused(without(lambda t: 11 <= t.day <= 20 and t.month == 2), 'has no readings now; ', 'more days')

    def test_the_hours_after_midnight_and_the_day_before(self):
        # The night profiles' last day of February ends on 1 March; the smoothing of the first day needs 31 January.
        self.refused([r for r in self.good if r[0] < datetime(2026, 3, 1)], 'app1: refused, kept as stored: 2026-02-28 has 12 of 24 readings now (stored: complete)')
        self.refused([r for r in self.good if r[0] >= datetime(2026, 2, 1)], 'app1: refused, kept as stored: 2026-02-01 needs the readings of the day before it')

    def test_months_that_are_not_staged_as_they_are_stored(self):
        self.refused([r for r in self.good if r[0] >= datetime(2026, 2, 10)], '2026-02: refused: it is stored for 2026-02-01 to 2026-02-28, and staged for 2026-02-10 to 2026-02-28.')
        self.refused([r for r in self.good if r[0] >= datetime(2026, 3, 1)], '2026-02: refused: it is not in the staged data (2026-03-01 to 2026-03-31).')
        self.refused(self.good, '2025-12: refused: history holds no analysis of it.', months='2025-12')
        site = self.new([r for r in self.wrong if r[0] < datetime(2026, 2, 25)])
        site.measure()
        site.put(self.good)
        r = site.remeasure('--remeasure-history', FEB)
        self.assertEqual(r.returncode, 1)
        self.assertIn('it is staged for more days (2026-02-01 to 2026-02-28) than it is stored for (2026-02-01 to 2026-02-24). Run --update-history first', r.stdout)

    def test_an_lpar_that_is_not_staged_and_one_that_is_refused_stay(self):
        # app3 had a second recording as well, and its own has a gap; app2 is not staged at all.
        wrong = self.wrong + [(t + timedelta(minutes=10), vm, round(use + 0.35, 2), q) for t, vm, use, q in self.good if vm == 'app3' and f'{t:%m-%d}' == '02-20']
        old = self.new(wrong)
        old.measure()
        site = self.new([r for r in self.good if r[1] == 'app1' or (r[1] == 'app3' and not (f'{r[0]:%m-%d}' == '02-20' and r[0].hour >= 9))], old)
        r = site.remeasure('--remeasure-history', FEB, '--remeasure-apply')
        self.assertEqual(r.returncode, 1, r.stderr[-1500:])
        self.assertIn('app3: refused, kept as stored: 2026-02-20 has', r.stdout)
        self.assertIn('1 LPAR not in the staged data, kept as stored: app2', r.stdout)
        was, now = (s.history()[FEB]['MonthlyWorkloadAnalysis'] for s in (old, site))
        for vm in ('app2', 'app3'):
            self.assertSame(was[vm], now[vm])
        self.assertSame(measured(site.history()[FEB])['MonthlyWorkloadAnalysis']['app1'], measured(self.control[FEB])['MonthlyWorkloadAnalysis']['app1'])

    def test_a_profile_that_is_defined_otherwise_now(self):
        site = self.new(self.good, self.old)
        path = pathlib.Path(site.dir, 'etc', 'nfit.profiles.cfg')
        text = path.read_text()
        start = text.index('[G3-95W15]')
        path.write_text(text[:start] + text[start:].replace('-p 95', '-p 94', 1))
        before = site.files()
        r = site.remeasure('--remeasure-history', FEB, '--remeasure-apply')
        self.assertEqual((r.returncode, site.files()), (1, before), r.stderr[-1500:])
        self.assertIn('app1: refused, kept as stored: G3-95W15 is defined otherwise now than when the month was measured', r.stdout)

    # -- occurrences ------------------------------------------------------------------
    def test_an_occurrence_that_cannot_be_measured_again_is_withheld(self):
        # The occurrence of 4 March was compared with 28 February, a day of the corrected month; it is not staged itself.
        site, said = self.corrected(data=[r for r in self.good if r[0] < datetime(2026, 3, 3)])
        reason = 'it was measured from 2026-02-28 to 2026-03-05, and the staged data hold 2026-01-01 to 2026-03-02'
        self.assertIn(f'early 2026-03: withheld for app1: {reason}', said)
        self.assertIn('early 2026-02: measured again for app1', said)
        old, now = (s.history()['2026-03']['SeasonalEventSnapshots']['early'] for s in (self.old, site))
        self.assertSame(old['results'], now['results'])                # kept as it was measured
        self.assertEqual((list(now['observationsWithheld']), now['observationsWithheld']['app1']['reason']), (['app1'], reason))
        site.put(self.good)
        plan = site.forecast()
        row = plan['early', 'row']
        self.assertEqual((row['app1']['Flags'], plan['early', 'plan']['app1']['Action']), ('[EVENT_DATA_CORRECTED]', 'withheld'))
        self.assertIn('event data corrected', plan['early', 'plan']['app1']['Unresolved'])
        self.assertIn('Withheld: readings the event was measured from were corrected after it was measured.', row['app1']['Action'])
        self.assertIn('Run --remeasure-history 2026-02 with every reading from 2026-02-28 to 2026-03-05 staged, before changing the allocation.', row['app1']['Action'])
        self.assertNotIn('EVENT_DATA_CORRECTED', row['app2']['Flags'])
        self.assertNotEqual(plan['early', 'plan']['app2']['Action'], 'withheld')
        self.assertNotIn('EVENT_DATA_CORRECTED', plan['sale', 'row']['app1']['Flags'])
        # A repeat says so again.
        self.assertIn('measured from readings that have been corrected since for 1 LPAR', site.forecast()['log'])
        # With the days staged: measured again, and the plan is that of the control.
        r = site.remeasure('--remeasure-history', FEB, '--remeasure-apply')
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        self.assertIn('early 2026-03: measured again for app1', r.stdout)
        for month, data in site.history().items():
            self.assertSame(measured(data), measured(self.control[month]))
        plan = site.forecast()
        self.assertEqual([plan['early', 'plan']['app1'][k] for k in ('Plan EC', 'Action')], [self.control_plan['early', 'plan']['app1'][k] for k in ('Plan EC', 'Action')])

    def test_excluded_days(self):
        # The same exclusions then and now: the occurrences are measured with them. Others now: withheld.
        exclude = 'exclude_dates = app1:2026-02-25:2026-02-25\n'
        old, clean = self.new(self.wrong), self.new(self.good)
        for site in (old, clean):
            site.calendar(exclude)
            site.measure()
        site = self.new(self.good, old)
        site.calendar(exclude)
        r = site.remeasure('--remeasure-history', FEB, '--remeasure-apply')
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        self.assertSame(measured(site.history()[FEB]), measured(clean.history()[FEB]))
        site = self.new(self.good, old)
        r = site.remeasure('--remeasure-history', FEB, '--remeasure-apply')
        self.assertIn('sale 2026-02: withheld for app1: its profiles or exclusions are defined otherwise now', r.stdout)

    # -- other corrections ------------------------------------------------------------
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

    # -- interruption, failure and undo -----------------------------------------------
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

    # -- the scope that was asked for -------------------------------------------------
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
        self.rejected(site, 'words that belong to no option: app2', *repair, '--vm', 'app1', 'app2')
        self.rejected(site, 'words that belong to no option: 2026-03', '--remeasure-history', FEB, '2026-03')
        self.rejected(site, '--remeasure-history was given more than once, with different values', *repair, '--remeasure-history', '2026-03')
        self.rejected(site, '--nmondir was given more than once, with different values', *repair, '--nmondir', 'stage')
        self.rejected(site, '--reset-seasonal-cache is not implemented: nothing was removed', '--reset-seasonal-cache')


if __name__ == '__main__':
    unittest.main(verbosity=2)
