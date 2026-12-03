#!/usr/bin/env python3
# ==============================================================================
# Unit tests for dev/width-impact: the recurring-episode witness of a planning
# row, from the minutes of its current configuration state in its profile
# hours, and the proposed pair it leads to (an estimate for the impact study).
# ==============================================================================
import importlib.machinery
import importlib.util
import os
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))


def _load(name):
    path = os.path.abspath(os.path.join(HERE, '..', 'dev', name))
    loader = importlib.machinery.SourceFileLoader(name.replace('-', '_'), path)
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


def _series(days, episodes):
    """Minute readings at 1.0 for `days` days from day 100; episodes: {day offset: (level, minutes)} from 10:00."""
    minutes, values = [], []
    for d in range(days):
        level, length = episodes.get(d, (1.0, 0))
        for i in range(1440):
            minutes.append((100 + d) * 1440 + i)
            values.append(level if 600 <= i < 600 + length else 1.0)
    return minutes, values


def _state(days):
    return {'start_epoch': 100 * 86400, 'end_epoch': (100 + days) * 86400}


class Calendar(unittest.TestCase):
    def test_the_profile_hours_are_those_of_nfit(self):
        impact = _load('width-impact')
        keep, label = impact.profile_calendar('-p 95 -w 15 -online --filter-above-perc 20 -no-weekends')
        thursday, saturday = 0, 2 * 1440          # 1 January 1970 was a Thursday
        self.assertEqual([keep(thursday + m) for m in (479, 480, 1019, 1020)], [False, True, True, False])
        self.assertFalse(keep(saturday + 600))
        self.assertEqual(label, 'online 08:00-17:00, weekdays')
        keep, label = impact.profile_calendar('-p 95 -w 15 -batch --decay medium')
        self.assertEqual([keep(m) for m in (0, 359, 360, 1079, 1080)], [True, True, False, False, True])
        keep, label = impact.profile_calendar('-p 95 -w 15 --decay medium')
        self.assertTrue(keep(saturday + 600))
        self.assertEqual(label, 'all hours')


class Assess(unittest.TestCase):
    def setUp(self):
        self.impact, self.tool = _load('width-impact'), _load('width-replay')
        self.keep = lambda minute: True

    def test_a_recurring_episode_raises_an_undersized_target_and_keeps_the_cut(self):
        # 6.00 on 20 VPs, target 5 VPs, this cycle 10: 20 minutes at 9.6 on two days, and at 12.0 on one day only.
        member = {'planningProfile': 'P', 'installedEntitlement': 6.0, 'installedVPs': 20,
                  'profiles': {'P': {'entitlement': 4.40, 'recommendedVPs': 5, 'currentCycle': {'entitlement': 4.40, 'VPs': 10, 'binding': []}}}}
        series = _series(40, {3: (9.6, 20), 17: (9.6, 20), 30: (12.0, 20)})
        r = self.impact.assess(member, series, _state(40), self.keep, self.tool, 15, 2)
        self.assertEqual((r['status'], r['witness']), ('assessed', 10), 'the single day at 12.0 does not set the width')
        self.assertAlmostEqual(r['level'][15], 9.6, places=4)
        self.assertEqual((r['proposedTarget'], r['proposedCycle']), ((4.40, 10), (4.40, 10)), '20 -> 10 this cycle still stands')
        self.assertEqual((r['wasAboveTarget'][0], r['left']), (60, (20, 1, 20)), 'what is left above 10 VPs is the one-day episode')
        self.assertEqual(r['width'][30], 1, 'no 30-minute episode: the 30-minute sensitivity gives no witness above the base')

    def test_the_entitlement_is_recalculated_at_the_wider_target_not_sized_on_the_episode(self):
        member = {'planningProfile': 'P', 'installedEntitlement': 6.0, 'installedVPs': 20,
                  'profiles': {'P': {'entitlement': 8.60, 'recommendedVPs': 9, 'guarantee': {'demand': 8.8228, 'budget': 0.60, 'withheld': False},
                                     'tierFloor': {'own': 0.754, 'floor': 8.5569, 'withheld': False},
                                     'currentCycle': {'entitlement': 6.00, 'VPs': 19, 'binding': ['CYCLE_WIDTH'], 'cycleWidth': {'own': 0.75}}}}}
        series = _series(40, {3: (12.1, 20), 17: (12.4, 20)})
        r = self.impact.assess(member, series, _state(40), self.keep, self.tool, 15, 2)
        self.assertEqual(r['witness'], 13)
        self.assertEqual(r['proposedTarget'], (2.60, 13), 'the floor at 13 VPs on the protected demand: (8.8228 - 7.8) / 0.4, in steps of 0.05')
        self.assertEqual(r['proposedCycle'], (2.60, 19), 'before the staging guard')
        self.assertAlmostEqual(r['borrowAtDemand'], 8.8228 - 2.60, places=4)
        self.assertAlmostEqual(r['borrowAtEpisode'], 12.1 - 2.60, places=3)

    def test_coverage_decides_whether_a_row_is_assessed(self):
        member = {'planningProfile': 'P', 'installedEntitlement': 6.0, 'installedVPs': 20,
                  'profiles': {'P': {'entitlement': 4.40, 'recommendedVPs': 5, 'currentCycle': {'entitlement': 4.40, 'VPs': 10}}}}
        r = self.impact.assess(member, _series(10, {3: (9.6, 20), 5: (9.6, 20)}), _state(10), self.keep, self.tool, 15, 2)
        self.assertEqual(r['status'], 'insufficient coverage', 'ten days in the current state are too few')
        quiet = self.impact.assess(member, _series(40, {}), _state(40), self.keep, self.tool, 15, 2)
        self.assertEqual((quiet['status'], quiet['witness'], quiet['proposedTarget'], quiet['proposedCycle']),
                         ('assessed', 1, (4.40, 5), (4.40, 10)), 'an assessed window with no qualifying episode changes nothing')
        self.assertEqual(self.impact.assess(member, None, _state(40), self.keep, self.tool, 15, 2)['status'], 'no samples')
        text = self.impact.render('sys_aaaaaa', 'decay-states', {'vm_bbbbbb': quiet, 'vm_cccccc': r}, 15, 2, 1.0)
        self.assertIn('assessed 1; insufficient coverage 1', text)
        self.assertIn('VP targets that rise: 0 of 1 assessed', text)
        self.assertIn('vm_cccccc (10 d, 100%)', text)

    def test_the_tier_floor_at_a_reach(self):
        impact = self.impact
        self.assertAlmostEqual(impact.tier_floor(8.8228, 0.60, 9), 8.557, places=3)
        self.assertEqual(impact.tier_floor(8.8228, 0.60, 19), 0.0)
        self.assertEqual(impact.tier_floor(None, 0.60, 9), 0.0)


class Policy(unittest.TestCase):
    def test_durations_are_compared_by_class_tier_and_calendar(self):
        impact, tool = _load('width-impact'), _load('width-replay')
        self.assertEqual((impact.profile_family('O3-95W15'), impact.profile_family('P-99W1'), impact.profile_family('B1-99W5')),
                         (('O', '3'), ('P', ''), ('B', '1')))
        member = {'planningProfile': 'O3-95W15', 'installedEntitlement': 6.0, 'installedVPs': 20,
                  'profiles': {'O3-95W15': {'entitlement': 4.40, 'recommendedVPs': 5, 'guarantee': {'demand': 4.74, 'budget': 0.60, 'withheld': False},
                                            'tierFloor': {'own': 0.92, 'floor': 4.35, 'withheld': False},
                                            'currentCycle': {'entitlement': 4.40, 'VPs': 10, 'binding': []}}}}
        # Eight minutes at 12.0 and twenty at 9.6 on two days each; forty at 6.5 on two days.
        minutes, values = [], []
        for d in range(40):
            for i in range(1440):
                minutes.append((100 + d) * 1440 + i)
                values.append(12.0 if d in (3, 17) and 600 <= i < 608 else 9.6 if d in (4, 18) and 600 <= i < 620
                              else 6.5 if d in (5, 19) and 600 <= i < 640 else 1.0)
        state = {'start_epoch': 100 * 86400, 'end_epoch': 140 * 86400}
        by_duration = {n: {'vm_aaaaaa': impact.assess(member, (minutes, values), state, lambda m: True, tool, n, 2)} for n in impact.SENSITIVITY}
        self.assertEqual([by_duration[n]['vm_aaaaaa']['witness'] for n in (5, 15, 30)], [12, 10, 7])
        r15 = by_duration[15]['vm_aaaaaa']
        self.assertEqual((r15['proposedTarget'], r15['held'], r15['proposedCycle']), ((0.92, 10), True, (4.40, 10)),
                         'the cut the witness brings is kept back at the pair of this cycle')
        self.assertAlmostEqual(r15['coreMinutesLeft'], 16 * 2.0, places=3)
        text = impact.policy_report('sys_aaaaaa', 'decay-states', by_duration, {'vm_aaaaaa': ('O', '3', 'online 08:00-17:00, weekdays')},
                                    {'vm_aaaaaa': 'default tier 3'}, set(), 2, 3.0)
        self.assertIn('O     3    online 08:00-17:00, weekdays', text)
        self.assertIn('(too few rows to judge)', text)
        self.assertIn('15 min: level 9.60 -> 10 VPs; target 0.92/10, cycle 4.40/10 (cut kept back); left 16 (2 d; 8; 32)', text)
        self.assertIn(' 5 min: level 12.00 -> 12 VPs', text)
        self.assertIn('30 min: level 6.50 -> 7 VPs', text)
        self.assertNotIn('WARNING', text)


class Resolved(unittest.TestCase):
    def test_the_rows_the_sizer_resolved(self):
        impact = _load('width-impact')
        members = {'a': {'planningProfile': 'P', 'installedEntitlement': 6.0, 'installedVPs': 20, 'profiles': {'P': {
            'entitlement': 0.93, 'recommendedVPs': 10,
            'episodeWitness': {'status': 'assessed', 'level': 9.53, 'vps': 10, 'raisedTarget': True, 'aboveTarget': {'minutes': 39, 'days': 4},
                               'withoutWitness': {'entitlement': 4.40, 'VPs': 5}},
            'currentCycle': {'entitlement': 4.40, 'VPs': 10, 'binding': ['EPISODE_BORROWING'],
                             'episodeBorrowing': {'borrowed': 5.13, 'share': 0.916, 'budget': 0.6, 'without': 0.93, 'targetBorrowed': 8.6, 'targetShare': 0.948}}}}},
                   'q': {'planningProfile': 'P', 'installedEntitlement': 4.0, 'installedVPs': 8, 'profiles': {'P': {
                       'entitlement': 0.2, 'recommendedVPs': 1, 'episodeWitness': {'status': 'assessed', 'raisedTarget': False}, 'currentCycle': {}}}}}
        text = impact.resolved(members, lambda vm: 'vm_' + vm * 6)
        self.assertIn('Rows with a witness assessed: 2; insufficient coverage: 0; VP targets raised: 1; entitlement targets lower than without the witness: 1; '
                      'cuts kept back this cycle: 1; targets conditional on borrowing: 1', text)
        self.assertIn('vm_aaaaaa     6.00/20 |     4.40/5 ->    0.93/10 |    4.40/10 | level 9.53', text)
        self.assertIn('CUT KEPT BACK from 0.93; target conditional; left above target 39 min on 4 d', text)
        self.assertNotIn('vm_qqqqqq', text)


if __name__ == '__main__':
    unittest.main()
