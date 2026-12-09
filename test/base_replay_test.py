#!/usr/bin/env python3
"""dev/nfit-base-replay (v10 step 7): the offline replay of the Base PhysC estimators and the promotion rule.

Scores: pinball loss, exceedance, shortfall core-minutes and the longest shortfall episode on a hand-worked case. The
test weeks end at local midnight before the day the data ends in, each with its training window before it. On the
fixture: every candidate is scored for every profile and week; with one configuration state the equal-weight pooled
value and the control differ by the rank convention only; a harmless split of the state moves no pooled value; a
15-minute resample keeps a quarter-hour grid. The gate promotes on 8 of 10 frames with tier-1 episodes held, and
keeps the legacy estimator on 7 of 10 or when a tier-1 longest episode is lengthened on more than 5% of LPARs. The
printed summary carries no LPAR name.
"""
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
FIXTURE = os.path.join(HERE, 'fixtures', 'stage-schema2', 'SYN0001')
TOOL = os.path.join(REPO, 'dev', 'nfit-base-replay')
ZONE = 'Africa/Johannesburg'

_loader = importlib.machinery.SourceFileLoader('nfit_base_replay', TOOL)
_spec = importlib.util.spec_from_loader('nfit_base_replay', _loader)
replay = importlib.util.module_from_spec(_spec)
_loader.exec_module(replay)


class Args:
    weeks, test_days, train_days = 2, 7, 21


def run_frame(split=False, resample=0, profiles=('G3-95W15', 'O1-99W5', 'B2-98W10')):
    """{vm: rows} of the fixture replayed in this process (one worker)."""
    frame = replay.load_frame(Path(FIXTURE), set(), resample)
    clock = replay.trace.ZoneInfo(ZONE)
    cfg = os.path.join(REPO, 'etc', 'nfit.profiles.cfg')
    profs = []
    for name in profiles:
        p = replay.trace.read_profile(cfg, name)
        p['tier'] = replay.tier_of(name)
        profs.append(p)
    replay._FRAME.clear()
    replay._FRAME.update(frame)
    replay._OPTS.clear()
    replay._OPTS.update({'tz': ZONE, 'profiles': profs, 'train_days': Args.train_days, 'weeks': replay.test_weeks(frame, Args, clock),
                         'half_lives': [15.0, 30.0, 60.0], 'split_states': split})
    return dict(replay.replay_lpar(vm) for vm in sorted(frame)), frame


class Scores(unittest.TestCase):
    def test_hand_worked_case(self):
        test = [(0, 1.0), (60, 3.0), (120, 3.0), (180, 0.0)]
        s = replay.score(test, 2.0, 0.9, 60)
        self.assertAlmostEqual(s['loss'], (0.1 + 0.9 + 0.9 + 0.2) / 4)
        self.assertAlmostEqual(s['exceed'], 0.5)
        self.assertAlmostEqual(s['shortfall'], 2.0)          # one core over two minutes
        self.assertAlmostEqual(s['episode'], 2.0)

    def test_gap_ends_an_episode(self):
        test = [(0, 3.0), (60, 3.0), (600, 3.0)]               # 9 minutes apart: a new episode
        self.assertAlmostEqual(replay.score(test, 2.0, 0.9, 60)['episode'], 2.0)

    def test_tau_and_tier(self):
        self.assertAlmostEqual(replay.tau_of({'percentile': 95.0, 'filter_perc': 20.0}), 0.2 + 0.8 * 0.95)
        self.assertEqual([replay.tier_of(n) for n in ('G1-99W5', 'O3-95W15', 'B4-90W15', 'P-99W1')], [1, 3, 4, 1])


class Fixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows, cls.frame = run_frame()

    def test_weeks_end_at_local_midnight(self):
        weeks = replay.test_weeks(self.frame, Args, replay.trace.ZoneInfo(ZONE))
        last = max(e[-1] for e, _, _ in self.frame.values())
        zone = replay.trace.ZoneInfo(ZONE)
        end = datetime.fromtimestamp(weeks[-1][1], zone)
        self.assertEqual((end.hour, end.minute), (0, 0))
        self.assertEqual(end.date(), datetime.fromtimestamp(last, zone).date())
        self.assertEqual(weeks[0][1], weeks[1][0])
        self.assertEqual(weeks[1][1] - weeks[1][0], 7 * 86400)

    def test_every_candidate_scored(self):
        names = {'control', 'pooled-equal', 'pooled-H15', 'pooled-H30', 'pooled-H60'}
        for vm, rows in self.rows.items():
            seen = {(r['profile'], r['week']): set() for r in rows}
            for r in rows:
                seen[(r['profile'], r['week'])].add(r['candidate'])
            self.assertEqual(len(seen), 6, vm)
            for got in seen.values():
                self.assertEqual(got, names)

    def test_equal_weights_differ_from_control_by_rank_only(self):
        for rows in self.rows.values():
            by = {(r['profile'], r['week'], r['candidate']): r['value'] for r in rows}
            for (profile, week, name), value in by.items():
                if name == 'pooled-equal':
                    control = by[(profile, week, 'control')]
                    self.assertLess(abs(value - control), 0.01 * control + 0.02, (profile, week))

    def test_split_moves_no_pooled_value(self):
        split, _ = run_frame(split=True)
        for vm, rows in self.rows.items():
            whole = {(r['profile'], r['week'], r['candidate']): r for r in rows}
            for r in split[vm]:
                self.assertEqual(r['states'], 2)
                if r['candidate'] != 'control':
                    self.assertEqual(r['value'], whole[(r['profile'], r['week'], r['candidate'])]['value'])

    def test_resample(self):
        frame = replay.load_frame(Path(FIXTURE), set(), 15)
        for epochs, _, _ in frame.values():
            self.assertTrue(all(datetime.utcfromtimestamp(e).minute % 15 == 0 for e in epochs))
            self.assertGreater(len(epochs), 0)


def results_file(root, name, frames):
    path = os.path.join(root, name)
    with open(path, 'w') as fh:
        json.dump({'frames': frames}, fh)
    return path


def frame(pooled_better, lpars=20, longer=0):
    """A frame of tier-1 rows: pooled-H30's loss below the control's or above it, and on 'longer' LPARs a longer
    tier-1 episode."""
    out = {}
    for i in range(lpars):
        c = {'profile': 'G1-99W5', 'tier': 1, 'week': 0, 'states': 1, 'exceed': 0.01, 'shortfall': 1.0}
        out['vm%02d' % i] = [dict(c, candidate='control', value=1.0, loss=1.0, episode=10.0),
                             dict(c, candidate='pooled-H30', value=1.0, loss=0.9 if pooled_better else 1.1,
                                  episode=20.0 if i < longer else 10.0)]
    return {'stage': 'x', 'lpars': out}


class Gate(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix='nfit-replay-gate-')

    def tearDown(self):
        shutil.rmtree(self.root)

    def verdict(self, frames):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            replay.gate([results_file(self.root, 'r.json', frames)])
        return buf.getvalue()

    def test_eight_of_ten_promotes(self):
        self.assertIn('PROMOTE pooled-H30', self.verdict([frame(i < 8) for i in range(10)]))

    def test_seven_of_ten_keeps(self):
        self.assertIn('KEEP the legacy estimator', self.verdict([frame(i < 7) for i in range(10)]))

    def test_tier1_episodes_hold_the_promotion(self):
        # 2 of 20 LPARs lengthened in each frame: 10% > 5%.
        self.assertIn('KEEP the legacy estimator', self.verdict([frame(True, longer=2) for _ in range(10)]))
        # 1 of 20 in each frame: 5%, within the rule.
        self.assertIn('PROMOTE pooled-H30', self.verdict([frame(True, longer=1) for _ in range(10)]))


class CommandLine(unittest.TestCase):
    def test_summary_carries_no_lpar_name(self):
        root = tempfile.mkdtemp(prefix='nfit-replay-cli-')
        try:
            out = os.path.join(root, 'r.json')
            res = subprocess.run([sys.executable, TOOL, '--stage', FIXTURE, '--train-days', '21', '--weeks', '2',
                                  '--profiles', 'G3-95W15', '--jobs', '2', '--out', out], capture_output=True, text=True, timeout=170)
            self.assertEqual(res.returncode, 0, res.stderr[-1500:])
            self.assertNotIn('SYNTH', res.stdout)
            self.assertNotIn('SYN0001', res.stdout)
            self.assertIn('pooled-H30', res.stdout)
            with open(out) as fh:
                self.assertEqual(len(json.load(fh)['frames'][0]['lpars']), 2)
            gate = subprocess.run([sys.executable, TOOL, '--gate', out], capture_output=True, text=True, timeout=60)
            self.assertEqual(gate.returncode, 0, gate.stderr[-1500:])
            self.assertIn('Verdict:', gate.stdout)
        finally:
            shutil.rmtree(root)


if __name__ == '__main__':
    unittest.main()
