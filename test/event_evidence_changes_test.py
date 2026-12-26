#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/event_evidence_changes_test.py
# PURPOSE  : End to end (26 December 2026): an event's calendar or exclusions are
#            edited after its occurrences were measured. For each kind of edit,
#            the plan from the existing history is held against that of a history
#            measured on the edited configuration from the start: it is the same,
#            or it is withheld and says which month to measure. January to March
#            2026, one LPAR, a sale each month, a busy day on 25 March. Both
#            seasonal models that read history (multiplicative and predictive
#            peak); event_date_changes_test.py covers a later start in full.
#              1. every edit: the CSV, plan, rationale, log and stored decision;
#              2. latest and all occurrences decide the same;
#              3. a repeat says so again and changes nothing;
#              4. measured again, the plan is that of the clean history.
# USAGE    : python3 test/event_evidence_changes_test.py
# ==============================================================================
import csv
import glob
import json
import os
import shutil
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

from event_date_changes_test import DATES, MODELS, Site, perl_ready

NO_FEBRUARY = DATES.replace('2026-02-25:2026-02-27, ', '')
NO_MARCH = DATES.replace('2026-03-25:2026-03-27, ', '')
OVER_MONTH_END = NO_FEBRUARY.replace('2026-01-28:2026-01-30', '2026-01-30:2026-02-02')
BUSY = 'app1:2026-03-25:2026-03-25'
FIGURES = ('Occurrence Start', 'Event EC', 'Event VP', 'Plan EC', 'Plan VP', 'Additional EC', 'Action', 'Unresolved')

# Edit: (dates and exclusions measured, dates and exclusions now, the models it withholds, the month to measure).
BOTH = ('sale', 'trend')
CASES = {
    'end one day earlier': ((DATES, ''), (DATES.replace('2026-03-27', '2026-03-26'), ''), BOTH, '2026-03'),
    'moved over a month-end': ((NO_FEBRUARY, ''), (OVER_MONTH_END, ''), BOTH, '2026-02'),
    'past date added': ((NO_FEBRUARY, ''), (DATES, ''), BOTH, '2026-02'),
    'replaced in another month': ((NO_FEBRUARY, ''), (NO_MARCH, ''), BOTH, '2026-02'),
    # The multiplicative model leaves out an occurrence with an excluded day whole, however it was measured.
    'exclusion added': ((DATES, ''), (DATES, BUSY), ('trend',), '2026-03'),
    'exclusion removed': ((DATES, BUSY), (DATES, ''), BOTH, '2026-03'),
    'exclusion shortened': ((DATES, 'app1:2026-03-25:2026-03-26'), (DATES, 'app1:2026-03-26:2026-03-26'), ('trend',), '2026-03'),
    'exclusion of another LPAR': ((DATES, ''), (DATES, 'app9:2026-03-25:2026-03-25'), (), ''),
    'exclusion for the future': ((DATES, ''), (DATES, 'app1:2026-04-27:2026-04-27'), (), ''),
    'date for the future': ((DATES, ''), (DATES + ', 2026-05-27:2026-05-29', ''), (), ''),
    'occurrence taken off': ((DATES, ''), (NO_MARCH, ''), (), ''),
}
IN_FULL = ('end one day earlier', 'exclusion removed')                    # also: all occurrences, a repeat, measured again


def configure(site, calendar):
    dates, exclusion, *edits = calendar                                    # edits: (file, text to replace, or '' to add at its end, new text)
    site.calendar(dates)
    for name, old, new in edits:
        path = os.path.join(site.dir, name)
        with open(path) as fh:
            text = fh.read()
        assert not old or text.count(old) == 1, old
        with open(path, 'w') as fh:
            fh.write(text.replace(old, new) if old else text + new)
    if exclusion:
        path = os.path.join(site.dir, 'etc', 'nfit.seasonality.cfg')
        with open(path) as fh:
            text = fh.read()
        with open(path, 'w') as fh:
            fh.write(text.replace('min_historical_periods = 1\n', f'min_historical_periods = 1\nexclude_dates = {exclusion}\n'))


def forecast(site, *flags):
    """One seasonal run: its log and rationale, and the rows of the latest CSV and plan of each event."""
    for path in glob.glob(os.path.join(site.dir, 'output', '*')):
        os.unlink(path)
    out = {'log': site.profile('--seasonal', *flags), 'rationale': ''}
    for event in MODELS:
        for kind, prefix in (('row', f'.{event}.'), ('plan', f'.{event}.capacity-plan.')):
            files = glob.glob(os.path.join(site.dir, 'output', f'*{prefix}2026-0?.*.csv'))
            if files:
                with open(max(files, key=lambda path: path.split(prefix)[1][:7])) as fh:
                    out[event, kind] = next(csv.DictReader(fh))
    for path in glob.glob(os.path.join(site.dir, 'output', '*seasonal*.log')):
        with open(path) as fh:
            out['rationale'] += fh.read()
    return out


@unittest.skipUnless(perl_ready(), 'perl with JSON and List::MoreUtils needed')
class EventEvidenceChangesTests(unittest.TestCase):

    CASES, IN_FULL = CASES, IN_FULL
    REASON, TAG, UNRESOLVED = "the event's dates or exclusions changed after it was measured.", '[EVENT_DATES_CHANGED]', 'event dates changed'

    @staticmethod
    def load(when):
        day = f'{when:%m-%d}'
        return 3.6 if day == '03-25' else 1.2 if day in ('01-28', '01-29', '01-30', '02-25', '02-26', '02-27', '03-26', '03-27') else 0.4

    @classmethod
    def prepare(cls, name, site, before):
        """Anything done to the measured history before the edit."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix='event-evidence-')
        site = Site(cls.tmp)
        os.makedirs(os.path.join(site.dir, 'input'))
        with open(os.path.join(site.dir, 'input', 'app1.nmon'), 'w') as fh:
            fh.write('AAA,host,app1\nAAA,SerialNumber,SYNS001\nBBBL,04,VP,4\nBBBL,06,SMT,8\nBBBL,07,Capped,0\nBBBL,18,Pool,8\n')
            for sample in range(90 * 48):
                when = datetime(2026, 1, 1) + timedelta(minutes=30 * sample)
                key = f'T{sample + 1:05d}'
                fh.write(f'ZZZZ,{key},{when:%H:%M:%S,%d-%b-%Y}\nLPAR,{key},{cls.load(when)},0,0,0,2\nPROC,{key},1\n')
        site.run('./nfit-stage-nmon', '--srcdir', 'input')
        stage = os.path.join(site.dir, 'stage')

        def measured(calendar):
            result = Site(cls.tmp, stage)
            configure(result, calendar)
            result.measure()
            return result

        with ThreadPoolExecutor(max_workers=os.cpu_count() or 2) as pool:
            sites = {calendar: pool.submit(measured, calendar) for case in cls.CASES.values() for calendar in case[:2]}
            sites = {calendar: job.result() for calendar, job in sites.items()}

            def edited(name):
                before, now = cls.CASES[name][:2]
                work = Site(cls.tmp, stage)
                shutil.copytree(os.path.join(sites[before].dir, 'history'), os.path.join(work.dir, 'history'))
                cls.prepare(name, work, before)
                configure(work, now)
                run = {'edited': forecast(work)}
                run['stored'] = cls.stored(work)
                if name in cls.IN_FULL:
                    run['repeat'] = forecast(work)
                    run['stored again'] = cls.stored(work)
                    run['all'] = forecast(work, '--seasonal-scope', 'all')
                    work.measure('--force')
                    run['again'] = forecast(work)
                    run['daily'] = cls.daily(work)
                return run

            clean = {calendar: pool.submit(forecast, sites[calendar]) for calendar in {case[1] for case in cls.CASES.values()}}
            runs = {name: pool.submit(edited, name) for name in cls.CASES}
            cls.runs = {name: job.result() for name, job in runs.items()}
            for name, case in cls.CASES.items():
                cls.runs[name]['clean'] = clean[case[1]].result()
                if name in cls.IN_FULL:
                    cls.runs[name]['clean daily'] = cls.daily(sites[case[1]])

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    @staticmethod
    def stored(site):
        """The decision saved with each event's latest forecast: the dates or exclusions found changed."""
        out = {event: {} for event in MODELS}
        for path in sorted(glob.glob(os.path.join(site.dir, 'history', 'SYNS001', 'nfit.hist.2026-*.json'))):
            with open(path) as fh:
                for month in json.load(fh).values():
                    for event, model in MODELS.items():
                        meta = month.get('SeasonalEventSnapshots', {}).get(event, {}).get('ModelForecasts', {}).get(model, {}).get('_meta', {})
                        out[event].update(meta.get('eventDatesChanged') or {})
        return out

    @staticmethod
    def daily(site):
        """The daily values history gives its readers, and what they measured: { month: (definition, series) }."""
        out = {}
        for path in sorted(glob.glob(os.path.join(site.dir, 'history', 'SYNS001', 'nfit.hist.2026-*.json'))):
            with open(path) as fh:
                for month, data in json.load(fh).items():
                    lpar = data['MonthlyWorkloadAnalysis']['app1']
                    out[month] = (lpar['DailyProfileSeriesDefinition']['G3-95W15'], lpar['DailyProfileSeries']['G3-95W15'])
        return out

    def assert_as_clean(self, run, clean, event):
        self.assertEqual((event, 'plan') in run, (event, 'plan') in clean)
        self.assertIn((event, 'row'), run)
        if (event, 'plan') in clean:
            self.assertEqual([run[event, 'plan'][f] for f in FIGURES], [clean[event, 'plan'][f] for f in FIGURES])
        for field in ('Cycle EC', 'Cycle VP', 'Target EC', 'Target VP', 'Flags'):
            self.assertEqual(run[event, 'row'][field], clean[event, 'row'][field], field)

    def assert_withheld(self, run, event, month):
        row, plan = run[event, 'row'], run[event, 'plan']
        self.assertEqual((row['Cycle EC'], row['Cycle VP'], row['Target EC'], row['Target VP']), (row['Current EC'], row['Current VP'], '', ''))
        self.assertIn(self.TAG, row['Flags'])
        self.assertTrue(row['Action'].startswith(f'Event window: Withheld: {self.REASON}'), row['Action'])
        self.assertRegex(row['Action'], f'Measure [0-9 and-]*{month} again before changing the allocation')
        self.assertEqual((plan['Action'], plan['Plan EC'], plan['Plan VP'], plan['Additional EC']), ('withheld', '', '', ''))
        self.assertIn(self.UNRESOLVED, plan['Unresolved'])
        self.assertIn(self.REASON, ' '.join(run['rationale'].split()))

    def test_the_plan_is_that_of_a_clean_history_or_is_withheld(self):
        for name, (_, _, withheld, month) in self.CASES.items():
            run = self.runs[name]
            for event in MODELS:
                with self.subTest(edit=name, event=event):
                    self.assertNotEqual(run['clean'].get((event, 'plan'), {}).get('Action'), 'withheld')
                    if event in withheld:
                        self.assert_withheld(run['edited'], event, month)
                        self.assertTrue(run['stored'][event])
                        self.assertIn(f'Measure {month} again: until then', run['edited']['log'])
                    else:
                        self.assert_as_clean(run['edited'], run['clean'], event)

    def test_an_edit_that_concerns_no_past_reading_says_nothing(self):
        for name in (n for n in self.CASES if not self.CASES[n][2] and n != 'occurrence taken off'):
            self.assertFalse(any(self.runs[name]['stored'].values()), name)
            self.assertNotIn('changed after it was measured.', self.runs[name]['edited']['rationale'], name)
            for event in MODELS:
                self.assertNotIn(f'{event} in 2026-', self.runs[name]['edited']['log'], (name, event))

    def test_every_occurrence_run_decides_as_the_latest(self):
        for name in self.IN_FULL:
            for event in MODELS:
                self.assert_as_clean(self.runs[name]['all'], self.runs[name]['edited'], event)

    def test_a_repeat_changes_nothing(self):
        # An unchanged forecast writes no CSV again: the ones of the run before it stand.
        for name in self.IN_FULL:
            self.assertEqual(self.runs[name]['repeat']['log'].count('unchanged since last analysis'), 2, name)
            for event in MODELS:
                self.assertNotIn((event, 'plan'), self.runs[name]['repeat'], (name, event))
                self.assertIn(f'Measure {self.CASES[name][3]} again: until then', self.runs[name]['repeat']['log'])
            self.assertEqual(self.runs[name]['stored again'], self.runs[name]['stored'], name)

    def test_measured_again_the_plan_is_that_of_the_clean_history(self):
        for name in self.IN_FULL:
            for event in MODELS:
                with self.subTest(edit=name, event=event):
                    self.assert_as_clean(self.runs[name]['again'], self.runs[name]['clean'], event)
            self.assertEqual(self.runs[name]['daily'], self.runs[name]['clean daily'], name)


if __name__ == '__main__':
    unittest.main()
