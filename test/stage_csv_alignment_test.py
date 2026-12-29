#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/stage_csv_alignment_test.py
# PURPOSE  : How nfit-stage-nmon matches an exported PhysC file with its run-queue
#            file (29 December 2026), through the complete program, on synthetic
#            files.
#            - values are matched by time and LPAR, whatever the order of rows and
#              columns; a missing row moves nothing;
#            - files that match are staged as before, byte for byte;
#            - zero is a reading and a blank is none;
#            - repeated values count once; different values for one time and LPAR
#              are not used; invalid times and values are left out; each is counted;
#            - the files are not held in memory.
# USAGE    : python3 test/stage_csv_alignment_test.py
# ==============================================================================
import csv
import json
import os
import pathlib
import random
import subprocess
import unittest

from stage_nmon_runq_test import ROOT, StagingCase

BEFORE = 'fa96f05'       # the last commit that paired the files by line


def table(rows, names=('vmA',), head='Time'):
    return '\n'.join([','.join((head,) + tuple(names))] + [','.join(str(c) for c in (r if ' ' in str(r[0]) or not str(r[0]).isdigit() else (f'2026-06-01 {int(r[0]):02d}:00:00',) + tuple(r[1:]))) for r in rows]) + '\n'


class AlignmentTests(StagingCase):

    def csv(self, physc, runq=None, program='nfit-stage-nmon', code=0, flags=()):
        for name, text in (('pc.csv', physc), ('rq.csv', runq)):
            if text is not None:
                with open(os.path.join(self.dir, name), 'w', newline='') as fh:
                    fh.write(text)
        cmd = [f'./{program}', '-pc', 'pc.csv', *(('-rq', 'rq.csv') if runq is not None else ()), '--cleanup', *flags]
        r = subprocess.run(cmd, cwd=self.dir, capture_output=True, text=True, timeout=170)
        self.assertEqual(r.returncode, code, r.stderr)
        if code:
            return r.stderr
        with open(os.path.join(self.dir, 'stage', 'csv_analysis', '.nfit.cache.data')) as fh:
            rows = [tuple(row) for row in csv.reader(fh)][1:]
        return [(t[11:13] if t.endswith(':00:00') and t.startswith('2026-06-01') else t, *rest) for t, *rest in rows], [w[9:] for w in r.stderr.splitlines() if w.startswith('Warning: ')]

    def test_a_missing_row_moves_nothing(self):
        # The case of the assessment: without a run queue at 01:00, the one of 02:00 was stored there.
        rows, said = self.csv(table([(h, float(h)) for h in range(4)]), table([(h, h * 10) for h in (0, 2, 3)]))
        self.assertEqual(rows, [('00', 'vmA', '0.0', '0'), ('01', 'vmA', '1.0', ''), ('02', 'vmA', '2.0', '20'), ('03', 'vmA', '3.0', '30')])
        self.assertEqual(said, ['1 of 4 interval(s) with CPU consumption have no run queue, on 1 LPAR(s) (vmA). nfit leaves those intervals out.'])
        rows, said = self.csv(table([(h, float(h)) for h in (0, 2, 3)]), table([(h, h * 10) for h in range(4)]))
        self.assertEqual((rows, said), ([('00', 'vmA', '0.0', '0'), ('02', 'vmA', '2.0', '20'), ('03', 'vmA', '3.0', '30')],
                                        ['1 run-queue value(s) are left out: the PhysC file has no row at their time.']))

    def test_the_order_of_rows_and_columns_is_free(self):
        names = ['vmC', 'vmA', 'vm-B.x']
        physc = [(h, *(round(h + i / 10, 1) for i in range(3))) for h in range(24)]
        runq = [(h, *(h * 100 + i for i in range(3))) for h in range(24)]
        wanted, said = self.csv(table(physc, names), table(runq, names))
        self.assertEqual((said, wanted[3:6]), ([], [('01', 'vmC', '1.0', '100'), ('01', 'vmA', '1.1', '101'), ('01', 'vm-B.x', '1.2', '102')]))
        rnd = random.Random(1)
        for _ in range(3):
            order = rnd.sample(range(3), 3)
            shuffled = [(r[0], *(r[1 + i] for i in order)) for r in rnd.sample(runq, 24)]
            self.assertEqual(self.csv(table(rnd.sample(physc, 24), names), table(shuffled, [names[i] for i in order])), (wanted, []))

    def test_files_that_match_are_staged_as_before(self):
        old = subprocess.run(['git', '-C', ROOT, 'show', f'{BEFORE}:nfit-stage-nmon'], capture_output=True)
        if old.returncode:
            self.skipTest('needs the git history')
        with open(os.path.join(self.dir, 'old-stage'), 'wb') as fh:
            fh.write(old.stdout)
        os.chmod(fh.name, 0o755)
        names = ['vmC', 'vmA', 'vmB', 'vmOnlyHere']
        physc = table([(h, 0.25, '', h, 2) for h in range(24)] + [('2026-06-02 00:01:00', '1.50', '0', '', '')], names)
        runq = table([(h, 0, h, '') for h in range(24)] + [('2026-06-02 00:01:00', '', '7', '')], ['vmB', 'vmC', 'vmA'])
        content = []
        for program in ('old-stage', 'nfit-stage-nmon'):
            self.csv(physc, runq, program=program)
            content.append(b''.join(pathlib.Path(self.dir, 'stage', 'csv_analysis', n).read_bytes() for n in ('.nfit.cache.data', '.nfit.cache.states')))
            subprocess.run(['mv', 'stage', f'stage-{program}'], cwd=self.dir, check=True)
        self.assertEqual(*content)

    def test_zero_blank_and_values_that_are_none(self):
        rows, said = self.csv(table([(0, '0'), (1, '0.00'), (2, ''), (3, '-1'), (4, 'n/a'), (5, 'nan'), (6, '1e-3'), (7, ' 2 ')]),
                              table([(0, 0), (1, ''), (2, 5), (3, 5), (4, ''), (5, -1), (6, 'x'), (7, '1')]))
        self.assertEqual(rows, [('00', 'vmA', '0', '0'), ('01', 'vmA', '0.00', ''), ('02', 'vmA', '', '5'), ('03', 'vmA', '', '5'), ('06', 'vmA', '1e-3', ''), ('07', 'vmA', '2', '1')])
        self.assertEqual(said[:2], ['the PhysC file has 3 value(s) that are text or negative. They count as missing.', 'the run-queue file has 2 value(s) that are text or negative. They count as missing.'])

    def test_repeated_and_conflicting_values(self):
        rows, said = self.csv(table([(0, 1.0), (0, '1.00'), (1, 1), (1, 2), (2, 1), (3, 1), (3, ''), (4, 1)]), table([(0, 3), (1, 3), (2, 3), (2, 4), (3, 3), (3, 3), (3, 3), (4, 3)]))
        self.assertEqual(rows, [('00', 'vmA', '1.0', '3'), ('01', 'vmA', '', '3'), ('02', 'vmA', '1', ''), ('03', 'vmA', '1', '3'), ('04', 'vmA', '1', '3')])
        self.assertEqual(said[:3], ['3 repeated value(s) for the same time and LPAR were counted once.', '1 time(s) of an LPAR have different PhysC values. No PhysC is taken for them.',
                                    '1 time(s) of an LPAR have different run-queue values. No run queue is taken for them.'])
        # An LPAR named twice in one file is the same matter.
        rows, said = self.csv(table([(0, 1, 1), (1, 1, 2)], ['vmA', 'vmA']), table([(0, 3), (1, 3)]))
        self.assertEqual((rows, len(said)), ([('00', 'vmA', '1', '3'), ('01', 'vmA', '', '3')], 2))
        # Whichever comes first.
        a, b = [(0, 1), (0, 2), (1, 5), (1, '5.0')], [(1, '5.0'), (0, 2), (1, 5), (0, 1)]
        self.assertEqual(self.csv(table(a), table([(0, 1), (1, 1)])), self.csv(table(b), table([(1, 1), (0, 1)])))

    def test_times_that_are_none(self):
        good = ['2026-06-01 00:00:00', '2026-6-1 1:00:00', '2026-06-01 02:00:00.250', '2028-02-29 00:00:00']
        bad = ['', 'Time', '2026-06-01', '2026-02-30 00:00:00', '2026-06-01 24:00:00', '2026-06-01 00:60:00', '01/06/2026 00:00:00', '2026-06-01 03:00:00Z', '1780272000']
        rows, said = self.csv(table([(t, 1) for t in good + bad]), table([(t, 2) for t in bad[1:] + good]))
        self.assertEqual([r[0] for r in rows], ['00', '01', '02', '2028-02-29 00:00:00'])
        self.assertEqual({r[2:] for r in rows}, {('1', '2')})
        self.assertEqual(said, ['the PhysC file has 9 row(s) whose first column is not a time (YYYY-MM-DD HH:MM:SS). They are left out.',
                                'the run-queue file has 8 row(s) whose first column is not a time (YYYY-MM-DD HH:MM:SS). They are left out.'])

    def test_columns_that_one_file_does_not_have(self):
        names = [f'x{i}' for i in range(7)]
        rows, said = self.csv(table([(0, 1, 2)], ['vmA', 'vmB']), table([(0, 5, *range(7))], ['vmA'] + names))
        self.assertEqual(rows, [('00', 'vmA', '1', '5'), ('00', 'vmB', '2', '')])
        self.assertEqual(said, ['7 LPAR(s) of the run-queue file are left out: the PhysC file does not name them (x0, x1, x2, x3, x4 and 2 more).',
                                '1 of 2 interval(s) with CPU consumption have no run queue, on 1 LPAR(s) (vmB). nfit leaves those intervals out.'])

    def test_files_as_spreadsheets_write_them(self):
        rows, said = self.csv('\ufeff' + table([(0, 1, 2), (1, 1)], ['vmA', ' vmB ']).replace('\n', ',\r\n') + ',,\r\n\r\n', table([(0, 3, 4), (1, 3, 4)], ['vmB', 'vmA']).replace('\n', '\r\n'))
        self.assertEqual((rows, said), ([('00', 'vmA', '1', '4'), ('00', 'vmB', '2', '3'), ('01', 'vmA', '1', '4'), ('01', 'vmB', '', '3')], []))

    def test_input_that_cannot_be_used_keeps_the_cache(self):
        self.csv(table([(0, 1)]), table([(0, 1)]))
        for physc, runq, reason in (('', None, "The PhysC file 'pc.csv' is empty."), ('Time\n2026-06-01 00:00:00\n', None, "The first line of the PhysC file 'pc.csv' names no LPAR."),
                                    (table([('x', 1)]), None, "The PhysC file 'pc.csv' has no row with a time."), (table([(0, '')]), None, 'The input holds no CPU consumption'),
                                    (table([(0, 1)]), '', "The run-queue file 'rq.csv' is empty.")):
            with self.subTest(reason):
                said = self.csv(physc, runq, code=1)
                self.assertIn(f'csv_analysis was not staged: {reason}', said)
                self.assertIn('Its cache is as it was.', said)
        r = subprocess.run(['./nfit-stage-nmon', '-pc', 'pc.csv', '-rq', 'none.csv'], cwd=self.dir, capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("Run-queue data file (--runq-data) 'none.csv' not found", r.stderr)

    def test_the_configuration_states_end_as_before(self):
        self.csv(table([(0, 1, 1), (1, 1, ''), (2, 1, '')], ['vmA', 'vmGone']), table([(0, 1, 1), (1, 1, ''), (2, 1, ''), (9, 1, 1)], ['vmA', 'vmGone']))
        with open(os.path.join(self.dir, 'stage', 'csv_analysis', '.nfit.cache.states')) as fh:
            states = json.load(fh)
        self.assertEqual([(s['end_epoch'] - s['start_epoch']) // 3600 for vm in ('vmA', 'vmGone') for s in states[vm]], [2, 0])

    def test_the_memory_does_not_grow_with_the_files(self):
        names = [f'vm{i:02d}' for i in range(40)]

        def peak(days):
            times = [f'2026-06-{1 + m // 1440:02d} {m // 60 % 24:02d}:{m % 60:02d}:00' for m in range(1440 * days)]
            self.csv(table([(t, *([1.25] * 40)) for t in times], names), table([(t, *([3] * 40)) for t in reversed(times)], names))
            code = ('import os,resource,subprocess;subprocess.run(["perl","./nfit-stage-nmon","-pc","pc.csv","-rq","rq.csv","--cleanup"],capture_output=True,check=True,'
                    'env=dict(os.environ,PATH="./sorting:"+os.environ["PATH"]));print(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss)')
            return int(subprocess.run(['python3', '-c', code], cwd=self.dir, capture_output=True, text=True, check=True).stdout)
        # sort(1) keeps what it can in memory and writes the rest to disk; it is held to 1 MB here, so that the program shows.
        os.makedirs(os.path.join(self.dir, 'sorting'))
        with open(os.path.join(self.dir, 'sorting', 'sort'), 'w') as fh:
            fh.write('#!/bin/sh\nPATH=/usr/bin:/bin\nexec sort -S 1M "$@"\n')
        os.chmod(fh.name, 0o755)
        small, large = peak(1), peak(8)
        self.assertLess(large, small * 1.25, (small, large))


if __name__ == '__main__':
    unittest.main(verbosity=2)
