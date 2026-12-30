#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/history_dates_test.py
# PURPOSE  : --update-history with --startdate, --enddate or --enddate-clamp
#            (30 December 2026): the dates limit the months that are written. Two
#            LPARs, 1 January to 20 April 2026, three events.
#              1. a new history: the month of the dates alone, or up to the clamped
#                 month-end, with the measurements of an update without dates: days,
#                 occurrences, and baselines that begin in the month before;
#              2. a history that is there: every other file stays byte for byte,
#                 with --force, growth figures, ceiling evidence, PhysB and pools;
#              3. dates inside a month: a new month holds those days, an occurrence
#                 that ends later waits, and a later update completes the month. A
#                 stored month is not cut down to the dates;
#              4. the batch runner writes complete months; without dates the whole
#                 cache is taken, as before.
# USAGE    : python3 test/history_dates_test.py
# ==============================================================================
import glob
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta

import member_exposure_test as M
from event_date_changes_test import ROOT, perl_ready
from history_remeasure_test import RemeasureSite, SYSTEM, differing, measured

JAN, FEB, MAR, APR = ALL = tuple(f'2026-0{n}' for n in range(1, 5))
SALE = {f'2026-{d}' for d in ('01-28', '01-29', '01-30', '02-25', '02-26', '02-27', '03-25', '03-26', '03-27')}
IN_FEB = ('--startdate', '2026-02-01', '--enddate', '2026-02-28')
CLAMP = ('--enddate-clamp', 'last-complete-month-end')


class DatesSite(RemeasureSite):

    def update(self, *flags, status=0, runs='--update-history'):
        r = subprocess.run(['./nfit-profile', '--nmondir', f'stage/{SYSTEM}', '--runq-perc-behavior=match', runs, *flags], cwd=self.dir, env=self.env,
                           capture_output=True, text=True, timeout=600)
        if r.returncode != status:
            raise AssertionError(r.stdout[-1500:] + r.stderr[-3000:])
        return r.stdout + r.stderr

    def file(self, month):
        return os.path.join(self.dir, 'history', SYSTEM, f'nfit.hist.{month}.json')

    def edit(self, month, change):
        with open(self.file(month)) as fh:
            data = json.load(fh)
        change(data[month])
        with open(self.file(month), 'w') as fh:
            json.dump(data, fh)

    def changed(self, before):
        now = self.partitions()
        return {name[10:17] for name in set(now) | set(before) if now.get(name) != before.get(name)}


@unittest.skipUnless(perl_ready(), 'perl with JSON and List::MoreUtils needed')
class HistoryDatesTests(unittest.TestCase):

    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix='history-dates-')
        M.MemberExposureTests.roots = []
        base = DatesSite(cls.tmp)
        os.makedirs(os.path.join(base.dir, 'input'))
        for vm, high in (('app1', 1.2), ('app2', 3.9)):                     # app2 works at its four VPs in a sale
            with open(os.path.join(base.dir, 'input', f'{vm}.nmon'), 'w') as fh:
                fh.write(f'AAA,host,{vm}\nAAA,SerialNumber,{SYSTEM}\nBBBL,04,VP,4\nBBBL,06,SMT,8\nBBBL,07,Capped,0\nBBBL,18,Pool,8\n')
                for i in range(110 * 48):
                    t = datetime(2026, 1, 1) + timedelta(minutes=30 * i)
                    use = high if f'{t:%Y-%m-%d}' in SALE else 0.4 + ((t.hour * 7 + t.day) % 11) / 20
                    fh.write(f'ZZZZ,T{i + 1:05d},{t:%H:%M:%S,%d-%b-%Y}\nLPAR,T{i + 1:05d},{use:.2f},0,0,0,2\nPROC,T{i + 1:05d},{1 + t.hour % 3}\n')
        base.run('./nfit-stage-nmon', '--srcdir', 'input')
        cls.stage = os.path.join(base.dir, 'stage')
        cls.whole = cls.site()                                              # without dates: the control
        for model in ('--decay-over-states', '--enable-windowed-decay'):
            cls.whole.update(runs=model)
        cls.said = cls.whole.update('--min-history-days', '15')
        cls.control = cls.whole.history()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)
        while M.MemberExposureTests.roots:
            shutil.rmtree(M.MemberExposureTests.roots.pop(), ignore_errors=True)

    @classmethod
    def site(cls, history=False):
        site = DatesSite(cls.tmp, cls.stage)
        site.calendar()
        if history:
            shutil.copytree(os.path.join(cls.whole.dir, 'history'), os.path.join(site.dir, 'history'))
        return site

    def same(self, month, stored):
        a, b = measured(stored), measured(self.control[month])
        for record in (r for x in (a, b) for e in x['SeasonalEventSnapshots'].values() for r in e['results'].get('OccurrencePeaks') or []):
            record.pop('manifest_fingerprint', None)                        # the runner gives no --runq-perc-behavior
        self.assertEqual(differing(a, b), [], month)

    def test_without_dates_the_whole_cache(self):
        self.assertEqual(tuple(self.control), ALL)
        self.assertNotIn('Dates of this update', self.said)
        # The dates of the capture itself, or beyond it, limit nothing.
        site = self.site(history=True)
        before = site.partitions()
        site.update('--startdate', '2025-12-01', '--enddate', '2026-12-31', '--min-history-days', '15')
        self.assertEqual(site.changed(before), set())

    def test_a_new_history(self):
        for dates, months, said in ((IN_FEB, (FEB,), '2026-02-01 - 2026-02-28'), (CLAMP, (JAN, FEB, MAR), '2026-01-01 - 2026-03-31'),
                                    (('--startdate', '2026-03-01'), (MAR, APR), '2026-03-01 - 2026-04-20'),
                                    (('--enddate', '2026-04-19', *CLAMP, '--startdate', '2026-02-01'), (FEB, MAR), '2026-02-01 - 2026-03-31')):
            with self.subTest(dates=dates):
                site = self.site()
                out = site.update('--force', '--min-history-days', '15', *dates)
                stored = site.history()
                self.assertEqual(tuple(stored), months)
                self.assertIn(f'Dates of this update: {said}\n', out)
                for month in set(ALL) - set(months):
                    self.assertIn(f'{month} is outside these dates: not changed', out)
                for month in months:
                    self.same(month, stored[month])
        self.assertEqual(set(self.control[FEB]['SeasonalEventSnapshots']), {'sale', 'trend', 'early'})     # 'early' has its baseline in January

    def test_the_other_months_stay_byte_for_byte(self):
        site = self.site(history=True)
        before = site.partitions()
        self.assertIn('Forcing re-processing of 2026-02', site.update('--force', *IN_FEB))
        self.assertEqual(site.changed(before), {FEB})
        self.same(FEB, site.history()[FEB])
        # Nothing to do within the dates.
        before = site.partitions()
        self.assertIn('No new months to process within these dates', site.update(*IN_FEB))
        self.assertEqual(site.changed(before), set())

    def test_growth_figures(self):
        site = self.site(history=True)
        for model in ('--decay-over-states', '--enable-windowed-decay'):
            site.update('--startdate', '2026-03-01', '--enddate', '2026-03-31', runs=model)
        before = site.partitions()
        site.update(*IN_FEB)
        self.assertEqual(site.changed(before), set())
        # An analysis of the whole of March is not one of the days asked for.
        def half(month):
            month['Metadata']['ProcessedEndDate'], month['Metadata']['ProcessedDays'] = '2026-03-20', 20
        cut = self.site(history=True)
        shutil.copy2(os.path.join(site.dir, 'stage', SYSTEM, '.nfit.cache.results'), os.path.join(cut.dir, 'stage', SYSTEM))
        cut.edit(MAR, half)
        cut.update('--startdate', '2026-03-01', '--enddate', '2026-03-20')
        site.update('--startdate', '2026-03-01', '--enddate', '2026-03-31')
        growth = [any('growthRationale' in vm for vm in s.history()[MAR]['MonthlyWorkloadAnalysis'].values()) for s in (cut, site)]
        self.assertEqual((growth, site.changed(before)), ([False, True], {MAR}))

    def test_ceiling_evidence(self):
        site = self.site(history=True)

        def without(month):
            found = [r for event in month['SeasonalEventSnapshots'].values() for r in event['results'].get('OccurrencePeaks') or [] if r.pop('ceiling_evidence', None)]
            self.assertTrue(found)
        for month in (FEB, MAR):
            site.edit(month, without)
        before = site.partitions()
        site.update('--backfill-ceiling-evidence', *IN_FEB)
        self.assertEqual(site.changed(before), {FEB})
        site.update('--backfill-ceiling-evidence')
        self.assertEqual(site.changed(before), {FEB, MAR})

    def test_busy_capacity_and_pool_records(self):
        root = M.MemberExposureTests.make_root()
        M.MemberExposureTests.run_profile(root, '--update-history', '--min-history-days', '1', '--force', '--no-physb-history', '--no-pool-history')
        before = M.MemberExposureTests.raw(root)
        for dates in (('--startdate', '2026-09-02'), ('--enddate', '2026-09-01')):
            for more in ((), ('--force',)):
                r = M.MemberExposureTests.run_profile(root, '--update-history', '--min-history-days', '1', *dates, *more)
                self.assertIn('2026-09 is stored for 2026-09-01 to 2026-09-02, and these dates hold only a part of that: not changed', r.stderr)
                self.assertEqual(M.MemberExposureTests.raw(root), before)
        M.MemberExposureTests.run_profile(root, '--update-history', '--min-history-days', '1', '--enddate', '2026-09-02')
        month = json.loads(M.MemberExposureTests.raw(root))[M.MONTH]
        self.assertTrue(month['MemberExposure'] and month['PoolHistory'] and month['MonthlyWorkloadAnalysis']['vmA']['PhysBMetrics'])

    def test_dates_inside_a_month(self):
        # A stored month is kept, with --force too.
        site = self.site(history=True)
        before = site.partitions()
        out = site.update('--force', '--startdate', '2026-02-10', '--enddate', '2026-03-20')
        for month, last in ((FEB, '28'), (MAR, '31')):
            self.assertIn(f'{month} is stored for {month}-01 to {month}-{last}, and these dates hold only a part of that: not changed', out)
        self.assertEqual(site.changed(before), set())
        # A new month holds the days asked for. The sale of 25 to 27 March ends after them.
        site = self.site()
        out = site.update('--force', '--startdate', '2026-02-10', '--enddate', '2026-03-26')
        self.assertIn('2026-02 has 19 staged day(s) within these dates, and a new month needs 21: not added', out)
        self.assertIn("'sale' 2026-03-25 to 2026-03-27 ends after the dates of this update (2026-03-26): not measured", out)
        month = site.history()[MAR]
        self.assertEqual((tuple(site.history()), month['Metadata']['ProcessedStartDate'], month['Metadata']['ProcessedEndDate'], set(month['SeasonalEventSnapshots'])),
                         ((MAR,), '2026-03-01', '2026-03-26', {'early'}))
        days = month['MonthlyWorkloadAnalysis']['app1']['DailyProfileSeries']['G3-95W15']
        whole = self.control[MAR]['MonthlyWorkloadAnalysis']['app1']['DailyProfileSeries']['G3-95W15']
        self.assertEqual(days, {d: v for d, v in whole.items() if d <= '2026-03-26'})
        # Later, up to the end of the month: as if it had been measured at once.
        site.update('--force', '--startdate', '2026-02-10', '--enddate', '2026-03-31')
        self.same(MAR, site.history()[MAR])

    def test_the_batch_runner(self):
        site = self.site()
        path = os.path.join(site.dir, 'etc', 'nfit.seasonality.cfg')
        with open(path) as fh:
            text = fh.read()
        with open(path, 'w') as fh:
            fh.write(text.replace('min_history_days = 21', 'min_history_days = 15'))        # April has 20 days
        os.makedirs(os.path.join(site.dir, 'scripts'))
        shutil.copy2(os.path.join(ROOT, 'scripts', 'run-nfit-cycle-parallel'), os.path.join(site.dir, 'scripts'))
        r = subprocess.run(['bash', 'scripts/run-nfit-cycle-parallel', '--stage', os.path.join(site.dir, 'stage'), '--cycle', os.path.join(site.dir, 'cycle'),
                            '--update-history'], cwd=site.dir, env=site.env, capture_output=True, text=True, timeout=800)
        self.assertEqual(r.returncode, 0, r.stdout[-1500:] + r.stderr[-1500:])
        self.assertEqual(tuple(site.history()), (JAN, FEB, MAR))
        for month, stored in site.history().items():
            self.same(month, stored)


if __name__ == '__main__':
    unittest.main(verbosity=2)
