#!/usr/bin/env python3
# ==============================================================================
# Unit tests for dev/width-replay: samples at or above a candidate width are
# counted with their days and longest unbroken episode, in all hours and in
# the profile hours; what coincided is taken from the same timestamps; gaps
# and the sampling interval are reported.
# ==============================================================================
import argparse
import datetime as dt
import importlib.machinery
import importlib.util
import os
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.abspath(os.path.join(HERE, '..', 'dev', 'width-replay'))


def _load():
    loader = importlib.machinery.SourceFileLoader('width_replay', TOOL)
    spec = importlib.util.spec_from_loader('width_replay', loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


def _rows():
    """A Monday of one-minute samples from 07:00: lpar a at 2.0, at 9.5 for 09:00-09:04 and 11.0 at 12:00; a gap
    of 30 minutes at 14:00; lpar b (same pool) at 1.0 and lpar c (another pool) at 3.0 throughout."""
    start = dt.datetime(2026, 10, 5, 7, 0, 0)
    for i in range(600):
        when = start + dt.timedelta(minutes=i)
        if dt.time(14, 0) <= when.time() < dt.time(14, 30):
            continue
        physc = 9.5 if dt.time(9, 0) <= when.time() < dt.time(9, 5) else 11.0 if when.time() == dt.time(12, 0) else 2.0
        ts = when.strftime('%Y-%m-%d %H:%M:%S')
        yield (ts, 'a', physc, physc * 4, physc * 0.8)
        yield ((when + dt.timedelta(seconds=20)).strftime('%Y-%m-%d %H:%M:%S'), 'b', 1.0, 1.0, None)   # another second of the minute
        yield (ts, 'c', 3.0, 1.0, None)


class WidthReplay(unittest.TestCase):
    def test_minutes_above_a_width_and_at_its_boundary_are_counted_apart(self):
        tool = _load()
        r = tool.replay(_rows(), 'a', {'a': 9, 'b': 9, 'c': 0}, [10, 11], 6.0, 'online', True)
        self.assertEqual((r['minutes'], r['gaps'], r['gap_minutes']), (570, 1, 31.0))
        t = r['tallies']['all']
        self.assertEqual((t[('above', 10)].minutes, t[('above', 10)].longest), (1, 1), '11.0 once is above 10 VPs')
        self.assertEqual((t[('boundary', 10)].minutes, t[('boundary', 10)].longest), (5, 5), '9.5 for five minutes is at the boundary')
        self.assertEqual((t[('above', 11)].minutes, t[('boundary', 11)].minutes), (0, 1), '11.0 is at the boundary of 11, not above it')
        self.assertAlmostEqual(t[('above', 10)].core_minutes, 1.0)
        self.assertEqual(t[('ec', 6.0)].minutes, 6, 'minutes above the entitlement')
        self.assertAlmostEqual(t[('ec', 6.0)].core_minutes, 5 * 3.5 + 5.0)
        self.assertEqual(sorted(e[0] for e in t[('ec', 6.0)].episodes), [1, 5], 'two episodes, of 5 minutes and of 1')
        self.assertEqual(max(t[('boundary', 10)].pool), 10.5, 'the pool sum takes the LPARs of the pool in the same minute')
        self.assertEqual(max(t[('boundary', 10)].frame), 13.5)
        self.assertEqual(set(t[('boundary', 10)].coverage), {2})
        self.assertAlmostEqual(max(t[('boundary', 10)].busy_share), 0.8)
        self.assertEqual(len(r['profile_values']), 510, '08:00 up to 17:00 less the gap')
        self.assertEqual(r['tallies']['profile'][('boundary', 10)].minutes, 5)

    def test_weekends_and_hours_outside_the_profile_are_left_out(self):
        tool = _load()
        saturday = [(ts.replace('2026-10-05', '2026-10-03'), vm, c, q, b) for ts, vm, c, q, b in _rows()]
        r = tool.replay(saturday, 'a', {'a': 9}, [10], None, 'online', True)
        self.assertEqual((len(r['profile_values']), r['tallies']['profile'][('boundary', 10)].minutes), (0, 0))
        self.assertEqual(r['tallies']['all'][('boundary', 10)].minutes, 5)

    def test_one_reading_per_lpar_per_minute(self):
        tool = _load()
        rows = [('2026-10-05 09:00:05', 'a', 2.0, 1.0, None), ('2026-10-05 09:00:35', 'a', 12.0, 1.0, None),
                ('2026-10-05 09:00:50', 'b', 1.0, 1.0, None), ('2026-10-05 09:01:05', 'a', 2.0, 1.0, None)]
        r = tool.replay(rows, 'a', {'a': 9, 'b': 9}, [10], None, 'all', False)
        self.assertEqual((r['minutes'], r['tallies']['all'][('above', 10)].minutes), (2, 1), 'the last reading of the minute stands')
        self.assertEqual(r['tallies']['all'][('above', 10)].pool, [13.0])

    def test_the_report_names_only_what_it_was_given(self):
        tool = _load()
        r = tool.replay(_rows(), 'a', {'a': 9, 'b': 9, 'c': 0}, [10], 6.0, 'online', True)
        a = argparse.Namespace(vm='vm_aaaaaa', system='sys_bbbbbb', widths='10', hours='online', no_weekends=True)
        text = tool.report(r, a, ['2026-10-01 to 2026-10-31: EC 6.0, 20 VPs'], 'pool 9 with 2 staged LPAR(s)', ['data 10 bytes'])
        self.assertIn('Effective dates: 2026-10-05 to 2026-10-05; 570 sampled minute(s)', text)
        self.assertIn('Capture        : data 10 bytes', text)
        self.assertIn('above 10 VPs (> 10.00)', text)
        self.assertIn('at the boundary of 10 VPs (9.00-10.00)', text)
        self.assertIn('5 min on 1 day(s); longest episode 5 min', text)
        self.assertIn('episodes >= 5 min: 1 on 1 day(s); >= 10 min: 0 on 0 day(s)', text)
        self.assertIn('core-minutes above it', text)
        self.assertIn('partial consumption', text)


class Sweep(unittest.TestCase):
    def test_the_level_sustained_for_n_minutes_on_k_days(self):
        tool = _load()
        day = 1440
        # Day 0: 10 cores for 6 minutes; day 1: 12 for 5 minutes with a missing minute after 3; day 2: 8 for 20 minutes.
        minutes, values = [], []
        for d, (level, length, hole) in enumerate(((10.0, 6, None), (12.0, 5, 3), (8.0, 20, None))):
            for i in range(60):
                if hole is not None and i == 10 + hole:
                    continue
                minutes.append(d * day + 600 + i)
                values.append(level if 10 <= i < 10 + length + (1 if hole is not None else 0) else 1.0)
        levels = tool.sustained_levels(minutes, values, (5, 15))
        self.assertEqual(levels[5], {0: 10.0, 1: 1.0, 2: 8.0}, 'a missing minute breaks the episode of day 1')
        self.assertEqual(levels[15], {0: 1.0, 1: 1.0, 2: 8.0})
        self.assertEqual([tool.level_on_days(levels[5], k) for k in (1, 2, 3, 4)], [10.0, 8.0, 1.0, 0.0])
        kept = tool.sustained_levels(minutes, values, (5,), keep=lambda m: m // day != 0)
        self.assertEqual(kept[5], {1: 1.0, 2: 8.0}, 'minutes outside the hours kept are not counted')

    def test_the_sweep_takes_lpars_by_installed_vps(self):
        tool = _load()
        states = {'a': {'virtual_cpus': 20, 'entitlement': 6.0}, 'b': {'virtual_cpus': 2, 'entitlement': 1.0}, 'c': {'virtual_cpus': 8, 'entitlement': 1.0}}
        r = tool.sweep(_rows(), states, 4)
        self.assertEqual(set(r), {'a', 'c'})
        self.assertEqual((r['a']['max'], r['a']['all'][(5, 1)], r['a']['all'][(5, 2)], r['a']['all'][(15, 1)]), (11.0, 9.5, 0.0, 2.0))
        self.assertEqual(r['a']['online'][(5, 1)], 9.5, 'a Monday at 09:00 is in the online hours')
        a = argparse.Namespace(system='sys_bbbbbb', min_vps=4)
        text = tool.sweep_report(r, states, lambda vm: 'vm_' + vm * 6, a, ['data 10 bytes'])
        self.assertIn('vm_aaaaaa', text)
        self.assertNotIn('vm_bbbbbb', text)


if __name__ == '__main__':
    unittest.main()
