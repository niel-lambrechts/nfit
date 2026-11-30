#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/candidate_admission_test.py
# PURPOSE  : The stored-forecast candidate admission contract, CA-1 to CA-3 and CA-5 (step 5a of the forecast
#            contract):
#            - CA-1: a model is qualified and ranked only on the losses of the tournament asked about; another
#              event's losses neither qualify nor rank it;
#            - CA-2: each nfit-forecast pair keeps its own origin; a pair without one is withheld, never given
#              another pair's or the storage month's; a late pair does not exclude a valid one;
#            - CA-3: a target is identified by its start and end; scoring uses the occurrence the candidates name,
#              and a candidate with a later origin or another target does not move it (others are reported pending);
#              live selection is for the occurrence the run resolved, not a majority of stored candidates;
#            - CA-4: a candidate is scored only against an occurrence measured on its own definitions: those the
#              occurrence states (v10), else those the model records stored with it agree on; otherwise withheld;
#            - CA-5: a negative demand and an unsupported semantics version are withheld, with their reasons;
#            - D-034: a record aggregating several occurrences, each forecast from its own origin, is a report, not a
#              candidate;
#            - D-023: a combination scenario (outcome A) competes for the primary occurrence under the model's own name,
#              its ledger contribution states the scenario; B and C compete as the primary's own forecast; the
#              selection carries the chosen candidate's combination and the pair's assessment.
#            Uses the fixtures and loader of test/tournament_test.py.
# USAGE    : python3 test/candidate_admission_test.py   (NFIT_FORECAST=<path> to test another copy)
# ==============================================================================
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import tournament_test as TT

T = TT.T
P1, AHEAD = TT.P1, TT.AHEAD
perl, occurrence, history = TT.perl, TT.occurrence, TT.history


def zone3(**pairs):
    """An AdaptiveForecast block: one candidate model with the given pairs (LPAR -> candidate), stamped with the
    definitions it was made on, as nfit-forecast's backfill stamps them."""
    return {'AdaptiveForecast': {'_meta': {'profile_definitions': 'flags-1:p1', 'exclusion_definitions': 'NONE'},
                                 'candidates': {'arima': {vm: {P1: cand} for vm, cand in pairs.items()}}}}


def candidate(value, data_end='2026-09-12', start='2026-10-01', end='2026-10-02'):
    out = {'forecast': value, 'output_quantity': 'profile-demand', 'training_source': 'MonthlyPeakValue',
           'target_start': start, 'target_date': end, 'target_basis': 'next occurrence after the last event value trained on'}
    if data_end:
        out['data_end'] = data_end
    return out


@unittest.skipUnless(T, 'nfit-forecast source with the tournament block not found')
class Definitions(unittest.TestCase):

    def raw(self):
        values = {'vmA': {P1: 2.0}}
        own = {'eventName': 'ev', 'periodEndDate': '2026-09-12', 'generatedOn': '2026-09-13T00:00:00',
               'results': {'HistoricPeak': values},
               'ModelForecasts': {'pp': perl('2026-09-12', names='2026-10-02', basis=AHEAD, vmA={P1: 1.9}),
                                  'other': perl('2026-09-12', names='2026-10-02', basis=AHEAD, exclusions='x9', vmA={P1: 1.9})}}
        return history(m2026_09={'ev': own}, m2026_10={'ev': occurrence('2026-10-01', '2026-10-02', values)})

    def test_scored_only_against_its_own_definitions(self):
        raw = self.raw()
        t = T['tournament_candidates'](raw, '2026-09', 'ad', 'ev')
        self.assertEqual(t['target']['definitionsBasis'], 'stated by the occurrence')
        self.assertEqual(sorted(t['admitted']), ['pp'])
        self.assertEqual(t['models']['other']['reason'], 'exclusions differ from those the observed occurrence was measured on')
        self.assertIn('Definitions of the observed occurrence: stated by the occurrence', T['format_tournament_participation']([t]))

    def test_older_occurrences_and_unstated_definitions(self):
        raw = self.raw()
        target = raw['2026-10']['SeasonalEventSnapshots']['ev']
        target.pop('definitions')
        t = T['tournament_candidates'](raw, '2026-09', 'ad', 'ev')
        self.assertEqual(t['models']['pp']['reason'], 'the definitions the observed occurrence was measured on are not stated')
        self.assertEqual(t['admitted'], {})
        # Before v10: the model records stored with the occurrence, written by the run that measured it.
        target['ModelForecasts'] = {'m': perl('2026-10-02', vmA={P1: 1.0}), 'n': perl('2026-10-02', vmA={P1: 1.0})}
        t = T['tournament_candidates'](raw, '2026-09', 'ad', 'ev')
        self.assertEqual(t['target']['definitionsBasis'], 'stated by the model records stored with the occurrence')
        self.assertEqual(sorted(t['admitted']), ['pp'])
        target['ModelForecasts']['n'] = perl('2026-10-02', profiles='flags-1:p2', vmA={P1: 1.0})
        t = T['tournament_candidates'](raw, '2026-09', 'ad', 'ev')
        self.assertEqual(t['models']['pp']['reason'], 'the model records stored with the observed occurrence state different definitions')
        # A historical definition is compared as it was, not against today's configuration: no current setting enters.
        target['ModelForecasts'] = {}
        target['definitions'] = {'profile_definitions': 'flags-1:p1', 'exclusion_definitions': 'x9'}
        t = T['tournament_candidates'](raw, '2026-09', 'ad', 'ev')
        self.assertEqual(sorted(t['admitted']), ['other'], 'the candidate made on the exclusions in force then is scored')


def combined(record, vm, outcome, **extra):
    """Adds a D-023 combination assessment to a record's LPAR (as nfit-profile stores it under components)."""
    combination = {'outcome': outcome, 'participants': [{'event': 'ev'}, {'event': 'fy'}], **extra}
    record[vm].setdefault('components', {})[P1] = {'seasonal_multiplier': 1.2, 'combination': combination}
    return record


@unittest.skipUnless(T, 'nfit-forecast source with the tournament block not found')
class AggregatesAndCombinations(unittest.TestCase):

    def raw(self, **records):
        values = {'vmA': {P1: 2.0}, 'vmB': {P1: 1.0}}
        own = {'eventName': 'ev', 'periodEndDate': '2026-09-12', 'generatedOn': '2026-09-13T00:00:00',
               'results': {'HistoricPeak': values}, 'ModelForecasts': dict(records)}
        return history(m2026_09={'ev': own}, m2026_10={'ev': occurrence('2026-10-01', '2026-10-02', values)})

    def test_a_bucket_aggregate_is_a_report(self):
        # nfit-profile's aggregating path states the record's scope; the bucket's count describes the month.
        bucket = perl('2026-09-12', names='2026-10-02', basis=AHEAD, vmA={P1: 2.0})
        bucket['_meta']['semantics'].update({'pair': 'not-corresponding', 'forecastScope': 'median of 4 occurrences'})
        bucket['_meta']['AnalysisContext']['bucket_occurrence_count'] = 4
        single = perl('2026-09-12', names='2026-10-02', basis=AHEAD, vmA={P1: 2.0})
        single['_meta']['AnalysisContext']['bucket_occurrence_count'] = 4          # in the same bucket, not an aggregate
        t = T['tournament_candidates'](self.raw(multiplicative_seasonal=bucket, single=single), '2026-09', 'ad', 'ev')
        self.assertEqual(t['models']['multiplicative_seasonal']['reason'],
                         'aggregate of 4 occurrences forecast from different origins: a report, not a candidate (D-034)')
        self.assertEqual(sorted(t['admitted']), ['single'])

    def test_a_scenario_competes_and_says_so_in_the_ledger(self):
        record = combined(perl('2026-09-12', names='2026-10-02', basis=AHEAD, vmA={P1: 2.4}, vmB={P1: 1.2}), 'vmA', 'A',
                          ratios={'ev': 1.2, 'fy': 1.1}, dampening=0.9, label='Combination scenario')
        combined(record, 'vmB', 'C', reason='not every participant has its minimum')
        raw = self.raw(multiplicative_seasonal=record, pp=perl('2026-09-12', names='2026-10-02', basis=AHEAD, vmA={P1: 2.0}))
        t = T['tournament_candidates'](raw, '2026-09', 'ad', 'ev')
        self.assertEqual(t['admitted']['multiplicative_seasonal'], {'vmA': {P1: 2.4}, 'vmB': {P1: 1.2}},
                         'the scenario and the primary-only forecast both compete for the primary occurrence')
        with tempfile.TemporaryDirectory() as folder:
            ledger = T['ScoreLedger'](folder)
            for vm in ('vmA', 'vmB'):
                combination = t['combinationsAdmitted']['multiplicative_seasonal'].get((vm, P1))
                ledger.record_observation(vm, P1, 'ad', 'multiplicative_seasonal', 2.0, 2.0, 0.95, '2026-09',
                                          target_detail=t['targets'][(vm, P1)], scenario=T['combination_scenario'](combination))
            scores = ledger.load()['scores']
            entry = lambda vm: scores[vm][P1]['ad']['models']['multiplicative_seasonal']['monthly_scores']['2026-09']
            self.assertEqual(entry('vmA')['scenario'], {'outcome': 'A', 'participants': ['ev', 'fy'], 'ratios': {'ev': 1.2, 'fy': 1.1}, 'dampening': 0.9})
            self.assertNotIn('scenario', entry('vmB'), 'C: the primary event alone')

    def test_the_selection_carries_the_combination(self):
        record = combined(perl('2026-09-12', names='2026-10-02', basis=AHEAD, vmA={P1: 2.4}), 'vmA', 'A', label='Combination scenario')
        raw = self.raw(multiplicative_seasonal=record, pp=perl('2026-09-12', names='2026-10-02', basis=AHEAD, vmA={P1: 2.0}))
        del raw['2026-10']
        pool = T['tournament_live_pool'](raw, 'ad', 'ev')
        self.assertEqual(pool['combinations']['vmA'][P1]['multiplicative_seasonal']['outcome'], 'A')
        pick = lambda name: (lambda vm, p, names, penalty: {'selection_mode': 'tournament', 'chosen_model': name})
        got = T['resolve_pool_selections'](pool, pick('multiplicative_seasonal'))['vmA'][P1]['resolved']
        self.assertEqual((got['forecast'], got['combination']['chosen']['outcome']), (2.4, 'A'), 'the scenario chosen: applied')
        got = T['resolve_pool_selections'](pool, pick('pp'))['vmA'][P1]['resolved']
        self.assertIsNone(got['combination']['chosen'], 'another forecast chosen: the scenario is not applied')
        self.assertEqual(got['combination']['assessed']['outcome'], 'A', 'the pair\'s assessment still travels')
        median = T['resolve_pool_selections'](pool, lambda vm, p, names, penalty: {'selection_mode': 'bootstrap', 'chosen_model': 'ensemble_median'})
        self.assertIsNone(median['vmA'][P1]['resolved']['combination']['chosen'], 'a median is no scenario')


@unittest.skipUnless(T, 'nfit-forecast source with the tournament block not found')
class ScoreContext(unittest.TestCase):

    def test_another_events_losses_neither_qualify_nor_rank(self):
        with tempfile.TemporaryDirectory() as folder:
            ledger = T['ScoreLedger'](folder)
            for index in range(8):
                ledger.record_observation('vmA', P1, 'black-friday', 'holt', 2.0, 2.0, 0.95, '2025-%02d' % (index + 1))
            for index in range(2):
                ledger.record_observation('vmA', P1, 'month-end', 'holt', 2.0, 2.0, 0.95, '2026-%02d' % (index + 1))
            got = ledger.select_best_model('vmA', P1, 'month-end', ['holt'])
            self.assertEqual(got['selection_mode'], 'bootstrap', 'two month-end scores do not qualify, whatever Black Friday holds')
            self.assertEqual(got['leaderboard'][0]['observations'], 2)
            self.assertEqual(ledger.select_best_model('vmA', P1, 'black-friday', ['holt'])['selection_mode'], 'unopposed')


@unittest.skipUnless(T, 'nfit-forecast source with the tournament block not found')
class Admission(unittest.TestCase):

    def raw(self, ad, **records):
        values = {'vmA': {P1: 2.0}, 'vmB': {P1: 1.0}, 'vmC': {P1: 1.0}}
        own = {'eventName': 'ev', 'periodEndDate': '2026-09-12', 'generatedOn': '2026-09-13T00:00:00',
               'results': {'HistoricPeak': values}, 'ModelForecasts': dict(records)}
        return history(m2026_09={'ev': own, 'ad': ad},
                       m2026_10={'ev': occurrence('2026-10-01', '2026-10-02', values)},
                       m2026_11={'ev': occurrence('2026-11-01', '2026-11-02', values)})

    def test_each_pair_keeps_its_own_origin(self):
        ad = zone3(vmA=candidate(2.1), vmB=candidate(1.2, data_end=None), vmC=candidate(1.3, data_end='2026-10-01'))
        t = T['tournament_candidates'](self.raw(ad), '2026-09', 'ad', 'ev')
        self.assertEqual(t['admitted']['arima'], {'vmA': {P1: 2.1}}, "vmB has no origin of its own; vmC's late origin excludes only vmC")
        self.assertEqual(t['models']['arima']['pairsWithheld'],
                         {'not frozen before its target (data ends 2026-10-01, target occurrence starts 2026-10-01)': 1})
        # No pair states an origin, and no storage date stands in for one.
        t = T['tournament_candidates'](self.raw(zone3(vmA=candidate(2.1, data_end=None))), '2026-09', 'ad', 'ev')
        self.assertEqual(t['models']['arima']['reason'],
                         'origin not stated: the candidates state neither their data end nor their own analysis window')

    def test_start_value_and_semantics_are_checked(self):
        ad = zone3(vmA=candidate(-0.5), vmB=candidate(1.2, start=None))
        t = T['tournament_candidates'](self.raw(ad, unsupported=perl('2026-09-12', {'version': 3, 'forecast': 'profile-demand'},
                                                                    names='2026-10-02', basis=AHEAD, vmA={P1: 2.0})), '2026-09', 'ad', 'ev')
        self.assertEqual(t['models']['arima']['pairsWithheld'], {'forecast demand is negative or not a number': 1, 'target start not stated': 1})
        self.assertEqual(t['models']['unsupported']['reason'], 'semantics version 3 is not one this reader supports (2)')
        t = T['tournament_candidates'](self.raw({}, nostart=perl('2026-09-12', names='2026-10-02', basis=AHEAD, start=False, vmA={P1: 2.0})),
                                       '2026-09', 'ad', 'ev')
        self.assertEqual(t['models']['nostart']['reason'], 'no candidate states the occurrence it is for',
                         'a candidate without a start does not name the month\'s target either')

    def test_the_scored_occurrence_is_the_one_named(self):
        base = dict(pp=perl('2026-09-12', names='2026-10-02', basis=AHEAD, vmA={P1: 1.9}))
        before = T['tournament_candidates'](self.raw({}, **base), '2026-09', 'ad', 'ev')
        self.assertEqual(before['target']['occurrenceEnd'], '2026-10-02')
        # A candidate with a later origin and another target does not move the target of the others.
        after = T['tournament_candidates'](self.raw({}, later=perl('2026-10-05', names='2026-11-02', basis=AHEAD, vmA={P1: 2.5}), **base),
                                           '2026-09', 'ad', 'ev')
        self.assertEqual(after['target']['occurrenceEnd'], '2026-10-02')
        self.assertEqual(after['admitted']['pp'], before['admitted']['pp'])
        self.assertEqual(after['pendingTargets'], ['2026-11-02'])
        self.assertIn('Other occurrences named (not scored this month, pending): ending 2026-11-02',
                      T['format_tournament_participation']([after]))

    def test_live_selection_is_for_the_occurrence_the_run_resolved(self):
        raw = self.raw({}, pp=perl('2026-09-12', names='2026-10-02', basis=AHEAD, vmA={P1: 1.9}),
                       mm=perl('2026-09-12', names='2026-11-02', basis=AHEAD, vmA={P1: 2.2}),
                       ms=perl('2026-09-12', names='2026-11-02', basis=AHEAD, vmA={P1: 2.4}))
        pool = T['tournament_live_pool'](raw, 'ad', 'ev', requested=('2026-11-01', '2026-11-02'))
        self.assertEqual((pool['target']['occurrenceStart'], pool['target']['occurrenceEnd']), ('2026-11-01', '2026-11-02'))
        self.assertEqual(sorted(pool['pool']['vmA'][P1]), ['mm', 'ms'])
        # Outside a run, with the event's definition: its next occurrence after the candidates' latest data end.
        dates = {'dates': '2026-10-01:2026-10-02,2026-11-01:2026-11-02'}
        pool = T['tournament_live_pool'](raw, 'ad', 'ev', timing=dates)
        self.assertEqual((pool['target']['occurrenceEnd'], pool['targetBasis']),
                         ('2026-10-02', "the event's next occurrence after the candidates' latest data end"))
        # Without either: the earliest occurrence a stored candidate names, not the one most of them name.
        pool = T['tournament_live_pool'](raw, 'ad', 'ev')
        self.assertEqual(pool['target']['occurrenceEnd'], '2026-10-02')
        self.assertEqual(sorted(pool['pool']['vmA'][P1]), ['pp'])
        self.assertIn('established as: the earliest occurrence a stored candidate names', T['format_tournament_live_pool'](pool))

    def test_a_month_of_nfit_forecast_candidates_alone_has_an_occurrence_ahead(self):
        raw = self.raw(zone3(vmA=candidate(2.1)))
        raw['2026-09']['SeasonalEventSnapshots']['ev']['ModelForecasts'] = {}
        pool = T['tournament_live_pool'](raw, 'ad', 'ev', timing={'dates': '2026-10-01:2026-10-02'})
        self.assertEqual(pool['target']['occurrenceEnd'], '2026-10-02')
        self.assertEqual(pool['pool']['vmA'][P1]['arima']['forecast'], 2.1)


if __name__ == '__main__':
    unittest.main()
