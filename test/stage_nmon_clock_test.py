#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/stage_nmon_clock_test.py
# PURPOSE  : The clock nfit-stage-nmon states for NMON captures (29 December
#            2026), through the complete programs, on synthetic captures.
#            - a capture recorded with "nmon -G" says so (the AAA,gmt line, the -G
#              option in AAA,command) and is staged as UTC; any other is local time,
#              whatever the clock of the machine that stages it;
#            - a capture that contradicts itself, and a system with captures of
#              both kinds, are refused, and the cache stays;
#            - nfit-profile reads UTC captures on the site's clock: operating hours,
#              days, months and event dates are those of the same readings staged
#              from InfluxDB, and those of a local recording.
# USAGE    : python3 test/stage_nmon_clock_test.py
# ==============================================================================
import csv
import glob
import json
import os
import re
import subprocess
import time
import unittest
from datetime import datetime, timedelta

from stage_nmon_runq_test import CPU, QUEUE, StagingCase, capture

COMMAND = 'AAA,command,/usr/bin/topas_nmon -f -t -s 60 -c 1440 -youtput_dir=/tmp -ystart_time=09:00:00,Jun01,2026'
ZONE = 'Africa/Johannesburg'           # two hours ahead of GMT, all year


def said(text, *lines):
    """A capture with more AAA lines, after its first."""
    head, _, rest = text.partition('\n')
    return '\n'.join([head, *lines, rest])


class ClockTests(StagingCase):

    def manifest(self, serial='DEMO001'):
        with open(os.path.join(self.dir, 'stage', serial, '.nfit.cache.manifest')) as fh:
            return dict(line.rstrip('\n').split(': ', 1) for line in fh)

    def clock(self, *lines, **more):
        self.setUp()
        self.write(said(capture([[CPU, QUEUE]] * 3, **more), *lines))
        r = self.stage()
        return self.manifest()['timestamp_clock'] if r.returncode == 0 else r.stderr

    def test_what_a_capture_says(self):
        for clock, lines in (('host-local', ()), ('host-local', (COMMAND,)), ('host-local', (COMMAND, 'AAA,time,09:00:00', 'AAA,date,01-JUN-2026', 'AAA,interval,60')),
                             ('UTC', ('AAA,gmt',)), ('UTC', ('AAA,gmt,',)), ('UTC', ('AAA,gmt,1',)), ('UTC', ('AAA,GMT,GMT',)), ('UTC', ('AAA,gmt,yes', 'AAA,time,08:59:58')),
                             ('UTC', (COMMAND.replace(' -t', ' -G'),)), ('UTC', (COMMAND.replace('-f -t', '-ftG'),)), ('UTC', (COMMAND + ' -G',)), ('UTC', (COMMAND + ' -G', 'AAA,gmt,1')),
                             ('host-local', ('AAA,gmt,0',)), ('host-local', ('AAA,gmt,off',)),
                             # A G that is part of a value, and an option of another program.
                             ('host-local', (COMMAND + ' -F /tmp/G-1.nmon -m /G -oG -rG',)), ('host-local', ('AAA,progname,nmon', COMMAND + ' -G', 'AAA,OS,Linux,4.18,x,ppc64le')),
                             ('host-local', ('AAA,runname,gmt',))):
            with self.subTest(lines=lines):
                self.assertEqual(self.clock(*lines), clock)

    def test_the_clock_of_this_machine_does_not_matter(self):
        for zone in ('UTC', 'America/New_York', 'Asia/Kolkata'):
            for lines, clock in (((), 'host-local'), (('AAA,gmt,1',), 'UTC')):
                self.setUp()
                self.write(said(capture([[CPU, QUEUE]] * 3), *lines))
                r = subprocess.run(['./nfit-stage-nmon', '--srcdir', 'demo'], cwd=self.dir, env=dict(os.environ, TZ=zone), capture_output=True, text=True)
                with open(os.path.join(self.dir, 'stage', 'DEMO001', '.nfit.cache.data')) as fh:
                    first = fh.read().splitlines()[1]
                self.assertEqual((r.returncode, self.manifest()['timestamp_clock'], first), (0, clock, '2026-06-01 09:00:00,demo01,0.6,3'))

    def test_a_capture_that_contradicts_itself(self):
        self.assertIn("'demo01.nmon' was started with the GMT option (-G) and says that GMT is off.", self.clock(COMMAND + ' -G', 'AAA,gmt,0'))
        # The start time is GMT by IBM's description. Interval times two hours from it are not on that clock.
        self.assertIn("'demo01.nmon' says that it was recorded in GMT, and its first interval (09:00:00) is not near its start time (07:00:01).", self.clock('AAA,gmt,1', 'AAA,time,07:00:01'))
        self.assertEqual(self.clock('AAA,time,07:00:01'), 'host-local')                 # says nothing of a local recording
        self.assertEqual(self.clock('AAA,gmt,1', 'AAA,time,23:59:50', start=datetime(2026, 6, 2, 0, 1)), 'UTC')
        self.assertEqual(self.clock('AAA,gmt,1', 'AAA,time,08:00:00', 'AAA,interval,3600'), 'UTC')

    def test_a_clock_that_could_not_be_checked_is_said(self):
        # IBM documents that the line is there with -G, not its value: another value is GMT too, but not unsaid. So is a
        # capture without its start time, with which the intervals would be compared.
        start = 'AAA,time,09:00:00'
        for lines, why in (((start, 'AAA,gmt,+02:00'), "its AAA,gmt line says '+02:00', which nFit does not know"), ((start, 'AAA,gmt,2'), "its AAA,gmt line says '2', which nFit does not know"),
                           (('AAA,gmt,1',), 'it states no start time to compare its intervals with'), (('AAA,gmt,1', 'AAA,time,morning'), 'it states no start time'), ((COMMAND + ' -G',), 'it states no start time'),
                           ((start, 'AAA,gmt'), None), ((start, 'AAA,gmt,1'), None), ((start, COMMAND + ' -G'), None), ((start, COMMAND + ' -G', 'AAA,gmt,+02:00'), None)):
            with self.subTest(lines=lines):
                self.setUp()
                self.write(said(capture([[CPU, QUEUE]] * 3), *lines))
                r = self.stage()
                self.assertEqual((r.returncode, self.manifest()['timestamp_clock']), (0, 'UTC'), r.stderr)
                self.assertEqual('could not be checked' in r.stderr, why is not None, r.stderr)
                self.assertIn(f"1 capture(s) are taken as recorded in GMT, which could not be checked (for example 'demo01.nmon': {why}" if why else '', r.stderr)
        for lines in ((), (start,), ('AAA,gmt,0',)):                                    # nothing is said of a local recording
            self.setUp()
            self.write(said(capture([[CPU, QUEUE]] * 3), *lines))
            self.assertNotIn('GMT', self.stage().stderr)

    def test_captures_on_two_clocks_are_refused(self):
        local, gmt = capture([[CPU, QUEUE]] * 3), said(capture([[CPU, QUEUE]] * 3, start=datetime(2026, 6, 2, 9)), 'AAA,gmt,1')
        for other in (gmt, gmt.replace('demo01', 'demo02')):                            # of one LPAR, or of two on one frame
            self.setUp()
            self.write(local, name='a.nmon')
            self.assertEqual(self.stage().returncode, 0)
            before = self.staged('PhysC')
            os.unlink(os.path.join(self.dir, 'stage', '.nfit_repo_scan.cache'))
            self.write(other, name='b.nmon')
            self.write(other.replace('DEMO001', 'DEMO002').replace('demo0', 'other0'), name='c.nmon')
            r = self.stage('--cleanup')
            self.assertEqual((r.returncode, self.staged('PhysC'), self.manifest()['timestamp_clock']), (1, before, 'host-local'), r.stderr)
            self.assertIn("1 of its captures were recorded in GMT (nmon -G; for example 'b.nmon') and 1 in local time (for example 'a.nmon'). The two cannot share a cache", r.stderr)
            self.assertEqual(self.manifest('DEMO002')['timestamp_clock'], 'UTC')        # another system may differ


class AnalysisTests(StagingCase):
    """Nine weeks at 15 minutes: busy from 08:00 to 17:00 at the site, a batch hour from 00:15 to 01:15, and on 1 October a peak in it."""
    START, DAYS = datetime(2026, 8, 1), 63

    def record(self, gmt):
        for day in range(self.DAYS):
            records, first = [], self.START + timedelta(days=day)
            for i in range(96):
                site = first + timedelta(minutes=15 * i, hours=2 if gmt else 0)
                minute = site.hour * 60 + site.minute
                use = 3.0 if 480 <= minute < 1020 and site.weekday() < 5 else 6.0 if 15 <= minute < 75 and (site.month, site.day) == (10, 1) else 1.5 if 15 <= minute < 75 else 0.5
                records.append([f'LPAR,{use + (site.day % 7) / 100:.2f},8,64,8,2', f'PROC,{int(use * 4)}'])
            text = capture(records, start=first, step=15)
            self.write(said(text, 'AAA,gmt,1', f'AAA,time,{first:%H:%M:%S}') if gmt else text, name=f'demo01_{first:%y%m%d}.nmon')
        with open(os.path.join(self.dir, 'etc', 'nfit.vms.cfg'), 'w') as fh:
            fh.write(f'[GLOBAL]\ntimezone = {ZONE}\n[demo01]\ntier = G3\n')
        with open(os.path.join(self.dir, 'etc', 'nfit.seasonality.cfg'), 'w') as fh:
            fh.write('[Global]\nmin_history_days = 1\nseasonal_lookback_days = 10\n[ev]\nmodel = recency_decay\npriority = 10\ndates = 2026-09-01:2026-09-01, 2026-10-01:2026-10-01\n'
                     'baseline_period_days = 14\nmin_historical_years = 0\nmin_historical_peaks = 1\nmin_historical_periods = 1\n')
        r = self.stage()
        self.assertEqual(r.returncode, 0, r.stderr)

    def label(self, **lines):
        path = os.path.join(self.dir, 'stage', 'DEMO001', '.nfit.cache.manifest')
        with open(path) as fh:
            text = fh.read()
        for key, value in lines.items():
            text = re.sub(rf'(?m)^{key}: .*$', f'{key}: {value}', text)
        with open(path, 'w') as fh:
            fh.write(text)

    def analyse(self):
        out = {}
        for old in glob.glob(os.path.join(self.dir, 'output', '*')) + glob.glob(os.path.join(self.dir, 'history', 'DEMO001', '*')):
            os.unlink(old)
        env = dict({k: v for k, v in os.environ.items() if not k.startswith('NFIT_')}, TZ='UTC', LC_ALL='C')
        for flags in (('--update-history', '--min-history-days', '1', '--force'), ('--runq-perc-behavior=match',), ('--apply-seasonality', 'ev')):
            r = subprocess.run(['./nfit-profile', '--nmondir', 'stage/DEMO001', *flags], cwd=self.dir, env=env, capture_output=True, text=True, timeout=600)
            self.assertEqual(r.returncode, 0, r.stderr[-1500:])
            out[flags[0]] = r.stderr
        tables = {}
        for path in sorted(glob.glob(os.path.join(self.dir, 'output', '*.csv'))):
            with open(path) as fh:
                tables[re.sub(r'\d{6,}', 'N', os.path.basename(path))] = [row for row in csv.reader(fh)]
        history = {}
        for path in sorted(glob.glob(os.path.join(self.dir, 'history', 'DEMO001', 'nfit.hist.*.json'))):
            with open(path) as fh:
                history.update(json.load(fh))
        return tables, history

    @staticmethod
    def untimed(x):
        if isinstance(x, dict):
            return {k: AnalysisTests.untimed(v) for k, v in x.items() if k not in ('LastUpdated', 'updated', 'availableAt', 'generatedOn')}
        if isinstance(x, list):
            return [AnalysisTests.untimed(v) for v in x]
        if isinstance(x, int) and abs(x - time.time()) < 86400:
            return 'now'
        return 'now' if isinstance(x, str) and x.startswith((f'{datetime.utcnow():%Y-%m-%dT}', f'{datetime.now():%Y-%m-%dT}')) else x

    def test_hours_days_and_events_are_those_of_the_site(self):
        self.record(gmt=True)
        tables, history = self.analyse()
        self.assertGreater(len(tables), 1)
        # The same readings as an InfluxDB cache: the clock is all that counts.
        self.label(staged_by='nfit-stage-influxdb.py v10.26.355.0')
        influx = self.analyse()
        self.assertEqual((influx[0], self.untimed(influx[1])), (tables, self.untimed(history)))
        # Labelled as before, the hours and dates are two hours off.
        self.label(staged_by='nfit-stage-nmon v10.26.355.0', timestamp_clock='host-local')
        wrong, wrong_history = self.analyse()
        self.assertNotEqual(wrong, tables)

        def peak(h, date):
            series = h[date[:7]]['MonthlyWorkloadAnalysis']['demo01']['DailyPeakSeries']
            # Of an all-hours profile: a batch night belongs to the day it starts.
            return next(row['raw_peak_value'] for row in series['G3-95W15'] if row['date'] == date)
        # The peak of 1 October at 00:15 was recorded at 22:15 GMT on 30 September: another day and another month.
        self.assertEqual((round(peak(history, '2026-10-01')), round(peak(history, '2026-09-30'))), (6, 3))
        self.assertEqual((round(peak(wrong_history, '2026-10-01')), round(peak(wrong_history, '2026-09-30'))), (3, 6))
        self.assertEqual(history['2026-10']['Metadata']['DateBasis'], f'operating:{ZONE}')
        self.assertEqual(wrong_history['2026-10']['Metadata']['DateBasis'], 'operating:recorded')

        # Staged again as UTC: a completed month is kept, with a warning, until --force rewrites it.
        self.label(timestamp_clock='UTC')
        env = dict({k: v for k, v in os.environ.items() if not k.startswith('NFIT_')}, TZ='UTC', LC_ALL='C')
        for flags, basis, value, warned in (((), 'operating:recorded', 3, 3), (('--force',), f'operating:{ZONE}', 6, 0)):
            r = subprocess.run(['./nfit-profile', '--nmondir', 'stage/DEMO001', '--update-history', '--min-history-days', '1', *flags], cwd=self.dir, env=env, capture_output=True, text=True, timeout=600)
            self.assertEqual(r.returncode, 0, r.stderr[-1500:])
            stored = {}
            for month in ('2026-08', '2026-09', '2026-10'):
                with open(os.path.join(self.dir, 'history', 'DEMO001', f'nfit.hist.{month}.json')) as fh:
                    stored.update(json.load(fh))
            self.assertEqual({m['Metadata']['DateBasis'] for m in stored.values()}, {basis})
            self.assertEqual(round(peak(stored, '2026-10-01')), value)
            self.assertEqual(r.stderr.count(f'was written on another clock (operating:recorded; now operating:{ZONE}): kept as stored. --update-history --force rewrites it.'), warned)
        # The daily series are measured again where the data hold every stored day whole; August begins with a part of a day.
        for block in ('DailyProfileSeries', 'DailyPeakSeries', 'ProfileValues'):
            for month in ('2026-09', '2026-10'):
                self.assertEqual(stored[month]['MonthlyWorkloadAnalysis']['demo01'][block], history[month]['MonthlyWorkloadAnalysis']['demo01'][block], (month, block))

        # A recording in local time gives the same figures.
        self.setUp()
        self.record(gmt=False)
        local = self.analyse()
        name, = [n for n in tables if '.ev.' not in n and 'state-based' in n and 'decisions' not in n]
        a, b = (dict(zip(t[name][0], t[name][1])) for t in (tables, local[0]))
        self.assertEqual({k: (a[k], b[k]) for k in a if k.startswith(('O', 'B', 'G', 'Cycle', 'Target', 'Credible')) and a[k] != b[k]}, {})
        self.assertEqual((round(peak(local[1], '2026-10-01')), round(peak(local[1], '2026-09-30'))), (6, 3))


if __name__ == '__main__':
    unittest.main(verbosity=2)
