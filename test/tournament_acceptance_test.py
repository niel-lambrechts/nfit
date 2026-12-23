#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/tournament_acceptance_test.py
# PURPOSE  : dev/tournament-acceptance runs the sizing tournament of one event
#            on a disposable copy of a kept work tree and reports in counts.
#            1. Its parts: the five participation groups, the census of the
#               censored path from a run's log (before and after the forecast
#               contract) and the forecast target of each pair, the candidate-source
#               setting written into the copy's seasonality file, and the check
#               that a selection carries the chosen candidate's own forecast and
#               interval.
#            2. End to end on a small kept tree (where nfit-forecast's modules
#               are installed): the kept tree is left as found, the working copy
#               is removed, the ledger rebuilt from nothing is identical byte for
#               byte, participation is set against the ledger of the previous
#               semantics version with the cause of each lost contribution, and
#               no LPAR or system is named.
# USAGE    : python3 test/tournament_acceptance_test.py
#            NFIT_TEST_TIMEOUT=<seconds> sets the time each end-to-end run may
#            take (default 600; a run can take several minutes).
# ==============================================================================
import csv
import importlib.machinery
import json
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, '..'))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
TOOL = os.path.join(REPO, 'dev', 'tournament-acceptance')
# The time an end-to-end run of the tool may take, in seconds (NFIT_TEST_TIMEOUT; 23 December 2026: 170 was too short).
RUN_TIMEOUT = int(os.environ.get('NFIT_TEST_TIMEOUT', '600'))
import member_exposure_test as M
import tournament_test as TT


def tool():
    loader = importlib.machinery.SourceFileLoader('tournament_acceptance', TOOL)
    spec = importlib.util.spec_from_loader('tournament_acceptance', loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


A = tool()


class PartsTests(unittest.TestCase):

    def test_each_reason_falls_in_one_of_five_groups(self):
        group = lambda status, reason: A.group_of({'status': status, 'reason': reason})
        self.assertEqual(group('participates', 'states profile-demand; frozen ...'), 'eligible now')
        for reason in ('no semantics marker (written before the correction)', 'semantics version 1 (model-demand)',
                       'output quantity not stated (written before outputs were stated)',
                       'target not established: the record does not state which occurrence its projection is for',
                       "profile definitions not stated by the record or by the source event's record"):
            self.assertEqual(group('withheld', reason), 'awaiting regeneration', reason)
        for reason in ('output is another quantity (weekly-raw-peak: 64)',
                       'names an occurrence its own data already covers (ends 2026-09-30; data ends 2026-09-30): not a forecast of a later occurrence'):
            self.assertEqual(group('withheld', reason), 'another quantity or no later target', reason)
        for reason in ('its target (occurrence ending 2026-11-30; x) is not the occurrence in question (ends 2026-10-31)',
                       'not frozen before its target (data ends 2026-10-01, target occurrence starts 2026-10-01)',
                       'no later occurrence of the event with results in history', "exclusions differ from those of the source event 'ev'",
                       'target results are not verified observations (no generatedOn)',
                       A.NO_STORED_OCCURRENCE):
            self.assertEqual(group('withheld', reason), 'target or provenance missing or ambiguous', reason)
        # The occurrence named lies after the latest one observed: its result is not yet due, nothing is missing.
        self.assertEqual(A.group_of({'status': 'withheld', 'reason': A.NO_STORED_OCCURRENCE}, awaiting=True), 'awaiting observed occurrence')
        self.assertEqual(A.group_of({'status': 'withheld', 'reason': 'output is another quantity (weekly-raw-peak: 1)'}, awaiting=True),
                         'another quantity or no later target')

    def test_the_censored_path_is_counted_from_a_runs_log(self):
        # Before the forecast contract: a fit lifted by a breakout factor, a fallback figure, a failed fit's
        # extrapolation, an abort. After it: a fit with its interval and ceilings, two withheld fits (one with the
        # engine's estimate kept as a diagnostic). Pairs outside the censored path are not counted in it.
        old = '\n'.join([
            '[vm1][P] EXPERT OVERRIDE: High clipping confidence detected. Engaging ...',
            '[vm1][P] TOBIT DIAGNOSTIC: prediction=2.1000 sigma=0.1 capacity_limit=2.0000 soft_cap=5.0 raw_pi=[1.9, 2.3] rails=none',
            '[vm1][P] BREAKOUT ADJUSTMENT: Applied 1.150x (saturation=40.0%, source=daily, capacity=2.0000)',
            '[vm1][P] MANUAL TOBIT FORECAST: 2.4150 cores (interval: [2.1, 2.6])',
            '[vm2][P] EXPERT OVERRIDE: High clipping confidence detected.',
            '[vm2][P] TOBIT FALLBACK: 1 uncensored observation(s) in cleaned series ...',
            '[vm2][P] MANUAL TOBIT FORECAST: 3.0000 cores (interval: [2.4, 3.6])',
            '[vm3][P] EXPERT OVERRIDE: High clipping confidence detected.',
            '[vm3][P] WARNING: Manual Tobit model fitting failed: singular. Falling back to simple extrapolation.',
            '[vm3][P] MANUAL TOBIT FORECAST: 2.2000 cores (interval: [1.8, 2.6])',
            '[vm4][P] EXPERT OVERRIDE: High clipping confidence detected.',
            "[vm4][P] WARNING: Cannot run Censored Model without valid 'capacityLimit'. Aborting.",
            '[vm5][P] MULTIPLIER FORECAST: baseline=1.0 x multiplier=1.2 = 1.2 cores'])
        got = A.censored_census(old)
        self.assertEqual({k: got[k] for k in ('entered', 'fit', 'heuristic', 'withheld', 'aborted', 'breakout')},
                         {'entered': 4, 'fit': 1, 'heuristic': 2, 'withheld': 0, 'aborted': 1, 'breakout': 1})
        self.assertEqual(got['intervals'], {'not stated (before the forecast contract)': 1})
        new = '\n'.join([
            '[vm1][P] EXPERT OVERRIDE: High clipping confidence detected.',
            '[vm1][P] TOBIT DIAGNOSTIC: prediction=2.1000 sigma=0.1000 n=5 censored=2 below_limit=3 limits=per occurrence '
            'interval_s=60 (recorded) ceilings=record:3|timeline:2 raw_pi=[1.9, 2.3] rails=none',
            '[vm1][P] MANUAL TOBIT FORECAST: 2.1000 cores (interval: [1.9, 2.3])',
            '[vm2][P] EXPERT OVERRIDE: High clipping confidence detected.',
            "[vm2][P] CENSORED FIT WITHHELD: 1 occurrence(s) below their own limit (at least 2 needed). Occurrences usable=3, "
            "withheld=none, removed by cleaning=0, ceilings=record:3. Using the ordinary forecast; hidden-demand estimate 4.7000 kept "
            "as a diagnostic, not a fit.",
            '[vm3][P] EXPERT OVERRIDE: High clipping confidence detected.',
            "[vm3][P] CENSORED FIT WITHHELD: sampling intervals differ across the occurrences. Occurrences usable=4, withheld=none, "
            "removed by cleaning=1, ceilings=timeline:4. Using the ordinary forecast."])
        got = A.censored_census(new)
        self.assertEqual({k: got[k] for k in ('entered', 'fit', 'heuristic', 'withheld', 'estimate kept', 'breakout')},
                         {'entered': 3, 'fit': 1, 'heuristic': 0, 'withheld': 2, 'estimate kept': 1, 'breakout': 0})
        self.assertEqual(got['reasons'], {'1 occurrence(s) below their own limit (at least 2 needed)': 1,
                                          'sampling intervals differ across the occurrences': 1})
        self.assertEqual((got['intervals'], got['limits']), ({'60 s (recorded)': 1}, {'per occurrence': 1}))
        self.assertEqual((got['fit ceilings'], got['withheld ceilings']), ({'record': 3, 'timeline': 2}, {'record': 3, 'timeline': 4}))
        self.assertEqual((got['usable'], got['not usable']), ({'3 or more': 2}, {'removed by cleaning': 1}))
        # None usable: why each occurrence was left out, summed over the pairs.
        none = A.censored_census('\n'.join([
            '[vm7][P] EXPERT OVERRIDE: High clipping confidence detected.',
            "[vm7][P] CENSORED FIT WITHHELD: 0 usable occurrence(s) (at least 3 needed). Occurrences usable=0, "
            "withheld={'no configuration timeline for the LPAR': 2, 'sampling interval unknown': 1}, removed by cleaning=0, "
            "ceilings=none. Using the ordinary forecast.",
            '[vm8][P] EXPERT OVERRIDE: High clipping confidence detected.',
            "[vm8][P] CENSORED FIT WITHHELD: 0 usable occurrence(s) (at least 3 needed). Occurrences usable=0, "
            "withheld={'no configuration timeline for the LPAR': 3}, removed by cleaning=1, ceilings=none. Using the ordinary forecast."]))
        self.assertEqual(none['usable'], {'0': 2})
        self.assertEqual(none['not usable'], {'no configuration timeline for the LPAR': 5, 'sampling interval unknown': 1, 'removed by cleaning': 1})
        report = '\n'.join(A.census_report([('current', none, 2, {})]))
        self.assertIn('occurrences of withheld fits not usable, by reason:', report)
        self.assertRegex(report, r'5 x no configuration timeline for the LPAR')
        # The forecast target of each pair: dated by the baseline's horizon before the contract; by fit after it.
        before = {'2026-10': {'SeasonalEventSnapshots': {'ev': {'forecast': {'ensemble_forecast': {
            'vm1': {'P': {'forecast': 2.0, 'forecast_horizon_days': 90}}}}}}}}
        self.assertEqual(A.forecast_targets(before, 'ev'), (1, {"dated by the baseline's 90-day horizon (before the forecast contract)": 1}))
        after = {'2026-09': {'SeasonalEventSnapshots': {'ev': {'forecast': {'ensemble_forecast': {'vm1': {'P': {'forecast': 9}}}}}}},
                 '2026-10': {'SeasonalEventSnapshots': {'ev': {'forecast': {'ensemble_forecast': {
                     'vm1': {'P': {'forecast_fit': 'censored fit over the occurrences', 'forecast_target_date': '2026-11-30'}},
                     'vm2': {'P': {'forecast_fit': 'ensemble over the weekly background series (x)', 'forecast_target_date': None,
                                   'forecast_target_withheld': 'forecasts the next week of the background series, not an event occurrence'}}}}}}}}
        pairs, kinds = A.forecast_targets(after, 'ev')
        self.assertEqual(pairs, 2)
        self.assertEqual(kinds, {'censored fit over the occurrences: dated (target occurrence ending 2026-11)': 1,
                                 'ensemble over the weekly background series (x): date withheld (forecasts the next week of the '
                                 'background series, not an event occurrence)': 1})
        text = '\n'.join(A.census_report([('previous', A.censored_census(old), 5, {}), ('current', got, 5, kinds)]))
        self.assertRegex(text, r'entering the censored path \(clipping confidence at the threshold\)\s+4\s+3\n')
        self.assertRegex(text, r'ordinary forecasts in all\s+2\s+4\n')
        for name in ('vm1', 'vm2', 'vm3'):
            self.assertNotIn(name, text)

    def test_clipping_classes_and_forecast_movement(self):
        # D-049: observations by clipping classification, from the fit's and the withheld line; observations counted
        # apart; the pairs fitted; and how far their forecasts moved against an earlier run.
        log = '\n'.join([
            '[vm1][P] EXPERT OVERRIDE: High clipping confidence detected.',
            '[vm1][P] TOBIT DIAGNOSTIC: prediction=3.9000 sigma=0.2000 n=5 censored=2 below_limit=3 limits=constant 4.0000 '
            'interval_s=60 (recorded) ceilings=record:5 classes=censored at the ceiling:1|censored at the observed maximum (inferred):1|'
            'observed:3 notes=observed although it stayed at the ceiling (unflagged):1 pools=censored at the observed maximum (inferred) / '
            'pool open:1|observed / pool not stated:3 raw_pi=[3.5, 4.4] rails=none',
            '[vm1][P] MANUAL TOBIT FORECAST: 3.9000 cores (interval: [3.5, 4.4])',
            '[vm2][P] EXPERT OVERRIDE: High clipping confidence detected.',
            "[vm2][P] CENSORED FIT WITHHELD: 2 usable occurrence(s) (at least 3 needed). Occurrences usable=2, "
            "withheld={'clipping flag set but no sustained stay at the ceiling': 1}, removed by cleaning=0, ceilings=record:2, "
            "classes=observed:2, notes=no clipping flag recorded:1, pools=withheld / pool contested:1. Using the ordinary forecast."])
        got = A.censored_census(log)
        self.assertEqual(got['fit classes'], {'censored at the ceiling': 1, 'censored at the observed maximum (inferred)': 1, 'observed': 3})
        self.assertEqual(got['withheld classes'], {'observed': 2})
        self.assertEqual(got['fit pools'], {'censored at the observed maximum (inferred) / pool open': 1, 'observed / pool not stated': 3})
        self.assertEqual(got['withheld pools'], {'withheld / pool contested': 1})
        self.assertEqual(A.censored_census(log.replace(' pools=censored at the observed maximum (inferred) / pool open:1|observed / pool not stated:3', ''))['notes'],
                         got['notes'], 'a log written before the pool states: the notes read as before')
        self.assertEqual(got['withheld ceilings'], {'record': 2})
        self.assertEqual(got['notes'], {'observed although it stayed at the ceiling (unflagged)': 1, 'no clipping flag recorded': 1})
        self.assertEqual(got['not usable'], {'clipping flag set but no sustained stay at the ceiling': 1})
        self.assertEqual(got['fitted pairs'], {('vm1', 'P')})
        text = '\n'.join(A.census_report([('current', got, 2, {}, {})]))
        self.assertIn('observations of the fits, by clipping classification:', text)
        self.assertRegex(text, r'1 x censored at the observed maximum \(inferred\)')
        self.assertIn('observations of the fits, by classification and pool state at the ceiling:', text)
        months = {'2026-10': {'SeasonalEventSnapshots': {'ev': {'forecast': {'ensemble_forecast': {
            'vm1': {'P': {'forecast': 3.9}}, 'vm2': {'P': {'forecast': 2.0}}}}}}}}
        values = A.forecast_values(months, 'ev')
        self.assertEqual(values, {('vm1', 'P'): 3.9, ('vm2', 'P'): 2.0})
        moved = A.movement({('vm1', 'P'): 3.0, ('vm2', 'P'): 2.0}, values, got['fitted pairs'])
        self.assertEqual(moved[0], 1)
        self.assertAlmostEqual(moved[1], 1.3)
        self.assertEqual(moved[6], 1.0)
        self.assertIn('1 pairs; forecast now / then: median 1.300', A.movement_line('x', moved))
        self.assertIn('no pair to compare', A.movement_line('x', A.movement({}, values, got['fitted pairs'])))

    def test_candidate_sources_are_written_into_the_event_of_the_copy_only(self):
        folder = tempfile.mkdtemp(prefix='acc-')
        self.addCleanup(lambda: shutil.rmtree(folder, ignore_errors=True))
        path = Path(folder) / 'nfit.seasonality.cfg'
        path.write_text('[a]\nmodel = predictive_peak\n\n[ad]\nmodel = adaptive_peak\ncandidate_sources = old\nsource_event = a\n\n[b]\nmodel = x\n')
        A.set_candidate_sources(path, 'ad', ['b', 'c'])
        self.assertEqual(path.read_text(), '[a]\nmodel = predictive_peak\n\n[ad]\ncandidate_sources = b, c\nmodel = adaptive_peak\nsource_event = a\n\n[b]\nmodel = x\n')

    def test_a_selection_is_checked_against_the_chosen_candidates_own_figures(self):
        folder = tempfile.mkdtemp(prefix='acc-')
        self.addCleanup(lambda: shutil.rmtree(folder, ignore_errors=True))
        pool = {'pool': {
            'v1': {'P': {'predictive_peak': 2.0, 'event_multiplier': {'forecast': 2.4, 'pi_lower': 2.0, 'pi_upper': 2.8}}},
            'v2': {'P': {'predictive_peak': 3.0, 'arima': {'forecast': 5.0, 'pi_lower': 4.0, 'pi_upper': 6.0}}}}}
        columns = ['VM', 'P_Model', 'P_Mode', 'P_Forecast', 'P_PI_Lower', 'P_PI_Upper', 'P_MultiplierForecast', 'P_Multiplier_PI_Lower', 'P_Multiplier_PI_Upper']
        rows = [
            ['v1', 'event_multiplier', 'tournament', '2.4', '2.0', '2.8', '', '', ''],          # own forecast and own interval
            ['v1', 'predictive_peak', 'tournament', '2.0', '', '', '', '', ''],                # no interval of its own, none reported
            ['v1', 'predictive_peak', 'tournament', '2.0', '1.0', '9.0', '', '', ''],          # another forecast's interval kept
            ['v2', 'arima', 'tournament', '5.5', '4.0', '6.0', '', '', ''],                    # not its own forecast
            ['v2', 'arima', 'tournament', '5.0', '4.0', '7.0', '', '', ''],                    # not its own interval
            ['v2', 'event_multiplier', 'tournament', '4.2', '3.9', '4.5', '4.2', '3.9', '4.5'],   # this run's own multiplier forecast
            ['v2', 'holt', 'tournament', '1.0', '', '', '', '', ''],                           # chosen from outside the pool
            ['v2', 'ensemble_median', 'bootstrap', '4.0', '', '', '', '', ''],                 # the median of 3.0 and 5.0
            ['v2', 'ensemble_median', 'bootstrap', '4.2', '', '', '4.2', '', ''],              # the median with this run's multiplier
            ['v2', 'ensemble_median', 'bootstrap', '4.0', '3.0', '5.0', '', '', ''],           # a borrowed interval
            ['v2', 'ensemble_median', 'bootstrap', '9.0', '', '', '', '', ''],                 # not the median
            ['v1', 'event_multiplier', 'unopposed', '2.4', '2.0', '2.8', '', '', ''],          # a single qualified model: its own figures
            ['v3', '', 'no eligible forecast', '', '', '', '', '', ''],                        # no candidate: nothing reported
            ['v3', '', 'no eligible forecast', '7.0', '6.0', '8.0', '', '', ''],               # ... and never another forecast in its place
        ]
        path = os.path.join(folder, 'selection.csv')
        with open(path, 'w', newline='') as fh:
            writer = csv.writer(fh)
            writer.writerow(columns)
            writer.writerows(rows)
        tally, chosen, modes = A.check_selection(path, pool)
        self.assertEqual(tally, {
            'tournament: own forecast and own interval': 2,
            'tournament: own forecast; the candidate has no interval and none is reported': 1,
            'tournament: an interval is reported although the chosen candidate has none': 1,
            "tournament: forecast differs from the chosen candidate's own": 1,
            "tournament: interval differs from the chosen candidate's own": 1,
            'tournament: the chosen model is not in the pool': 1,
            'bootstrap: the median of the pool, no interval reported': 2,
            'bootstrap: an interval is reported although a median has none of its own': 1,
            'bootstrap: forecast is not the median of the pool': 1,
            'unopposed: own forecast and own interval': 1,
            'no eligible forecast: nothing reported': 1,
            'no eligible forecast: a forecast or an interval is reported all the same': 1})
        self.assertEqual(modes, {'tournament': 7, 'bootstrap': 4, 'unopposed': 1, 'no eligible forecast': 2})
        self.assertEqual(chosen[('ensemble_median', 'bootstrap')], 4)


class SizingReportTests(unittest.TestCase):

    def test_the_sizing_is_compared_lpar_by_lpar_on_the_planning_profile(self):
        def member(planning, ent, ds, role=None):
            out = {'planningProfile': planning, 'profiles': {planning: {'entitlement': ent, 'currentCycle': {'entitlement': ent}, 'demandSource': ds}}}
            if role:
                out['role'] = {'entitlement': role}
            return out
        sel = lambda mode, demand, source: {'source': 'selection', 'mode': mode, 'demand': demand, 'sourceModelDemand': source}
        adaptive = {'context': {'selection': {'status': 'used', 'storedIn': '2026-09', 'candidatesStoredIn': '2026-09',
                                              'target': {'occurrenceStart': '2026-10-28', 'occurrenceEnd': '2026-10-31'},
                                              'withheld': {'no eligible forecast': 1}, 'modes': {'tournament': 9, 'bootstrap': 3}},
                                'notAssessed': ['PowerHA role sizing (standard runs only)', 'frame capacity']},
                    'members': {'a': member('G', 2.5, sel('tournament', 2.5, 2.0)), 'b': member('G', 1.0, sel('bootstrap', 0.8, 1.0)),
                                'c': member('P', 3.0, {'source': 'source model', 'demand': 3.0, 'reason': 'no eligible forecast'}, role=3.2)}}
        predictive = {'members': {'a': member('G', 2.0, {}), 'b': member('G', 1.0, {}), 'c': member('G', 3.0, {}, role=3.2)}}
        text = '\n'.join(A.sizing_report(adaptive, predictive))
        self.assertIn('selection used: stored in 2026-09, candidates of 2026-09, for the occurrence 2026-10-28 to 2026-10-31', text)
        self.assertIn('proposal profiles by demand source: 1 tournament, 1 bootstrap median, 1 source model', text)
        self.assertRegex(text, r'tournament\s+1\s+2\.00\s+2\.50\s+1\.250\s+2\.50\s+2\.00\s+1\s+0')
        self.assertRegex(text, r'bootstrap median\s+1\s+1\.00\s+0\.80\s+0\.800\s+1\.00\s+1\.00\s+0\s+0')
        self.assertRegex(text, r'source model\s+1\s+3\.00\s+3\.00\s+1\.000\s+3\.20\s+3\.20\s+0\s+0')    # a VIOS role publishes its own figure
        self.assertIn('LPARs on another planning profile than in the source event run: 1', text)
        self.assertIn('VIOS roles: 1 in this run, 1 in the source event run', text)
        self.assertIn('sized pairs from the selection: 3 bootstrap median, 9 tournament', text)
        # With two or more LPARs in a group: the spread of selected against source demand, and how many are equal.
        two = dict(adaptive, members=dict(adaptive['members'], d=member('G', 2.2, sel('tournament', 2.0, 2.0))))
        self.assertIn('tournament         selected / source model: quartiles 1.062, 1.125, 1.188; equal within 0.05%: 1 of 2',
                      '\n'.join(A.sizing_report(two, predictive)))
        self.assertIn('1  sized pairs from the source model: no eligible forecast', text)
        withheld = dict(adaptive, context={'selection': {'status': 'withheld', 'reason': 'its target occurrence is already observed'}})
        self.assertIn('selection NOT used: its target occurrence is already observed', '\n'.join(A.sizing_report(withheld, None)))
        self.assertEqual(A.sizing_report(None, predictive), ['  the adaptive run wrote no proposal'])


class CapacityPlanReportTests(unittest.TestCase):

    def test_the_plan_is_summarised_and_its_rules_checked(self):
        def cp(action, ient, ivp, pent, pvp, **extra):
            return {'capacityPlan': dict({'action': action, 'unresolved': [], 'installed': {'entitlement': ient, 'VPs': ivp},
                                          'plan': {'entitlement': pent, 'VPs': pvp},
                                          'additional': {'entitlement': round(pent - ient, 2), 'VPs': pvp - ivp, 'workloadEntitlement': round(pent - ient, 2),
                                                         'workloadVPs': pvp - ivp, 'platformMinimumEntitlement': 0, 'widthVPs': 0},
                                          'combinedEvents': [], 'overlaps': []}, **extra)}
        context = {'capacityPlan': {'produced': True, 'occurrence': {'start': '2026-11-24', 'end': '2026-11-30'}, 'requiredBy': '2026-11-24 00:00',
                                    'timeBasis': 'UTC', 'alternatives': ['month-end-predictive'],
                                    'overlaps': [{'event': 'bf', 'overlapStart': '2026-11-24', 'overlapEnd': '2026-11-27'}],
                                    'pools': [{'pool': 7, 'verdict': 'raise', 'planned': 7.4, 'reliedOn': 0, 'maximum': 7, 'requiredMaximum': 8}],
                                    'normalPlan': {'model': 'hybrid-state-decay', 'status': 'matching'}}}
        members = {'a': cp('increase', 2.0, 4, 2.6, 4, unresolved=['overlapping event', 'confirm before the event'], overlaps=[{'event': 'bf', 'combined': False}],
                           confirmBeforeEvent='the run queue is implausibly high (XRQ); find its cause',
                           step={'entitlement': 2.4, 'VPs': 4, 'limit': "limited by pool 7's maximum (7); it adds VPs only to carry the entitlement"}),
                   'b': cp('retain', 1.5, 3, 1.5, 3, normalPlanConflict={'entitlement': 1.2}),
                   'c': dict(cp('increase', 1.6, 2, 1.6, 3, overlaps=[{'event': 'bf', 'combined': False}]),           # its overlap left out
                             planningProfile='G', profiles={'G': {'currentCycle': {'VPs': 2, 'reviewVPs': 3}}})}
        members['c']['capacityPlan']['eventRequirement'] = {'entitlement': 1.5}
        text = '\n'.join(A.capacity_plan_report({'context': context, 'members': members}))
        self.assertIn('event days 2026-11-24 to 2026-11-30; capacity needed by 2026-11-24 00:00 (time zone: UTC)', text)
        self.assertIn('LPARs: 3 (2 to increase, 1 already sufficient)', text)
        self.assertIn('to add: +0.60 processing units (of which +0.00 only to reach the PowerVM minimum per VP), +1 VPs (of which +0 only to carry the entitlement)', text)
        self.assertIn('checks: planned below installed 0; entitlement and VPs PowerVM cannot configure together 0; increases missing a dependency in their row 1', text)
        self.assertIn("this cycle's recommendation (Cycle EC / Cycle VP) below the event figure: 1 LPAR (it adds VPs only to carry the entitlement: 1; limited by pool 7's maximum: 1)", text)
        self.assertIn('increases resting on run-queue readings flagged as doubtful (confirm before the event): 1 LPAR, +0.60 processing units, +0 VPs', text)
        self.assertIn('totals: installed 5.10 processing units / 9 VPs; event requirement 1.50 processing units; planned 5.70 / 10 VPs (installed kept where it is higher)', text)
        self.assertIn('pool 7: raise the maximum from 7 to at least 8 (planned entitlements 7.40)', text)
        self.assertIn('overlapping events: bf 2026-11-24 to 2026-11-27; LPARs whose forecast included one: 0', text)
        self.assertIn('normal recommendation (hybrid-state-decay run): saved on the same data; 1 LPAR below the event requirement', text)
        self.assertEqual(A.capacity_plan_report({'context': {'capacityPlan': {'produced': False, 'reason': 'x'}}}), ['  not produced: x'])
        self.assertEqual(A.capacity_plan_report(None), ['  the adaptive run wrote no capacity plan'])


class WorkedCaseTests(unittest.TestCase):
    """Release gate 7: one LPAR's planning profile from the forecast's target to the published figures."""

    def _fixture(self, tmp):
        pool = {'quantity': 'peak demand of the occurrence', 'forecastMonth': '2026-10', 'dataEnds': '2026-10-31', 'targetBasis': 'event definition',
                'target': {'occurrenceStart': '2026-11-24', 'occurrenceEnd': '2026-11-30', 'observed': False},
                'models': {'m_a': {'status': 'participates', 'sourceEvent': 'me', 'origin': '2026-10-31'},
                           'm_b': {'status': 'participates', 'sourceEvent': 'me', 'origin': '2026-10-31'},
                           'm_c': {'status': 'withheld', 'reason': 'made on other profile definitions'}},
                'pool': {'lp2': {'P': {'m_a': {'forecast': 3.0, 'pi_lower': 2.5, 'pi_upper': 3.5, 'data_end': '2026-10-30',
                                               'target_start': '2026-11-24', 'target_date': '2026-11-30'},
                                       'm_b': {'forecast': 4.0, 'pi_lower': 3.0, 'pi_upper': 5.0, 'data_end': '2026-10-31',
                                               'target_start': '2026-11-24', 'target_date': '2026-11-30'}}},
                         'lp1': {'P': {'m_a': 1.0}}}}
        csv_path = os.path.join(tmp, 'sel.csv')
        with open(csv_path, 'w', newline='') as fh:
            w = csv.writer(fh)
            w.writerow(['VM', 'P_Model', 'P_Mode', 'P_Forecast', 'P_MultiplierForecast'])
            w.writerow(['lp2', 'ensemble_median', 'bootstrap', '4.0', '5.0'])

        def member(pool_id, additional, source='selection'):
            return {'planningProfile': 'P', 'poolId': pool_id,
                    'capacityPlan': {'action': 'increase', 'additional': {'entitlement': additional}},
                    'profiles': {'P': {'entitlement': 2.4, 'recommendedVPs': 4, 'currentCycle': {'entitlement': 2.4, 'VPs': 4},
                                       'demandSource': {'source': source, 'mode': 'bootstrap', 'demand': 4.0, 'sourceModelDemand': 3.6},
                                       'tierFloor': {'own': 2.0, 'demand': 4.0, 'floor': 2.5, 'budget': 0.4, 'gate': 'applied', 'withheld': False},
                                       'cutProtection': {'status': 'noCompetition', 'target': 2.4, 'cut': False}}}}
        adaptive = {'context': {'selection': {'status': 'used', 'storedIn': '2026-11', 'candidatesStoredIn': '2026-10'},
                                'capacityPlan': {'pools': [{'pool': 5, 'verdict': 'fits', 'planned': 6.1, 'maximum': 8}]}},
                    'members': {'lp1': member(5, 0.5), 'lp2': member(5, 0.4), 'lp3': member(0, 0.9, source='source model')}}
        return pool, csv_path, adaptive

    def test_the_case_is_chosen_and_its_arithmetic_stated(self):
        with tempfile.TemporaryDirectory() as tmp:
            pool, csv_path, adaptive = self._fixture(tmp)
            # lp1 has one candidate only and lp3 was not sized from the selection: lp2 is the case.
            self.assertEqual(A._pick_worked_case(pool, adaptive), ('lp2', 'P'))
            self.assertEqual(A._pick_worked_case(pool, adaptive, 'lp3'), ('lp3', 'P'))
            plan = 'Seasonal Capacity Plan (event x, occurrence y)\n  Frame first: the planned entitlements (145.42)\n    exceed the shared processors by 25.42.\n  Pool changes'
            text = A.worked_case_text(pool, csv_path, adaptive, plan, 'lp2', 'P')
        self.assertIn('occurrence ahead  : 2026-11-24 to 2026-11-30 (event definition)', text)
        self.assertIn('forecast   3.0000  interval [2.5000, 3.5000]', text)
        self.assertIn('data ends 2026-10-30 (before 2026-11-24); names 2026-11-24 to 2026-11-30', text)
        self.assertIn('m_c: made on other profile definitions', text)
        self.assertIn("the pool's forecasts, ordered: 3.0000, 4.0000; median 3.5000", text)
        self.assertIn("with this run's own multiplier forecast (5.0000): median 4.0000", text)
        # Reachable implied by the floor: (4.0 - 2.5 x 0.6) / 0.4 = 6.25.
        self.assertIn('(4.0 - 2.5 x (1 - 0.4)) / 0.4 = 6.2500', text)
        self.assertIn('pool 5: {', text)
        self.assertIn('Frame first: the planned entitlements (145.42) exceed the shared processors by 25.42.', text)
        self.assertNotIn('Pool changes', text)
        del adaptive['members']['lp2']['profiles']['P']['tierFloor']
        self.assertIn('no record: the floor did not exceed', A.worked_case_text(pool, None, adaptive, '', 'lp2', 'P'))


class BootstrapCompareTests(unittest.TestCase):
    """Worked case finding F1: bootstrap methods compared on stored history, with the occurrence as the unit."""

    @staticmethod
    def fake(months_def):
        """candidates_of over a fixed table: month -> (occurrence, {(vm, profile): ({model: forecast}, actual, increment)})."""
        def candidates_of(months, month, event, source, sources):
            occ, pairs = months_def[month]
            admitted, targets = {}, {}
            for (vm, p), (cands, actual, inc) in pairs.items():
                for m, v in cands.items():
                    admitted.setdefault(m, {}).setdefault(vm, {})[p] = v
                targets[(vm, p)] = {'target': actual + inc, 'observed': actual, 'hiddenIncrement': inc}
            return {'target': {'occurrenceStart': occ[0], 'occurrenceEnd': occ[1], 'observationsUsable': occ[2]},
                    'admitted': admitted, 'targets': targets}
        return candidates_of

    def test_the_three_methods_and_what_is_left_out(self):
        pool = {'arima_event': 8.65, 'holt_event': 8.651, 'huber_event': 8.649, 'event_multiplier': 8.27}
        table = {'2026-08': (('2026-09-24', '2026-09-30', True), {('a', 'P'): (pool, 8.4, 0.0),
                                                                    ('b', 'P'): ({'holt_event': 3.0}, 3.1, 0.0)}),
                 '2026-09': (('2026-10-24', '2026-10-31', True), {('a', 'P'): (pool, 8.9, 0.2)}),
                 '2026-10': (('2026-11-24', '2026-11-30', False), {('a', 'P'): (pool, 0.0, 0.0)})}
        result = A.compare_bootstrap_methods(dict.fromkeys(table), 'ev', 'src', ['src'], self.fake(table))
        self.assertEqual(result['monthsScored'], ['2026-08', '2026-09'], 'an occurrence not yet observed is not scored')
        self.assertEqual((len(result['cases']), result['withoutMultiplier'], result['notBootstrap']), (2, 1, 0))
        case = result['cases'][0]
        self.assertAlmostEqual(case['forecasts']['median of the pool'], (8.649 + 8.65) / 2)
        self.assertAlmostEqual(case['forecasts']['equal weight per family'], (8.65 + 8.27) / 2, 'two families, equal weight')
        self.assertEqual(case['forecasts']['event multiplier alone'], 8.27)
        self.assertEqual((case['families'], case['candidates']), (2, 4))
        self.assertTrue(result['cases'][1]['estimated'], 'an estimated target is told apart')
        text = '\n'.join(A.bootstrap_compare_report(result, 0.95))
        self.assertIn('2 cases', text)
        self.assertIn('on 2 distinct occurrences', text)
        self.assertIn('observed targets (1 cases, 1 occurrences)', text)
        self.assertIn('too thin to tell the methods apart', text)

    def test_a_pool_past_bootstrap_is_left_out(self):
        pool = {'holt_event': 2.0, 'event_multiplier': 2.2}
        table = {'2026-%02d' % m: (('2026-%02d-24' % (m + 1), '2026-%02d-28' % (m + 1), True), {('a', 'P'): (pool, 2.1, 0.0)})
                 for m in range(1, 8)}
        result = A.compare_bootstrap_methods(dict.fromkeys(table), 'ev', 'src', ['src'], self.fake(table), min_observations=5)
        self.assertEqual((len(result['cases']), result['notBootstrap']), (5, 2), 'after five scored outcomes the pool is not in bootstrap')

    def test_forecast_differences_need_no_outcome(self):
        def pool_of(months, event, source, sources, timing=None):
            month = max(months)
            return {'forecastMonth': month, 'target': {'occurrenceStart': '2026-11-24', 'occurrenceEnd': '2026-11-30'},
                    'pool': {'a': {'P': {'arima_event': {'forecast': 8.65}, 'holt_event': 8.651, 'event_multiplier': {'forecast': 8.27}}},
                             'b': {'P': {'holt_event': 3.0}},
                             'c': {'P': {'holt_event': 2.0, 'huber_event': 2.0, 'event_multiplier': 2.0}}}}
        months = {'2026-09': {}, '2026-10': {'SeasonalEventSnapshots': {'ev': {'AdaptiveForecast': {'candidates': {'x': {}}}}}}}
        result = A.forecast_differences(months, 'ev', 'src', ['src'], pool_of)
        self.assertEqual(result['origins'], ['2026-10'], 'only a month storing candidates is an origin')
        self.assertEqual(len(result['cases']), 2, 'b has no multiplier')
        a = next(c for c in result['cases'] if c['pair'] == ('a', 'P'))['forecasts']
        self.assertAlmostEqual(a['median of the pool'], 8.65)
        self.assertAlmostEqual(a['equal weight per family'], (8.6505 + 8.27) / 2)
        text = '\n'.join(A.forecast_differences_report(result))
        self.assertIn('matched cases: 2', text)
        self.assertIn('median of the pool against equal weight per family: same to the hundredth in 1 of 2 (50.0%)', text)
        self.assertIn('differing by 0.10 cores or more: 1;', text)

    def test_targets_without_definitions_and_the_staged_span(self):
        strict = {'cases': [], 'withoutMultiplier': 0, 'notBootstrap': 0, 'monthsScored': ['2026-08', '2026-09'],
                  'targetsWithheld': [('2026-09-24', '2026-09-30'), ('2026-10-25', '2026-10-31')]}
        self.assertIn('0 comparable cases: the definitions of the historical targets could not be established (2 occurrences',
                      '\n'.join(A.bootstrap_compare_report(strict, 0.95)))
        text = '\n'.join(A.target_coverage_report(strict, ('2026-10-01', '2026-11-05')))
        self.assertIn('no stated definitions: 2; inside the staged data: 1 (2026-10-25 to 2026-10-31)', text)
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, '.nfit.cache.data'), 'w') as fh:
                fh.write('Timestamp,VMName,PhysC,RunQ\n2026-10-02 00:00:00,x,1,1\n2026-09-30 00:00:00,y,1,1\n')
            self.assertEqual(A.staged_days(tmp), ('2026-09-30', '2026-10-02'))

    def test_pinball_and_sign_test(self):
        self.assertAlmostEqual(A._pinball(10.0, 8.0, 0.95), 1.9)
        self.assertAlmostEqual(A._pinball(8.0, 10.0, 0.95), 0.1)
        self.assertAlmostEqual(A._sign_test_p(6, 0), 2 / 64)
        self.assertEqual(A._sign_test_p(2, 0), 0.5)
        self.assertEqual(A._sign_test_p(0, 0), 1.0)


class MatchedTests(unittest.TestCase):

    def test_models_are_compared_on_the_cases_both_were_scored_on(self):
        def scores(losses, label='observed'):
            return {'monthly_scores': {month: {'pinball_loss': loss, 'target_class': label} for month, loss in losses.items()}}
        months = ['2026-0%d' % n for n in range(1, 8)]
        ledger = {'scores': {'v1': {'P': {'ad': {'models': {
            'event_multiplier': scores({m: 0.20 for m in months}),
            'holt_event': scores({m: 0.10 for m in months}),
            'predictive_peak': scores({'2026-06': 0.30, '2026-07': 0.50})}}, 'other': {'models': {'x': scores({'2026-01': 9.0})}}}},
            'v2': {'P': {'ad': {'models': {'event_multiplier': scores({'2026-07': 0.40}, 'estimated (hidden demand added)')}}}}}}
        cases = A.ledger_cases(ledger, 'ad')
        self.assertEqual(sorted(cases), ['event_multiplier', 'holt_event', 'predictive_peak'])        # the other event's scores are not read
        text = '\n'.join(A.matched_report(cases, 5))
        # Outcomes are counted once, however many candidates were scored against them.
        self.assertIn('outcomes scored against: 8 (LPAR, profile, occurrence) - 1 estimated (hidden demand added), 7 observed; 17 candidate evaluations of them', text)
        self.assertRegex(text, r'holt_event\s+all\s+7\s+7\s+0\.1000\s+0\.2000\s+-0\.1000\s+100%')
        self.assertRegex(text, r'predictive_peak\s+all\s+2\s+2\s+0\.4000\s+0\.2000\s+\+0\.2000\s+0%')
        # At the sixth and seventh origins five earlier scores are known: holt_event has the lowest and is chosen.
        self.assertIn('2 cases: mean loss of the model chosen 0.1000; of event_multiplier on the same cases 0.2000; difference -0.1000', text)
        self.assertIn('chosen: 2 x holt_event', text)
        self.assertEqual(A.matched_report({}, 5), [])


@unittest.skipUnless(TT.T and M.perl_ready() and TT.RUNTIME, "nfit-forecast, perl with JSON or nfit-forecast's Python modules unavailable")
class EndToEndTests(unittest.TestCase):

    def kept_tree(self):
        """A kept work tree (the application in app/, staged data and history in case/) and its seasonality file."""
        import profile_demand_test as P
        M.MemberExposureTests.roots = []
        self.addCleanup(M.MemberExposureTests.tearDownClass)
        # The fixture's template is made once and kept on the class; an earlier test's clean-up removes its folder.
        if P.Case.template and not os.path.isdir(P.Case.template):
            P.Case.template = None
        case = P.Case('occurrence', peak={P.PROFILE: 1.2}, models=('predictive_peak', 'multiplicative_seasonal'), later_peak=1.3,
                      target_event={'eventName': 'ev', 'periodEndDate': '2026-09-12', 'generatedOn': '2026-09-13T00:00:00'})
        # A kept work tree: the application in app/, staged data and history in case/.
        work = Path(tempfile.mkdtemp(prefix='kept-')) / 'history-check'
        self.addCleanup(lambda: shutil.rmtree(work.parent, ignore_errors=True))
        (work / 'case').mkdir(parents=True)
        shutil.copytree(os.path.join(case.root, 'stage'), work / 'case' / 'stage')
        shutil.copytree(os.path.join(case.root, 'history'), work / 'case' / 'history')
        shutil.copytree(case.root, work / 'app', ignore=shutil.ignore_patterns('stage', 'history'))
        seasonality = work.parent / 'nfit.seasonality.cfg'
        with open(os.path.join(case.root, 'etc', 'nfit.seasonality.cfg')) as fh:
            text = fh.read()
        # (The source event is a predictive peak event, as an adaptive event's must be for the sizing of section 5.)
        seasonality.write_text(text.replace(P.NEXT_DATES, P.NEXT_DATES + ', 2026-11-01:2026-11-01').replace('2026-09-01:2026-09-01, ', '')
                               .replace('model = multiplicative_seasonal', 'model = predictive_peak')
                               + '\n[ad]\nmodel = adaptive_peak\nsource_event = ev\npriority = 10\n')
        return work, seasonality

    def test_the_previous_version_runs_first_and_its_ledger_is_carried_over(self):
        # A previous nfit-forecast that differs only in its semantics version: the current one takes over the history
        # it scored (each month scored again under the current version), and every contribution is kept as it was.
        work, seasonality = self.kept_tree()
        source = Path(TT.FORECAST).read_text()
        previous = work.parent / 'nfit-forecast.previous'
        previous.write_text(source.replace("TOURNAMENT_SEMANTICS = 'profile-requirement-2'", "TOURNAMENT_SEMANTICS = 'profile-requirement-1'")
                                  .replace("'nfit.scores.profile-requirement-2.json'", "'nfit.scores.profile-requirement-1.json'"))
        before = A.fingerprint(work)
        run = subprocess.run([sys.executable, TOOL, '--work', str(work), '--event', 'ad', '--seasonality', str(seasonality), '--no-seasonal-run',
                              '--no-sizing', '--previous-forecast', str(previous), '--backfill-ceiling-evidence'],
                             capture_output=True, text=True, timeout=RUN_TIMEOUT)
        text = run.stdout
        self.assertEqual(run.returncode, 0, (run.stdout + run.stderr)[-2500:])
        self.assertEqual(A.fingerprint(work), before)
        # Step 0: the ceiling evidence of the stored occurrences (D-049). This history was written with the evidence,
        # so there is nothing to add; the step still reports its cost, and a second run changes nothing.
        self.assertIn('Ceiling evidence of the stored occurrences (backfill)', text)
        self.assertIn('--backfill-ceiling-evidence: no stored occurrence near its ceiling can be given ceiling evidence', text)
        self.assertRegex(text, r'  run time \d+\.\d s; peak memory \d+ MB \(largest process so far\)\n'
                               r'  ceiling evidence added to the history: 0\.0 KB \(\+0\.00% of [\d.]+ MB\); the history in all [+-][\d.]+ KB'
                               r' \(other blocks --update-history writes included\)\n  a second run: stored occurrences unchanged\n')
        self.assertIn('Running the previous nfit-forecast on the copy (its ledger is the previous ledger)', text)
        self.assertRegex(text, r'Censored path of the live forecast \(forecast contract\)\n  LPAR-profile pairs\s+previous\s+current\n'
                               r'  forecast by the run\s+(\d+)\s+\1\n')
        self.assertIn('Participation against the previous ledger (nfit.scores.profile-requirement-1.json, written by the previous '
                      'nfit-forecast on this copy)', text)
        self.assertRegex(text, r'predictive_peak\s+(\d+)\s+\1\s+\1\s+0\s+0\s+0\n')
        self.assertIn('no contribution of the previous ledger is lost', text)
        self.assertIn('Ledger rebuilt from nothing: identical, byte for byte', text)
        self.assertRegex(text, r'Occurrence ahead: 2026-11-01 to 2026-11-01\n\s+established as: the event.s next occurrence')

    def test_the_acceptance_run_on_a_copy_of_a_kept_tree(self):
        import profile_demand_test as P
        work, seasonality = self.kept_tree()
        # The ledger of the previous semantics version, in the kept tree's history: a September contribution of a
        # model that is no longer stored, and a May contribution of a month that stores no candidate now.
        def scores(losses):
            return {'monthly_scores': {m: {'pinball_loss': loss} for m, loss in losses.items()}}
        previous = {'meta': {'semantics': 'profile-requirement-1'}, 'scores': {P.LPARS[0]: {P.PROFILE: {'ad': {'models': {
            'retired_model': scores({'2026-09': 0.25}), 'predictive_peak': scores({'2026-05': 0.5})}}}}}}
        (work / 'case' / 'history' / M.SERIAL / 'nfit.scores.profile-requirement-1.json').write_text(json.dumps(previous))
        before = A.fingerprint(work)

        run = subprocess.run([sys.executable, TOOL, '--work', str(work), '--event', 'ad', '--seasonality', str(seasonality), '--no-seasonal-run',
                              '--screen-sensitivity'], capture_output=True, text=True, timeout=RUN_TIMEOUT)
        text = run.stdout
        self.assertEqual(run.returncode, 0, (run.stdout + run.stderr)[-2500:])
        self.assertEqual(A.fingerprint(work), before)                               # the kept tree: nothing written, nothing removed
        self.assertEqual(sorted(p.name for p in work.parent.iterdir()), ['history-check', 'nfit.seasonality.cfg'])   # the copy is gone
        self.assertIn('the kept tree is not written to', text)
        self.assertIn("Event ad: observed occurrences of 'ev'; nfit-profile records of ev.", text)
        self.assertRegex(text, r'2026-09 \(data ends 2026-09-12\), scored against occurrence 2026-10-01 to 2026-10-01')
        self.assertRegex(text, r'eligible now\s+predictive_peak\s+ev\s+\d+ pairs  states profile-demand; frozen 2026-09-12')
        self.assertRegex(text, r'eligible now\s+event_multiplier\s+ad\s+\d+ pairs')
        self.assertRegex(text, r'another quantity or no later target\s+holt\s+ad\s+0 pairs  output is another quantity')
        self.assertIn('1. Eligible forecasts (admitted to scoring)', text)
        self.assertRegex(text, r'2\. Scored candidates \(the ledger of this run\)\n  ledger nfit\.scores\.profile-requirement-2\.json: profile-requirement-2, quantity profile-demand')
        self.assertRegex(text, r'predictive_peak\s+\d+\s+\d+\s+\d+\.\d{4}')
        self.assertIn('none: every selection falls back to the median of the pool (bootstrap)', text)     # one scored occurrence is not five
        self.assertIn('Ledger rebuilt from nothing: identical, byte for byte', text)
        # The raw-maximum screen of inferred censoring, run again at 99% and 97% at the end (D-049).
        self.assertIn('Sensitivity of inferred censoring to the raw-maximum screen (the unbroken 10-minute run held fixed)', text)
        self.assertRegex(text, r'screen\s+fits\s+inferred\s+at the ceiling\s+withheld\n  95% \(this version\)\s+\d+\s+\d+\s+\d+\s+\d+\n'
                               r'  99%\s+\d+\s+\d+\s+\d+\s+\d+\n  97%\s+\d+\s+\d+\s+\d+\s+\d+\n')
        # October's candidates are for 1 November, after the latest observed occurrence: awaiting it, not missing.
        self.assertRegex(text, r'2026-10 \(data ends [\d-]+\), scored against the occurrence ending 2026-11-01, not yet observed')
        self.assertRegex(text, r'awaiting observed occurrence\s+event_multiplier\s+ad\s+0 pairs')
        self.assertRegex(text, r'scoring scans the 12 months before this one \(\d{4}-\d\d to \d{4}-\d\d\); months storing candidates of the '
                               r'event outside them: \d+')
        self.assertIn('Participation against the previous ledger (nfit.scores.profile-requirement-1.json)', text)
        self.assertRegex(text, r'retired_model\s+1\s+0\s+0\s+0\s+1\s+0\n')
        self.assertRegex(text, r'retired_model\s+1 x the model has no stored candidate in that month now')
        self.assertRegex(text, r'predictive_peak\s+1 x no candidate of the event stored in that month now')
        self.assertIn('4. Matched comparison (the same LPAR, profile and occurrence)', text)
        self.assertRegex(text, r'holt_event\s+all\s+1\s+\d+\s+\d\.\d{4}')                   # the derived candidates are scored and compared
        self.assertIn('ad, candidates for selection: those stored in 2026-10', text)
        self.assertRegex(text, r'\d+ x bootstrap: the median of the pool, no interval reported')
        for wrong in ('differs', 'although', 'is not the median', 'not in the pool\n', 'DIFFERENT', 'HISTORY CHANGED'):
            self.assertNotIn(wrong, text.split('Selection for the occurrence ahead')[1] if wrong == 'although' else text, wrong)
        # 5. The adaptive event sized through its source event. The selection is for November; the source model on this
        # data forecasts an earlier occurrence, so every pair keeps the source model's demand, and the two runs agree.
        self.assertIn("5. Sizing from the selection ('ad' through 'ev', latest bucket)", text)
        self.assertRegex(text, r'selection NOT used: it is for the occurrence 2026-11-01 to 2026-11-01; this run sizes ')
        self.assertRegex(text, r'proposal profiles by demand source: \d+ source model\n')
        self.assertRegex(text, r'source model\s+\d+\s+[\d.]+\s+[\d.]+\s+[\d.]+\s+([\d.]+)\s+\1\s+0\s+0\n')
        self.assertIn('LPARs on another planning profile than in the source event run: 0', text)
        self.assertIn('not assessed by either run: PowerHA role sizing (standard runs only), frame capacity', text)
        self.assertIn('6. Seasonal Capacity Plan of the adaptive run (totals only; no LPAR names)', text)
        self.assertIn('checks: planned below installed 0; entitlement and VPs PowerVM cannot configure together 0; increases missing a dependency in their row 0', text)
        self.assertIn('history after the adaptive run: unchanged', text)
        self.assertIn('Kept tree: history as it was found', text)
        for name in P.LPARS + (M.SERIAL,):
            self.assertNotIn(name, text)


if __name__ == '__main__':
    unittest.main(verbosity=2)
