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
        yield (ts, 'b', 1.0, 1.0, None)
        yield (ts, 'c', 3.0, 1.0, None)


class WidthReplay(unittest.TestCase):
    def test_minutes_days_and_episodes_at_each_width(self):
        tool = _load()
        r = tool.replay(_rows(), 'a', {'a': 9, 'b': 9, 'c': 0}, [10, 11], 6.0, 'online', True)
        self.assertEqual((r['samples'], r['step'], r['gaps'], r['gap_minutes']), (570, 60.0, 1, 31.0))
        t = r['tallies']['all']
        self.assertEqual((t[('approach', 10)].samples, t[('approach', 10)].longest), (6, 5), '9.5 for five minutes and 11.0 once')
        self.assertEqual((t[('at', 10)].samples, t[('at', 11)].samples, t[('approach', 11)].samples), (1, 1, 1))
        self.assertEqual(t[('ec', 6.0)].samples, 6, 'minutes above the entitlement')
        self.assertEqual(len(t[('approach', 10)].days), 1)
        self.assertEqual(max(t[('approach', 10)].pool), 12.0, 'the pool sum is of the LPARs of the same pool at that minute')
        self.assertEqual(max(t[('approach', 10)].frame), 15.0)
        self.assertAlmostEqual(max(t[('approach', 10)].busy_share), 0.8)
        self.assertEqual(max(t[('approach', 10)].runq), 44.0)
        self.assertEqual(len(r['profile_values']), 510, '08:00 up to 17:00 less the gap')
        self.assertEqual(r['tallies']['profile'][('approach', 10)].samples, 6)

    def test_weekends_and_hours_outside_the_profile_are_left_out(self):
        tool = _load()
        saturday = [(ts.replace('2026-10-05', '2026-10-03'), vm, c, q, b) for ts, vm, c, q, b in _rows()]
        r = tool.replay(saturday, 'a', {'a': 9}, [10], None, 'online', True)
        self.assertEqual((len(r['profile_values']), r['tallies']['profile'][('approach', 10)].samples), (0, 0))
        self.assertEqual(r['tallies']['all'][('approach', 10)].samples, 6)

    def test_the_report_names_only_what_it_was_given(self):
        tool = _load()
        r = tool.replay(_rows(), 'a', {'a': 9, 'b': 9, 'c': 0}, [10], 6.0, 'online', True)
        a = argparse.Namespace(vm='vm_aaaaaa', system='sys_bbbbbb', widths='10', hours='online', no_weekends=True)
        text = tool.report(r, a, ['2026-10-01 to 2026-10-31: EC 6.0, 20 VPs'], 'pool 9 with 2 staged LPAR(s)')
        self.assertIn('approaching 10 VPs (>= 9.00)', text)
        self.assertIn('6 min on 1 day(s); longest episode 5 min', text)
        self.assertIn('1 gap(s) longer than twice the interval, 31 min in all', text)
        self.assertIn('above entitlement 6.00', text)


if __name__ == '__main__':
    unittest.main()
