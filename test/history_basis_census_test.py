#!/usr/bin/env python3
"""nfit-forecast's statement of the history's date basis (v10 step 6): the census of the daily series by date basis and
measurement definition, and its summary. Extracts the two functions from the nfit-forecast source."""
import ast
import os
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
FORECAST = os.environ.get('NFIT_FORECAST', os.path.join(REPO, 'nfit-forecast'))


def functions():
    if not os.path.exists(FORECAST):
        return None
    with open(FORECAST, encoding='utf-8') as fh:
        tree = ast.parse(fh.read())
    wanted = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in ('history_date_basis_census', 'history_date_basis_summary')]
    if len(wanted) != 2:
        return None
    ns = {}
    exec(compile(ast.Module(body=wanted, type_ignores=[]), FORECAST, 'exec'), ns)
    return ns


def month(basis=None, vms=None):
    meta = {'ProcessedDays': 30}
    if basis:
        meta['DateBasis'] = basis
    return {'Metadata': meta, 'MonthlyWorkloadAnalysis': vms or {}}


def vm(profiles, ids=None, side=None, basis=None):
    block = {'DailyProfileSeries': {p: {'2026-10-01': 1.0} for p in profiles}}
    if ids:
        block['DailyProfileSeriesDefinition'] = ids
    if side:
        block['DailyProfileSeriesByDefinition'] = side
    if basis:
        block['DateBasis'] = basis
    return block


ZONE = 'operating:Africa/Johannesburg'


@unittest.skipIf(functions() is None, 'nfit-forecast source with the census not found')
class HistoryBasisCensusTest(unittest.TestCase):

    def setUp(self):
        ns = functions()
        self.census, self.summary = ns['history_date_basis_census'], ns['history_date_basis_summary']

    def test_a_history_written_before_v10_is_stated_by_nothing_new(self):
        history = {'2026-08': month(vms={'A': vm(['G1'])}), '2026-09': month(vms={'A': vm(['G1'])})}
        c = self.census(history)
        self.assertEqual(c['monthsByBasis'], {'recorded': 2})
        self.assertEqual(c['seriesWithMixedDefinitions'], 0)
        self.assertEqual(self.summary(c), (None, None))

    def test_months_on_both_bases_are_counted_and_the_series_stated_mixed(self):
        history = {'2026-09': month(vms={'A': vm(['G1', 'O1'])}),
                   '2026-10': month(ZONE, {'A': vm(['G1', 'O1'], ids={'G1': 'a' * 16, 'O1': 'b' * 16})}),
                   '2026-11': month(ZONE, {'A': vm(['G1', 'O1'], ids={'G1': 'a' * 16, 'O1': 'b' * 16})})}
        c = self.census(history)
        self.assertEqual(c['monthsByBasis'], {'recorded': 1, ZONE: 2})
        self.assertEqual(c['series'][('A', 'G1')], {'bases': {'recorded': 1, ZONE: 2}, 'definitions': ['a' * 16, 'recorded']})
        self.assertEqual(c['seriesWithMixedDefinitions'], 2)
        meta, line = self.summary(c)
        self.assertEqual(meta, {'monthsByBasis': {ZONE: 2, 'recorded': 1}, 'seriesWithMixedDefinitions': 2})
        self.assertEqual(line, 'History date basis: 2 month(s) on operating days (Africa/Johannesburg), 1 on recorded dates; '
                               '2 daily series span more than one measurement definition (all their months are used)')

    def test_one_definition_throughout_is_not_mixed(self):
        history = {'2026-10': month(ZONE, {'A': vm(['G1'], ids={'G1': 'a' * 16})}),
                   '2026-11': month(ZONE, {'A': vm(['G1'], ids={'G1': 'a' * 16})})}
        c = self.census(history)
        self.assertEqual(c['seriesWithMixedDefinitions'], 0)
        self.assertEqual(self.summary(c)[0]['monthsByBasis'], {ZONE: 2})

    def test_a_carried_lpar_and_a_side_block_count(self):
        history = {'2026-10': month(ZONE, {'A': vm(['G1'], ids={'G1': 'a' * 16}, side={'c' * 16: {'G1': {}}}),
                                           'B': vm(['G1'], basis='recorded')}),
                   '2026-11': month(ZONE, {'B': vm(['G1'], ids={'G1': 'a' * 16})})}
        c = self.census(history)
        self.assertEqual(c['series'][('A', 'G1')]['definitions'], ['a' * 16, 'c' * 16], 'a side block is another definition')
        self.assertEqual(c['series'][('B', 'G1')]['bases'], {'recorded': 1, ZONE: 1}, 'a carried LPAR is on recorded dates')
        self.assertEqual(c['seriesWithMixedDefinitions'], 2)


if __name__ == '__main__':
    unittest.main()
