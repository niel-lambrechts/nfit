#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/stage_nmon_overlap_test.py
# PURPOSE  : NMON captures of one LPAR that cover the same time (29 December 2026),
#            through the complete programs, on synthetic captures. What is staged is
#            compared with that of captures that do not overlap (the control).
#            - copies, and readings that are the same, count once;
#            - readings of one time that differ, in a measurement or in a setting,
#              are withheld and reported, never chosen by the order of the files;
#            - a PhysC of one capture is not put together with a run queue of another;
#            - recordings at other moments or another interval do not add weight;
#            - the hour a local clock repeats is withheld;
#            - profiles, coverage and history are those of the control;
#            - captures that do not overlap are staged as before, byte for byte.
# USAGE    : python3 test/stage_nmon_overlap_test.py
# ==============================================================================
import csv
import glob
import json
import math
import os
import pathlib
import random
import re
import subprocess
import unittest
from datetime import datetime, timedelta

from stage_nmon_runq_test import AIX_CPU, AIX_PROC, ROOT, StagingCase

BEFORE = 'fa96f05'       # the last commit that wrote every reading of every file
HEAD = 'LPAR,Logical Partition demo01,PhysicalCPU,virtualCPUs,logicalCPUs,poolCPUs,entitled,weight,PoolIdle,usedAllCPU%,usedPoolCPU%,SharedCPU,Capped,Pool_id'
FILES = ('.nfit.cache.data', '.nfit.cache.states')
T0 = datetime(2026, 6, 1)


def level(t):
    """The consumption of the LPAR at a time, to two decimals."""
    return round(1.5 + math.sin(t.hour / 24 * 6.28) + (t.minute % 10 == 0) * 2 + (t.day % 5) / 20, 2)


def reading(t, use=None, queue=None, ec='2.00', vps=8, pool=16):
    use = level(t) if use is None else use
    out = [] if use is False else [f'LPAR,{use},{vps},{vps * 8},{pool},{ec},128,0,0,0,1,0,3']
    return out + ([] if queue is False else [f'PROC,{round(use * 3) if queue is None else queue}'])


def recording(start, count, step=60, what=reading, more=(), host='demo01', interval=True):
    """A capture: readings of the LPAR at the times start, start + step, ..."""
    lines = [f'AAA,host,{host}', 'AAA,SerialNumber,DEMO001', *([f'AAA,interval,{step}'] if interval else []), *more, 'BBBL,06,smt threads,8', AIX_CPU, HEAD, AIX_PROC]
    for i in range(count):
        t = start + timedelta(seconds=i * step)
        lines.append(f'ZZZZ,T{i + 1:04d},{t:%H:%M:%S,%d-%b-%Y}'.upper())
        for record in what(t):
            name, _, values = record.partition(',')
            lines.append(f'{name},T{i + 1:04d},{values}')
    return '\n'.join(lines) + '\n'


class OverlapCase(StagingCase):

    def put(self, files):
        """Stages these captures ({ name: text }) and returns (data and states, warnings)."""
        for path in glob.glob(os.path.join(self.dir, 'demo', '**', '*'), recursive=True) + glob.glob(os.path.join(self.dir, 'stage', '.nfit_repo*')):
            if os.path.isfile(path):
                os.unlink(path)
        for name, text in files.items():
            os.makedirs(os.path.dirname(os.path.join(self.dir, 'demo', name)), exist_ok=True)
            self.write(text, name=name)
        self.last = self.stage('--cleanup')
        self.assertEqual(self.last.returncode, 0, self.last.stderr)
        return self.content(), [w[9:] for w in self.last.stderr.splitlines() if w.startswith('Warning: ')]

    def content(self, folder='DEMO001'):
        return b'--'.join(pathlib.Path(self.dir, 'stage', folder, n).read_bytes() for n in FILES).decode()

    def rows(self):
        return [tuple(line.split(',')) for line in self.content().split('--')[0].splitlines()[1:]]


class OverlapTests(OverlapCase):

    def test_copies_are_read_once(self):
        day = recording(T0, 600)
        control, said = self.put({'a.nmon': day})
        self.assertEqual(said, [])
        content, said = self.put({'a.nmon': day, 'copy/a.nmon': day, 'copy/b.nmon.gz': day})
        self.assertEqual((content, said), (control, ['captures of 1 LPAR(s) cover the same time (demo01). 2 capture(s) are copies and were read once; 0 interval(s) with the same readings count once; '
                                                     '0 interval(s) were left out because another capture covers their time.']))

    def test_the_same_readings_count_once(self):
        control, _ = self.put({'a.nmon': recording(T0, 600)})
        content, said = self.put({'a.nmon': recording(T0, 400), 'b.nmon': recording(T0 + timedelta(minutes=300), 300)})
        self.assertEqual(content, control)
        self.assertIn('100 interval(s) with the same readings count once; 0 interval(s) were left out', said[0])
        # The end of a capture that was cut off is in the next one whole.
        cut = recording(T0, 400).rsplit('PROC', 1)[0]
        content, said = self.put({'a.nmon': cut, 'b.nmon': recording(T0 + timedelta(minutes=399), 201)})
        self.assertEqual(content, control)

    def test_readings_that_differ_are_withheld(self):
        control, _ = self.put({'a.nmon': recording(T0, 600)})
        at = {T0 + timedelta(minutes=m) for m in (350, 360)}
        for name, other in (('PhysC', lambda t: reading(t, use=9.99 if t in at else None, queue=round(level(t) * 3))), ('run queue', lambda t: reading(t, queue=99 if t in at else None)),
                            ('entitlement', lambda t: reading(t, ec='7.00' if t in at else '2.00')), ('VPs', lambda t: reading(t, vps=9 if t in at else 8))):
            a, b = recording(T0, 400), recording(T0 + timedelta(minutes=300), 300, what=other)
            results = [self.put(files) for files in ({'a.nmon': a, 'b.nmon': b}, {'b.nmon': a, 'a.nmon': b}, {'z/x.nmon': b, 'x.nmon': a})]
            with self.subTest(name):
                self.assertEqual(results[0][0], results[1][0])
                self.assertEqual(results[0][0], results[2][0])
                wanted = '\n'.join(line for line in control.split('--')[0].splitlines() if not line.startswith(tuple(f'{t:%Y-%m-%d %H:%M}' for t in at)))
                self.assertEqual(results[0][0].split('--')[0].strip(), wanted)
                self.assertEqual(json.loads(results[0][0].split('--')[1]), json.loads(control.split('--')[1]))      # nor is their setting used
                self.assertEqual(results[0][1][-1], 'demo01: captures disagree about 2 interval(s), the first at 2026-06-01 05:50:00 (a.nmon, b.nmon). No reading is taken for them: '
                                                    'nfit sees a gap there. Remove the capture that does not hold, and stage again.')

    def test_measurements_of_two_captures_are_not_put_together(self):
        full, physc, queue = (recording(T0, 60, what=w) for w in (reading, lambda t: reading(t, queue=False), lambda t: reading(t, use=False, queue=5)))
        control, _ = self.put({'a.nmon': full})
        # The one holds all of the other.
        content, said = self.put({'a.nmon': physc, 'b.nmon': full})
        self.assertEqual(content, control)
        # Neither does: a PhysC here and a run queue there.
        self.put({'a.nmon': physc, 'b.nmon': queue, 'c.nmon': recording(T0 + timedelta(hours=2), 5)})
        self.assertEqual([r[0][11:16] for r in self.rows()], ['02:00', '02:01', '02:02', '02:03', '02:04'])
        self.assertIn('demo01: captures disagree about 60 interval(s)', self.last.stderr)
        # Where a capture has no run queue, one at other moments that has both is used.
        self.put({'a.nmon': physc, 'b.nmon': recording(T0 + timedelta(seconds=20), 60)})
        self.assertEqual(sum(1 for r in self.rows() if r[3] != ''), 60)

    def test_recordings_at_other_moments_add_no_weight(self):
        first = recording(T0, 600)
        control, _ = self.put({'a.nmon': first})
        second = recording(T0 + timedelta(minutes=300, seconds=30), 400)
        content, said = self.put({'a.nmon': first, 'b.nmon': second})
        self.assertEqual(len(self.rows()), 600 + 101)
        self.assertTrue(content.startswith(control.split('--')[0].rstrip()))
        self.assertIn('299 interval(s) were left out because another capture covers their time', said[0])
        self.assertEqual(self.put({'y.nmon': second, 'x.nmon': first})[0], content)
        # A gap of the first is filled by the second.
        gap = recording(T0, 200), recording(T0 + timedelta(minutes=300), 300)
        self.put({'a.nmon': gap[0], 'c.nmon': gap[1], 'b.nmon': recording(T0 + timedelta(seconds=30), 600)})
        self.assertEqual(len({r[0][:16] for r in self.rows()}), 600)
        # Daily recordings that meet at midnight lose nothing.
        days = {f'{d}.nmon': recording(T0 + timedelta(days=d, seconds=2), 1440) for d in range(3)}
        self.assertEqual((self.put(days)[1], len(self.rows())), ([], 3 * 1440))

    def test_recordings_at_another_interval(self):
        usual = {f'{d}.nmon': recording(T0 + timedelta(days=d), 288, step=300) for d in range(3)}
        control, _ = self.put(usual)
        # An hour of 30-second data would count ten times.
        for interval in (True, False):
            content, said = self.put({**usual, 'hour.nmon': recording(T0 + timedelta(hours=30), 120, step=30, interval=interval)})
            self.assertEqual(content, control)
            self.assertIn('0 interval(s) with the same readings count once; 120 interval(s) were left out', said[0])
        # As much time at one minute as at five: the finer data.
        fine = {f'fine{d}.nmon': recording(T0 + timedelta(days=d), 1440) for d in range(3)}
        control, _ = self.put(fine)
        self.assertEqual(self.put({**usual, **fine})[0], control)

    def test_a_change_of_the_entitlement(self):
        change = T0 + timedelta(minutes=350)

        def what(t):
            return reading(t, ec='2.00' if t < change else '3.50', vps=8 if t < change else 10)
        control, _ = self.put({'a.nmon': recording(T0, 600, what=what)})
        self.assertEqual(self.put({'a.nmon': recording(T0, 400, what=what), 'b.nmon': recording(T0 + timedelta(minutes=300), 300, what=what)})[0], control)
        states = json.loads(control.split('--')[1])['demo01']
        self.assertEqual([(s['metadata']['entitlement'], s['metadata']['virtual_cpus']) for s in states], [(2, 8), (3.5, 10)])
        # From two recordings at other moments: the change where the one that is used shows it.
        content, _ = self.put({'a.nmon': recording(T0, 600, what=what), 'b.nmon': recording(T0 + timedelta(seconds=30), 599, what=what)})
        self.assertEqual(content, control)

    def test_the_hour_a_local_clock_repeats(self):
        # 25 October 2026 in Europe: after 02:59 comes 02:00.
        start, back = datetime(2026, 10, 25), 180

        def local(count, step, first=0):
            text = recording(start, 1)
            head, _, _ = text.partition('ZZZZ')
            lines = [head.rstrip()]
            for i in range(count):
                minute = first + i * step
                t = start + timedelta(minutes=minute - (60 if minute >= back else 0))
                lines += [f'ZZZZ,T{i + 1:04d},{t:%H:%M:%S,%d-%b-%Y}'.upper(), f'LPAR,T{i + 1:04d},{1 + minute / 1000},8,64,16,2.00,128,0,0,0,1,0,3', f'PROC,T{i + 1:04d},3']
            return '\n'.join(lines) + '\n'
        for step in (1, 5, 15):
            self.put({'a.nmon': local(600 // step, step)})
            hours = {}
            for r in self.rows():
                hours[r[0][11:13]] = hours.get(r[0][11:13], 0) + 1
            self.assertEqual(hours, {f'{h:02d}': 60 // step for h in range(9) if h != 2}, step)
            self.assertIn(f"demo01: the clock of 'a.nmon' was set back during the recording, so that the times from 2026-10-25 02:00:00 to 2026-10-25 02:{60 - step:02d}:00 occur twice. "
                          f'Its {120 // step} readings of those times are withheld', self.last.stderr)
        # One file for each side of the change: the times are in both, with other values.
        self.put({'a.nmon': local(180, 1), 'b.nmon': local(420, 1, first=180)})
        self.assertEqual({r[0][11:13] for r in self.rows()}, {f'{h:02d}' for h in range(9) if h != 2})
        self.assertIn('captures disagree about 60 interval(s), the first at 2026-10-25 02:00:00 (a.nmon, b.nmon)', self.last.stderr)
        # A clock corrected by seconds is another matter.
        text = recording(T0, 10).replace('00:05:00', '00:03:58')
        self.put({'a.nmon': text})
        self.assertEqual((len(self.rows()), 'set back' in self.last.stderr), (10, False))

    def test_the_order_and_the_names_of_the_files_do_not_matter(self):
        rnd = random.Random(7)
        captures = [recording(T0, 500), recording(T0 + timedelta(minutes=200), 500), recording(T0 + timedelta(minutes=100, seconds=20), 700), recording(T0 + timedelta(minutes=250), 60, step=300),
                    recording(T0 + timedelta(minutes=450), 100, what=lambda t: reading(t, use=1)), recording(T0, 500), recording(T0 + timedelta(minutes=900), 100, what=lambda t: reading(t, ec='4.00'))]
        control = None
        for _ in range(5):
            order = rnd.sample(captures, len(captures))
            content, said = self.put({f'{"abc"[rnd.randrange(3)]}{i}.nmon': text for i, text in enumerate(order)})
            seen = (content, [re.sub(r'\(.*?\)|\w+\.nmon', '', w) for w in said])
            control = control or seen
            self.assertEqual(seen, control)
        self.assertEqual(len({r[0] for r in self.rows()}), len(self.rows()))

    def test_captures_that_do_not_overlap_are_staged_as_before(self):
        old = subprocess.run(['git', '-C', ROOT, 'show', f'{BEFORE}:nfit-stage-nmon'], capture_output=True)
        if old.returncode:
            self.skipTest('needs the git history')
        rnd, files = random.Random(3), {}
        for host in ('demo01', 'Demo-2', 'demo10'):
            setting = {'ec': '2.00', 'vps': 8, 'pool': 16}

            def what(t):
                if rnd.random() < 0.02:
                    setting.update(ec=rnd.choice(['1.00', '2.00', '2.50']), vps=rnd.choice([4, 8, 9]), pool=rnd.choice([0, 12, 16]))
                r = reading(t, use=rnd.choice([None, 0, 0.5]), queue=rnd.choice([None, 0]), **setting)
                return r[:1] if rnd.random() < 0.05 else r[1:] if rnd.random() < 0.05 else [] if rnd.random() < 0.05 else r
            for d in range(4):
                more = [] if d else ['BBBL,07,capped,1', 'BBBP,100,lparstat -i,"Shared Pool ID                             : 3"']
                files[f'{host}-{d}.nmon'] = recording(T0 + timedelta(days=d, minutes=rnd.randrange(30)), rnd.randrange(50, 1300), what=what, host=host, more=more)
        now, said = self.put(files)
        self.assertEqual([w for w in said if 'cover the same time' in w or 'disagree' in w], [])
        with open(os.path.join(self.dir, 'nfit-stage-nmon'), 'wb') as fh:
            fh.write(old.stdout)
        self.assertEqual(self.put(files)[0], now)

    def test_captures_that_are_no_longer_there(self):
        self.put({'a.nmon': recording(T0, 60), 'b.nmon': recording(T0 + timedelta(hours=1), 60)})
        os.unlink(os.path.join(self.dir, 'demo', 'b.nmon'))
        r = self.stage('--cleanup')                       # with the list of the first run
        self.assertEqual((r.returncode, len(self.rows())), (0, 60))
        self.assertIn("1 file(s) of the list in .nfit_repo_scan.cache no longer exist (for example 'b.nmon').", r.stderr)

    def test_an_lpar_that_moved(self):
        self.put({'a.nmon': recording(T0, 60), 'b.nmon': recording(T0 + timedelta(hours=1), 30).replace('DEMO001', 'DEMO002')})
        self.assertEqual([len(self.content(f).split('--')[0].splitlines()) - 1 for f in ('DEMO001', 'DEMO002')], [60, 30])
        for flags in (('--vms', 'demo01'), ('--mgsys', 'DEMO001'), ('--mgsys', 'DEMO002')):
            r = self.stage('--cleanup', *flags)
            self.assertEqual((r.returncode, r.stdout.count('Processing Managed System')), (0, 2 if flags[0] == '--vms' else 1), r.stderr)


class FigureTests(OverlapCase):
    """What nfit and nfit-profile make of it."""

    def run_program(self, *cmd):
        env = dict({k: v for k, v in os.environ.items() if not k.startswith('NFIT_')}, TZ='UTC', LC_ALL='C')
        r = subprocess.run(cmd, cwd=self.dir, env=env, capture_output=True, text=True, timeout=600)
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        return r

    def test_the_percentile_of_the_assessment(self):
        # One minute in ten is busy. With those minutes twice, P85 rose from 1.39 to 1.71.
        def what(t, busy=True):
            return reading(t, use=4.0 if t.minute % 10 == 0 else 1.0, queue=1)
        day = recording(T0, 1440, what=what)
        busy = recording(T0, 144, step=600, what=what)

        def p85():
            out = self.run_program('./nfit', '--nmondir', 'stage/DEMO001', '-p', '85', '-w', '1', '--profile-label', 'X').stdout
            return round(json.loads(out)['metrics']['physc']['X']['P85'], 2)
        self.put({'a.nmon': day})
        self.assertEqual(p85(), 1.39)
        for files in ({'a.nmon': day, 'b.nmon': busy.replace('AAA,interval,600', 'AAA,interval,60')}, {'a.nmon': day, 'b.nmon': busy}, {'a.nmon': day, 'b.nmon.gz': day}):
            self.put(files)
            self.assertEqual(p85(), 1.39)
        path = os.path.join(self.dir, 'stage', 'DEMO001', '.nfit.cache.data')
        text = pathlib.Path(path).read_text()
        pathlib.Path(path).write_text(''.join(line * (2 if ',4.0,' in line else 1) for line in text.splitlines(True)))      # as it was staged before
        manifest = pathlib.Path(self.dir, 'stage', 'DEMO001', '.nfit.cache.manifest')
        manifest.write_text(''.join(line for line in manifest.read_text().splitlines(True) if '_revision' not in line))
        self.assertEqual(p85(), 1.71)

    def analyse(self):
        for old in glob.glob(os.path.join(self.dir, 'output', '*')) + glob.glob(os.path.join(self.dir, 'history', 'DEMO001', '*')):
            os.unlink(old)
        self.run_program('./nfit-profile', '--nmondir', 'stage/DEMO001', '--update-history', '--min-history-days', '1', '--force')
        self.run_program('./nfit-profile', '--nmondir', 'stage/DEMO001', '--runq-perc-behavior=match')
        table, = [p for p in glob.glob(os.path.join(self.dir, 'output', '*state-based*.csv'))]
        with open(table) as fh:
            row, = csv.DictReader(fh)
        return row, self.month()

    def month(self):
        with open(os.path.join(self.dir, 'history', 'DEMO001', 'nfit.hist.2026-06.json')) as fh:
            return json.load(fh)['2026-06']['MonthlyWorkloadAnalysis']

    def test_profiles_coverage_and_history(self):
        with open(os.path.join(self.dir, 'etc', 'nfit.seasonality.cfg'), 'w') as fh:
            fh.write('[Global]\nmin_history_days = 1\n')
        days = {f'{d:02d}.nmon': recording(T0 + timedelta(days=d), 288, step=300) for d in range(30)}
        self.put(days)
        control = self.analyse()
        # A second recording of the busiest days, the same or at other moments, and a copy.
        more = {f'x{d:02d}.nmon': recording(T0 + timedelta(days=d, hours=6), 144, step=300) for d in (3, 8, 13)}
        more.update({f'y{d:02d}.nmon': recording(T0 + timedelta(days=d, hours=2, seconds=140), 200, step=300) for d in (4, 9)})
        more['copy/05.nmon.gz'] = days['05.nmon']
        self.put({**days, **more})
        self.assertEqual(self.analyse(), control)
        coverage = control[1]['demo01']['DailyCoverage']
        self.assertEqual({tuple(c[:2]) for c in coverage['G3-95W15'].values()}, {(288, 288)})


if __name__ == '__main__':
    unittest.main(verbosity=2)
