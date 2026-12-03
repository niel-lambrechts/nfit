"""Recurring served work as a VP width witness, through the real sizing path on synthetic caches
of 30 days of one-minute readings without pool observations (as the frames of the study).

  burst   4.00 on 8 VPs, idle but for 20 minutes at 5.40 cores on two days: the level held for
          15 consecutive minutes on two days asks for 6 VPs; the peak statistic alone does not.
  oneday  the same with one day at 7.00 cores: a single day does not set the width.
  quiet   4.00 on 8 VPs at 0.20 cores: no witness; its reduction is as before.
"""
import csv
import glob
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
import rationale_parts
import member_exposure_test as mx
import width_evidence_test as we

LPARS = {'burst': (4.0, 8, 0), 'oneday': (4.0, 8, 0), 'quiet': (4.0, 8, 0)}


def minute_of(vm, day, minute):
    if vm == 'burst' and day in (5, 12) and 600 <= minute < 620:
        return 5.40, 4.80, 30.0
    if vm == 'oneday' and day == 5 and 600 <= minute < 620:
        return 7.00, 6.20, 30.0
    return (0.20, 0.15, 2.0) if vm == 'quiet' else (0.30, 0.20, 3.0)


@unittest.skipUnless(mx.perl_ready(), 'Perl modules required')
class EpisodeWitnessTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.root = tempfile.mkdtemp(prefix="episode-witness-")
        os.makedirs(os.path.join(cls.root, 'etc'))
        os.makedirs(os.path.join(cls.root, 'output'))
        for prog in ('nfit', 'nfit-profile'):
            shutil.copy(os.path.join(mx.REPO, prog), cls.root)
        for name in mx.TRACKED_ETC:
            src = os.path.join(mx.REPO, 'etc', name)
            if os.path.exists(src):
                shutil.copy(src, os.path.join(cls.root, 'etc', name))
        open(os.path.join(cls.root, 'etc', 'nfit.seasonality.cfg'), 'w').close()
        saved = we.minute_of
        we.minute_of = minute_of
        try:
            cache = we.build(cls.root, 'SYNEW', LPARS, with_pool=False)
        finally:
            we.minute_of = saved
        proc = subprocess.run(['perl', os.path.join(cls.root, 'nfit-profile'), '--nmondir', cache, '--runq-perc-behavior=match'],
                              cwd=cls.root, capture_output=True, text=True, timeout=280)
        assert proc.returncode == 0, proc.stderr[-1500:]
        plan, = glob.glob(os.path.join(cache, '.nfit.store', 'proposals', 'v1', 'state-based', '*.json'))
        with open(plan) as fh:
            cls.members = json.load(fh)['members']
        path, = [f for f in glob.glob(os.path.join(cls.root, 'output', '*.csv')) if 'state-based' in f and '.decisions.' not in f]
        with open(path) as fh:
            cls.rows = {r['VM']: r for r in csv.DictReader(fh)}
        log, = [f for f in glob.glob(os.path.join(cls.root, 'output', '*.log')) if 'state-based' in f]
        cls.log = re.sub(r'\s+', ' ', rationale_parts.whole(log))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.root, ignore_errors=True)

    def sized(self, vm):
        m = self.members[vm]
        return m['profiles'][m['planningProfile']]

    def test_a_level_held_on_two_days_sets_the_vp_target(self):
        p = self.sized('burst')
        witness = p['episodeWitness']
        self.assertEqual((witness['status'], witness['vps'], witness['raisedTarget']), ('assessed', 6, True))
        self.assertAlmostEqual(witness['level'], 5.40, places=2)
        self.assertEqual(p['recommendedVPs'], 6)
        self.assertLess(witness['withoutWitness']['VPs'], 6, 'the sizing made without the witness is recorded')
        self.assertTrue(p['vpGovernor'].startswith('recurring served work'), p['vpGovernor'])
        self.assertRegex(self.log, r'Recurring served work: 5\.40 cores held for 15 consecutive minutes on at least 2 days '
                                   r'\(profile hours of the current configuration: 30 days, 100% of the minutes sampled\) -> floor 6 VPs; '
                                   r'served work, so no retention factor is applied')
        self.assertIn('Recurring served', self.log)

    def test_the_cycle_keeps_the_width_and_states_the_borrowing_at_its_own_pair(self):
        p = self.sized('burst')
        cycle = p['currentCycle']
        self.assertTrue(6 <= cycle['VPs'] <= 8, cycle)
        borrowing = cycle['episodeBorrowing']
        self.assertAlmostEqual(borrowing['level'], 5.40, places=2)
        self.assertAlmostEqual(borrowing['borrowed'], round(max(0.0, 5.40 - cycle['entitlement']), 2), places=2)
        if 'EPISODE_BORROWING' in cycle['binding']:
            self.assertGreater(borrowing['withoutShare'], borrowing['budget'])
            self.assertEqual(cycle['entitlement'], borrowing['retained'])
            self.assertRegex(self.rows['burst']['Action'], r'Entitlement kept at \d+\.\d\d this cycle: this LPAR held 5\.40 cores')
        else:
            self.assertLessEqual(borrowing['share'], borrowing['budget'] + 1e-6)
        self.assertTrue(0.05 * cycle['VPs'] <= cycle['entitlement'] <= cycle['VPs'])

    def test_a_single_day_does_not_set_the_width(self):
        p = self.sized('oneday')
        self.assertEqual(p['episodeWitness']['status'], 'assessed')
        self.assertNotIn('vps', {k: v for k, v in p['episodeWitness'].items() if v is not None})
        self.assertFalse(p['episodeWitness']['raisedTarget'])
        self.assertLess(p['recommendedVPs'], 7)
        self.assertNotIn('episodeBorrowing', p['currentCycle'])

    def test_a_quiet_wide_lpar_is_reduced_as_before(self):
        p = self.sized('quiet')
        self.assertFalse(p['episodeWitness']['raisedTarget'])
        self.assertLessEqual(p['recommendedVPs'], 2)
        self.assertLess(p['currentCycle']['VPs'], 8)
        self.assertRegex(self.log, r'Recurring served work: no level above 1\.00 cores was held for 15 consecutive minutes on at least 2 days')


if __name__ == '__main__':
    unittest.main()
