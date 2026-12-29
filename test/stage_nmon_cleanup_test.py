#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/stage_nmon_cleanup_test.py
# PURPOSE  : Staging NMON files again with --cleanup (28 December 2026), through
#            the complete program, on synthetic captures.
#            - the directory is staged again, more than once; without --cleanup
#              the old data stays and the program says so;
#            - nfit-profile then gives the figures of a clean start, also where the
#              old data held the idle percentage as the run queue;
#            - every system is staged again, not only the first;
#            - a directory staged from InfluxDB, or holding pool observations, is
#              refused before anything is changed, and the others are still staged.
# USAGE    : python3 test/stage_nmon_cleanup_test.py
# ==============================================================================
import csv
import glob
import os
import shutil
import subprocess
import unittest

from stage_nmon_runq_test import CPU, IDLE, QUEUE, ROOT, StagingCase, capture

BEFORE = '1c741be'       # the last commit that read CPU_ALL


class CleanupTests(StagingCase):

    def test_an_existing_directory_is_kept_or_staged_again(self):
        self.write(capture([[CPU, QUEUE, IDLE]]))
        self.assertEqual(self.stage().returncode, 0)
        self.write(capture([[CPU, 'PROC,9', IDLE]]))
        r = self.stage()
        self.assertEqual((r.returncode, self.staged()), (0, ['3']))
        self.assertIn('already exists. Use --cleanup', r.stderr)
        for _ in range(2):
            r = self.stage('--cleanup')
            self.assertEqual((r.returncode, self.staged()), (0, ['9']), r.stderr)
        self.assertEqual(sorted(f for f in os.listdir(os.path.join(self.dir, 'stage', 'DEMO001')) if 'lock' in f), ['.nfit.cache.publish.lock'])      # created once, never removed

    def test_the_directory_of_another_stager_is_not_touched(self):
        self.write(capture([[CPU, QUEUE, IDLE]]))
        self.assertEqual(self.stage().returncode, 0)
        folder = os.path.join(self.dir, 'stage', 'DEMO001')
        manifest, pool = os.path.join(folder, '.nfit.cache.manifest'), os.path.join(folder, '.nfit.cache.pool.series')
        for text, orphan, reason in (('staged_by: nfit-stage-influxdb.py v10\n', False, 'was staged by nfit-stage-influxdb.py'),
                                     ('cache_build_status: success\n', True, 'holds pool observations staged from InfluxDB'),
                                     ('staged_by: nfit-stage-nmon v10\n', True, 'holds pool observations staged from InfluxDB')):
            with open(manifest, 'w') as fh:
                fh.write(text)
            if orphan:
                open(pool, 'w').close()
            for flags in (('--cleanup',), ('--cleanup', '--preserve-results')):
                kept = sorted(os.listdir(folder))
                r = self.stage(*flags)
                self.assertEqual((r.returncode, sorted(os.listdir(folder)), self.staged()), (1, kept, ['3']), r.stderr)
                self.assertIn(f"{reason}. Nothing was changed. Stage the NMON files into another directory (--stagedir).", r.stderr)
        os.unlink(pool)
        # A directory this program staged before it named itself in the manifest.
        with open(manifest, 'w') as fh:
            fh.write('cache_build_status: success\n')
        self.assertEqual(self.stage('--cleanup').returncode, 0)

    def profile(self, *flags):
        for path in glob.glob(os.path.join(self.dir, 'output', '*')):
            os.unlink(path)
        env = dict({k: v for k, v in os.environ.items() if not k.startswith('NFIT_')}, TZ='UTC', LC_ALL='C')
        r = subprocess.run(['./nfit-profile', '--nmondir', 'stage/DEMO001', '--decay-over-states', '--runq-perc-behavior=match', *flags],
                           cwd=self.dir, env=env, capture_output=True, text=True, timeout=600)
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        path, = glob.glob(os.path.join(self.dir, 'output', '*hybrid-state-decay*.csv'))
        with open(path) as fh:
            row, = csv.DictReader(fh)
        return row

    def test_staging_again_replaces_the_figures_of_the_idle_time(self):
        old = subprocess.run(['git', '-C', ROOT, 'show', f'{BEFORE}:nfit-stage-nmon'], capture_output=True)
        if old.returncode:
            self.skipTest('needs the git history')
        # Two threads on a quiet LPAR that is idle for most of the time, PROC written before CPU_ALL.
        self.write(capture([['LPAR,0.6,4,32,8,2', 'PROC,2', 'CPU_ALL,10,5,0,85']] * (30 * 288), step=5))
        program = os.path.join(self.dir, 'nfit-stage-nmon')
        with open(program, 'wb') as fh:
            fh.write(old.stdout)
        self.assertEqual(self.stage().returncode, 0)
        self.assertEqual(set(self.staged()), {'85'})
        wrong = self.profile()
        shutil.copy2(os.path.join(ROOT, 'nfit-stage-nmon'), program)
        self.assertEqual(self.stage('--cleanup').returncode, 0)
        self.assertEqual(set(self.staged()), {'2'})
        again = self.profile()
        shutil.rmtree(os.path.join(self.dir, 'stage'))
        self.assertEqual(self.stage().returncode, 0)
        clean = self.profile()
        self.assertEqual(again, clean)
        self.assertEqual([(r['Pressure'], r['Cycle VP'], r['Target VP']) for r in (wrong, clean)], [('True', '4', '2'), ('False', '2', '1')])


    def test_every_system_is_staged_again(self):
        def write(queue):
            for i in (1, 2, 3):
                self.write(capture([[CPU, f'PROC,{queue}', IDLE]], host=f'demo0{i}').replace('DEMO001', f'DEMO00{i}'), name=f'demo0{i}.nmon')

        def queues():
            out = []
            for i in (1, 2, 3):
                with open(os.path.join(self.dir, 'stage', f'DEMO00{i}', '.nfit.cache.data')) as fh:
                    out += [row['RunQ'] for row in csv.DictReader(fh)]
            return out
        write(3)
        self.assertEqual(self.stage().returncode, 0)
        write(5)
        self.assertEqual(self.stage('--cleanup').returncode, 0)
        self.assertEqual(queues(), ['5', '5', '5'])
        open(os.path.join(self.dir, 'stage', 'DEMO002', '.nfit.cache.pool.observations.csv.gz'), 'w').close()
        write(7)
        self.assertEqual(self.stage('--cleanup').returncode, 1)
        self.assertEqual(queues(), ['7', '5', '7'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
