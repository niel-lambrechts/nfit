#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/stage_nmon_discovery_test.py
# PURPOSE  : Which recordings nfit-stage-nmon finds (30 December 2026), through
#            the complete program, on synthetic captures.
#            - every run searches --srcdir anew: a recording that was added,
#              changed, moved or removed counts, and so does another --srcdir; the
#              list an earlier version kept in the staging directory is not read;
#            - a directory or a file that cannot be read ends the run before any
#              cache is touched, unless the time window leaves the file out;
#            - files that name no LPAR or system are left out, which is said.
# USAGE    : python3 test/stage_nmon_discovery_test.py
# ==============================================================================
import csv
import os
import shutil
import subprocess
import time
import unittest
from datetime import datetime

from stage_nmon_runq_test import CPU, StagingCase, capture

LIST = '.nfit_repo_scan.cache'


def recording(host, day, serial='DEMO001', queue=3, readings=3):
    return capture([[CPU, f'PROC,{queue}']] * readings, host=host, start=datetime(2026, 6, day, 9)).replace('DEMO001', serial)


class DiscoveryCase(StagingCase):

    def rows(self, serial='DEMO001'):
        """{ (LPAR, day): the run queues staged }"""
        found = {}
        with open(os.path.join(self.dir, 'stage', serial, '.nfit.cache.data')) as fh:
            for row in csv.DictReader(fh):
                found.setdefault((row['VMName'], int(row['Timestamp'][8:10])), []).append(row['RunQ'])
        return found

    def good(self, *flags):
        r = self.stage(*flags)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r

    def cache(self):
        content = {}
        for folder, _, names in os.walk(os.path.join(self.dir, 'stage')):
            for name in names:
                with open(os.path.join(folder, name), 'rb') as fh:
                    content[os.path.join(folder, name)] = fh.read()
        return content


class DiscoveryTests(DiscoveryCase):

    def test_recordings_added_changed_moved_and_removed(self):
        self.write(recording('app1', 1), 'a.nmon')
        self.write(recording('app2', 1), 'b.nmon')
        self.good()
        self.assertEqual(sorted(self.rows()), [('app1', 1), ('app2', 1)])
        self.assertFalse(os.path.exists(os.path.join(self.dir, 'stage', LIST)))
        self.write(recording('app1', 2), 'c.nmon')                                      # added
        self.good('--cleanup')
        self.assertEqual(sorted(self.rows()), [('app1', 1), ('app1', 2), ('app2', 1)])
        path = os.path.join(self.dir, 'demo', 'c.nmon')
        stamp = os.stat(path).st_mtime
        self.write(recording('app1', 2, readings=5), 'c.nmon')                          # it has grown
        self.good('--cleanup')
        self.assertEqual(len(self.rows()[('app1', 2)]), 5)
        self.write(recording('app3', 2, queue=7), 'c.nmon')                             # another file by the same name and time
        os.utime(path, (stamp, stamp))
        self.good('--cleanup')
        self.assertEqual(sorted(self.rows()), [('app1', 1), ('app2', 1), ('app3', 2)])
        os.makedirs(os.path.join(self.dir, 'demo', 'x', 'y'))
        os.rename(path, os.path.join(self.dir, 'demo', 'x', 'y', 'c.nmon'))             # moved
        os.unlink(os.path.join(self.dir, 'demo', 'b.nmon'))                             # removed
        r = self.good('--cleanup')
        self.assertEqual(sorted(self.rows()), [('app1', 1), ('app3', 2)])
        self.assertEqual(r.stderr, '')

    def test_a_modification_time_that_changed(self):
        now = time.time()
        for name, age in (('a.nmon', 40), ('b.nmon', 40)):
            self.write(recording('app1', 1 if name == 'a.nmon' else 2), name)
            os.utime(os.path.join(self.dir, 'demo', name), (now - age * 86400,) * 2)
        self.good()
        os.utime(os.path.join(self.dir, 'demo', 'b.nmon'), (now, now))
        self.good('--cleanup', '--days', '7')
        self.assertEqual(sorted(self.rows()), [('app1', 2)])

    def test_another_source_with_the_same_system(self):
        self.write(recording('app1', 1), 'a.nmon')
        self.good()
        other = os.path.join(self.dir, 'other')
        os.mkdir(other)
        with open(os.path.join(other, 'a.nmon'), 'w') as fh:
            fh.write(recording('app4', 3))
        for source, expected in (('other', ('app4', 3)), ('demo', ('app1', 1))):
            r = subprocess.run(['./nfit-stage-nmon', '--srcdir', source, '--cleanup'], cwd=self.dir, capture_output=True, text=True, timeout=300)
            self.assertEqual((r.returncode, sorted(self.rows())), (0, [expected]), r.stderr)

    def test_the_list_of_an_earlier_version_is_not_read(self):
        self.write(recording('app1', 1), 'a.nmon')
        os.mkdir(os.path.join(self.dir, 'stage'))
        path, text = os.path.join(self.dir, 'stage', LIST), '/none/x.nmon\t1\tgone\tDEMO009\n'
        with open(path, 'w') as fh:
            fh.write(text)
        r = self.good()
        self.assertNotIn('DEMO009', r.stdout + r.stderr)
        self.assertEqual(sorted(self.rows()), [('app1', 1)])
        with open(path) as fh:
            self.assertEqual(fh.read(), text)

    def test_what_cannot_be_read_keeps_every_cache(self):
        def damaged(name='bad.nmon.gz', data=b'\x1f\x8b\x08\x00not a gzip file'):
            path = os.path.join(self.dir, 'demo', name)
            with open(path, 'wb') as fh:
                fh.write(data)
            return path

        def folder():
            path = os.path.join(self.dir, 'demo', 'closed')
            os.mkdir(path, 0)
            self.addCleanup(lambda: os.path.isdir(path) and os.chmod(path, 0o700))
            return path

        def closed():
            path = damaged('bad.nmon', recording('app2', 1).encode())
            os.chmod(path, 0)
            return path

        def link():
            path = os.path.join(self.dir, 'demo', 'bad.nmon')
            os.symlink('/none/bad.nmon', path)
            return path
        file_text = "1 file(s) under --srcdir cannot be read (for example '{}'). Repair them, or move them out of the source directory. Nothing was staged."
        for name, prepare, said in (('damaged gzip', damaged, file_text), ('damaged bzip2', lambda: damaged('bad.nmon.bz2'), file_text), ('a link to nothing', link, file_text),
                                    ('no permission for a file', closed, file_text), ('no permission for a directory', folder, 'closed\' cannot be read (Permission denied). Nothing was staged.')):
            with self.subTest(name):
                self.setUp()
                self.write(recording('app1', 1), 'a.nmon')
                self.write(recording('app9', 1, 'DEMO002'), 'z.nmon')
                self.good()
                before = self.cache()
                self.write(recording('app1', 2), 'b.nmon')
                path = prepare()
                if 'permission' in name and os.access(path, os.R_OK):
                    continue                                                            # run as root
                for flags in (('--cleanup',), ('--cleanup', '--mgsys', 'DEMO001'), ('--cleanup', '--vms', 'app1')):
                    r = self.stage(*flags)
                    self.assertEqual((r.returncode, self.cache()), (2, before), r.stderr)
                    self.assertIn(said.format(os.path.basename(path)), r.stderr)
                if name == 'damaged gzip':                                              # outside the time window it does not matter
                    os.utime(path, (time.time() - 40 * 86400,) * 2)
                    self.good('--cleanup', '--days', '7')
                    self.assertEqual(sorted(self.rows()), [('app1', 1), ('app1', 2)])
                    shutil.rmtree(os.path.join(self.dir, 'stage'))                      # nor is anything made on a first run
                    os.utime(path)
                    self.assertEqual((self.stage().returncode, os.path.exists(os.path.join(self.dir, 'stage'))), (2, False))

    def test_a_recording_that_goes_away_during_the_run(self):
        self.write(recording('app1', 1), 'a.nmon')
        self.write(recording('app2', 1), 'b.nmon.gz')
        self.write(recording('app9', 1, 'DEMO002'), 'z.nmon')
        self.good()
        before = self.rows()
        self.write(recording('app9', 2, 'DEMO002'), 'z.nmon')
        os.mkdir(os.path.join(self.dir, 'bin'))
        program = os.path.join(self.dir, 'bin', 'gzip')
        with open(program, 'w') as fh:                                                  # a.nmon was found by then, and is not read yet
            fh.write(f'#!/bin/sh\nrm -f "{self.dir}/demo/a.nmon"\nexec {shutil.which("gzip")} "$@"\n')
        os.chmod(program, 0o755)
        path = os.environ['PATH']
        self.addCleanup(os.environ.update, PATH=path)
        os.environ['PATH'] = os.path.dirname(program) + ':' + path
        r = self.stage('--cleanup')
        self.assertEqual((r.returncode, self.rows(), sorted(self.rows('DEMO002'))), (1, before, [('app9', 2)]), r.stderr)
        self.assertIn("DEMO001 was not staged: 'a.nmon' cannot be read to its end.", r.stderr)

    def test_files_without_a_name_are_left_out_and_said(self):
        self.write(recording('app1', 1), 'a.nmon')
        for name, text in (('empty.nmon', ''), ('text.nmon', 'hello\n'), ('noserial.nmon', 'AAA,host,app5\nBBBL,1\n'), ('notes.txt', 'x')):
            self.write(text, name)
        with open(os.path.join(self.dir, 'demo', 'empty.nmon.gz'), 'wb'):
            pass
        os.mkdir(os.path.join(self.dir, 'demo', 'folder.nmon'))
        os.mkdir(os.path.join(self.dir, 'demo', 'lost+found'), 0)
        r = self.good()
        self.assertEqual(sorted(self.rows()), [('app1', 1)])
        self.assertIn("Warning: 4 file(s) do not state an LPAR and a managed system in their first lines (AAA,host and AAA,SerialNumber) and are left out (for example 'empty.nmon').", r.stderr)
        self.assertIn('Found 1 recording(s).', r.stdout)

    def test_a_long_compressed_recording(self):
        """gzip is stopped after the first lines: that is no damage."""
        self.write(recording('app1', 1, readings=900) + ''.join(f'TOP,{i},{i * 7919 % 1000003}\n' for i in range(60000)), 'a.nmon.gz')
        r = self.good()
        self.assertEqual((len(self.rows()[('app1', 1)]), r.stderr), (900, ''))


if __name__ == '__main__':
    unittest.main(verbosity=2)
