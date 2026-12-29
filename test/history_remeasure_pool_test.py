#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/history_remeasure_pool_test.py
# PURPOSE  : --remeasure-history on data staged from InfluxDB, with busy capacity
#            (PhysB) and pool observations (29 December 2026): one LPAR's readings
#            are corrected. Two days, four LPARs in pools.
#              1. an update after the restaging measures the PhysB and pool records
#                 again by itself, and keeps the wrong days;
#              2. remeasured, the month, with its PhysB, pool competition and pool
#                 records, is that of a history made from the corrected data;
#              3. repaired for one LPAR, or for those that can be, the pool records of
#                 all others stay as stored, until the next history update;
#              4. where the staged data no longer hold the pool observations or
#                 PhysB, the LPAR is refused and the history stays as it is.
# USAGE    : python3 test/history_remeasure_pool_test.py
# ==============================================================================
import json
import os
import pathlib
import shutil
import subprocess
import unittest

import member_exposure_test as M
from history_remeasure_test import differing, measured, perl_ready

VM = 'vmA'
OTHER = 'vmB'


@unittest.skipUnless(perl_ready(), 'perl with JSON and List::MoreUtils needed')
class RemeasurePoolTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        make = M.MemberExposureTests
        make.roots = []
        good = make.make_root()
        cls.data = pathlib.Path(good, 'stage', M.SERIAL, '.nfit.cache.data').read_text()
        cls.clean = cls.copy(good)
        cls.update(cls.clean)
        # The first morning of one LPAR as another program had staged it: a third higher.
        rows = []
        for line in cls.data.splitlines():
            f = line.split(',')
            if f[1] == VM and f[0][8:13] in ('01 08', '01 09', '01 10', '01 11'):
                f[2], f[3], f[4] = f'{float(f[2]) * 1.33:.4f}', f'{float(f[3]) * 1.33:.4f}', f'{float(f[4]) * 1.33:.4f}' if f[4] else f[4]
            rows.append(','.join(f))
        cls.old = cls.copy(good)
        cls.put(cls.old, '\n'.join(rows) + '\n', 'synthetic-0')
        cls.update(cls.old)

    @classmethod
    def tearDownClass(cls):
        while M.MemberExposureTests.roots:
            shutil.rmtree(M.MemberExposureTests.roots.pop(), ignore_errors=True)

    @staticmethod
    def copy(root):
        new = root + '-' + str(len(M.MemberExposureTests.roots))
        shutil.copytree(root, new)
        M.MemberExposureTests.roots.append(new)
        return new

    @staticmethod
    def put(root, text, revision, header=None):
        folder = pathlib.Path(root, 'stage', M.SERIAL)
        shutil.rmtree(folder / '.nfit.store', ignore_errors=True)
        for name in ('.nfit.cache.results', '.nfit.cache.idx'):
            if (folder / name).exists():
                (folder / name).unlink()
        (folder / '.nfit.cache.data').write_text(text)
        manifest = folder / '.nfit.cache.manifest'
        lines = [f'data_revision: {revision}' if line.startswith('data_revision') else line for line in manifest.read_text().splitlines()]
        manifest.write_text('\n'.join(lines) + '\n')

    @staticmethod
    def update(root):
        M.MemberExposureTests.run_profile(root, '--update-history', '--min-history-days', '1', '--force')

    def corrected(self):
        root = self.copy(self.old)
        self.put(root, self.data, 'synthetic-1')
        return root

    @staticmethod
    def remeasure(root, *flags):
        return subprocess.run(['perl', os.path.join(root, 'nfit-profile'), '--nmondir', os.path.join(root, 'stage', M.SERIAL), '--remeasure-history', M.MONTH, *flags],
                              capture_output=True, text=True, timeout=280, cwd=root)

    @staticmethod
    def month(root):
        data = measured(json.loads(M.MemberExposureTests.raw(root))[M.MONTH])
        for name in ('PoolEvidence', 'MemberExposureEvidence', 'ContestedBusyEvidence', 'PhysB'):       # when each was written
            for key in ('availableAt', 'updated'):
                (data['Metadata'].get(name) or {}).pop(key, None)
        return data

    def test_the_month_with_its_pool_records_is_that_of_a_clean_history(self):
        root, clean = self.corrected(), self.month(self.clean)
        self.assertTrue(clean['MemberExposure'][VM] and clean['ContestedBusy'] and clean['MonthlyWorkloadAnalysis'][VM]['PhysBMetrics'])
        self.update(root)
        kept = self.month(root)
        self.assertEqual({d.split('/')[3] for d in differing(kept, clean) if d.startswith('/MonthlyWorkloadAnalysis')} - {'DailyCoverage'}, {'DailyProfileSeries', 'DailyPeakSeries', 'DailyCrediblePeak'})
        for root in (root, self.corrected()):
            r = self.remeasure(root, '--remeasure-apply')
            self.assertEqual(r.returncode, 0, r.stderr[-1500:])
            self.assertIn(f'{VM}: corrected: ', r.stdout)
            # The PhysB records of the other LPARs name the revision they were measured from, until the next update.
            self.assertEqual([d for d in differing(self.month(root), clean) if not d.startswith('/Metadata/') and not d.endswith('/PhysBMetrics/Source/dataRevision')], [])
            again = pathlib.Path(root, 'history', M.SERIAL, f'nfit.hist.{M.MONTH}.json').read_bytes()
            self.assertEqual((self.remeasure(root, '--remeasure-apply').returncode, pathlib.Path(root, 'history', M.SERIAL, f'nfit.hist.{M.MONTH}.json').read_bytes()), (0, again))
            self.update(root)                                           # and an update finds nothing more to correct
            self.assertEqual([d for d in differing(self.month(root), clean) if not d.startswith('/Metadata/')], [])

    def test_the_pool_records_of_other_lpars_stay(self):
        # The readings of a second LPAR are other ones now as well, or are cut short.
        def staged(change):
            root = self.copy(self.old)
            rows = [line.split(',') for line in self.data.splitlines()]
            out = []
            for f in rows:
                if f[1] == OTHER and f[0][8:13] in ('01 08', '01 09', '01 10', '01 11'):
                    if change is None:
                        continue
                    f[2:] = [f'{float(v) * change:.4f}' if v and i < 3 else v for i, v in enumerate(f[2:])]
                out.append(','.join(f))
            self.put(root, '\n'.join(out) + '\n', 'synthetic-1')
            return root
        for change, flags, status in ((0.9, ('--vm', VM), 0), (None, (), 1)):
            with self.subTest(change=change):
                root = staged(change)
                old, clean = self.month(self.old), self.month(self.clean)
                r = self.remeasure(root, '--remeasure-apply', *flags)
                self.assertEqual(r.returncode, status, r.stdout + r.stderr[-1500:])
                self.assertIn(f'{VM}: corrected: ', r.stdout)
                now = self.month(root)
                for block in ('MonthlyWorkloadAnalysis', 'MemberExposure', 'ContestedBusy'):
                    self.assertEqual({vm for vm in set(now[block]) | set(old[block]) if now[block].get(vm) != old[block].get(vm)}, {VM}, block)
                    self.assertEqual([d for d in differing(now[block][VM], clean[block][VM])], [], block)
                for name in ('MemberExposureEvidence', 'ContestedBusyEvidence', 'Features'):
                    self.assertEqual(now['Metadata'][name], old['Metadata'][name])
                self.update(root)                                       # finds the records out of date, as for any restaged month
                self.assertNotEqual(self.month(root)['Metadata']['MemberExposureEvidence'], old['Metadata']['MemberExposureEvidence'])

    def test_records_that_cannot_be_measured_again(self):
        root = self.corrected()
        os.unlink(os.path.join(root, 'stage', M.SERIAL, '.nfit.cache.pool.observations.csv.gz'))
        before = M.MemberExposureTests.raw(root)
        r = self.remeasure(root, '--remeasure-apply')
        self.assertEqual((r.returncode, M.MemberExposureTests.raw(root)), (1, before), r.stderr[-1500:])
        self.assertIn(f'{VM}: refused, kept as stored: the month holds its pool competition records, and the staged data cannot measure them again', r.stdout)


if __name__ == '__main__':
    unittest.main(verbosity=2)
