#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/seasonal_historic_test.py
# PURPOSE  : End to end (28 December 2026): an LPAR that is no longer sampled at
#            the analysis end is historic in every output of an event run, by the
#            presence rule of the standard models. Two LPARs, January to March
#            2026; the event ends on 27 March, the analysis on 31 March.
#              - the event CSV, the capacity plan and its CSV, the rationale and
#                the saved proposal agree, for the three event models and for a
#                selected forecast: no pair, no addition, no place in a total;
#              - two days without samples are not a departure, three are, counted
#                from the analysis end and not from the end of the event;
#              - an LPAR that is sampled again before the end is present; one that
#                is sampled again after it was historic then;
#              - an earlier month is analysed as it stood: its recommendation, the
#                measured occurrences and the stored forecasts stay;
#              - without event evidence the LPAR is historic, not withheld;
#              - an event limited to some LPARs; several occurrences in a month;
#              - a repeat names it again, and a result stored by a build that did
#                not mark it is made again; its saved plan is not read.
# USAGE    : python3 test/seasonal_historic_test.py [class]
# ==============================================================================
import csv
import glob
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

from event_date_changes_test import DATES, ROOT, Site, perl_ready
from seasonal_frame_test import capture, restate

BEFORE = 'fe324f8'                      # the last commit whose event reports did not mark such an LPAR
MODELS = {'sale': 'multiplicative_seasonal', 'trend': 'predictive_peak', 'recent': 'recency_decay'}
PLANNED = ('sale', 'trend')             # recency_decay has no forward plan
ESTIMATES = ('Current EC', 'Current VP', 'G3-95W15 EC', 'G3-95W15 VP', 'Peak PhysC', 'Credible Peak')
NO_CHANGE = 'No change is recommended on this managed system. Confirm where the LPAR runs.'
MARCH, FEBRUARY, JANUARY = '2026-03', '2026-02', '2026-01'


def said(day, days):
    return f'last sampled on {day}, {days} days before the analysis end'


class Runs:
    """The measured site, with the samples of app2 on chosen days only."""

    def __init__(self, tmp):
        site = self.site = Site(tmp)
        os.makedirs(os.path.join(site.dir, 'input'))
        for name in ('app1', 'app2'):
            capture(site, name)
        site.run('./nfit-stage-nmon', '--srcdir', 'input')
        self.events()
        site.measure()
        self.data = os.path.join(site.dir, 'stage', 'SYNS001', '.nfit.cache.data')
        self.stamp = os.stat(self.data).st_mtime
        with open(self.data) as fh:
            self.lines = fh.read().splitlines()

    def events(self, *names, extra='', ad=False, dates=DATES):
        with open(os.path.join(self.site.dir, 'etc', 'nfit.seasonality.cfg'), 'w') as fh:
            fh.write('[Global]\nmin_history_days = 21\nseasonal_lookback_days = 29\n')
            for name in names or MODELS:
                fh.write(f'\n[{name}]\nmodel = {MODELS[name]}\ndates = {dates}\nbaseline_period_days = 10\nmin_historical_periods = 1\nmin_historical_peaks = 2\n{extra}')
            if ad:
                fh.write('\n[ad]\nmodel = adaptive_peak\nsource_event = trend\npriority = 20\nmin_historical_peaks = 2\n')

    def sampled(self, wanted):
        """Keeps the samples of app2 on the days wanted(day) names. A standard run reads them, as in a cycle. Returns its rows."""
        self.keep(wanted)
        for path in glob.glob(os.path.join(self.site.dir, 'output', '*')):
            os.unlink(path)
        self.site.profile('--decay-over-states')
        with open(glob.glob(os.path.join(self.site.dir, 'output', '*hybrid*.csv'))[0]) as fh:
            return {row['VM']: row for row in csv.DictReader(fh)}

    def keep(self, wanted):
        with open(self.data, 'w') as fh:
            fh.write('\n'.join(l for l in self.lines if l.split(',')[1:2] != ['app2'] or wanted(l[:10])) + '\n')
        restate(os.path.dirname(self.data))

    def run(self, *flags, program=None):
        """One seasonal run: log, rationale, and per event and month the rows of the CSV and the plan, the section and the proposal."""
        out = {'months': set()}
        folder = os.path.join(self.site.dir, 'output')
        for path in glob.glob(os.path.join(folder, '*')):
            os.unlink(path)
        flags = flags if flags and flags[0].startswith('--apply') else ('--seasonal',) + flags
        out['log'] = self.site.profile(*flags)
        out['text'] = ''
        for path in glob.glob(os.path.join(folder, '*.log')):
            with open(path) as fh:
                out['text'] += fh.read()
        for path in glob.glob(os.path.join(folder, '*')):
            event, *rest = os.path.basename(path).split('.')[2:]
            if event not in ('ad', *MODELS) or path.endswith('.log'):
                continue
            kind = rest[0] if rest[0] in ('capacity-plan', 'proposal') else 'row'
            month = rest[0] if kind == 'row' else rest[1]
            with open(path) as fh:
                out[event, month, kind] = json.load(fh) if kind == 'proposal' else {row['VM']: row for row in csv.DictReader(fh)}
            out['months'].add((event, month))
        for found in re.finditer(r'(?ms)^Seasonal Capacity Plan \(event (\w+), occurrence (\S+) .*?^  Post-event', out['text']):
            out.setdefault(('plans', found[1]), []).append(' '.join(found[0].split()))
        return out

    def history(self):
        found = {}
        for path in sorted(glob.glob(os.path.join(self.site.dir, 'history', 'SYNS001', 'nfit.hist.*.json'))):
            with open(path) as fh:
                found.update(json.load(fh))
        return found


@unittest.skipUnless(perl_ready(), 'perl with JSON and List::MoreUtils needed')
class Base(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix='seasonal-historic-')
        cls.runs = Runs(cls.tmp)
        cls.prepare()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(getattr(cls, 'tmp', ''), ignore_errors=True)

    def assert_historic(self, run, event, month, day, days, evidence=()):
        """Every output of one event and month says the same of app2, and none counts it."""
        row = run[event, month, 'row']['app2']
        self.assertEqual([row[name] for name in ('Cycle EC', 'Cycle VP', 'Target EC', 'Target VP')], ['', '', '', ''])
        self.assertEqual(row['Flags'].split('; ')[:1 + len(evidence)], ['[HISTORIC]', *evidence])
        self.assertTrue(row['Action'].startswith(f'Historic: {said(day, days)}. {NO_CHANGE}'), row['Action'])
        self.assertNotRegex(row['Action'], r'(?i)raise|reduce|increase|withheld|moved|decommission|removed')
        self.assertTrue(row['Current EC'] and row['G3-95W15 EC'] and row['Peak PhysC'])
        document = run[event, month, 'proposal']
        member = document['members']['app2']
        self.assertEqual((member['historic']['daysBeforeEnd'], member['published']['entitlement'], member['published']['VPs']), (days, '', ''))
        self.assertEqual(member['published']['action'], row['Action'])
        self.assertEqual(member['published']['alerts'][0], '[HISTORIC]')
        self.assertNotIn('eventWindow', member)
        self.assertIn('entitlement', member['profiles']['G3-95W15'])
        self.assertIn(f'Historic: {said(day, days)}.', ' '.join(run['text'].split()))
        if event == 'recent':
            self.assertNotIn('capacityPlan', member)
            return
        plan = run[event, month, 'capacity-plan']['app2']
        self.assertEqual((plan['Action'], plan['Current EC']), ('historic', row['Current EC']))
        self.assertEqual({name: plan[name] for name in plan if name.startswith(('Plan ', 'Additional ', 'Cycle ')) or name in
                          ('Platform Minimum EC', 'Pair Adjustment', 'Pool Prerequisite', 'Overlap', 'Role Limitation', 'Normal Plan Conflict')
                          and plan[name]}, {name: '' for name in ('Plan EC', 'Plan VP', 'Additional EC', 'Additional VP', 'Cycle EC', 'Cycle VP', 'Cycle Reason')})
        self.assertEqual((plan['Event EC'], plan['Event VP']), (row['G3-95W15 EC'], row['G3-95W15 VP']))
        self.assertIn(NO_CHANGE, plan['Confirmation'])
        self.assertTrue(plan['Unresolved'].startswith('not sampled at the analysis end'), plan['Unresolved'])
        saved = member['capacityPlan']
        self.assertEqual((saved['action'], saved['lastKnown']['entitlement'], saved['historic']['daysBeforeEnd']), ('historic', float(row['Current EC']), days))
        self.assertFalse({'plan', 'additional', 'installed', 'eventRequirement', 'normalPlanConflict', 'poolPrerequisite', 'step'} & set(saved))
        text = run['plans', event][-1]
        self.assertIn('Historic (1 LPAR), no longer sampled at the analysis end. No change is recommended for it on this managed system', text)
        self.assertRegex(text, rf'app2: {said(day, days)}; last known allocation 2\.00 / 4; event estimate {plan["Event EC"]} / {plan["Event VP"]}, for reference\.')
        self.assertIn('the planned entitlements of 1 shared-processor LPAR ', text)
        for listed in re.findall(r'(?:Increases|Withheld|Already sufficient|Still open|Normal recommendation below)[^:]*:(.*?)(?= [A-Z][a-z]+[^:]*:|$)', text):
            self.assertNotIn('app2', listed, text)

    def assert_present(self, run, event, month):
        row = run[event, month, 'row']['app2']
        self.assertTrue(row['Cycle EC'] and row['Target EC'], row)
        self.assertNotIn('HISTORIC', row['Flags'])
        self.assertNotIn('historic', run[event, month, 'proposal']['members']['app2'])
        if event in PLANNED:
            self.assertEqual(run[event, month, 'capacity-plan']['app2']['Action'], 'increase')


class DepartureTests(Base):
    """The rule, the outputs and the repeat."""

    @classmethod
    def prepare(cls):
        runs = cls.runs
        cls.control = runs.run('--force')
        cls.two_rows = runs.sampled(lambda day: day <= '2026-03-29')
        cls.two = runs.run('--force')
        cls.three_rows = runs.sampled(lambda day: day <= '2026-03-28')
        cls.history_before = runs.history()
        cls.three = runs.run()                     # no --force: the result stored for the present LPAR must not stand
        cls.repeat = runs.run()
        cls.history_after = runs.history()
        cls.back_rows = runs.sampled(lambda day: not '2026-03-05' <= day <= '2026-03-20')
        cls.back = runs.run()

    def test_two_days_are_not_a_departure(self):
        self.assertNotIn('HISTORIC', self.two_rows['app2']['Flags'])
        for event in MODELS:
            self.assert_present(self.two, event, MARCH)
            self.assertEqual({name: self.two[event, MARCH, 'row']['app2'][name] for name in ('Cycle EC', 'Cycle VP', 'Action')},
                             {name: self.control[event, MARCH, 'row']['app2'][name] for name in ('Cycle EC', 'Cycle VP', 'Action')})

    def test_three_days_are_one_in_every_output(self):
        self.assertIn('[HISTORIC]', self.three_rows['app2']['Flags'])                # as the standard model has it
        for event in MODELS:
            self.assert_historic(self.three, event, MARCH, '28 Mar 2026', 3)
            self.assertEqual(self.three[event, MARCH, 'proposal']['context']['presenceEnd'], '2026-03-31')

    def test_its_measurements_and_estimates_and_the_other_lpar_are_as_before(self):
        for event in MODELS:
            now, then = self.three[event, MARCH, 'row'], self.two[event, MARCH, 'row']
            self.assertEqual({name: now['app2'][name] for name in ESTIMATES}, {name: then['app2'][name] for name in ESTIMATES})
            self.assertEqual(now['app1'], then['app1'])
        for event in PLANNED:
            now, then = (run[event, MARCH, 'capacity-plan']['app1'] for run in (self.three, self.two))
            self.assertEqual({k: v for k, v in now.items() if k != 'Overlap'}, {k: v for k, v in then.items() if k != 'Overlap'})
            self.assertIn('Increases (1 LPAR, +1.00 processing units', self.three['plans', event][-1])
            self.assertIn('Increases (2 LPARs, +2.00 processing units', self.two['plans', event][-1])

    def test_the_result_stored_for_a_present_lpar_is_made_again_and_a_repeat_names_it(self):
        line = '1 LPAR historic, no change is recommended for it: app2 (last sampled on 28 Mar 2026)'
        self.assertEqual(self.three['log'].count(line), 3)
        self.assertIn('LPARs no longer sampled changed', self.three['log'])
        self.assertEqual(self.repeat['log'].count(line), 3)
        self.assertEqual(self.repeat['log'].count('unchanged since last analysis'), 3)
        self.assertEqual(self.repeat['months'], set())
        self.assertNotIn('historic, no change', self.two['log'])

    def test_measurements_and_forecasts_in_history_stay(self):
        for month in (JANUARY, FEBRUARY, MARCH):
            before, after = (h[month]['SeasonalEventSnapshots'] for h in (self.history_before, self.history_after))
            for event in PLANNED:
                self.assertEqual(before[event]['results'], after[event]['results'])
                self.assertNotIn('scores_valid', after[event])
        record = self.history_after[MARCH]['SeasonalEventSnapshots']['trend']['ModelForecasts']['predictive_peak']
        self.assertAlmostEqual(record['app2']['forecast']['G3-95W15'], record['app1']['forecast']['G3-95W15'], places=3)

    def test_an_lpar_sampled_again_before_the_end_is_present(self):
        self.assertNotIn('HISTORIC', self.back_rows['app2']['Flags'])
        for event in MODELS:
            row = self.back[event, MARCH, 'row']['app2']
            self.assertNotIn('HISTORIC', row['Flags'])
            self.assertTrue(row['Cycle EC'])
        self.assertNotIn('historic, no change', self.back['log'])


class AnchorTests(Base):
    """Earlier months, an end before the departure, limited events, evidence, and a selected forecast."""

    @classmethod
    def prepare(cls):
        runs = cls.runs
        runs.sampled(lambda day: day <= '2026-03-18')
        cls.all = runs.run('--seasonal-scope', 'all', '--force')
        cls.february = runs.run('--force', '--enddate', '2026-02-28')
        runs.events('trend', extra='vms = app1\n')
        cls.other_only = runs.run('--force')
        runs.events('trend', 'sale', extra='vms = app2\n')
        cls.gone_only = runs.run('--force')
        runs.events('trend', 'sale', extra='exclude_dates = %s\n' % ', '.join(
            f'{vm}:{day}' for vm in ('app1', 'app2') for day in DATES.split(', ')[:3]))
        cls.no_evidence = runs.run('--force')
        # Several occurrences in the month: one report, of the last.
        runs.events('sale', dates=DATES.replace('2026-03-25:2026-03-27', '2026-03-10:2026-03-11, 2026-03-24:2026-03-25'))
        cls.several = runs.run('--force')
        runs.events('trend', ad=True)
        runs.run('--force')
        cls.select(runs)
        cls.selected = runs.run('--apply-seasonality', 'ad')
        # Away in February, sampled again from March: historic in an analysis that ends in February, present in March.
        runs.events('trend')
        runs.sampled(lambda day: not '2026-02-19' <= day <= '2026-02-28')
        cls.away = runs.run('--force', '--enddate', '2026-02-28')
        cls.returned = runs.run('--force')

    @classmethod
    def select(cls, runs):
        """What nfit-forecast writes: each pair selected at 1.1 times the source model's demand."""
        path = os.path.join(runs.site.dir, 'history', 'SYNS001', 'nfit.hist.2026-03.json')
        with open(path) as fh:
            data = json.load(fh)
        events = data[MARCH]['SeasonalEventSnapshots']
        record = events['trend']['ModelForecasts']['predictive_peak']
        meta = record['_meta']
        target = {'occurrenceStart': meta['forecast_target_start'], 'occurrenceEnd': meta['forecast_target_date'], 'observed': False}
        definitions = {name: meta[name] for name in ('profile_definitions', 'exclusion_definitions')}
        events['ad'] = {'eventName': 'ad', 'AdaptiveForecast': {'candidates': {}, 'selection': {vm: {profile: {
            'chosen_model': 'holt_event', 'chosen_source': 'Zone 3', 'forecast': round(value * 1.1, 4), 'pi_lower': value, 'pi_upper': value * 1.2,
            'confidence_score': 55, 'selection_mode': 'tournament', 'observations': 6, 'rationale': 'test', 'quantity': 'profile-demand',
            'candidates_stored_in': MARCH, 'target_occurrence': target} for profile, value in record[vm]['forecast'].items()} for vm in ('app1', 'app2')},
            'selection_meta': {'semantics': 'selected-demand-1', 'quantity': 'profile-demand', 'event': 'ad', 'source_event': 'trend', 'written_to': MARCH,
                               'candidates_stored_in': MARCH, 'target_occurrence': target, 'data_ends': meta['AnalysisContext']['analysis_end'][:10],
                               'record_definitions': definitions, 'live_candidates_added': 0, 'generated_on': '2026-03-31T00:00:00', **definitions}}}
        with open(path, 'w') as fh:
            json.dump(data, fh)

    def test_the_days_are_counted_to_the_end_of_the_analysis(self):
        for event in MODELS:
            self.assert_historic(self.all, event, MARCH, '18 Mar 2026', 13)

    def test_an_earlier_month_is_analysed_as_it_stood(self):
        for event in MODELS:
            row = self.all[event, FEBRUARY, 'row']['app2']
            self.assertNotIn('HISTORIC', row['Flags'])
            self.assertTrue(row['Cycle EC'])
            self.assertEqual(row, dict(self.all[event, FEBRUARY, 'row']['app1'], VM='app2'))
        self.assertEqual(self.all['trend', FEBRUARY, 'capacity-plan']['app2']['Action'], 'increase')
        self.assertEqual(self.all['trend', FEBRUARY, 'proposal']['context']['presenceEnd'], '2026-02-27')

    def test_an_analysis_that_ends_before_the_departure(self):
        for event in MODELS:
            self.assertNotIn('HISTORIC', self.february[event, FEBRUARY, 'row']['app2']['Flags'])
        self.assertEqual(self.february['trend', FEBRUARY, 'capacity-plan']['app2']['Action'], 'increase')
        self.assertNotIn('historic, no change', self.february['log'])

    def test_an_event_limited_to_the_other_lpar(self):
        self.assertEqual(list(self.other_only['trend', MARCH, 'row']), ['app1'])
        self.assertNotIn('historic, no change', self.other_only['log'])
        text = self.other_only['plans', 'trend'][-1]
        self.assertIn('Not counted: 1 LPAR no longer sampled at the analysis end (app2, last on 18 Mar 2026)', text)
        self.assertNotIn('Historic (', text)

    def test_an_event_limited_to_the_lpar_that_is_gone(self):
        for event in PLANNED:
            row = self.gone_only[event, MARCH, 'capacity-plan']['app2']
            self.assertEqual((row['Action'], row['Plan EC'], row['Additional EC']), ('historic', '', ''))
            self.assertIn('Increases: none.', self.gone_only['plans', event][-1])
            self.assertNotIn('Already sufficient', self.gone_only['plans', event][-1])

    def test_without_event_evidence_it_is_historic_and_not_withheld(self):
        for event in PLANNED:
            self.assert_historic(self.no_evidence, event, MARCH, '18 Mar 2026', 13, evidence=('[EVENT_NO_EVIDENCE]',))
            run = self.no_evidence
            self.assertIn('is not supported: the event has too few usable measurements', run[event, MARCH, 'row']['app2']['Action'])
            self.assertIn('no event evidence', run[event, MARCH, 'capacity-plan']['app2']['Unresolved'])
            self.assertEqual(run[event, MARCH, 'capacity-plan']['app1']['Action'], 'withheld')
            self.assertIn('Withheld (1 LPAR)', run['plans', event][-1])
            self.assertIn('eventNoEvidence', run[event, MARCH, 'proposal']['members']['app2'])
        self.assertNotRegex(self.no_evidence['text'], r'recommendation of 2 LPARs is withheld')

    def test_several_occurrences_in_the_month(self):
        self.assertIn('aggregating 2 sale event occurrence(s)', self.several['log'])
        self.assert_historic(self.several, 'sale', MARCH, '18 Mar 2026', 13)

    def test_a_selected_forecast(self):
        self.assertIn('the selection', self.selected['log'])
        row = self.selected['ad', MARCH, 'row']
        self.assertAlmostEqual(float(row['app1']['Target EC']), 1.1 * float(self.all['trend', MARCH, 'row']['app1']['Target EC']), delta=0.06)
        self.assert_historic(self.selected, 'ad', MARCH, '18 Mar 2026', 13)

    def test_an_lpar_that_returned_after_the_end(self):
        self.assertEqual(self.away['trend', FEBRUARY, 'capacity-plan']['app2']['Action'], 'historic')
        self.assertIn(said('18 Feb 2026', 10), self.away['trend', FEBRUARY, 'row']['app2']['Action'])
        self.assertNotIn('HISTORIC', self.returned['trend', MARCH, 'row']['app2']['Flags'])


@unittest.skipUnless(subprocess.run(['git', '-C', ROOT, 'cat-file', '-e', f'{BEFORE}:nfit-profile'], capture_output=True).returncode == 0,
                     'needs the repository history')
class StoredResultTests(Base):
    """What a build that did not mark such an LPAR left behind."""

    @classmethod
    def prepare(cls):
        runs = cls.runs
        runs.sampled(lambda day: day <= '2026-03-18')
        program = os.path.join(runs.site.dir, 'nfit-profile')
        shutil.move(program, program + '.now')
        with open(program, 'wb') as fh:
            fh.write(subprocess.run(['git', '-C', ROOT, 'show', f'{BEFORE}:nfit-profile'], capture_output=True, check=True).stdout)
        os.chmod(program, 0o755)
        runs.events('trend', 'sale')
        cls.earlier = runs.run('--force')
        shutil.move(program + '.now', program)
        # One event alone first: the other's stored plan is the earlier build's.
        cls.one = runs.run('--apply-seasonality', 'sale')
        cls.both = runs.run()
        # Staged again over the same days, and no pass has read it yet.
        runs.events('sale')
        runs.keep(lambda day: day <= '2026-03-20')
        cls.restaged = runs.run()
        cls.settled = runs.run()

    def test_the_stored_recommendation_does_not_stand(self):
        for event in PLANNED:
            self.assertEqual(self.earlier[event, MARCH, 'capacity-plan']['app2']['Action'], 'increase')
        self.assert_historic(self.one, 'sale', MARCH, '18 Mar 2026', 13)
        self.assert_historic(self.both, 'trend', MARCH, '18 Mar 2026', 13)
        self.assertNotIn(('sale', MARCH), self.both['months'])                         # made again once

    def test_its_saved_plan_is_not_read(self):
        overlap = self.one['sale', MARCH, 'capacity-plan']['app1']['Overlap']
        self.assertIn('trend', overlap)
        self.assertIn('not used', overlap)
        self.assertIn('its saved plan on the same data', self.both['trend', MARCH, 'capacity-plan']['app1']['Overlap'])

    def test_data_staged_again_is_not_taken_as_unchanged(self):
        self.assertIn('Historic: ' + said('20 Mar 2026', 11), self.restaged['sale', MARCH, 'row']['app2']['Action'])
        for run in (self.restaged, self.settled):
            self.assertEqual(run['log'].count('app2 (last sampled on 20 Mar 2026)'), 1)
        self.assertIn('unchanged since last analysis', self.settled['log'])            # its own pass read them: not made again


del Base                                    # shared code, not a suite of its own


if __name__ == '__main__':
    unittest.main()
