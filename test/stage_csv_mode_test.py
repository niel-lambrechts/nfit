#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/stage_csv_mode_test.py
# PURPOSE  : An exported CSV file and NMON files are staged apart (30 December
#            2026), through the complete program, on synthetic input.
#            - an export goes into csv_analysis and nowhere else; an option that
#              selects NMON files is refused with it, by every name it has;
#            - an option of an export is refused with --srcdir;
#            - a refused command creates and changes nothing;
#            - an inventory that is not there, or that names no LPARs, is refused,
#              and so is a command without a source.
# USAGE    : python3 test/stage_csv_mode_test.py
# ==============================================================================
import json
import os
import subprocess
import unittest

from stage_nmon_runq_test import CPU, QUEUE, StagingCase, capture

NMON_ONLY = {'--mgsys': ('--mgsys', '--system', '--serial', '--host'), '--vms': ('--vms',), '--vm-list': ('--vm-list', '-l'), '--days': ('--days',),
             '--startd': ('--startd', '--start-date'), '--endd': ('--endd', '--end-date')}
VALUE = {'--mgsys': 'DEMO001', '--vms': 'demo01', '--vm-list': 'hosts', '--days': '9', '--startd': '2026-06-01', '--endd': '2026-06-01'}
CSV_ONLY = {'--runq-data': ('--runq-data', '-rq'), '--config': ('--config',)}


class ModeCase(StagingCase):

    def setUp(self):
        super().setUp()
        self.write(capture([[CPU, QUEUE]] * 3))
        for name, text in (('physc.csv', 'Timestamp,app1\n2026-06-01 09:00:00,0.60\n2026-06-01 09:01:00,0.80\n'), ('hosts', 'demo01\n'),
                           ('runq.csv', 'Timestamp,app1\n2026-06-01 09:00:00,0\n2026-06-01 09:01:00,3\n'), ('vms.csv', 'hostname,smt,entitledcpu,maxcpu\napp1,4,1.50,6\n')):
            self.put(name, text)

    def put(self, name, text):
        with open(os.path.join(self.dir, name), 'w', newline='', encoding='utf-8') as fh:
            fh.write(text)

    def run_stager(self, *flags):
        return subprocess.run(['./nfit-stage-nmon', *flags], cwd=self.dir, capture_output=True, text=True, timeout=300)

    def export(self, *flags):
        return self.run_stager('--physc-data', 'physc.csv', '--runq-data', 'runq.csv', *flags)

    def tree(self):
        """Every file under the staging directory with its content."""
        found = {}
        for folder, folders, names in os.walk(os.path.join(self.dir, 'stage')):
            found.update({os.path.join(folder, name): None for name in folders})
            for name in names:
                with open(os.path.join(folder, name), 'rb') as fh:
                    found[os.path.join(folder, name)] = fh.read()
        return found

    def refused(self, r, *texts):
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        for text in texts:
            self.assertIn(text, r.stderr)

    def setting(self, name):
        with open(os.path.join(self.dir, 'stage', 'csv_analysis', '.nfit.cache.states')) as fh:
            return json.load(fh)['app1'][0]['metadata'][name]


class ModeTests(ModeCase):

    def test_an_export_never_replaces_the_cache_of_a_system(self):
        self.assertEqual(self.stage('--mgsys', 'DEMO001').returncode, 0)
        before = self.tree()
        for option, names in NMON_ONLY.items():
            for name in names:
                for more in ((), ('--cleanup',)):
                    with self.subTest(option=name, more=more):
                        self.refused(self.export(name, VALUE[option], *more), f'Only for NMON files (--srcdir), not for --physc-data, which is staged as a whole into csv_analysis: {option}. Nothing was staged.')
                        self.assertEqual(self.tree(), before)
        self.refused(self.export('--serial', 'DEMO001', '--vms', 'demo01'), 'csv_analysis: --mgsys, --vms.')

    def test_an_export_is_staged_and_staged_again(self):
        self.assertEqual(self.stage().returncode, 0)
        before = self.tree()
        for physc, flags in (('0.60', ()), ('0.90', ('--cleanup',)), ('0.70', ('--cleanup', '--preserve-results', '--publish-wait', '5'))):
            self.put('physc.csv', f'Timestamp,app1\n2026-06-01 09:00:00,{physc}\n')
            r = self.export(*flags)
            self.assertEqual(r.returncode, 0, r.stderr)
            with open(os.path.join(self.dir, 'stage', 'csv_analysis', '.nfit.cache.data')) as fh:
                self.assertEqual(fh.read(), f'Timestamp,VMName,PhysC,RunQ\n2026-06-01 09:00:00,app1,{physc},0\n')
        self.assertEqual({k: v for k, v in self.tree().items() if 'csv_analysis' not in k and not k.endswith('.nfit.cache.lock')}, {k: v for k, v in before.items() if not k.endswith('.nfit.cache.lock')})

    def test_the_options_of_an_export_are_refused_for_nmon_files(self):
        for fresh in (True, False):
            before = self.tree()
            self.assertEqual(before == {}, fresh)
            for option, names in CSV_ONLY.items():
                for name in names:
                    with self.subTest(option=name, fresh=fresh):
                        self.refused(self.stage(name, 'runq.csv', '--cleanup'), f'Only for an exported CSV file (--physc-data), not for --srcdir: {option}. Nothing was staged.')
                        self.assertEqual(self.tree(), before)
            self.assertEqual(self.stage().returncode, 0)

    def test_a_command_without_a_source(self):
        for flags in ((), ('--cleanup',), ('--mgsys', 'DEMO001')):
            r = self.run_stager(*flags)
            self.refused(r, 'A data source is required: --srcdir for NMON files or --physc-data for an exported CSV file. Nothing was staged.', 'Usage:')
        self.assertFalse(os.path.exists(os.path.join(self.dir, 'stage')))
        for flag in ('--help', '--version'):
            self.assertEqual((self.run_stager(flag).returncode, self.run_stager(flag).stderr), (0, ''))

    def test_the_inventory_of_an_export(self):
        self.assertEqual(self.export('--config', 'vms.csv').returncode, 0)
        self.assertEqual([self.setting(n) for n in ('entitlement', 'smt', 'max_cpu')], ['1.50', '4', '6'])
        before = self.tree()
        r = self.export('--config', 'none.csv', '--cleanup')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("VM configuration file (--config) 'none.csv' not found.", r.stderr)
        self.assertEqual(self.tree(), before)
        for text in ('server,smt\napp1,4\n', ''):
            self.put('other.csv', text)
            r = self.export('--config', 'other.csv', '--cleanup')
            self.assertEqual(r.returncode, 1, r.stderr)
            self.assertIn("The VM configuration file (--config) has no 'hostname' column.", r.stderr)
            self.assertIn('Its cache is as it was.', r.stderr)
            self.assertEqual({k: v for k, v in self.tree().items() if 'lock' not in k}, {k: v for k, v in before.items() if 'lock' not in k})
        # As a spreadsheet writes it.
        self.put('sheet.csv', '\ufeffHostname, SMT,EntitledCPU,MaxCPU\r\napp1,2,0.75,5\r\n')
        self.assertEqual(self.export('--config', 'sheet.csv', '--cleanup').returncode, 0)
        self.assertEqual([self.setting(n) for n in ('entitlement', 'smt', 'max_cpu')], ['0.75', '2', '5'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
