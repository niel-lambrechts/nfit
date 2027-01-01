"""Interval-aware evidence (v10 stage 3.4) on the member-exposure fixture reduced to
15-minute samples: every fifteenth LPAR sample and pool observation is kept, as a
collector with a 15-minute interval would record them.

  - An observation is one sample. Nothing is spread into minute buckets, and coverage
    is measured against what the cadence can give.
  - One credible contested observation limits a cut, never above installed, and the
    action says the overlap inside the interval is unknown.
  - The absence of competition at this resolution does not enable the pool-borrowing
    exemption.
  - LPAR and pool at different cadences: the evidence is misaligned and the no-evidence
    path is taken.
  - A pool at its maximum is counted in intervals, with no longest run.
"""
import csv
import glob
import gzip
import json
import os
import shutil
import time
import unittest
from pathlib import Path
import member_exposure_test as mx
from one_entry_point_test import run
import rationale_parts

STEP = 15


def coarse_root(pool_step=STEP, member_step=STEP, pool_shift=0, no_pool=False):
    """The fixture of member_exposure_test with its data file and pool observations thinned."""
    root = Path(mx.MemberExposureTests.make_root())
    cache = root / 'stage' / mx.SERIAL
    header, *rows = (cache / '.nfit.cache.data').read_text().splitlines()
    keep = [r for r in rows if (int(r[14:16]) % member_step) == 0]
    (cache / '.nfit.cache.data').write_text('\n'.join([header] + keep) + '\n')
    with gzip.open(cache / '.nfit.cache.pool.observations.csv.gz', 'rt') as fh:
        head, *obs = fh.read().splitlines()
    kept = [o for o in obs if (int(o.split(',')[0]) // mx.NS // 60) % pool_step == 0]
    if pool_shift:                                    # the pool is observed a few minutes after the LPARs
        kept = [','.join([str(int(o.split(',')[0]) + pool_shift * mx.NS)] + o.split(',')[1:]) for o in kept]
    with gzip.open(cache / '.nfit.cache.pool.observations.csv.gz', 'wt') as fh:
        fh.write('\n'.join([head] + kept) + '\n')
    if no_pool:                                       # as with NMON files: no pool observations at all
        os.remove(cache / '.nfit.cache.pool.observations.csv.gz')
    return root, cache, len(keep) // 4


STRICT = ('--guarantee-policy', 'strict')


class CoarseRun:
    def __init__(self, pool_step=STEP, enddate='2026-09-02', pool_shift=0, no_pool=False, member_step=STEP, extra=()):
        mx.MemberExposureTests.roots = []
        self.root, self.cache, self.samples_per_lpar = coarse_root(pool_step, member_step, pool_shift=pool_shift, no_pool=no_pool)
        cfg = self.root / 'vms.csv'
        with cfg.open('w') as f:
            w = csv.writer(f)
            w.writerow('hostname serial systemtype procpool_name procpool_id entitledcpu maxcpu'.split())
            for vm, role in [('vmA', 'AIX'), ('vmB', 'VIO Server'), ('vmS', 'PowerHA Standby')]:
                ent, vp, pool, _ = mx.CONFIG[vm]
                w.writerow([vm, mx.SERIAL, role, 'pool', pool, ent, vp])
        run(str(self.root), str(self.cache), '--config', str(cfg), '--enddate', enddate, *extra)
        self.log = glob.glob(str(self.root / 'output' / '*.log'))[0]
        self.log = rationale_parts.whole(self.log)                        # with its profiles file (v10 B9b)
        self.flat = ' '.join(self.log.split())
        text = [p for p in glob.glob(str(self.root / 'output' / '*.csv')) if '.decisions.' not in p][0]
        self.rows = {r['VM']: r for r in csv.DictReader(Path(text).read_text(encoding='utf-8').splitlines())}
        snaps = glob.glob(str(self.cache / '.nfit.store' / 'proposals' / 'v1' / '*' / '*.json'))
        self.members = json.loads(Path(snaps[0]).read_text())['members'] if snaps else {}
        self.settings = json.loads(Path(snaps[0]).read_text())['settings'] if snaps else {}

    def gates(self, vm):
        return {v['tierFloor']['gate'] for v in self.members[vm]['profiles'].values() if 'tierFloor' in v}

    def close(self):
        shutil.rmtree(self.root, ignore_errors=True)


@unittest.skipUnless(mx.perl_ready(), 'Perl modules required')
class IntervalEvidenceTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.coarse = CoarseRun(extra=STRICT)        # the hold is the explicit strict policy
        cls.mixed = CoarseRun(pool_step=5)          # pool every 5 minutes, LPARs every 15
        cls.shifted = CoarseRun(pool_shift=180)     # pool observed three minutes after the LPAR samples
        cls.no_pool = CoarseRun(no_pool=True, extra=STRICT)       # coarse LPAR samples, no pool observations
        cls.fine_no_pool = CoarseRun(no_pool=True, member_step=1)
        cls.normal = CoarseRun()                    # the default: normal planning
        cls.five = CoarseRun(pool_step=5, member_step=5)   # coarse is any interval above one minute, not only 15

    @classmethod
    def tearDownClass(cls):
        cls.coarse.close()
        cls.mixed.close()
        cls.shifted.close()
        cls.no_pool.close()
        cls.fine_no_pool.close()
        cls.normal.close()
        cls.five.close()

    def test_an_observation_is_one_sample_and_coverage_follows_the_cadence(self):
        support = [v['cutProtection']['support'] for v in self.coarse.members['vmA']['profiles'].values() if 'cutProtection' in v]
        self.assertTrue(support)
        for s in support:
            # Paired observations cannot exceed the samples recorded: nothing was repeated into minutes.
            self.assertLessEqual(s['pairedMinutes'], self.coarse.samples_per_lpar)
            self.assertLessEqual(s['contestedMinutes'], s['pairedMinutes'])
        all_hours = max(support, key=lambda s: s['expectedMinutes'])
        self.assertEqual(all_hours['expectedMinutes'], 2 * 1440)                 # the window, in minutes
        self.assertGreaterEqual(all_hours['pairedMinutes'], 0.95 * 2 * 96)       # 96 samples a day were there to be had
        # The standby's pool was never contested and every sample was classified: at one minute that
        # withholds the rule. Its coverage is still read as complete against the cadence.
        self.assertRegex(self.coarse.flat, r'applies as legacy policy: no pool competition was observed, but at 15-minute resolution short '
                                           r'competition is not seen')
        self.assertNotIn('pool evidence insufficient', self.coarse.flat)

    def test_absence_of_competition_does_not_enable_the_exemption(self):
        # Since v10 step 3 the B entitlements of vmS follow its quiet batch hours, so the rule no longer binds for
        # the profiles that saw no contested minute; the coarse-cadence branch itself is covered by
        # uplift_gate_cadence.t. Here: at a 15-minute cadence no LPAR has the rule withheld.
        gates = set().union(*(self.coarse.gates(vm) for vm in self.coarse.members))
        self.assertTrue(gates)
        self.assertFalse([g for g in gates if g.startswith('withheld')], gates)   # no profile has the rule withheld
        self.assertNotIn('not applied: no pool competition observed', self.coarse.flat)

    def test_one_contested_observation_limits_a_cut_as_a_precaution(self):
        records = [v['cutProtection'] for v in self.coarse.members['vmA']['profiles'].values() if 'cutProtection' in v]
        contested = [r for r in records if r['support']['contestedMinutes'] > 0]
        self.assertTrue(contested, 'a 15-minute sample falls inside a contested window of the fixture')
        for r in contested:
            self.assertLessEqual(r['bound']['ladder'], r['installed'])           # never above installed
        action = self.coarse.rows['vmA']['Action']
        self.assertRegex(action, r'^Reduction limited to 2\.00 \(the profile alone gives \d\.\d\d\): busy demand and a full pool 7 were observed in \d+ of the '
                                 r'15-minute intervals over \d days?; whether they overlapped within the interval is not known\.')
        self.assertNotIn('minutes over', action)
        self.assertEqual(self.coarse.rows['vmA']['Cycle EC'], '2.00')
        self.assertRegex(self.coarse.flat, r'Reduction protection : \d\.\d\d from the profile, held at 2\.00 \(tier share 0\.\d\d\); busy demand and a full pool 7 observed in '
                                           r'\d+ of the 15-minute intervals over \d days?; whether they overlapped within an interval is not known')

    def test_a_cut_is_held_and_its_target_kept(self):
        # The standby's own-workload target is well below its installed 1.50. With 15-minute pool evidence the
        # entitlement stays this cycle; the target is still the calculated one.
        row = self.coarse.rows['vmS']
        self.assertEqual(row['Cycle EC'], '1.50')
        self.assertLess(float(row[row['Planning Profile'] + ' EC']), 1.5)
        self.assertRegex(row['Action'], r'^No change\. Hold back the reduction to \d\.\d\d: 15-minute data cannot show brief periods when the pool was full\. '
                                               r'Obtain finer evidence or authorise a monitored trial\.$')
        self.assertNotIn('Hold back the reduction', self.coarse.rows['vmX']['Action'])       # a dedicated LPAR has no pool evidence

    def test_normal_planning_applies_the_cut_and_says_what_the_data_could_not_show(self):
        strict, normal = self.coarse.rows['vmS'], self.normal.rows['vmS']
        profile = normal['Planning Profile']
        self.assertEqual(normal[profile + ' EC'], strict[profile + ' EC'])                               # the target does not depend on the policy
        self.assertLess(float(normal['Cycle EC']), 1.5)
        self.assertNotIn('Hold back the reduction', normal['Action'])
        # Pool 9 holds 1.50 of guarantees under a maximum of 2: the cut is marked for review, in place of the general sentence.
        self.assertEqual(normal['Action'].count('Review the reduction: 15-minute data may hide brief periods when the pool was full; the members\' entitlements total 75% of the pool maximum.'), 1)
        self.assertNotIn('cannot show brief periods when the pool was full', normal['Action'])
        self.assertNotIn('Review the reduction', strict['Action'])                          # a held cut needs no review advisory
        self.assertIn('Pool 9 (pool): review the entitlement reduction of vmS before applying it. 15-minute data may hide brief periods when the pool was full; the members\' entitlements '
                      'total 75% of the pool maximum. Pools not listed here are not shown to be free of such periods.', self.normal.flat)
        self.assertNotIn('review the entitlement cut', self.coarse.flat)
        self.assertEqual(self.normal.members['vmS'].get('coarseReview'), {'pool': 9, 'share': 0.75})
        self.assertNotIn('NFIT_COARSE', normal.get('Flags', ''))                   # no comment tag for the indicator
        self.assertEqual((self.normal.settings['guaranteePolicy'], self.coarse.settings['guaranteePolicy']), ('normal', 'strict'))
        self.assertNotIn('cannot assess', self.normal.rows['vmX']['Action'])      # dedicated
        # Both policies' pairs are recorded by either run, and agree with what each run published.
        for run_, policy in ((self.coarse, 'strict'), (self.normal, 'normal')):
            saved = run_.members['vmS']['profiles'][profile]
            self.assertEqual(saved['currentCycle']['entitlement'], saved['cycleByPolicy'][policy]['entitlement'])
            self.assertAlmostEqual(saved['cycleByPolicy']['strict']['entitlement'], 1.5)
            self.assertAlmostEqual(saved['cycleByPolicy']['normal']['entitlement'], float(normal['Cycle EC']))
        self.assertNotIn('cycleByPolicy', self.fine_no_pool.members.get('vmS', {}).get('profiles', {}).get(profile, {}))

    def test_five_minute_data_is_coarse_and_named_as_five_minutes(self):
        row = self.five.rows['vmS']
        self.assertLess(float(row['Cycle EC']), 1.5)
        self.assertIn('Review the reduction: 5-minute data may hide brief periods when the pool was full; the members\' entitlements total 75% of the pool maximum.', row['Action'])
        self.assertNotIn('15-minute', row['Action'])
        self.assertTrue(all('resolution' in g for g in self.five.gates('vmA') if g.startswith('applied (legacy')) or not self.five.gates('vmA'))

    def test_the_hold_does_not_depend_on_pool_observations_being_present(self):
        # Coarse LPAR samples with no pool observations at all: the uncapped shared-pool LPAR's cut is held as well.
        row = self.no_pool.rows['vmS']
        self.assertEqual(row['Cycle EC'], '1.50')
        self.assertIn('Hold back the reduction', row['Action'])
        self.assertIn('15-minute data cannot show brief periods when the pool was full', row['Action'])
        self.assertNotIn('Hold back the reduction', self.no_pool.rows['vmX']['Action'])      # dedicated: not a shared-pool LPAR
        # One-minute samples without pool observations keep the established path: the cut is applied.
        fine = self.fine_no_pool.rows['vmS']
        self.assertLess(float(fine['Cycle EC']), 1.5)
        self.assertNotIn('Hold back the reduction', fine['Action'])

    def test_pool_observations_offset_from_the_lpar_samples_are_still_matched(self):
        # The same data with the pool read three minutes later: exact-minute pairing would find nothing.
        for run in (self.coarse, self.shifted):
            support = [v['cutProtection']['support'] for v in run.members['vmA']['profiles'].values() if 'cutProtection' in v]
            self.assertTrue(all(s['classifiedMinutes'] >= 0.95 * s['pairedMinutes'] for s in support))
        both = lambda run: sorted(v['cutProtection']['support']['contestedMinutes'] for v in run.members['vmA']['profiles'].values() if 'cutProtection' in v)
        self.assertEqual(both(self.shifted), both(self.coarse))
        self.assertGreater(max(both(self.shifted)), 0)
        self.assertIn('busy demand and a full pool 7 were observed in', self.shifted.rows['vmA']['Action'])

    def test_a_full_pool_is_counted_in_intervals(self):
        import rationale_parts
        pools = rationale_parts.section(self.coarse.log, 'Pools of the Plan')
        self.assertRegex(' '.join(pools.split()), r'Shared Processor Pool 7 \(pool\) Verdict : .*? Check : Within capacity \(maximum: 4; .*? Measured Utilisation : Median: [\d.]+ cores \| P95: [\d.]+ cores \| '
                                                  r'P99: [\d.]+ cores \| Peak: [\d.]+ cores \| at its maximum in \d+ of the 15-minute intervals on \d days?, last on [\d-]+\.')
        self.assertNotIn('(longest', pools)
        self.assertIn('Resolution: pool observations arrive every 15 minutes.', self.coarse.flat)
        self.assertIn('Pool reduction not assessed: 15-minute data can hide short peaks. Collect one-minute data.', self.coarse.flat)

    def test_mixed_cadence_takes_the_no_evidence_path(self):
        # LPAR samples every 15 minutes, pool observations every 5: not compatible, so nothing is classified.
        for vm in ('vmA', 'vmS'):
            for v in self.mixed.members[vm]['profiles'].values():
                if 'cutProtection' in v:
                    self.assertEqual(v['cutProtection']['support']['classifiedMinutes'], 0, vm)
                    self.assertEqual(v['cutProtection']['support']['contestedMinutes'], 0, vm)
        self.assertNotIn('Reduction limited', self.mixed.rows['vmA']['Action'])
        self.assertTrue(all(g.startswith('applied (legacy') for g in self.mixed.gates('vmS')), self.mixed.gates('vmS'))


if __name__ == '__main__':
    unittest.main()
