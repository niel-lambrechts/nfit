#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/event_no_evidence_test.py
# PURPOSE  : End to end (27 December 2026): a seasonal recommendation needs
#            measured occurrences of the event. Two LPARs, January to March 2026,
#            busy every Wednesday from 08:00 to 17:00 and quiet otherwise: the
#            ordinary baseline is far below what the event needs. Both seasonal
#            models that read history (multiplicative and predictive peak).
#              1. weekly and daily events, which history does not measure, and a
#                 new event before its history exists: withheld, in the CSV, the
#                 capacity plan, the rationale, the log and the saved decision;
#                 a repeat that finds nothing changed says it again in the log;
#              2. forecasts stored earlier are no evidence, also those of a build
#                 that did not say so: they are made again and withheld;
#              3. one LPAR without evidence, the other keeps its plan;
#              4. a measured fallback event is used, an unmeasured one is not;
#              5. measured, the plan is that of a history that had the event from
#                 the start;
#              6. several dates in a month: the plan names the next occurrence
#                 after the data of its run, for the latest and for all months.
# USAGE    : python3 test/event_no_evidence_test.py
# ==============================================================================
import csv
import glob
import json
import os
import shutil
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta

from event_date_changes_test import MODELS, Site, perl_ready

ONE_A_MONTH = 'dates = 2026-01-28, 2026-02-25, 2026-03-25, 2026-04-29\nduration_days = 1\n'
WEDNESDAYS = 'dates = %s\nduration_days = 1\n' % ', '.join(str(date(2026, 1, 7) + timedelta(7 * week)) for week in range(21))
WEEKLY = 'period = weekly\nday_of_week = wed\nduration_days = 1\n'
DAILY = 'period = daily\n'
EXCLUDED = 'exclude_dates = %s\n' % ', '.join(f'app2:{day}:{day}' for day in ('2026-01-28', '2026-02-25', '2026-03-25'))
FLAG = '[EVENT_NO_EVIDENCE]'
KEPT = 'The installed allocation is kept, but has not been shown to be sufficient for the event.'
LPARS = ('app1', 'app2')
MONTHS = ('2026-01', '2026-02', '2026-03')
FIGURES = ('Occurrence Start', 'Required By', 'Event EC', 'Event VP', 'Plan EC', 'Plan VP', 'Additional EC', 'Action', 'Unresolved')


def configure(site, schedule, extra='', **more):
    """The two events on one schedule; more = other sections: name -> lines."""
    with open(os.path.join(site.dir, 'etc', 'nfit.seasonality.cfg'), 'w') as fh:
        fh.write('[Global]\nmin_history_days = 21\nseasonal_lookback_days = 29\n')
        for event, model in MODELS.items() if schedule else ():
            fh.write(f'\n[{event}]\nmodel = {model}\n{schedule}{extra}baseline_period_days = 10\nmin_historical_periods = 1\nmin_historical_peaks = 2\n')
        for name, lines in more.items():
            fh.write(f'\n[{name}]\n{lines}')


def seasonal(site, *flags):
    """One seasonal run: its log and rationale, and per event and month the rows of the CSV, the plan and the saved decision."""
    for path in glob.glob(os.path.join(site.dir, 'output', '*')):
        os.unlink(path)
    out = {'log': site.profile('--seasonal', *flags), 'rationale': ''}
    for path in glob.glob(os.path.join(site.dir, 'output', '*')):
        event, *rest = os.path.basename(path).split('.')[2:]
        if event == 'seasonal':
            with open(path) as fh:
                out['rationale'] += fh.read()
        elif event in MODELS or event == 'base':
            kind = rest[0] if rest[0] in ('capacity-plan', 'proposal') else 'row'
            month = rest[0] if kind == 'row' else rest[1]
            with open(path) as fh:
                out[event, month, kind] = json.load(fh)['members'] if kind == 'proposal' else {row['VM']: row for row in csv.DictReader(fh)}
    return out


def stored(site, month):
    with open(os.path.join(site.dir, 'history', 'SYNS001', f'nfit.hist.{month}.json')) as fh:
        return json.load(fh)


@unittest.skipUnless(perl_ready(), 'perl with JSON and List::MoreUtils needed')
class EventNoEvidenceTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix='no-evidence-')
        site = Site(cls.tmp)
        os.makedirs(os.path.join(site.dir, 'input'))
        for lpar in LPARS:
            with open(os.path.join(site.dir, 'input', f'{lpar}.nmon'), 'w') as fh:
                fh.write(f'AAA,host,{lpar}\nAAA,SerialNumber,SYNS001\nBBBL,04,VP,4\nBBBL,06,SMT,8\nBBBL,07,Capped,0\nBBBL,18,Pool,8\n')
                for sample in range(90 * 96):
                    when = datetime(2026, 1, 1) + timedelta(minutes=15 * sample)
                    load = (2.4 if when.weekday() == 2 and 8 <= when.hour < 17 else 0.4) + 0.01 * (sample % 4)
                    key = f'T{sample + 1:05d}'
                    fh.write(f'ZZZZ,{key},{when:%H:%M:%S,%d-%b-%Y}\nLPAR,{key},{load:.2f},0,0,0,2\nPROC,{key},1\n')
        site.run('./nfit-stage-nmon', '--srcdir', 'input')
        stage = os.path.join(site.dir, 'stage')
        fresh = lambda: Site(cls.tmp, stage)

        def recurring(schedule):
            one = fresh()
            configure(one, schedule)
            one.measure()
            # (A daily event has every day of the month to go through: its latest month only.)
            everything = ('--seasonal-scope', 'all') if schedule == WEEKLY else ()
            return seasonal(one), seasonal(one, *everything) if everything else None, seasonal(one, *everything)

        def new_event():
            one = fresh()
            configure(one, '')
            one.measure()
            configure(one, ONE_A_MONTH)
            runs = {'new': seasonal(one, '--seasonal-scope', 'all'), 'repeat': seasonal(one, '--seasonal-scope', 'all'), 'record': stored(one, '2026-03')}
            # As a build that recommended the baseline stored it: no word on the evidence, earlier seasonal rules.
            for month in MONTHS:
                data = stored(one, month)
                for event, model in MODELS.items():
                    record = data[month]['SeasonalEventSnapshots'][event]['ModelForecasts'][model]
                    record['_meta']['fingerprints']['engine_version'] = '1.1.0'
                    for lpar in LPARS:
                        for entry in record[lpar]['components'].values():
                            entry.pop('event_evidence'), entry.pop('measured_occurrences')
                with open(os.path.join(one.dir, 'history', 'SYNS001', f'nfit.hist.{month}.json'), 'w') as fh:
                    json.dump(data, fh)
            runs['earlier build'] = seasonal(one)
            one.measure('--force')
            runs['measured'] = seasonal(one, '--seasonal-scope', 'all')
            return runs

        def listed(schedule, extra=''):
            one = fresh()
            configure(one, schedule, extra)
            one.measure()
            return (seasonal(one), seasonal(one, '--seasonal-scope', 'all', '--force'), stored(one, '2026-02'),
                    seasonal(one, '--seasonal-scope', 'all'))                               # the last: a repeat, nothing changed

        def fallback(model, measured=True):
            one = fresh()
            base = 'model = %s\n%sbaseline_period_days = 10\nmin_historical_periods = 1\n' % (model, ONE_A_MONTH)
            configure(one, '', **({'base': base} if measured else {}))
            one.measure()
            configure(one, ONE_A_MONTH, 'fallback_event = base\n', base=base)
            return seasonal(one, '--seasonal-scope', 'all'), seasonal(one, '--force')

        # Each scenario is run once, when a test first asks for it: together where every test runs, alone for a single one.
        cls.pool, cls.jobs = ThreadPoolExecutor(4), {}
        cls.scenarios = {'weekly': (recurring, WEEKLY), 'daily': (recurring, DAILY), 'new': (new_event,), 'clean': (listed, ONE_A_MONTH),
                         'several': (listed, WEDNESDAYS), 'one_lpar': (listed, ONE_A_MONTH, EXCLUDED),
                         'with_fallback': (fallback, 'multiplicative_seasonal'),
                         'fallback_unmeasured': (fallback, 'multiplicative_seasonal', False), 'fallback_recency': (fallback, 'recency_decay')}

    def need(self, *names):
        for name in names:
            if name not in self.jobs:
                self.jobs[name] = self.pool.submit(*self.scenarios[name])
        return [self.jobs[name].result() for name in names]

    @classmethod
    def tearDownClass(cls):
        cls.pool.shutdown()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def assert_withheld(self, run, event, month, lpar, reason, plan=True):
        where = (event, month, lpar)
        row, saved = run[event, month, 'row'][lpar], run[event, month, 'proposal'][lpar]
        self.assertEqual((row['Cycle EC'], row['Cycle VP'], row['Target EC'], row['Target VP']), (row['Current EC'], row['Current VP'], '', ''), where)
        self.assertEqual(row['Flags'], FLAG, where)
        self.assertTrue(row['Action'].startswith('Event window: Withheld: the event has too few usable measurements to support a forecast. '), row['Action'])
        self.assertRegex(row['Action'], reason)
        self.assertIn(KEPT, row['Action'])
        self.assertLess(float(row['G3-95W15 EC']), 1.5)                                       # the estimate stays, as a diagnosis
        self.assertEqual([c['kind'] for c in saved['eventNoEvidence']], ['no evidence'], where)
        self.assertNotIn('eventDatesChanged', saved)
        self.assertEqual(plan, (event, month, 'capacity-plan') in run, where)
        if plan:
            line = run[event, month, 'capacity-plan'][lpar]
            self.assertEqual((line['Action'], line['Unresolved'].split(';')[0]), ('withheld', 'no event evidence'), where)
            self.assertEqual((line['Plan EC'], line['Plan VP'], line['Additional EC'], line['Additional VP']), ('', '', '', ''), where)
            self.assertTrue(line['Event EC'])
            self.assertRegex(line['Confirmation'], reason)
            self.assertEqual((saved['capacityPlan']['action'], len(saved['capacityPlan']['eventNoEvidence'])), ('withheld', 1), where)

    def assert_planned(self, run, event, month, lpar):
        row = run[event, month, 'row'][lpar]
        self.assertEqual(row['Flags'], '', (event, month, lpar))
        self.assertGreater(float(row['Cycle EC']), 2.3, (event, month, lpar))                 # what a Wednesday needs
        self.assertEqual(run[event, month, 'capacity-plan'][lpar]['Action'], 'increase')

    def test_weekly_and_daily_events_are_withheld_in_both_scopes(self):
        weekly, daily = self.need('weekly', 'daily')
        for runs, period in ((weekly, 'weekly'), (daily, 'daily')):
            latest, everything, repeat = runs
            for event in MODELS:
                reason = f'{event} is a {period} event, and weekly and daily events are not measured in this version. '
                for run, months in ((latest, MONTHS[-1:]), (everything, MONTHS)):
                    if run is None:
                        continue
                    self.assertEqual(sorted(k[1] for k in run if k[0] == event and k[2] == 'row'), sorted(months))
                    for month in months:
                        for lpar in LPARS:
                            self.assert_withheld(run, event, month, lpar, reason, plan=False)
                self.assertIn(f'SYNS001: {event} has no measured occurrence in history ({period} events are not measured in this version; '
                              'list its days in dates)', repeat['log'])                       # also where nothing is written again
                self.assertNotIn((event, '2026-03', 'row'), repeat)
            flat = ' '.join(latest['rationale'].split())
            self.assertIn(f'Not produced: a {period} event has no capacity plan in this version: list the days of the event in dates.', flat)
            self.assertIn('Withheld (2 LPARs): the event has too few usable measurements to support a forecast.', flat)
            self.assertIn('It has not been shown to be sufficient for the event.', flat)

    def test_a_new_event_is_withheld_and_earlier_forecasts_are_no_evidence(self):
        new, = self.need('new')
        run = new['new']
        for event in MODELS:
            for month in MONTHS:
                for lpar in LPARS:
                    self.assert_withheld(run, event, month, lpar, f'{event} has no usable measured occurrence on ')
            # January's and February's forecasts are in history when March is read, and count for nothing.
            self.assertEqual(run['log'].count(f"Insufficient history for event '{event}' (found 0 measured occurrence(s), min. 1)"), 3)
            record = new['record']['2026-03']['SeasonalEventSnapshots'][event]['ModelForecasts'][MODELS[event]]
            for lpar in LPARS:
                self.assertEqual({(c['event_evidence'], c['measured_occurrences']) for c in record[lpar]['components'].values()}, {(0, 0)})
            self.assertEqual(new['repeat']['log'].count(f'SYNS001: {event} has no measured occurrence in history: '), 1)
            # Stored by a build that recommended it: made again, and withheld.
            for lpar in LPARS:
                self.assert_withheld(new['earlier build'], event, '2026-03', lpar, f'{event} has no usable measured occurrence on ')
        self.assertEqual([k for k in new['repeat'] if isinstance(k, tuple)], [])
        self.assertNotIn('still withheld', new['repeat']['log'])                              # said for the event as a whole

    def test_measured_the_event_gets_the_plan_of_a_history_that_had_it_from_the_start(self):
        new, clean_runs = self.need('new', 'clean')
        for event in MODELS:
            for month in MONTHS[1:]:
                for lpar in LPARS:
                    self.assert_planned(new['measured'], event, month, lpar)
                    got, clean = (run[event, month, 'capacity-plan'][lpar] for run in (new['measured'], clean_runs[1]))
                    self.assertEqual([got[f] for f in FIGURES], [clean[f] for f in FIGURES])

    def test_a_trend_needs_the_occurrences_its_event_asks_for(self):
        clean, = self.need('clean')
        for lpar in LPARS:
            self.assert_withheld(clean[1], 'trend', '2026-01', lpar, r'trend has 1 measured occurrence on [OG]3-95W15; its forecast needs 2\. ')
            self.assert_planned(clean[1], 'sale', '2026-01', lpar)                       # one is enough for a multiplier

    def test_a_repeat_says_again_what_the_stored_results_withhold(self):
        clean, one_lpar = self.need('clean', 'one_lpar')
        for runs in (clean, one_lpar):
            self.assertEqual([k for k in runs[3] if isinstance(k, tuple)], [])                # unchanged: no report is written
            self.assertEqual(runs[3]['log'].count('unchanged since last analysis'), 6)
        still = lambda run: [line.strip() for line in run['log'].splitlines() if 'still withheld' in line]
        # January's trend has one occurrence of the two it needs; the other months and the other event have their evidence.
        found = still(clean[3])
        self.assertEqual(len(found), 1, found)
        self.assertRegex(found[0], r'^\[WARN\] SYNS001: 2026-01: still withheld for 2 LPARs: trend has 1 measured occurrence on [OG]3-95W15; its forecast needs 2$')
        # One of the two LPARs: counted, not named.
        found = still(one_lpar[3])
        self.assertEqual(sum('still withheld for 1 LPAR: sale has no occurrence on' in line for line in found), 3, found)
        self.assertEqual(sum('still withheld for 1 LPAR: trend has no usable measured occurrence on' in line for line in found), 3, found)
        self.assertNotIn('app2', ' '.join(found))

    def test_one_lpar_without_evidence_leaves_the_other_its_plan(self):
        one_lpar, clean_runs = self.need('one_lpar', 'clean')
        for event in MODELS:
            reason = {'sale': r'sale has no occurrence on [OG]3-95W15 that the exclusions of the LPAR do not leave out\. ',
                      'trend': 'trend has no usable measured occurrence on '}[event]
            for run in one_lpar[:2]:
                self.assert_planned(run, event, '2026-03', 'app1')
                self.assert_withheld(run, event, '2026-03', 'app2', reason)
            got, clean = (runs[0][event, '2026-03', 'row']['app1'] for runs in (one_lpar, clean_runs))
            self.assertEqual([got[c] for c in ('Cycle EC', 'Cycle VP', 'Target EC', 'G3-95W15 EC')],
                             [clean[c] for c in ('Cycle EC', 'Cycle VP', 'Target EC', 'G3-95W15 EC')])

    def test_a_measured_fallback_event_is_used_and_an_unmeasured_one_is_not(self):
        with_fallback, unmeasured, recency = self.need('with_fallback', 'fallback_unmeasured', 'fallback_recency')
        for number, run in enumerate(with_fallback):                                          # the second finds the forecasts of the first
            for event in MODELS:
                self.assertIn(f"Insufficient history for event '{event}' (found 0 measured occurrence(s), min. 1)", run['log'], number)
                self.assertIn("fallback event 'base' selected", run['log'])
                self.assertNotIn(f'{event} has no measured occurrence in history', run['log'])
                for lpar in LPARS:
                    self.assert_planned(run, event, '2026-03', lpar)
        for run in unmeasured:
            for event in MODELS:
                for lpar in LPARS:
                    self.assert_withheld(run, event, '2026-03', lpar, 'base has no usable measured occurrence on ')
        # A recency-decay event is not measured in history: it is sized from the staged data, in its own report, and that stands.
        for run in recency:
            for lpar in LPARS:
                for event in MODELS:
                    self.assert_withheld(run, event, '2026-03', lpar, f'{event} has fewer measured occurrences than its minimum, and its fallback base '
                                                                       'is sized by recency decay in a report of its own. ')
                    self.assertIn(f'Use the report of base, or measure more occurrences of {event}, before changing the allocation.',
                                  run[event, '2026-03', 'row'][lpar]['Action'])
                own = run['base', '2026-03', 'row'][lpar]
                self.assertEqual(own['Flags'], '')
                self.assertTrue(own['Target EC'] and own['Action'])

    def test_several_dates_in_a_month_plan_for_the_next_one_after_the_data(self):
        (latest, everything, february, _), clean = self.need('several', 'clean')
        for event in MODELS:
            for run, months in ((latest, ('2026-03',)), (everything, MONTHS)):
                for month in months:
                    following = {'2026-01': '2026-02-04', '2026-02': '2026-03-04', '2026-03': '2026-04-01'}[month]
                    line = run[event, month, 'capacity-plan']['app1']
                    self.assertEqual((line['Occurrence Start'], line['Occurrence End'], line['Required By']), (following, following, f'{following} 00:00'))
        # The record of February's run: trained on what had been measured by its end, for the occurrence that was next then.
        meta = february['2026-02']['SeasonalEventSnapshots']['trend']['ModelForecasts']['predictive_peak']['_meta']
        self.assertEqual((meta['last_trained_occurrence_end'], meta['AnalysisContext']['analysis_end'][:10], meta['forecast_target_start']),
                         ('2026-02-04', '2026-02-25', '2026-03-04'))
        # One occurrence a month: the next month's, as before.
        for run, month, following in ((clean[0], '2026-03', '2026-04-29'), (clean[1], '2026-02', '2026-03-25')):
            for event in MODELS:
                self.assertEqual(run[event, month, 'capacity-plan']['app1']['Occurrence Start'], following)


if __name__ == '__main__':
    unittest.main(verbosity=2)
