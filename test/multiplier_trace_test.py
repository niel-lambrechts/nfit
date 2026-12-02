#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/multiplier_trace_test.py
# PURPOSE  : dev/multiplier-trace puts the stored and live event-multiplier
#            forecasts of one LPAR and profile side by side (finding F2). Its
#            parts: the first component in which the two differ, in the order
#            the forecast is built, every component that differs, and the
#            difference split exactly into a baseline part and a multiplier
#            part: F_s - F_l = (B_s - B_l) x M_s + B_l x (M_s - M_l).
# USAGE    : python3 test/multiplier_trace_test.py
# ==============================================================================
import copy
import importlib.machinery
import importlib.util
import os
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, '..', 'dev', 'multiplier-trace')


def tool():
    loader = importlib.machinery.SourceFileLoader('multiplier_trace', TOOL)
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


T = tool()


def side(data_end='2026-10-31', baseline=6.8, multiplier=1.2, occurrences=None):
    occ = occurrences if occurrences is not None else [
        {'start': '2026-08-24', 'end': '2026-08-31', 'value': 8.0, 'baseline': 6.5, 'ratio': 8.0 / 6.5},
        {'start': '2026-09-24', 'end': '2026-09-30', 'value': 8.2, 'baseline': 6.6, 'ratio': 8.2 / 6.6}]
    return {'dataEnd': data_end, 'target': ('2026-11-24', '2026-11-30'), 'daysAhead': 30, 'occurrences': occ,
            'multiplier': multiplier, 'baseline': baseline, 'forecast': baseline * multiplier}


class Parts(unittest.TestCase):

    def test_identical_sides_have_no_difference(self):
        self.assertIsNone(T.first_difference(side(), side()))
        self.assertEqual(T.differences(side(), side()), [])

    def test_the_first_difference_follows_the_order_of_the_build(self):
        live = side(data_end='2026-11-03', baseline=6.7, multiplier=1.18)
        self.assertEqual(T.first_difference(side(), live), 'data end')
        self.assertEqual(T.differences(side(), live), ['data end', 'multiplier', 'projected baseline', 'forecast'])
        more = side(occurrences=side()['occurrences'] + [{'start': '2026-10-24', 'end': '2026-10-31', 'value': 8.1, 'baseline': 6.7,
                                                         'ratio': 8.1 / 6.7}])
        self.assertEqual(T.first_difference(side(), more), 'past occurrences used')
        moved = copy.deepcopy(side())
        moved['occurrences'][1]['baseline'] = 6.61
        self.assertEqual(T.first_difference(side(), moved), 'baseline as of the occurrence of 2026-09-24')
        self.assertEqual(T.first_difference(side(), side(baseline=6.9)), 'projected baseline')

    def test_the_difference_is_split_exactly(self):
        stored, live = side(baseline=6.85, multiplier=1.2072), side(baseline=6.7356, multiplier=1.2080)
        parts = T.reconcile(stored, live)
        self.assertAlmostEqual(parts['difference'], stored['forecast'] - live['forecast'], places=12)
        self.assertAlmostEqual(parts['baselinePart'] + parts['multiplierPart'], parts['difference'], places=12)
        self.assertAlmostEqual(parts['baselinePart'], (6.85 - 6.7356) * 1.2072, places=12)


if __name__ == '__main__':
    unittest.main(verbosity=2)
