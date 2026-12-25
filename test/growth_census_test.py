#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/growth_census_test.py
# PURPOSE  : dev/nfit-growth-census (25 December 2026) on a synthetic finalised
#            cycle of two frames: the outcomes, the allowances by persistence,
#            strength and variance, what the threshold held back by share of the
#            base (15% opens the last band), planning profiles apart from
#            comparison profiles, a moved LPAR counted once, what is left out
#            and why, no name in the output, and a refusal of an unfinalised
#            cycle or an unreadable plan.
# USAGE    : python3 test/growth_census_test.py
# ==============================================================================
import gzip
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / 'dev' / 'nfit-growth-census'


def growth(method, base=2.0, **fields):
    return {'baseAnalysis': {'preGrowthBase': base, 'growth': dict({'method': method, 'applied': 0, 'significanceTest': 2}, **fields)}}


def applied(cores, slope, description, factor=1, reached=False):
    return growth('sen_slope', applied=cores, slope=slope, autocorrelationFactor=factor, limit={'reached': reached},
                  persistence={'description': description})


def held(share, slope, base=2.0):
    return growth('sen_slope_too_small', base, slope=slope, unrestrictedProjection=round(base * share / 100, 4), autocorrelationFactor=1)


def member(planning, alerts=(), comparison=None):
    profiles = {'O3-95W15': planning}
    if comparison:
        profiles['G3-95W15'] = comparison
    return {'planningProfile': 'O3-95W15', 'profiles': profiles, 'published': {'alerts': list(alerts)}}


FRAMES = {
    'FRAMEAAA.hybrid-state-decay': {
        'secreta1': member(applied(0.3, 0.012, 'level_change', 2.4, True), comparison=applied(0.7, 0.03, 'both_halves')),
        'secreta2': member(applied(0.2, 0.03, 'both_halves')),
        'secreta3': member(held(13.1, 0.005)),
        'secreta4': member(held(15, 0.009)),
        'secreta5': member(growth('sen_slope_not_significant', slope=0.004)),
        'secretmoved': member(applied(9, 0.09, 'both_halves'), alerts=['[HISTORIC]']),
    },
    'FRAMEBBB.hybrid-state-decay': {
        'secretmoved': member(applied(0.1, 0.0149, 'weaker_recent')),
        'secretb2': member(growth('none')),
        'secretb3': member(growth('sen_slope_too_small', slope=-0.002, unrestrictedProjection=-0.1)),
        'secretb4': member({}),
        'secretb5': member({'baseAnalysis': {'preGrowthBase': 1, 'growth': {'method': 'sen_slope', 'applied': 0.05}}}),
    },
    'FRAMEAAA.windowed-decay': {'secreta1': member(applied(0.4, 0.02, 'inconclusive'))},
}


class GrowthCensusTests(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cycle = Path(self.tmp.name)
        for folder in ('final', 'plans', 'runs'):
            (self.cycle / folder).mkdir()
        written, registrations = {}, {}
        for i, (key, members) in enumerate(FRAMES.items()):
            # The finalisation changed the first plan; it left the others as they were analysed.
            changed = (i == 0)
            with gzip.open(self.cycle / ('final' if changed else 'plans') / f'{i:064d}.json.gz', 'wt') as fh:
                json.dump({'model': key.split('.', 1)[1], 'system': key.split('.')[0], 'members': members}, fh)
            written[key] = {'final': f'{i:064d}'} if changed else {'outputs': {}}
            registrations[key] = f'token{i}'
            (self.cycle / 'runs' / (key + '.json')).write_text(json.dumps({'token': f'token{i}', 'plan': 'analysed' if changed else f'{i:064d}'}))
        (self.cycle / 'finalised.json').write_text(json.dumps({'written': written, 'registrations': registrations}))

    def tearDown(self):
        self.tmp.cleanup()

    def census(self, *args):
        return subprocess.run([sys.executable, str(TOOL), str(self.cycle), *args], capture_output=True, text=True)

    def sections(self, *args):
        """(planning, comparison) sections of the hybrid census, spaces collapsed line by line."""
        r = self.census('--model', 'hybrid-state-decay', *args)
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = '\n'.join(re.sub(r'\s+', ' ', line).strip() for line in r.stdout.splitlines())
        return lines.split('Comparison profiles')

    def test_the_planning_profiles(self):
        planning, _ = self.sections()
        for line in ('Model: hybrid-state-decay - 2 managed systems, 10 LPARs',
                     'Left out: 1 historic records (LPARs no longer on the frame)',
                     'Allowance applied 4 44.4%', 'Below growth threshold 3 33.3%', 'Trend not significant 1 11.1%',
                     'Allowances applied: 4, of which 1 at the growth limit',
                     'Possible level change 0.01 to <0.015 widened 1', 'Growth in both halves 0.02 to <0.05 unchanged 1',
                     'Weaker recent growth 0.01 to <0.015 unchanged 1', 'No assessment in the plan not recorded not recorded 1',
                     'Growth in both halves 0.2000', 'Possible level change 0.3000',
                     'Held back by the growth threshold: 2', '10% to <15% 0.005 to <0.01 1', '15% and over 0.005 to <0.01 1',
                     'Trends of the significance test before its correction: 1 (analyse again)',
                     'below the threshold: slope not positive, nothing held back 1',
                     'no base analysis in the plan (the state-based model projects no growth) 1'):
            self.assertIn(line + '\n', planning)

    def test_comparison_profiles_stand_apart_without_cores(self):
        _, comparison = self.sections()
        self.assertIn('Allowances applied: 1, of which 0 at the growth limit', comparison)
        self.assertNotIn('Cores of allowance', comparison)

    def test_models_stand_apart(self):
        out = self.census().stdout
        self.assertEqual(re.findall(r'^Model: (\S+)', out, re.M), ['hybrid-state-decay', 'windowed-decay'])

    def test_no_name_is_printed(self):
        r = self.census()
        self.assertNotRegex(r.stdout + r.stderr, r'(?i)secret|frame[ab]{3}|O3-95|' + re.escape(os.path.basename(self.tmp.name)))

    def test_a_frame_analysed_after_the_finalisation_is_refused(self):
        (self.cycle / 'runs' / 'FRAMEBBB.hybrid-state-decay.json').write_text(json.dumps({'token': 'later', 'plan': 'x'}))
        r = self.census()
        self.assertEqual((r.returncode, r.stdout), (1, ''))
        self.assertIn('analysed again', r.stderr)

    def test_a_part_of_a_cycle_gets_no_census(self):
        next((self.cycle / 'final').iterdir()).write_bytes(b'broken')
        r = self.census()
        self.assertEqual((r.returncode, r.stdout), (1, ''))
        self.assertIn('cannot be read', r.stderr)
        (self.cycle / 'finalised.json').unlink()
        r = self.census()
        self.assertEqual(r.returncode, 1)
        self.assertIn('not finalised', r.stderr)


if __name__ == '__main__':
    unittest.main()
