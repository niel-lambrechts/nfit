#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/stager_fallback_test.py
# PURPOSE  : --config of nfit-stage-influxdb, the configuration of LPARs that have
#            none in InfluxDB (30 December 2026), through the complete program,
#            against a synthetic InfluxDB.
#            - a file that was named and cannot be used ends the run before any
#              cache is written: missing, without a hostname column, different rows
#              for one LPAR, values that are no setting, an LPAR of another system;
#            - rows of LPARs that InfluxDB describes are not looked at;
#            - what is assumed is named, with or without a file.
# USAGE    : python3 test/stager_fallback_test.py
# ==============================================================================
import json
import os
import unittest

import stager_pool_test as pool
from stager_selection_test import FULL, StagerCase

HEAD = 'hostname,serial,entitledcpu,smt,maxcpu,capped,procpool_id,pool_cpu,proc_clock,model,osversion\n'
GOOD = 'S1,1.50,8,4,0,2,16,3200,Demo,7.3\n'
ASSUMED = 'WARNING: the configuration of {} LPAR(s) is assumed, at least in part. Confirm it before their sizing is used:\n'


class FallbackTests(StagerCase):

    def setUp(self):
        super().setUp()
        self.csv = os.path.join(self.tmp, 'site.csv')
        self.described = {'vmC'}                                                 # by InfluxDB
        self.st.get_config_events_by_measurement = lambda *a, **k: {
            f: [e for e in events if e['host'] in self.described] for f, events in pool.config_events(*a, **k).items()}

    def put(self, text, encoding='utf-8'):
        with open(self.csv, 'w', encoding=encoding, newline='') as fh:
            fh.write(text)

    def settings(self, vm):
        with open(self.path('S1', '.nfit.cache.states')) as fh:
            state, = json.load(fh)[vm]
        m = state['metadata']
        self.assertEqual(m['serial_number'], 'S1')
        return tuple(m[k] for k in ('entitlement', 'smt', 'virtual_cpus', 'capped', 'pool_id', 'pool_cpu', 'proc_clock', 'proc_type', 'proc_version'))

    RUN = f'--mgsys S1 {FULL}'

    def test_a_usable_file(self):
        self.put(HEAD + 'vmA,' + GOOD + 'vmB,' + GOOD.replace('1.50,8,4', '0.75,4,2'))
        _, err = self.stager(f'{self.RUN} --config {self.csv}')
        self.assertEqual((self.settings('vmA'), self.settings('vmB')), ((1.5, 8, 4, 0, 2, 16, 3200.0, 'Demo', '7.3'), (0.75, 4, 2, 0, 2, 16, 3200.0, 'Demo', '7.3')))
        self.assertNotIn('is assumed', err)
        # As a spreadsheet or nfit-profile's inventory may have it, with a row that is not needed and says nothing usable.
        self.put('\ufeffHostname, EntitledCPU,SMT,MaxCPU,Capped,extra\r\n"vmA","1.50","SMT8","4.00","1","a, b"\r\nvmA,1.50,SMT8,4.00,1,"a, b"\r\nvmB,2,4,3,0,\r\nvmC,none,,2.5,,\r\n\r\n')
        self.stager(f'{self.RUN} --config {self.csv}')
        self.assertEqual((self.settings('vmA')[:4], self.settings('vmB')[:4]), ((1.5, 8, 4, 1), (2.0, 4, 3, 0)))

    def test_a_file_that_cannot_serve(self):
        self.described = {'vmA', 'vmB', 'vmC'}
        self.stager(self.RUN)
        missing = os.path.join(self.tmp, 'none.csv')
        for described in ({'vmA', 'vmB', 'vmC'}, {'vmC'}):                       # also where it would not be needed
            self.described = described
            self.refused(f'{self.RUN} --config {missing}', f'--config: {missing} cannot be read: No such file or directory.', code=2)
            self.refused(f'{self.RUN} --config {self.tmp}', 'cannot be read: Is a directory.', code=2)
            for text in ('', 'server,smt\nvmA,8\n'):
                self.put(text)
                self.refused(f'{self.RUN} --config {self.csv}', "site.csv has no 'hostname' column.", code=2)
            self.put(HEAD + 'vmA,' + GOOD.replace('Demo', 'Dem\xf6'), 'latin-1')
            self.refused(f'{self.RUN} --config {self.csv}', 'cannot be read', code=2)

    def test_rows_that_cannot_serve(self):
        self.described = {'vmA', 'vmB', 'vmC'}
        self.stager(self.RUN)
        self.described = {'vmC'}
        for row, said in ((GOOD.replace('1.50', 'many'), "entitledcpu 'many' is not a positive number"), (GOOD.replace('1.50', '0'), "entitledcpu '0' is not a positive number"),
                          (GOOD.replace('1.50', 'nan'), "entitledcpu 'nan' is not"), (GOOD.replace('1.50', '-1'), "entitledcpu '-1' is not"), (GOOD.replace('1.50', 'inf'), "entitledcpu 'inf' is not"),
                          (GOOD.replace(',8,', ',3,'), "smt '3' is not 1, 2, 4 or 8"), (GOOD.replace(',4,', ',2.5,'), "maxcpu '2.5' is not a positive whole number (the virtual processors)"),
                          (GOOD.replace(',4,', ',0,'), "maxcpu '0' is not a positive whole number"), (GOOD.replace(',0,2,', ',yes,2,'), "capped 'yes' is not 0 or 1"),
                          (GOOD.replace(',16,', ',x,'), "pool_cpu 'x' is not a whole number"), (GOOD.replace('3200', 'fast'), "proc_clock 'fast' is not a number"),
                          (GOOD.replace('S1', 'S2'), 'the file places it on S2, not on S1')):
            with self.subTest(said):
                self.put(HEAD + 'vmA,' + row + 'vmB,' + GOOD)
                self.refused(f'{self.RUN} --config {self.csv}', 'ERROR: --config cannot be used for 1 LPAR(s) without configuration in InfluxDB. Nothing was changed.', f'  - vmA: {said}')
        self.put(HEAD + 'vmA,' + GOOD + 'vmA,' + GOOD.replace('1.50', '3.00') + 'vmB,' + GOOD.replace(',4,', ',x,'))
        self.refused(f'{self.RUN} --config {self.csv}', 'for 2 LPAR(s)', '  - vmA: the file has 2 different rows for it\n  - vmB: maxcpu')
        # One row of each system, for an LPAR that moved: that of the system counts. The same row twice is one.
        self.put(HEAD + 'vmA,' + GOOD.replace('S1,1.50', 'S2,9.00') + 'vmA,' + GOOD + 'vmA,' + GOOD + 'vmB,' + GOOD)
        self.stager(f'{self.RUN} --config {self.csv}')
        self.assertEqual(self.settings('vmA')[0], 1.5)

    def test_what_is_assumed_is_named(self):
        nothing = (0.1, 8, 1, 0, 0, 0, 0.0, 'Unknown', 'Unknown')
        _, err = self.stager(self.RUN)                                           # no file: as before, and said at the end
        self.assertEqual((self.settings('vmA'), self.settings('vmB')), (nothing, nothing))
        self.assertIn("WARNING: Configuration for 'vmA' not found. Creating synthetic state.", err)
        self.assertIn(ASSUMED.format(2) + '  - vmA: all settings\n  - vmB: all settings\n', err)
        self.put('hostname,entitledcpu,smt,maxcpu\nvmA,2.00,,4\nvmX,1,8,1\n')
        _, err = self.stager(f'{self.RUN} --config {self.csv}')
        self.assertEqual((self.settings('vmA')[:4], self.settings('vmB')), ((2.0, 8, 4, 0), nothing))
        self.assertIn("WARNING: Configuration for 'vmB' not found in InfluxDB or in --config. Creating synthetic state.", err)
        self.assertIn(ASSUMED.format(2) + '  - vmA: smt, capped, procpool_id, pool_cpu, proc_clock, model, osversion\n  - vmB: all settings\n', err)
        self.described = {'vmA', 'vmB', 'vmC'}
        self.assertNotIn('is assumed', self.stager(self.RUN)[1])


if __name__ == '__main__':
    unittest.main(verbosity=2)
