#!/usr/bin/env python3
# ==============================================================================
# Backfill of ceiling evidence into stored event occurrences (v10 D-049),
# end to end on the synthetic system of member_exposure_test: an event on
# 10 September in twelve days of data, written with --update-history. The
# ceiling evidence and kind are then taken out of the stored occurrences, as
# history written before them lacks them, the snapshot's definitions removed
# (written before they were stated) and one raw maximum changed. Then:
#   - --update-history --backfill-ceiling-evidence gives every occurrence near
#     its ceiling the evidence it was first written with, noting that it was
#     read on today's definitions; the changed occurrence is unassessed, with
#     the reason; nothing else in the month changes;
#   - a second run changes nothing (the month file is identical);
#   - without the option, nothing is measured again;
#   - where the measurement fails (the engine exits with an error on the
#     backfill's pass), the occurrences are left as they were, never marked
#     unassessed.
# ==============================================================================
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import member_exposure_test as M
import event_window_test as E

ADDED = ('ceiling_evidence', 'ceiling_kind')


def without(month, keys=ADDED):
    """The month with the given occurrence fields and the update time taken out."""
    out = json.loads(json.dumps(month))
    out.get('Metadata', {}).pop('LastUpdated', None)
    out.pop('_metadata', None)                            # stamped on every write of history
    for snap in out.get('SeasonalEventSnapshots', {}).values():
        for occ in snap.get('results', {}).get('OccurrencePeaks', []):
            for key in keys:
                occ.pop(key, None)
    return out


@unittest.skipUnless(M.perl_ready(), 'perl with JSON and List::MoreUtils needed')
class CeilingEvidenceBackfillTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.fixture = M.MemberExposureTests
        cls.fixture.roots = []
        M.DAYS = 12
        try:
            cls.root = cls.fixture.make_root()
        finally:
            M.DAYS = 2
        with open(os.path.join(cls.root, 'etc', 'nfit.seasonality.cfg'), 'w') as fh:
            fh.write(E.EVENT % ('predictive_peak', '2026-09-10:2026-09-10', 3, 1, 1))
        cls.path = os.path.join(cls.root, 'history', M.SERIAL, 'nfit.hist.2026-09.json')
        cls.fixture.run_profile(cls.root, '--update-history', '--min-history-days', '1', '--force')
        cls.written = cls.month()

        # History as written before the evidence: no evidence or kind, no stated definitions, one raw maximum changed.
        old = json.loads(json.dumps(cls.written))
        snap = old['SeasonalEventSnapshots']['ev']
        snap.pop('definitions', None)
        near = [o for o in snap['results']['OccurrencePeaks'] if 'ceiling_evidence' in o]
        for occ in snap['results']['OccurrencePeaks']:
            for key in ADDED:
                occ.pop(key, None)
        cls.changed = (near[0]['vm'], near[0]['profile'])
        near[0]['raw_peak_value'] = near[0]['raw_peak_value'] - 0.01
        cls.before = old
        with open(cls.path, 'w') as fh:
            json.dump({'2026-09': old}, fh)

        cls.plain = cls.fixture.run_profile(cls.root, '--update-history', '--min-history-days', '1')
        cls.after_plain = cls.month()
        cls.first = cls.fixture.run_profile(cls.root, '--update-history', '--min-history-days', '1', '--backfill-ceiling-evidence')
        cls.after = cls.month()
        with open(cls.path, 'rb') as fh:
            cls.bytes_first = fh.read()
        cls.second = cls.fixture.run_profile(cls.root, '--update-history', '--min-history-days', '1', '--backfill-ceiling-evidence')
        with open(cls.path, 'rb') as fh:
            cls.bytes_second = fh.read()

        # The engine fails: an occurrence that lacks evidence keeps lacking it.
        month = json.loads(cls.bytes_second)
        occ = next(o for o in month['2026-09']['SeasonalEventSnapshots']['ev']['results']['OccurrencePeaks']
                   if o.get('ceiling_evidence', {}).get('status') == 'assessed')
        cls.failed_key = (occ['vm'], occ['profile'])
        for key in ADDED:
            occ.pop(key, None)
        with open(cls.path, 'w') as fh:
            json.dump(month, fh)
        engine = os.path.join(cls.root, 'nfit')
        os.rename(engine, engine + '.real')
        try:
            with open(engine, 'w') as fh:
                # Fails the backfill's own pass only; every other call reaches the engine.
                fh.write('#!/bin/sh\ncase "$*" in *CeilingEvidence*) exit 2 ;; esac\nexec "%s.real" "$@"\n' % engine)
            os.chmod(engine, 0o755)
            cls.failing = cls.fixture.run_profile(cls.root, '--update-history', '--min-history-days', '1', '--backfill-ceiling-evidence')
        finally:
            os.replace(engine + '.real', engine)
        cls.after_failure = cls.month()

    @classmethod
    def tearDownClass(cls):
        cls.fixture.tearDownClass()

    @classmethod
    def month(cls):
        with open(cls.path) as fh:
            return json.load(fh)['2026-09']

    def occurrences(self, month):
        return {(o['vm'], o['profile']): o for o in month['SeasonalEventSnapshots']['ev']['results']['OccurrencePeaks']}

    def test_the_first_write_has_evidence_near_the_ceiling(self):
        near = [o for o in self.occurrences(self.written).values() if 'ceiling_evidence' in o]
        self.assertTrue(near, 'the fixture has occurrences near their ceiling')
        self.assertTrue(all(o['ceiling_evidence']['status'] == 'assessed' for o in near))

    def test_without_the_option_nothing_is_measured_again(self):
        self.assertEqual(without(self.after_plain), without(self.before))
        self.assertFalse(any('ceiling_evidence' in o for o in self.occurrences(self.after_plain).values()))

    def test_the_backfill_restores_the_evidence_first_written(self):
        self.assertIn('Ceiling evidence:', self.first.stderr)
        written, after = self.occurrences(self.written), self.occurrences(self.after)
        for key, occ in written.items():
            if 'ceiling_evidence' not in occ or key == self.changed:
                self.assertEqual('ceiling_evidence' in after[key], 'ceiling_evidence' in occ, key)
                continue
            got = dict(after[key]['ceiling_evidence'])
            self.assertEqual(got.pop('basis_note'), 'the stored occurrence states no profile definitions: read on the definitions in force')
            self.assertEqual(got, occ['ceiling_evidence'], key)
            self.assertEqual(after[key]['ceiling_kind'], occ['ceiling_kind'], key)

    def test_an_occurrence_not_reproduced_is_unassessed_with_the_reason(self):
        evidence = self.occurrences(self.after)[self.changed]['ceiling_evidence']
        self.assertEqual((evidence['status'], evidence['reason']), ('unassessed', 'the raw maximum is not reproduced'))
        self.assertNotIn('ceiling_kind', self.occurrences(self.after)[self.changed])

    def test_nothing_else_in_the_month_changes(self):
        self.assertEqual(without(self.after), without(self.before))

    def test_a_second_run_changes_nothing(self):
        self.assertEqual(self.bytes_first, self.bytes_second)
        self.assertIn('no stored occurrence near its ceiling can be given ceiling evidence', self.second.stderr)

    def test_a_failed_measurement_leaves_the_occurrences_as_they_were(self):
        self.assertIn('left as they were (the measurement failed)', self.failing.stderr)
        self.assertNotIn('ceiling_evidence', self.occurrences(self.after_failure)[self.failed_key])


if __name__ == '__main__':
    unittest.main(verbosity=2)
