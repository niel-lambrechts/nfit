#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/mixed_cache_test.py
# PURPOSE  : A staging directory that holds pool observations staged from
#            InfluxDB beside CPU data staged from NMON files (28 December 2026).
#            - the pool observations take no part in a standard analysis, an event
#              analysis or a history update: each gives what it gives without the
#              file, and says why;
#            - the file, the stored history and its pool blocks are left as they are;
#            - the same data staged from InfluxDB, and a cache that names no
#              stager, use their pool observations as before.
#            Synthetic data only, through the complete program.
# USAGE    : python3 test/mixed_cache_test.py
# ==============================================================================
import glob
import hashlib
import json
import os
import re
import shutil
import unittest

import event_window_test as E
import member_exposure_test as M

POOL = '.nfit.cache.pool.observations.csv.gz'
NMON = 'staged_by: nfit-stage-nmon v10.26.355.0\ntimestamp_clock: host-local\n'
INFLUX = 'staged_by: nfit-stage-influxdb.py v10.26.355.0\ntimestamp_clock: UTC\n'
HISTORY = ('--update-history', '--min-history-days', '1', '--force')
WHY = 'the pool observations in the cache were staged from InfluxDB and its CPU data from NMON files'


@unittest.skipUnless(M.perl_ready(), 'perl with JSON and List::MoreUtils needed')
class MixedCacheTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.fixture = M.MemberExposureTests
        cls.fixture.roots = []
        cls.influx = cls.analysed(INFLUX)
        cls.nmon = cls.analysed(NMON, pool=False)
        cls.mixed = cls.analysed(NMON)

    @classmethod
    def tearDownClass(cls):
        for root in cls.fixture.roots:
            shutil.rmtree(root, ignore_errors=True)

    @classmethod
    def root_of(cls, stager, pool=True, identifier=None):
        root = cls.fixture.make_root()
        cache = os.path.join(root, 'stage', M.SERIAL)
        with open(os.path.join(cache, '.nfit.cache.manifest'), 'a') as fh:
            fh.write(stager)
        if identifier:
            with open(os.path.join(cache, '.nfit_stage_id'), 'w') as fh:
                fh.write(identifier + '\n')
        if not pool:
            os.remove(os.path.join(cache, POOL))
        with open(os.path.join(root, 'etc', 'nfit.seasonality.cfg'), 'w') as fh:
            fh.write(E.EVENT % ('predictive_peak', '2026-09-01:2026-09-01', 1, 1, 1))
        return root

    @classmethod
    def analysed(cls, stager, pool=True):
        """History, the event and a standard run of one cache."""
        root = cls.root_of(stager, pool)
        before = cls.digest(root) if pool else None
        said = {'history': cls.fixture.run_profile(root, *HISTORY).stderr}
        history = json.loads(cls.fixture.raw(root))[M.MONTH]
        E.measured_before(root, peak=1.0)
        said['event'] = cls.fixture.run_profile(root, '--apply-seasonality', 'ev').stderr
        said['standard'] = cls.fixture.run_profile(root).stderr
        assert before is None or cls.digest(root) == before, 'the pool observations were changed'
        results = {}
        for path in sorted(glob.glob(os.path.join(root, 'output', '*'))):
            if path.endswith(('.csv', '.log')):
                with open(path, encoding='utf-8') as fh:
                    results[re.sub(r'\d{6,}', 'N', os.path.basename(path))] = cls.plain(fh.read(), root)
        return {'said': said, 'history': cls.untimed(history), 'results': results}

    @staticmethod
    def digest(root):
        with open(os.path.join(root, 'stage', M.SERIAL, POOL), 'rb') as fh:
            return hashlib.sha256(fh.read()).hexdigest()

    @staticmethod
    def plain(text, root):
        """Without the root, the time of the run and the reason that names the evidence."""
        text = ' '.join(text.replace(os.path.realpath(root), 'ROOT').replace(root, 'ROOT').split()) if os.path.isdir(root) else text
        text = text.replace(WHY, 'REASON').replace('the cache holds no pool observations', 'REASON')
        return re.sub(r'\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d(?:Z| [A-Z]{3,4}| ?[+-]\d{4})?|\b\d+(?:\.\d+)? ?(?:s|seconds?)\b|\b\w{3} \w{3} +\d+ \d\d:\d\d:\d\d(?: \w+)? \d{4}', 'TIME', text)

    @classmethod
    def untimed(cls, x):
        if isinstance(x, dict):
            return {k: cls.untimed(v) for k, v in x.items() if k not in ('availableAt', 'updated', 'LastUpdated', 'poolRevision')}
        if isinstance(x, list):
            return [cls.untimed(v) for v in x]
        return cls.plain(x, '') if isinstance(x, str) else x

    def test_the_fixture_uses_the_observations_of_an_influxdb_cache(self):
        self.assertTrue(self.influx['history'].get('PoolHistory') and self.influx['history'].get('MemberExposure'))
        self.assertNotEqual(self.influx['results'], self.nmon['results'])
        self.assertNotIn(WHY, ''.join(self.influx['said'].values()))

    def test_every_analysis_is_that_of_the_nmon_data_alone(self):
        self.assertEqual(sorted(self.mixed['results']), sorted(self.nmon['results']))
        self.assertTrue(any('.ev.' in name for name in self.mixed['results']) and len(self.mixed['results']) > 3, list(self.mixed['results']))
        for name, text in self.nmon['results'].items():
            with self.subTest(file=name):
                self.assertEqual(self.mixed['results'][name], text)
        self.assertEqual(self.mixed['history'], self.nmon['history'])
        self.assertFalse({'PoolHistory', 'MemberExposure'} & set(self.mixed['history']))

    def test_every_run_says_it_once(self):
        for run, text in self.mixed['said'].items():
            self.assertEqual(text.count(f'{WHY}. The pool observations are not used, and nothing was changed. Stage each source into a directory of its own.'), 1, (run, text[-800:]))
            self.assertNotIn(WHY, self.nmon['said'][run])

    def test_stored_pool_blocks_are_left_as_they_are(self):
        root = self.root_of(INFLUX)
        self.fixture.run_profile(root, *HISTORY)
        before = json.loads(self.fixture.raw(root))[M.MONTH]
        manifest = os.path.join(root, 'stage', M.SERIAL, '.nfit.cache.manifest')
        with open(manifest) as fh:
            text = fh.read()
        with open(manifest, 'w') as fh:
            fh.write(text.replace(INFLUX, NMON))
        p = self.fixture.run_profile(root, *HISTORY, '--pool-history')
        after = json.loads(self.fixture.raw(root))[M.MONTH]
        self.assertEqual(after['PoolHistory'], before['PoolHistory'])
        self.assertEqual(after['Metadata']['PoolEvidence'], before['Metadata']['PoolEvidence'])
        self.assertIn(f'--pool-history: {WHY}; no pool blocks are written', p.stderr)

    def test_which_caches_are_mixed(self):
        for stager, identifier, used in ((NMON, None, False),
                                         ('staged_by: nfit-stage-nmon v10.26.340.0\n', None, False),
                                         ('', 'Created by nfit-stage.pl v8.26.136.0 for system SYNEX', False),       # NMON manifests of before v10
                                         ('', None, True),                                                          # no stager named: as before
                                         ('', 'Created by nfit-stage-influxdb.py v8.26.136.0 for system SYNEX', True),
                                         ('staged_by: nfit-stage-influxdb.py v8.26.136.0\n', None, True),
                                         (INFLUX, 'Created by nfit-stage.pl v8.26.136.0 for system SYNEX', True)):   # the manifest is the later word
            with self.subTest(stager=stager, identifier=identifier):
                root = self.root_of(stager, identifier=identifier)
                p = self.fixture.run_profile(root, *HISTORY)
                self.assertEqual(('PoolHistory' in json.loads(self.fixture.raw(root))[M.MONTH], WHY not in p.stderr), (used, used))


if __name__ == '__main__':
    unittest.main(verbosity=2)
