#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/history_remeasure_refused_test.py
# PURPOSE  : --remeasure-history, what it cannot show (29 December 2026; the fixture is
#            that of history_remeasure_test.py). Refused by name, and kept as stored:
#              1. days without readings, cut off, or without the hours after midnight or
#                 the day before; months staged for fewer or more days, or not stored;
#                 LPARs that are not staged; profiles defined otherwise now.
#            Withheld, with its recommendation, until its days are staged:
#              2. an occurrence that cannot be measured again; one with other exclusions.
# USAGE    : python3 test/history_remeasure_refused_test.py
# ==============================================================================
import pathlib
import unittest
from datetime import datetime, timedelta

from history_remeasure_test import FEB, RemeasureCase, measured, perl_ready


@unittest.skipUnless(perl_ready(), 'perl with JSON and List::MoreUtils needed')
class HistoryRemeasureRefusedTests(RemeasureCase):

    def refused(self, data, *texts, months=FEB):
        site = self.new(data, self.old)
        before = site.files()
        r = site.remeasure('--remeasure-history', months, '--remeasure-apply')
        self.assertEqual((r.returncode, site.files()), (1, before), r.stdout + r.stderr[-1500:])
        for text in texts:
            self.assertIn(text, r.stdout)
        self.assertNotIn('delete', r.stdout)

    def test_days_that_are_missing_or_cut_off(self):
        def without(what):
            return [r for r in self.good if not (r[1] == 'app1' and what(r[0]))]
        self.refused(without(lambda t: f'{t:%m-%d}' == '02-12'), 'app1: refused, kept as stored: 2026-02-11 has 12 of 24 readings now (stored: complete); 2026-02-12 has no readings now; 2026-02-13 needs the readings of the day before it',
                     'Nothing else to correct: the history stays as it is.')
        self.refused(without(lambda t: f'{t:%m-%d}' == '02-12' and t.hour >= 9), 'app1: refused, kept as stored: 2026-02-12 has 2 of 18 readings now (stored: complete); 2026-02-13 needs')
        self.refused(without(lambda t: 11 <= t.day <= 20 and t.month == 2), 'has no readings now; ', 'more days')

    def test_the_hours_after_midnight_and_the_day_before(self):
        # The night profiles' last day of February ends on 1 March; the smoothing of the first day needs 31 January.
        self.refused([r for r in self.good if r[0] < datetime(2026, 3, 1)], 'app1: refused, kept as stored: 2026-02-28 has 12 of 24 readings now (stored: complete)')
        self.refused([r for r in self.good if r[0] >= datetime(2026, 2, 1)], 'app1: refused, kept as stored: 2026-02-01 needs the readings of the day before it')

    def test_months_that_are_not_staged_as_they_are_stored(self):
        self.refused([r for r in self.good if r[0] >= datetime(2026, 2, 10)], '2026-02: refused: it is stored for 2026-02-01 to 2026-02-28, and staged for 2026-02-10 to 2026-02-28.')
        self.refused([r for r in self.good if r[0] >= datetime(2026, 3, 1)], '2026-02: refused: it is not in the staged data (2026-03-01 to 2026-03-31).')
        self.refused(self.good, '2025-12: refused: history holds no analysis of it.', months='2025-12')
        # Stored while February was not complete: an update without dates, as one with the month-end clamp does not write it.
        site = self.new([r for r in self.wrong if r[0] < datetime(2026, 2, 25)])
        site.run('./nfit-profile', '--nmondir', 'stage/SYNS001', '--runq-perc-behavior=match', '--update-history', '--force')
        site.put(self.good)
        r = site.remeasure('--remeasure-history', FEB)
        self.assertEqual(r.returncode, 1)
        self.assertIn('it is staged for more days (2026-02-01 to 2026-02-28) than it is stored for (2026-02-01 to 2026-02-24). Run --update-history first', r.stdout)

    def test_an_lpar_that_is_not_staged_and_one_that_is_refused_stay(self):
        # app3 had a second recording as well, and its own has a gap; app2 is not staged at all.
        wrong = self.wrong + [(t + timedelta(minutes=10), vm, round(use + 0.35, 2), q) for t, vm, use, q in self.good if vm == 'app3' and f'{t:%m-%d}' == '02-20']
        old = self.new(wrong)
        old.measure()
        site = self.new([r for r in self.good if r[1] == 'app1' or (r[1] == 'app3' and not (f'{r[0]:%m-%d}' == '02-20' and r[0].hour >= 9))], old)
        r = site.remeasure('--remeasure-history', FEB, '--remeasure-apply')
        self.assertEqual(r.returncode, 1, r.stderr[-1500:])
        self.assertIn('app3: refused, kept as stored: 2026-02-20 has', r.stdout)
        self.assertIn('1 LPAR not in the staged data, kept as stored: app2', r.stdout)
        was, now = (s.history()[FEB]['MonthlyWorkloadAnalysis'] for s in (old, site))
        for vm in ('app2', 'app3'):
            self.assertSame(was[vm], now[vm])
        self.assertSame(measured(site.history()[FEB])['MonthlyWorkloadAnalysis']['app1'], measured(self.control[FEB])['MonthlyWorkloadAnalysis']['app1'])

    def test_a_profile_that_is_defined_otherwise_now(self):
        site = self.new(self.good, self.old)
        path = pathlib.Path(site.dir, 'etc', 'nfit.profiles.cfg')
        text = path.read_text()
        start = text.index('[G3-95W15]')
        path.write_text(text[:start] + text[start:].replace('-p 95', '-p 94', 1))
        before = site.files()
        r = site.remeasure('--remeasure-history', FEB, '--remeasure-apply')
        self.assertEqual((r.returncode, site.files()), (1, before), r.stderr[-1500:])
        self.assertIn('app1: refused, kept as stored: G3-95W15 is defined otherwise now than when the month was measured', r.stdout)

    def test_an_occurrence_that_cannot_be_measured_again_is_withheld(self):
        # The occurrence of 4 March was compared with 28 February, a day of the corrected month; it is not staged itself.
        site, said = self.corrected(data=[r for r in self.good if r[0] < datetime(2026, 3, 3)])
        reason = 'it was measured from 2026-02-28 to 2026-03-05, and the staged data hold 2026-01-01 to 2026-03-02'
        self.assertIn(f'early 2026-03: withheld for app1: {reason}', said)
        self.assertIn('early 2026-02: measured again for app1', said)
        old, now = (s.history()['2026-03']['SeasonalEventSnapshots']['early'] for s in (self.old, site))
        self.assertSame(old['results'], now['results'])                # kept as it was measured
        self.assertEqual((list(now['observationsWithheld']), now['observationsWithheld']['app1']['reason']), (['app1'], reason))
        site.put(self.good)
        plan = site.forecast()
        row = plan['early', 'row']
        self.assertEqual((row['app1']['Flags'], plan['early', 'plan']['app1']['Action']), ('[EVENT_DATA_CORRECTED]', 'withheld'))
        self.assertIn('event data corrected', plan['early', 'plan']['app1']['Unresolved'])
        self.assertIn('Withheld: readings the event was measured from were corrected after it was measured.', row['app1']['Action'])
        self.assertIn('Run --remeasure-history 2026-02 with every reading from 2026-02-28 to 2026-03-05 staged, before changing the allocation.', row['app1']['Action'])
        self.assertNotIn('EVENT_DATA_CORRECTED', row['app2']['Flags'])
        self.assertNotEqual(plan['early', 'plan']['app2']['Action'], 'withheld')
        self.assertNotIn('EVENT_DATA_CORRECTED', plan['sale', 'row']['app1']['Flags'])
        # A repeat says so again.
        self.assertIn('measured from readings that have been corrected since for 1 LPAR', site.forecast()['log'])
        # With the days staged: measured again, and the plan is that of the control.
        r = site.remeasure('--remeasure-history', FEB, '--remeasure-apply')
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        self.assertIn('early 2026-03: measured again for app1', r.stdout)
        for month, data in site.history().items():
            self.assertSame(measured(data), measured(self.control[month]))
        plan = site.forecast()
        self.assertEqual([plan['early', 'plan']['app1'][k] for k in ('Plan EC', 'Action')], [self.control_plan['early', 'plan']['app1'][k] for k in ('Plan EC', 'Action')])

    def test_excluded_days(self):
        # The same exclusions then and now: the occurrences are measured with them. Others now: withheld.
        exclude = 'exclude_dates = app1:2026-02-25:2026-02-25\n'
        old, clean = self.new(self.wrong), self.new(self.good)
        for site in (old, clean):
            site.calendar(exclude)
            site.measure()
        site = self.new(self.good, old)
        site.calendar(exclude)
        r = site.remeasure('--remeasure-history', FEB, '--remeasure-apply')
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        self.assertSame(measured(site.history()[FEB]), measured(clean.history()[FEB]))
        site = self.new(self.good, old)
        r = site.remeasure('--remeasure-history', FEB, '--remeasure-apply')
        self.assertIn('sale 2026-02: withheld for app1: its profiles or exclusions are defined otherwise now', r.stdout)


if __name__ == '__main__':
    unittest.main(verbosity=2)
