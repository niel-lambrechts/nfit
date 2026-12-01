#!/usr/bin/env python3
# ==============================================================================
# Tests for dev/seasonal-reader-compare (v10 D-052 acceptance): the pool-minute
# reconciliation against the ceiling evidence, the population kinds, and the
# evidence and model-target extraction from a run's stored proposal.
# ==============================================================================
import importlib.machinery
import importlib.util
import json
import shutil
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


def load():
    loader = importlib.machinery.SourceFileLoader('seasonal_reader_compare', str(REPO / 'dev' / 'seasonal-reader-compare'))
    spec = importlib.util.spec_from_loader('seasonal_reader_compare', loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


R = load()


def occ(kind, at95, pool=None, status='assessed'):
    ev = {'version': 1, 'status': status, 'minutes_at_95': at95}
    if pool is not None:
        ev['pool_minutes'] = pool
    return {'vm': 'v', 'profile': 'P', 'ceiling_kind': kind, 'ceiling_evidence': ev}


class SeasonalReaderCompareTests(unittest.TestCase):

    def test_population_kinds(self):
        self.assertEqual([R.kind_of(p) for p in ('online+no-weekends', 'batch+no-weekends', 'none', 'online', None)],
                         ['weekday-only', 'weekday-only', 'all days', 'all days', 'all days'])

    def test_reconciliation_compares_like_with_like(self):
        folder = Path(tempfile.mkdtemp(prefix='src-'))
        self.addCleanup(lambda: shutil.rmtree(folder, ignore_errors=True))
        peaks = [occ('virtual processors', 30, {'open': 20, 'contested': 10, 'alone': 0, 'unknown': 0}),
                 occ('virtual processors', 30, {'open': 40, 'contested': 0, 'alone': 0, 'unknown': 5}),
                 occ('virtual processors', 30, {'open': 10, 'contested': 0, 'alone': 0, 'unknown': 0}),
                 occ('virtual processors', 30),
                 occ('entitlement', 30, {'open': 1, 'contested': 0, 'alone': 0, 'unknown': 0}),
                 occ('virtual processors', 30, {'open': 1}, status='unassessed')]
        (folder / 'nfit.hist.2026-09.json').write_text(json.dumps(
            {'2026-09': {'SeasonalEventSnapshots': {'ev': {'results': {'OccurrencePeaks': peaks}}}}}))
        got = R.reconciliation(folder)
        self.assertEqual({k: got[k] for k in ('compared', 'equal', 'poolMore', 'poolLess', 'withoutPoolMinutes')},
                         {'compared': 3, 'equal': 1, 'poolMore': 1, 'poolLess': 1, 'withoutPoolMinutes': 1})
        self.assertEqual(got['medianRatio'], 1.0)

    def test_evidence_and_model_targets_from_a_proposal(self):
        members = {'v': {'planningProfile': 'O3-95W15',
                         'eventEvidence': {'online+no-weekends': {'verdict': 'insufficient', 'profiles': ['O3-95W15'], 'usableWindows': 0},
                                           'none': {'verdict': 'noCompetition', 'profiles': ['G3-95W15'], 'usableWindows': 3}},
                         'profiles': {'O3-95W15': {'cutProtection': {'target': 1.6, 'population': 'online+no-weekends'},
                                                   'tierFloor': {'own': 1.2, 'floor': 1.6, 'demand': 1.5, 'withheld': False}},
                                      'G3-95W15': {}}}}
        self.assertEqual(R.evidence_by_population(members)[('v', 'none')]['verdict'], 'noCompetition')
        self.assertEqual(R.model_targets(members), {('v', 'O3-95W15'): (1.2, 1.5, False)},
                         "the tier-floor record's own value and demand, not the cut-protection target")
        self.assertEqual(R.population_of_profile(members, 'v', 'O3-95W15'), 'online+no-weekends')
        self.assertEqual(R.population_of_profile(members, 'v', 'G3-95W15'), 'none')

    def test_borrowing_relied_on_is_counted_where_the_floor_is_withheld(self):
        doc = {'members': {
            'a': {'planningProfile': 'O1', 'profiles': {'O1': {'tierFloor': {'withheld': True}}},
                  'eventWindow': {'borrowingReliedOn': 0.9}, 'capacityPlan': {'borrowingReliedOn': 0.9}},
            'b': {'planningProfile': 'O1', 'profiles': {'O1': {'tierFloor': {'withheld': True}}}, 'capacityPlan': {'borrowingReliedOn': 0.5}},
            'c': {'planningProfile': 'O1', 'profiles': {'O1': {'tierFloor': {'withheld': True}}}},
            'd': {'planningProfile': 'G3', 'profiles': {'G3': {'tierFloor': {'withheld': False}}}, 'capacityPlan': {}}},
            'context': {'capacityPlan': {'pools': [{'reliedOn': 1.4, 'verdict': 'fits'}, {'reliedOn': 0, 'verdict': 'fits'}]}}}
        got = R.borrowing(doc)
        self.assertEqual({k: got[k] for k in ('floorWithheld', 'reliedInEventWindow', 'reliedInCapacityPlan', 'reliedNowhere', 'reliedCores')},
                         {'floorWithheld': 3, 'reliedInEventWindow': 1, 'reliedInCapacityPlan': 2, 'reliedNowhere': 1, 'reliedCores': 1.4})
        self.assertEqual((got['pools'], got['poolsReliedOnCores'], got['poolVerdicts']), (2, 1.4, {'fits': 2}))


if __name__ == '__main__':
    unittest.main()
