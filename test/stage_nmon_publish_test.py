#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/stage_nmon_publish_test.py
# PURPOSE  : How nfit-stage-nmon replaces a cache (29 December 2026), through the
#            complete program, on synthetic captures.
#            - a run that fails while it reads, builds or checks leaves the cache
#              of the system as it was, byte for byte, and stages the others;
#            - a run killed at any step leaves the old or the new generation, or a
#              directory the readers refuse until it is recovered; the next run of
#              this program, or the recovery of nfit-stage-influxdb, completes it;
#            - it waits for running analyses, and an analysis waits for it;
#            - history, proposals, sample stores and, with --preserve-results, the
#              results cache are kept;
#            - runs of this program share a base directory, but not a system, and
#              not a directory nfit-stage-influxdb is writing.
# USAGE    : python3 test/stage_nmon_publish_test.py
# ==============================================================================
import fcntl
import importlib.machinery
import importlib.util
import json
import os
import shutil
import signal
import subprocess
import sys
import time
import unittest

from stage_nmon_runq_test import CPU, IDLE, QUEUE, ROOT, StagingCase, capture

FILES = ('.nfit.cache.data', '.nfit.cache.states', '.nfit.cache.manifest', '.nfit_stage_id')
CONTENT = FILES[:2]
BEFORE_COMMIT = ('work_written', 'validated')
AFTER_COMMIT = ('journal',) + tuple(f'publish:{what}:{name}' for name in FILES for what in ('moved', 'placed')) + ('publish:invalidated', 'publish:journal_removed')
# The program as it is, with something to happen at a step.
AT_STEP = r'''our $PUBLISH_FAULT = sub { return unless $_[0] eq $ENV{STEP}; kill 'KILL', $$ if $ENV{ACT} eq 'kill'; die "interrupted\n" if $ENV{ACT} eq 'die';
open my $f, '>', $ENV{MARK} or die; close $f; sleep 2 }; $0 = './nfit-stage-nmon'; do $0; die $@'''


def influx_stager():
    try:
        loader = importlib.machinery.SourceFileLoader('influx_stager', os.path.join(ROOT, 'nfit-stage-influxdb'))
        module = importlib.util.module_from_spec(importlib.util.spec_from_loader('influx_stager', loader))
        loader.exec_module(module)
        return module
    except (ImportError, SystemExit):
        return None


class PublicationTests(StagingCase):

    def setUp(self):
        super().setUp()
        self.folder = os.path.join(self.dir, 'stage', 'DEMO001')
        self.env = dict({k: v for k, v in os.environ.items() if not k.startswith('NFIT_')}, TZ='UTC', LC_ALL='C')

    def first(self, queue=3):
        """The first generation, and the captures of the second in place."""
        self.write(capture([[CPU, QUEUE, IDLE]] * 5))
        r = self.stage()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.write(capture([[CPU.replace('0.6', '0.7'), 'PROC,9', IDLE]] * 6))
        return self.contents()

    def contents(self, names=FILES):
        out = {}
        for name in names:
            with open(os.path.join(self.folder, name), 'rb') as fh:
                out[name] = fh.read()
        return out

    def at(self, step, act, *flags, wait=True):
        env = dict(self.env, STEP=step, ACT=act, MARK=os.path.join(self.dir, 'mark'))
        p = subprocess.Popen(['perl', '-e', AT_STEP, '--', '--srcdir', 'demo', *flags], cwd=self.dir, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        if wait:
            p.out, p.err = p.communicate(timeout=60)
            return p
        for _ in range(200):
            if os.path.exists(env['MARK']):
                return p
            time.sleep(0.05)
        self.fail('the step was not reached')

    def nfit(self, wait=True):
        cmd = ['./nfit', '--nmondir', 'stage/DEMO001', '-p', '90', '--profile-label', 'P90']
        p = subprocess.Popen(cmd, cwd=self.dir, env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        if wait:
            p.out, p.err = p.communicate(timeout=60)
        return p

    def leftovers(self):
        return sorted(set(os.listdir(self.folder)) & {'.work', '.publish.journal', '.nfit.stage.lock', '.nfit.cache.lock', 'nmon_view'})

    # -- a run that fails -------------------------------------------------------------
    def test_a_failure_before_the_publication_keeps_the_cache(self):
        def damaged(name='demo02.nmon.gz'):
            self.write(capture([[CPU, QUEUE]] * 2000, host='demo02'), name=name)
            path = os.path.join(self.dir, 'demo', name)
            os.truncate(path, os.path.getsize(path) - 200)

        def unreadable():
            os.chmod(os.path.join(self.dir, 'demo', 'demo01.nmon'), 0)

        def program(name, text):
            def put():
                os.makedirs(os.path.join(self.dir, 'bin'), exist_ok=True)
                with open(os.path.join(self.dir, 'bin', name), 'w') as fh:
                    fh.write(text)
                os.chmod(fh.name, 0o755)
                os.environ['PATH'] = os.path.join(self.dir, 'bin') + ':' + os.environ['PATH']
            return put

        def no_consumption():
            self.write(capture([[QUEUE, IDLE]] * 5))

        path = os.environ['PATH']
        self.addCleanup(os.environ.update, PATH=path)
        for name, prepare, reason, flags in (
                ('a damaged file', damaged, "'demo02.nmon.gz' cannot be read to its end. Repair it, or move it out of the source directory.", ()),
                ('a file that cannot be opened', unreadable, "'demo01.nmon' cannot be read to its end.", ()),
                ('a sort that fails', program('sort', '#!/bin/sh\necho 2026-06-01 09:00:00,demo01,1,1\nexit 2\n'), 'The external sort command failed with exit status 2.', ()),
                ('no consumption', no_consumption, 'The input holds no CPU consumption (PhysC) for any LPAR.', ()),
                ('no file in the period', lambda: None, 'No NMON file of this system is in the selected period.', ('--endd', '2001-01-01'))):
            with self.subTest(name):
                os.environ['PATH'] = path
                self.setUp()
                before = self.first()
                listing = sorted(os.listdir(self.folder))
                prepare()
                os.unlink(os.path.join(self.dir, 'stage', '.nfit_repo_scan.cache'))
                if name == 'a file that cannot be opened':
                    with open(os.path.join(self.dir, 'stage', '.nfit_repo_scan.cache'), 'w') as fh:       # as listed before
                        fh.write(f"{os.path.realpath(self.dir)}/demo/demo01.nmon\t1\tdemo01\tDEMO001\n")
                    if os.access(os.path.join(self.dir, 'demo', 'demo01.nmon'), os.R_OK):
                        continue                                                                          # run as root
                r = self.stage('--cleanup', *flags)
                self.assertEqual((r.returncode, self.contents(), sorted(os.listdir(self.folder))), (1, before, listing), r.stderr)
                self.assertIn(f'Error: DEMO001 was not staged: {reason}', r.stderr)
                self.assertIn('Its cache is as it was.', r.stderr)
                self.assertEqual(self.nfit().returncode, 0)

    def test_a_recording_that_is_still_being_written(self):
        """Its last line can be cut anywhere. A cut number is not a reading."""
        text = capture([[CPU, QUEUE, IDLE]] * 4 + [['LPAR,12.4,4,32,8,2,128', 'PROC,31,0']])
        last = text.rindex('LPAR,')
        for ending, physc, runq in (('LPAR,T0005,1', 4, 4), ('LPAR,T0005,12.4\n', 5, 4), ('LPAR,T0005,12.4\nPROC,T0005,3', 5, 4), ('LPAR,T0005,12.4\nPROC,T0005,31\n', 5, 5)):
            with self.subTest(ending):
                self.write(text[:last] + ending)
                r = self.stage('--cleanup')
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual([v for v in self.staged('PhysC') if v], (['0.6'] * 4 + ['12.4'])[:physc])
                self.assertEqual([v for v in self.staged() if v], (['3'] * 4 + ['31'])[:runq])

    def test_a_first_run_that_fails_leaves_nothing_in_the_way(self):
        self.write(capture([[QUEUE, IDLE]] * 5))
        r = self.stage()
        self.assertEqual((r.returncode, os.path.exists(self.folder)), (1, False), r.stderr)
        self.assertIn('It has no cache.', r.stderr)
        self.write(capture([[CPU, QUEUE, IDLE]]))
        self.assertEqual((self.stage().returncode, self.staged()), (0, ['3']))

    def test_the_other_systems_are_staged(self):
        for i in (1, 2, 3):
            self.write(capture([[QUEUE if i == 2 else CPU, 'PROC,4']], host=f'demo0{i}').replace('DEMO001', f'DEMO00{i}'), name=f'demo0{i}.nmon')
        r = self.stage()
        self.assertEqual((r.returncode, sorted(n for n in os.listdir(os.path.join(self.dir, 'stage')) if n.startswith('D'))), (1, ['DEMO001', 'DEMO003']))
        self.assertIn('Staging ended: 1 of 3 managed system(s) not staged', r.stdout)

    # -- a run that is killed ---------------------------------------------------------
    def test_killed_at_every_step(self):
        influx = influx_stager()
        for step in BEFORE_COMMIT + AFTER_COMMIT:
            for recover in ('this program',) + (('the other',) if influx else ()):
                with self.subTest(step=step, recover=recover):
                    self.setUp()
                    before = self.first()
                    p = self.at(step, 'kill', '--cleanup')
                    self.assertEqual(p.returncode, -signal.SIGKILL, p.err)
                    committed = step in AFTER_COMMIT and step != 'publish:journal_removed'
                    self.assertEqual(os.path.exists(os.path.join(self.folder, '.publish.journal')), committed)
                    reader = self.nfit()
                    if committed:
                        self.assertNotEqual(reader.returncode, 0)
                        self.assertIn('Run the program that staged it (nfit-stage-influxdb or nfit-stage-nmon)', reader.err)
                    else:
                        self.assertEqual(reader.returncode, 0, reader.err)
                    # A run without --cleanup recovers, and leaves it at that.
                    if recover == 'the other':
                        influx.recover_publication(self.folder, 5)
                    else:
                        r = self.stage()
                        self.assertEqual(r.returncode, 0, r.stderr)
                        self.assertIn('already exists. Use --cleanup', r.stderr)
                        self.assertEqual('Completed an interrupted publication' in r.stderr, committed)
                    self.assertEqual(self.leftovers(), ['.nfit.stage.lock'] if recover == 'the other' else [])
                    self.assertEqual(self.staged(), ['3'] * 5 if step in BEFORE_COMMIT else ['9'] * 6)
                    if step in BEFORE_COMMIT:
                        self.assertEqual(self.contents(), before)
                    self.assertEqual(self.nfit().returncode, 0)

    def test_the_recovery_itself_is_interrupted(self):
        self.first()
        self.assertEqual(self.at('publish:placed:.nfit.cache.data', 'kill', '--cleanup').returncode, -9)
        for step in ('recover:moved:.nfit.cache.states', 'recover:placed:.nfit.cache.states', 'recover:invalidated'):
            self.assertEqual(self.at(step, 'kill').returncode, -9)
        self.assertEqual(self.stage().returncode, 0)
        self.assertEqual((self.staged(), self.leftovers()), (['9'] * 6, []))

    def test_an_error_during_the_publication(self):
        self.first()
        p = self.at('publish:moved:.nfit.cache.states', 'die', '--cleanup')
        self.assertEqual(p.returncode, 1, p.err)
        self.assertIn('Its publication is not complete: run this program for the system again to complete it.', p.err)
        r = self.stage('--cleanup')
        self.assertEqual((r.returncode, self.staged(), self.leftovers()), (0, ['9'] * 6, []), r.stderr)

    def test_a_new_file_that_changed_after_it_was_checked(self):
        self.first()
        self.assertEqual(self.at('journal', 'kill', '--cleanup').returncode, -9)
        with open(os.path.join(self.folder, '.work', '.nfit.cache.states'), 'a') as fh:
            fh.write(' ')
        r = self.stage('--cleanup')
        self.assertEqual(r.returncode, 4)
        self.assertIn("cannot complete the publication of '.nfit.cache.states': the new file is missing or changed", r.stderr)
        self.assertNotEqual(self.nfit().returncode, 0)          # never a mixture

    # -- readers ----------------------------------------------------------------------
    def test_a_running_analysis_is_waited_for(self):
        before = self.first()
        with open(os.path.join(self.folder, '.nfit.cache.publish.lock'), 'a') as reader:
            fcntl.flock(reader, fcntl.LOCK_SH)
            r = self.stage('--cleanup', '--publish-wait', '1')
            self.assertEqual((r.returncode, self.contents(), self.leftovers()), (4, before, []), r.stderr)
            self.assertIn('an analysis has been reading its cache for more than 1 seconds (--publish-wait); nothing was published.', r.stderr)
            p = subprocess.Popen(['./nfit-stage-nmon', '--srcdir', 'demo', '--cleanup'], cwd=self.dir, env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
            time.sleep(1.5)
            self.assertEqual((p.poll(), self.contents()), (None, before))
        self.assertIn('Waiting for readers', p.communicate(timeout=30)[1])
        self.assertEqual((p.returncode, self.staged()), (0, ['9'] * 6))

    def test_an_analysis_waits_for_the_publication(self):
        # New data beside old states; no manifest; no identifier.
        for step in ('publish:placed:.nfit.cache.data', 'publish:moved:.nfit.cache.manifest', 'publish:moved:.nfit_stage_id'):
            with self.subTest(step=step):
                self.setUp()
                self.write(capture([[CPU, QUEUE]] * 300))
                self.assertEqual(self.stage().returncode, 0)
                old = json.loads(self.nfit().out)
                time.sleep(1.1)                    # nfit knows such data by size and time in seconds
                self.write(capture([[CPU.replace('0.6', '0.7'), QUEUE]] * 300))
                p = self.at(step, 'wait', '--cleanup', wait=False)
                reader = self.nfit(wait=False)
                out, err = reader.communicate(timeout=60)
                p.communicate(timeout=60)
                self.assertEqual((p.returncode, reader.returncode), (0, 0), err)
                self.assertIn('Waiting for a cache publication to finish', err)
                values = [json.loads(text)['metrics']['physc']['P90']['P90'] for text in (out, self.nfit().out)]
                self.assertEqual([round(v, 3) for v in values + [old['metrics']['physc']['P90']['P90']]], [0.7, 0.7, 0.6])

    def test_a_system_with_an_interrupted_publication_is_not_left_out(self):
        self.write(capture([[CPU, QUEUE]] * 300))
        self.write(capture([[CPU, QUEUE]] * 300, host='demo02').replace('DEMO001', 'DEMO002'), name='demo02.nmon')
        self.assertEqual(self.stage().returncode, 0)
        self.assertEqual(self.at('publish:moved:.nfit_stage_id', 'kill', '--cleanup').returncode, -9)
        for where in ('stage', 'stage/DEMO001'):
            r = subprocess.run(['./nfit-profile', '--nmondir', where], cwd=self.dir, env=self.env, capture_output=True, text=True, timeout=120)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn('interrupted publication that has not been recovered', r.stderr)

    # -- what is kept -----------------------------------------------------------------
    def test_what_is_not_the_staged_data_is_kept(self):
        for flags, kept in (((), False), (('--preserve-results',), True)):
            with self.subTest(flags=flags):
                self.setUp()
                before = self.first()
                store = os.path.join(self.folder, '.nfit.store', 'proposals', 'v1')
                os.makedirs(store)
                os.makedirs(os.path.join(self.folder, 'nmon_view'))         # as earlier versions left it
                history = os.path.join(self.dir, 'history', 'DEMO001')
                os.makedirs(history)
                mine = {os.path.join(store, 'p.json'): 'proposal', os.path.join(history, 'nfit.hist.2026-05.json'): '{}', os.path.join(self.folder, 'notes.txt'): 'mine',
                        os.path.join(self.folder, '.nfit.history.json'): '{"a":1}'}
                gone = [os.path.join(self.folder, '.nfit.cache.idx')]
                (mine.__setitem__(os.path.join(self.folder, '.nfit.cache.results'), 'r') if kept else gone.append(os.path.join(self.folder, '.nfit.cache.results')))
                for path, text in list(mine.items()) + [(g, 'x') for g in gone]:
                    with open(path, 'w') as fh:
                        fh.write(text)
                r = self.stage('--cleanup', *flags)
                self.assertEqual((r.returncode, self.staged()), (0, ['9'] * 6), r.stderr)
                for path, text in mine.items():
                    with open(path) as fh:
                        self.assertEqual(fh.read(), text, path)
                self.assertEqual([g for g in gone if os.path.exists(g)], [])
                self.assertEqual(self.leftovers(), [])
                self.assertTrue(os.path.exists(os.path.join(self.folder, '.nfit.history.json.bak')))
                now, self.folder = self.folder, os.path.join(self.folder, '.previous')
                self.assertEqual(self.contents(), before)                    # one generation back
                self.folder = now

    def test_the_new_cache_is_that_of_a_clean_start(self):
        self.first()
        self.assertEqual(self.stage('--cleanup').returncode, 0)
        again = self.contents(CONTENT)
        shutil.rmtree(os.path.join(self.dir, 'stage'))
        self.assertEqual(self.stage().returncode, 0)
        self.assertEqual(self.contents(CONTENT), again)

    # -- other staging runs -------------------------------------------------------------
    def test_two_runs_for_one_system(self):
        self.first()
        p = self.at('validated', 'wait', '--cleanup', wait=False)
        self.write(capture([[CPU, 'PROC,5', IDLE]]))
        r = self.stage('--cleanup')
        self.assertEqual(p.wait(timeout=30), 0)
        p.communicate()
        self.assertEqual((r.returncode, self.staged(), self.leftovers()), (0, ['5'], []), r.stderr)

    def test_the_lock_of_the_influxdb_stager(self):
        self.first()
        path = os.path.join(self.dir, 'stage', '.nfit.cache.lock')
        with open(path, 'a') as other:                             # as nfit-stage-influxdb holds it for a whole run
            fcntl.flock(other, fcntl.LOCK_EX)
            p = subprocess.Popen(['./nfit-stage-nmon', '--srcdir', 'demo', '--cleanup'], cwd=self.dir, env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            time.sleep(1)
            self.assertEqual((p.poll(), self.staged()), (None, ['3'] * 5))
            os.unlink(path)                                        # and removes it when it ends
        self.assertEqual((p.wait(timeout=30), self.staged(), os.path.exists(path)), (0, ['9'] * 6, False))
        p = self.at('validated', 'wait', '--cleanup', wait=False)
        with open(path, 'a') as other:
            self.assertRaises(BlockingIOError, fcntl.flock, other, fcntl.LOCK_EX | fcntl.LOCK_NB)
        p.communicate(timeout=30)

    def test_an_interrupted_publication_of_the_other_stager(self):
        self.first()
        with open(os.path.join(self.folder, '.nfit.cache.manifest'), 'w') as fh:
            fh.write('cache_build_status: success\nstaged_by: nfit-stage-influxdb.py v10\ntimestamp_clock: UTC\n')
        self.assertEqual(self.at('validated', 'die', '--cleanup').returncode, 1)      # refused before the step
        os.makedirs(os.path.join(self.folder, '.work'))
        for path, text in (('.work/.nfit.cache.pool.series', '{}'), ('.publish.journal', json.dumps({'version': 1, 'files': [
                {'name': '.nfit.cache.pool.series', 'op': 'replace', 'sha256': '44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a'}], 'invalidate': []}))):
            with open(os.path.join(self.folder, path), 'w') as fh:
                fh.write(text)
        r = self.stage('--cleanup')
        self.assertEqual((r.returncode, self.leftovers()), (1, []), r.stderr)
        self.assertTrue(os.path.exists(os.path.join(self.folder, '.nfit.cache.pool.series')))
        self.assertIn('was staged by nfit-stage-influxdb.py. Nothing was changed.', r.stderr)


if __name__ == '__main__':
    unittest.main(verbosity=2)
