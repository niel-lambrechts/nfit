#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/stage_nmon_layout_test.py
# PURPOSE  : The CPU consumption and configuration nfit-stage-nmon takes from
#            NMON files (28 December 2026), through the complete program, on
#            synthetic captures in the published layouts.
#            - LPAR columns are found by their header, in any order; BBBL items by
#              their label, because their numbers differ between AIX 5.3/6.1 and
#              AIX 7;
#            - the entitlement of a Linux capture is partition_entitled_capacity;
#            - a consistent AIX 7 capture gives the states it gave before;
#            - without headers the positions of AIX hold, and a Linux capture has
#              no entitlement;
#            - a change of the configuration during a capture is followed;
#            - zero consumption is a reading; a setting of zero, -1 or text is none;
#            - a layout or a value that cannot be read is reported, and no other
#              field is taken instead.
# USAGE    : python3 test/stage_nmon_layout_test.py
# ==============================================================================
import json
import os
import subprocess
import unittest
from datetime import datetime, timezone

from stage_nmon_runq_test import AIX_CPU, AIX_PROC, LINUX_PROC, ROOT, StagingCase

BEFORE = 'b434703'       # the last commit that read positions and item numbers
AIX_LPAR = ('LPAR,Logical Partition demo01,PhysicalCPU,virtualCPUs,logicalCPUs,poolCPUs,entitled,weight,PoolIdle,usedAllCPU%,usedPoolCPU%,SharedCPU,Capped,'
            'EC_User%,EC_Sys%,EC_Wait%,EC_Idle%,VP_User%,VP_Sys%,VP_Wait%,VP_Idle%,Folded,Pool_id')
LINUX_LPAR = ('LPAR,Shared CPU LPAR Stats demo01,PhysicalCPU,capped,shared_processor_mode,system_potential_processors,system_active_processors,pool_capacity,MinEntCap,'
              'partition_entitled_capacity,partition_max_entitled_capacity,MinProcs')
# The items as AIX 5.3 and 6.1 number them, and as AIX 7 does (IBM, Processor statistics).
ITEMS_61 = ['lparno', 'lparname', 'CPU in sys', 'Virtual CPU', 'Logical CPU', 'Pool CPU', 'smt threads', 'capped', 'min Virtual', 'max Virtual', 'min Logical',
            'max Logical', 'min Capacity', 'max Capacity', 'Entitled Capacity', 'Weight', 'min Memory MB', 'max Memory MB', 'online Memory', 'pool id']
ITEMS_7 = ['lparno', 'lparname', 'CPU in sys', 'Virtual CPU', 'Logical CPU', 'smt threads', 'capped', 'min Virtual', 'max Virtual', 'min Logical', 'max Logical',
           'min Capacity', 'max Capacity', 'Entitled Capacity', 'min Memory MB', 'max Memory MB', 'online Memory', 'Pool CPU', 'Weight', 'pool id']
VALUES = {'lparno': 2, 'lparname': 'demo01', 'CPU in sys': 24, 'Virtual CPU': 4, 'Logical CPU': 16, 'Pool CPU': 12, 'smt threads': 4, 'capped': 1, 'min Virtual': 1,
          'max Virtual': 8, 'min Logical': 1, 'max Logical': 32, 'min Capacity': '0.1  ', 'max Capacity': '8.0  ', 'Entitled Capacity': '2.0  ', 'Weight': 128,
          'min Memory MB': 1024, 'max Memory MB': 94208, 'online Memory': 63488, 'pool id': 3}
QUEUE = 'PROC,3,0,512'


def items(names, **more):
    values = dict(VALUES, **{k.replace('_', ' '): v for k, v in more.items()})
    return [f'BBBL,{i + 1:02d},{name},{values[name]}' for i, name in enumerate(names) if values[name] is not None]


def aix(physc=0.6, vps=4, logical=16, pool=12, ec='2.00', capped=1, pool_id=3):
    return f'LPAR,{physc},{vps},{logical},{pool},{ec},128,5.00,2.50,5.00,1,{capped},10.0,5.0,0.0,15.0,5.0,2.5,0.0,7.5,0,{pool_id}'


def linux(physc='  0.600000', ec='1.50', capped=0):
    return f'LPAR,{physc},{capped},1,32,24,2400,0.10,{ec},4.00,1'


class LayoutTests(StagingCase):

    def read(self, intervals, config=(), headers=(AIX_CPU, AIX_LPAR, AIX_PROC), system=(), name='demo01.nmon', start=datetime(2026, 6, 1, 9), stage=True):
        lines = ['AAA,host,demo01', 'AAA,SerialNumber,DEMO001', *system, *config, *headers]
        for i, records in enumerate(intervals):
            number = f'T{i + 1:04d}'
            lines.append(f'ZZZZ,{number},{start.hour:02d}:{i:02d}:00,{start:%d-%b-%Y}'.upper())
            for record in records:
                key, _, values = record.partition(',')
                lines.append(f'{key},{number},{values}')
        self.write('\n'.join(lines) + '\n', name=name)
        if not stage:
            return None
        r = self.stage()
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(os.path.join(self.dir, 'stage', 'DEMO001', '.nfit.cache.states')) as fh:
            return json.load(fh)['demo01'], [w for w in r.stderr.splitlines() if w.startswith('Warning')]

    def settings(self, state, *names):
        return tuple(float(state['metadata'][n]) if n in state['metadata'] else None for n in names)

    ALL = ('entitlement', 'virtual_cpus', 'smt', 'capped', 'pool_cpu', 'pool_id')

    def test_the_two_numberings_of_aix(self):
        for names in (ITEMS_7, ITEMS_61):
            with self.subTest(sixth=names[5]):
                self.setUp()
                states, said = self.read([[aix(), QUEUE]] * 3, items(names))
                self.assertEqual((len(states), self.settings(states[0], *self.ALL)), (1, (2, 4, 4, 1, 12, 3)))
                self.assertEqual((self.staged('PhysC'), said), (['0.6'] * 3, []))

    def test_the_older_numbering_was_misread(self):
        old = subprocess.run(['git', '-C', ROOT, 'show', f'{BEFORE}:nfit-stage-nmon'], capture_output=True)
        if old.returncode:
            self.skipTest('needs the git history')
        program = os.path.join(self.dir, 'nfit-stage-nmon')
        with open(program, 'rb') as fh:
            kept = fh.read()
        with open(program, 'wb') as fh:
            fh.write(old.stdout)
        states, _ = self.read([[aix(), QUEUE]] * 3, items(ITEMS_61))
        # Twelve pool processors as SMT threads, uncapped, and the maximum memory as the size of the pool.
        self.assertEqual(self.settings(states[0], 'smt', 'capped', 'pool_cpu'), (12, 0, 94208))
        # A consistent AIX 7 capture gives the same states, byte for byte, with both.
        text = []
        for content in (old.stdout, kept):
            self.setUp()
            with open(os.path.join(self.dir, 'nfit-stage-nmon'), 'wb') as fh:
                fh.write(content)
            self.read([[aix(), QUEUE], [aix(0.7), QUEUE], [aix(0.8, ec='2.50'), QUEUE]], items(ITEMS_7) + ['BBBP,104,lparstat -i,"Shared Pool ID                             : 3"'])
            with open(os.path.join(self.dir, 'stage', 'DEMO001', '.nfit.cache.states')) as fh:
                text.append(fh.read() + ','.join(self.staged('PhysC')))
        self.assertEqual(*text)

    def test_columns_in_another_order(self):
        header = 'LPAR,Logical Partition demo01,entitled,Capped,PoolIdle,Pool_id,poolCPUs,PhysicalCPU,virtualCPUs'
        states, said = self.read([['LPAR,2.00,0,7.77,3,12,0.6,4', QUEUE]], items(ITEMS_7, capped=0), headers=(AIX_PROC, header, AIX_CPU))
        self.assertEqual((self.staged('PhysC'), self.settings(states[0], *self.ALL), said), (['0.6'], (2, 4, 4, 0, 12, 3), []))

    def test_the_entitlement_of_linux(self):
        system = ['AAA,OS,Linux,4.18.0,#1 SMP,ppc64le']
        states, said = self.read([[linux(), QUEUE]] * 2, headers=(AIX_CPU, LINUX_LPAR, LINUX_PROC), system=system)
        # Not 24, the processors of the machine.
        self.assertEqual((self.staged('PhysC'), self.settings(states[0], 'entitlement', 'capped', 'virtual_cpus')), (['0.600000'] * 2, (1.5, 0, None)))
        self.assertTrue(any('give no usable number of virtual processors' in w for w in said) and any('give no usable SMT setting' in w for w in said), said)
        self.setUp()
        states, said = self.read([[linux(), QUEUE]] * 2, headers=(), system=system)
        self.assertEqual((self.staged('PhysC'), self.settings(states[0], 'entitlement')), (['0.600000'] * 2, (None,)))
        self.assertIn("Warning: demo01: 1 of 1 files give no usable entitlement under a name nmon uses. An earlier file's value is kept, if there is one.", said)

    def test_without_headers_the_positions_of_aix_hold(self):
        short = ['BBBL,04,VP,4', 'BBBL,06,SMT,8', 'BBBL,07,Capped,0', 'BBBL,18,Pool,8']
        states, said = self.read([['LPAR,0.6,0,0,0,2', 'PROC,3']] * 3, short, headers=())
        # The other positions are not used: they hold no setting in such a file.
        self.assertEqual((self.settings(states[0], *self.ALL), said), ((2, 4, 8, 0, 8, None), []))
        self.assertEqual((self.staged('PhysC'), self.staged()), (['0.6'] * 3, ['3'] * 3))

    def test_a_change_during_the_capture(self):
        # The items state the configuration the recording started with; the records of the intervals the one that holds.
        states, _ = self.read([[aix(), QUEUE]] * 2 + [[aix(vps=6, logical=24, pool=16, capped=0), QUEUE]] * 2 + [[aix(vps=6, logical=24, pool=16, capped=0, ec='3.00'), QUEUE]], items(ITEMS_7))
        self.assertEqual([self.settings(s, *self.ALL) for s in states], [(2, 4, 4, 1, 12, 3), (2, 6, 4, 0, 16, 3), (3, 6, 4, 0, 16, 3)])
        start = int(datetime(2026, 6, 1, 9, tzinfo=timezone.utc).timestamp())
        self.assertEqual([(int(s['start_epoch']) - start, int(s['end_epoch']) - start) for s in states], [(0, 119), (120, 239), (240, 240)])
        self.assertEqual([s['metadata']['max_capacity'] for s in states], [2, 6, 6])
        # And where the items were out of date from the start.
        self.setUp()
        states, _ = self.read([[aix(vps=6, logical=24), QUEUE]] * 2, items(ITEMS_7))
        self.assertEqual([self.settings(s, 'virtual_cpus') for s in states], [(6,)])

    def test_a_setting_only_the_intervals_or_only_the_items_have(self):
        states, said = self.read([['CPU_ALL,1,1,1,97', QUEUE]] + [[aix(), QUEUE]] * 2, items(ITEMS_7, Virtual_CPU=None, smt_threads=None, Pool_CPU=None))
        self.assertEqual((self.settings(states[-1], *self.ALL), said), ((2, 4, 4, 1, 12, 3), []))       # four threads: sixteen logical on four virtual processors
        self.setUp()
        header = 'LPAR,Logical Partition demo01,PhysicalCPU,weight'
        states, said = self.read([['LPAR,0.6,128', QUEUE]] * 4, items(ITEMS_7), headers=(AIX_CPU, header, AIX_PROC))
        self.assertEqual((len(states), self.settings(states[0], *self.ALL), said), (1, (2, 4, 4, 1, 12, 3), []))
        self.assertEqual(int(states[0]['end_epoch']) - int(states[0]['start_epoch']), 180)       # to the last reading

    def test_values_that_are_none(self):
        states, said = self.read([[aix(physc=0), QUEUE], [aix(physc='0.00'), QUEUE], [aix(physc=-1), QUEUE], [aix(physc='nan'), QUEUE], [aix(physc=''), QUEUE]], items(ITEMS_7))
        self.assertEqual(self.staged('PhysC'), ['0', '0.00', '', '', ''])
        self.setUp()
        states, said = self.read([[aix(vps=0, logical=0, pool=0, ec='0.00', capped='-'), QUEUE]] * 2, items(ITEMS_7))
        self.assertEqual((self.settings(states[0], *self.ALL), said), ((2, 4, 4, 1, 12, 3), []))       # the items still say it
        self.setUp()
        states, said = self.read([[aix(vps=0, logical=0, pool=0, ec='-1', capped='no idea', pool_id='-'), QUEUE]] * 2)
        self.assertEqual(self.settings(states[0], *self.ALL), (None,) * 6)
        self.assertEqual(len(said), 5, said)
        self.assertIn('Warning: demo01: 1 of 1 files give no usable capping under a name nmon uses. The LPAR is then taken as uncapped.', said)
        self.assertIn('Warning: demo01: 1 of 1 files give no usable SMT setting under a name nmon uses. nfit then assumes 8 threads.', said)
        self.setUp()
        states, _ = self.read([[aix(capped=2), QUEUE]], items(ITEMS_7, capped=0))      # IBM: 1 capped, 2 uncapped
        self.assertEqual(self.settings(states[0], 'capped'), (0,))

    def test_a_layout_that_is_not_known(self):
        # Such captures alone give no cache; beside others they are reported.
        def refused(*args, **more):
            self.read(*args, stage=False, **more)
            r = self.stage()
            self.assertEqual(r.returncode, 1)
            self.assertIn('Error: DEMO001 was not staged: The input holds no CPU consumption (PhysC) for any LPAR.', r.stderr)
            self.assertFalse(os.path.exists(os.path.join(self.dir, 'stage', 'DEMO001')))
            return [w for w in r.stderr.splitlines() if w.startswith('Warning')]
        said = refused([['LPAR,0.6,2,4', QUEUE]] * 2, items(ITEMS_7), headers=(AIX_CPU, 'LPAR,Logical Partition demo01,cores_used,ec,vp', AIX_PROC))
        self.assertIn('Warning: demo01: the LPAR header of 1 of 1 files names no PhysicalCPU column. No CPU consumption is read from them.', said)
        self.setUp()
        said = refused([['CPU_ALL,10,5,0,85', QUEUE]] * 2, items(ITEMS_7), headers=(AIX_CPU, AIX_PROC))
        self.assertIn('Warning: demo01: 1 of 1 files have no LPAR records, and so no CPU consumption (PhysC). nmon writes them for shared processor partitions.', said)

    def test_files_of_different_layouts_give_one_timeline(self):
        self.read([[aix(), QUEUE]] * 2, items(ITEMS_61), name='a.nmon', stage=False)
        states, said = self.read([[aix(), QUEUE]] * 2, items(ITEMS_7), name='b.nmon', start=datetime(2026, 6, 2, 9))
        self.assertEqual((len(states), self.settings(states[0], *self.ALL), said), (1, (2, 4, 4, 1, 12, 3), []))


if __name__ == '__main__':
    unittest.main(verbosity=2)
