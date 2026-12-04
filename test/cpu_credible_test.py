#!/usr/bin/env python3
# ==============================================================================
# Impossible CPU readings (D-059): a PhysC or PhysB reading above what the LPAR's
# virtual processors can consume is excluded where the samples are read; the
# staged rows stay as they are. On one synthetic cache, by the text pass and by
# the sample store:
#   - two corrupt rows of a 1-VP LPAR (PhysC and PhysB near 469 million) leave
#     its peak, percentiles and paired evidence as if the CPU cells were absent,
#     are counted once for the LPAR, and their run-queue readings are kept;
#   - a valid peak of 5.5 cores recorded while the state in force still says
#     4 VPs (a DLPAR change to 6 VPs, state times being coarse) is kept;
#   - a sample with PhysC and no PhysB (a partly missing observation) stays a
#     PhysC sample.
# The L2 results-cache format is above 6, so no stored result made before the
# rule is served.
# ==============================================================================
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import sample_store_test as S                                   # the synthetic cache and its manifest

REPO = S.REPO
CORRUPT = ('2026-09-08 06:18:00', '2026-09-08 07:22:00')         # vmD, 1 VP
CHANGE = S.FIRST + 4 * S.DAY                                     # vmA: 4 VPs before, 6 VPs from here
PEAK_AT = time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime(CHANGE - 1800))
PARTIAL = '2026-09-09 03:00:00'                                  # vmD: PhysC and no PhysB


def variant(rows, corrupt):
    """The rows with the test's samples set: corrupt = 'bad' (impossible CPU cells), 'absent' (no CPU cells) or 'clean'."""
    out = []
    for line in rows:
        cells = line.split(',')
        if len(cells) < 6:
            out.append(line)
            continue
        if cells[1] == 'vmD' and cells[0] in CORRUPT:
            cells[3] = '1.5000'
            if corrupt == 'bad':
                cells[2], cells[4] = '469240320.0', '469240448.0'
            elif corrupt == 'absent':
                cells[2], cells[4] = 'n/a', ''
            else:
                cells[2], cells[4] = '0.5000', '0.3000'
        elif cells[1] == 'vmD' and cells[0] == PARTIAL:
            cells[2], cells[4] = '0.7000', ''
        elif cells[1] == 'vmA' and cells[0] == PEAK_AT:
            cells[2], cells[3], cells[4] = '5.5000', '6.0000', '5.0000'
        out.append(','.join(cells))
    return out


def by_vm(objects):
    out = {}
    for text in objects:
        o = json.loads(text)
        out.setdefault(o.get('vmName') or o.get('vm') or o.get('VMName'), []).append(o)
    return out


def metric(objects, name):
    """Every value of one metric family of the objects, as canonical text; the family must be present."""
    def dig(o):
        for part in name.split('.'):
            o = (o or {}).get(part)
        return o
    values = [dig(o.get('metrics', {})) for o in objects]
    assert any(v is not None for v in values), 'no %s in the engine output: %s' % (name, sorted(objects[0].get('metrics', {})))
    return json.dumps(values, sort_keys=True)


@unittest.skipUnless(S.perl_ready(), 'perl with JSON and List::MoreUtils needed')
class CpuCredibleTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.root = tempfile.mkdtemp(prefix='cpu-credible-')
        shutil.copy(os.path.join(REPO, 'nfit'), cls.root)
        rows = S.data_rows()
        cls.caches = {}
        for kind in ('bad', 'absent', 'clean'):
            cls.caches[kind] = os.path.join(cls.root, kind, 'SYNSS')
            S.write_cache(cls.caches[kind], variant(rows, kind))
        with open(os.path.join(cls.root, 'm.json'), 'w') as fh:
            json.dump(S.manifest(), fh)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.root, ignore_errors=True)

    engine = S.SampleStoreTests.engine

    def run_both(self, kind, args):
        text = self.engine(self.caches[kind], args, store=False)
        stored = self.engine(self.caches[kind], args, store=True)
        self.assertEqual(text, stored, 'the text pass and the sample store agree')
        return by_vm(stored)

    def test_the_corrupt_rows_are_excluded_and_counted_once(self):
        args = ['--manifest', 'm.json', '--enable-clipping-detection', '--physb-paired']
        bad, absent, clean = (self.run_both(kind, args) for kind in ('bad', 'absent', 'clean'))
        d = bad['vmD']
        # Counted once for the LPAR, with and without the paired outputs.
        self.assertEqual([o['metadata'].get('excludedCpuSamples') for o in d if 'excludedCpuSamples' in o['metadata']], [2])
        plain = self.run_both('bad', ['--manifest', 'm.json'])['vmD']
        self.assertEqual([o['metadata'].get('excludedCpuSamples') for o in plain if 'excludedCpuSamples' in o['metadata']], [2])
        # The paired PhysB outputs reject the same readings by their own bound and count them, as before.
        quality = [q for o in d for q in [((o['metrics'].get('physb') or {}).get(k) or {}).get('quality') for k in (o['metrics'].get('physb') or {})] if q]
        self.assertTrue(quality and sum(q['cAboveCeiling'] for q in quality) >= 2)
        self.assertLessEqual(max(float(o['metadata'].get('peakPhyscFromLatestState', 0)) for o in d), 1.0)
        self.assertNotIn('4692', json.dumps(d))
        # CPU figures: as if the two CPU cells were absent (never zero).
        for name in ('physc', 'runq.normalized'):
            self.assertEqual(metric(d, name), metric(absent['vmD'], name), name)
        # The run queue of those samples is kept: the same AbsRunQ as with valid CPU cells; a row without CPU drops it.
        self.assertEqual(metric(d, 'runq.absolute'), metric(clean['vmD'], 'runq.absolute'))
        self.assertNotEqual(metric(d, 'runq.absolute'), metric(absent['vmD'], 'runq.absolute'))
        self.assertTrue(all('excludedCpuSamples' not in o['metadata'] for vm in clean for o in clean[vm]))
        # The staged rows are untouched.
        with open(os.path.join(self.caches['bad'], '.nfit.cache.data')) as fh:
            self.assertEqual(sum(1 for line in fh if '469240320.0' in line), 2)

    def test_a_valid_peak_around_a_dlpar_change_is_kept(self):
        bad = self.run_both('bad', ['--manifest', 'm.json'])
        a = bad['vmA']
        self.assertEqual(max(float(o['metadata'].get('peakPhyscFromLatestState', 0)) for o in a), 5.5)
        self.assertTrue(all('excludedCpuSamples' not in o['metadata'] for o in a))

    def test_the_decay_models_agree_between_the_passes(self):
        for model in (['--decay-over-states', '--enable-growth-prediction'], ['--enable-windowed-decay', '--enable-growth-prediction']):
            bad = self.run_both('bad', ['--manifest', 'm.json'] + model)
            self.assertNotIn('4692', json.dumps(bad['vmD']))

    def test_no_result_stored_before_the_rule_is_served(self):
        with open(os.path.join(REPO, 'nfit')) as fh:
            version = int(re.search(r'^my \$L2_CACHE_FORMAT_VERSION = (\d+);', fh.read(), re.M).group(1))
        self.assertGreaterEqual(version, 7)


if __name__ == '__main__':
    unittest.main()
