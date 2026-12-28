#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/stage_nmon_runq_test.py
# PURPOSE  : The run queue nfit-stage-nmon takes from NMON files (28 December
#            2026), through the complete program, on synthetic captures.
#            - it comes from the run-queue column of PROC, found by its header
#              (Runnable, or RunQueue in older AIX versions), whatever the order
#              of the records; CPU_ALL holds percentages and is never read;
#            - zero is a reading; -1, blank and text are none, and an interval
#              without one stays blank (also the last of an interrupted capture);
#            - a header that names no run queue gives none; without a header the
#              first PROC value is taken, as in every AIX and Linux layout;
#            - intervals with CPU and no run queue are reported.
# USAGE    : python3 test/stage_nmon_runq_test.py
# ==============================================================================
import csv
import gzip
import os
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AIX_CPU = 'CPU_ALL,CPU Total demo01,User%,Sys%,Wait%,Idle%,Busy,PhysicalCPUs'
AIX_PROC = 'PROC,Processes demo01,Runnable,Swap-in,pswitch,syscall,read,write,fork,exec,sem,msg,asleep_bufio,asleep_rawio,asleep_diocio'
OLD_PROC = 'PROC,Processes demo01,RunQueue,Swap-in,pswitch,syscall,read,write,fork,exec,sem,msg'
LINUX_PROC = 'PROC,Processes demo01,Runnable,Blocked,pswitch,syscall,read,write,fork,exec,sem,msg'
LPAR = 'LPAR,Logical Partition demo01,PhysicalCPU,virtualCPUs,logicalCPUs,poolCPUs,entitled,weight,PoolIdle,usedAllCPU%,usedPoolCPU%,SharedCPU,Capped'


def perl_ready():
    return shutil.which('perl') is not None and subprocess.run(['perl', '-MJSON', '-MList::MoreUtils', '-e1'], capture_output=True).returncode == 0


def capture(intervals, headers=(AIX_CPU, LPAR, AIX_PROC), host='demo01', start=datetime(2026, 6, 1, 9), step=1):
    """An NMON file: intervals are lists of records without their interval number, e.g. ['LPAR,0.6,4,32,8,2', 'PROC,3']."""
    lines = [f'AAA,host,{host}', 'AAA,SerialNumber,DEMO001', 'BBBL,04,VP,4', 'BBBL,06,SMT,8', 'BBBL,07,Capped,0', 'BBBL,18,Pool,8', *headers]
    for i, records in enumerate(intervals):
        number = f'T{i + 1:04d}'
        lines.append(f'ZZZZ,{number},{start + timedelta(minutes=i * step):%H:%M:%S,%d-%b-%Y}')
        for record in records:
            name, _, values = record.partition(',')
            lines.append(f'{name},{number},{values}')
    return '\n'.join(lines) + '\n'


CPU, IDLE, QUEUE = 'LPAR,0.6,4,32,8,2,128', 'CPU_ALL,10,5,0,85,,2', 'PROC,3,0,512,900,10,5,1,1,0,0,0,0,0'


@unittest.skipUnless(perl_ready(), 'perl with JSON and List::MoreUtils needed')
class StagingCase(unittest.TestCase):
    """A program folder of its own with one folder of captures, demo."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='stage-nmon-')
        self.addCleanup(shutil.rmtree, self.dir, True)
        for item in ('nfit-stage-nmon', 'nfit', 'nfit-profile', 'etc/nfit.profiles.cfg'):
            os.makedirs(os.path.dirname(os.path.join(self.dir, item)), exist_ok=True)
            shutil.copy2(os.path.join(ROOT, item), os.path.join(self.dir, item))
        os.makedirs(os.path.join(self.dir, 'demo'))
        with open(os.path.join(self.dir, 'etc', 'nfit.vms.cfg'), 'w') as fh:
            fh.write('[GLOBAL]\ntimezone = UTC\n[demo01]\ntier = G3\n')

    def write(self, text, name='demo01.nmon', newline='\n'):
        path = os.path.join(self.dir, 'demo', name)
        data = text.replace('\n', newline).encode()
        with (gzip.open if name.endswith('.gz') else open)(path, 'wb') as fh:
            fh.write(data)

    def stage(self, *flags):
        env = dict({k: v for k, v in os.environ.items() if not k.startswith('NFIT_')}, TZ='UTC', LC_ALL='C')
        return subprocess.run(['./nfit-stage-nmon', '--srcdir', 'demo', *flags], cwd=self.dir, env=env, capture_output=True, text=True, timeout=300)

    def staged(self, column='RunQ'):
        with open(os.path.join(self.dir, 'stage', 'DEMO001', '.nfit.cache.data')) as fh:
            return [row[column] for row in csv.DictReader(fh)]


class StagedRunQueueTests(StagingCase):

    def queues(self, intervals, **more):
        self.write(capture(intervals, **more))
        r = self.stage()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(self.staged('PhysC')), len(intervals))
        return self.staged(), r.stderr

    def test_the_order_of_the_records_does_not_matter(self):
        got, said = self.queues([[CPU, QUEUE, IDLE], [CPU, IDLE, QUEUE], [IDLE, QUEUE, CPU], [CPU, IDLE]])
        self.assertEqual(got, ['3', '3', '3', ''])
        self.assertIn('Warning: demo01: 1 of 4 intervals with CPU consumption have no run queue. nfit leaves those intervals out.', said)

    def test_the_layouts_of_aix_and_linux(self):
        for headers in ((AIX_CPU, LPAR, AIX_PROC), (AIX_CPU, LPAR, OLD_PROC), (AIX_PROC, LPAR, AIX_CPU), (AIX_CPU, LPAR, LINUX_PROC),
                        (AIX_CPU, LPAR, 'PROC,Processes demo01, Run Queue ,Swap-in'), ()):
            with self.subTest(headers=headers):
                self.setUp()
                got, said = self.queues([[CPU, QUEUE, IDLE], [CPU, IDLE, QUEUE]], headers=headers)
                self.assertEqual((got, 'Warning' in said), (['3', '3'], False))

    def test_the_column_is_found_by_its_name(self):
        got, _ = self.queues([[CPU, 'PROC,512,7,900', IDLE]], headers=(AIX_CPU, LPAR, 'PROC,Processes demo01,pswitch,Runnable,syscall'))
        self.assertEqual(got, ['7'])

    def test_a_header_without_a_run_queue_gives_none(self):
        got, said = self.queues([[CPU, 'PROC,512,900', IDLE]] * 2, headers=(AIX_CPU, LPAR, 'PROC,Processes demo01,pswitch,syscall'))
        self.assertEqual(got, ['', ''])
        self.assertIn('2 of 2 intervals with CPU consumption have no run queue (the PROC header of 1 of 1 files names none). nfit leaves those intervals out, '
                      'so this LPAR cannot be sized.', said)

    def test_zero_is_a_reading_and_minus_one_is_not(self):
        got, said = self.queues([[CPU, f'PROC,{value},0,512', IDLE] for value in ('0', '0.0', ' 2.5', '1e1', '-1', '-1.0', '', 'nan', 'inf', 'n/a')] + [[CPU, 'PROC', IDLE]])
        self.assertEqual(got, ['0', '0.0', '2.5', '1e1'] + [''] * 7)
        self.assertIn('7 of 11 intervals', said)

    def test_an_interrupted_capture(self):
        # The collector was stopped between CPU_ALL and PROC of its last interval.
        got, _ = self.queues([[IDLE, CPU, QUEUE]] * 3 + [[IDLE, CPU]])
        self.assertEqual(got, ['3', '3', '3', ''])

    def test_compressed_files_and_windows_line_ends(self):
        self.write(capture([[CPU, QUEUE, IDLE]]), name='a.nmon.gz')
        self.write(capture([[CPU, QUEUE, IDLE]], start=datetime(2026, 6, 2)), name='b.nmon', newline='\r\n')
        r = self.stage()
        self.assertEqual((r.returncode, self.staged()), (0, ['3', '3']), r.stderr)


if __name__ == '__main__':
    unittest.main(verbosity=2)
