#!/usr/bin/env python3
"""The pooled Base PhysC estimator (v10 step 4), end to end.

Engine: the hybrid model's shadow equals dev/nfit-vm-trace --pooled (an independent restatement: smoothing, operating
days, age weights, weighted cut and inverse weighted CDF) for an all-hours, a batch and a weekday online profile, in
both engine passes, and leaves the base value untouched; --estimator pooled applies it and keeps the legacy value.
A harmless split of the configuration state changes neither the weighted nor the equal-weight pooled value (the
state-based model's shadow); a split whose first state had fewer VPs is reported. The windowed model weights windows
by their observed share. nfit-profile: --estimator-shadow leaves the CSV and the sizing unchanged, and the rationale
and the saved plan carry the estimator.
"""
import copy
import csv
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
FIXTURE = os.path.join(HERE, 'fixtures', 'stage-schema2', 'SYN0001')
ENGINE = os.environ.get('NFIT_ENGINE', os.path.join(REPO, 'nfit'))
PROFILE = os.environ.get('NFIT_PROFILE', os.path.join(REPO, 'nfit-profile'))
TRACE = os.path.join(REPO, 'dev', 'nfit-vm-trace')
ZONE = 'Africa/Johannesburg'
VM = 'SYNTH_B'
FLAGS = {
    'G3-95W15': ['-p', '95', '-w', '15', '--filter-above-perc', '20', '--decay', 'medium'],
    'B2-98W10': ['-p', '98', '-w', '10', '-batch', '--filter-above-perc', '25', '--decay', 'medium'],
    'O1-99W5':  ['-p', '99', '-w', '5', '-online', '-no-weekends', '--filter-above-perc', '30', '--decay', 'medium'],
}


def staged(root, name, states=None):
    stage = os.path.join(root, name, 'SYN0001')
    shutil.copytree(FIXTURE, stage)
    with open(os.path.join(stage, '.nfit.cache.manifest'), 'a') as fh:
        fh.write('timestamp_clock: UTC\n')
    if states is not None:
        with open(os.path.join(stage, '.nfit.cache.states'), 'w') as fh:
            json.dump(states, fh)
    return stage


def split_states(first_vps=None):
    with open(os.path.join(FIXTURE, '.nfit.cache.states')) as fh:
        states = json.load(fh)
    one = states[VM][0]
    mid = one['start_epoch'] + 20 * 86400
    a, b = copy.deepcopy(one), copy.deepcopy(one)
    a['end_epoch'], b['start_epoch'] = mid - 1, mid
    a['duration_days'], b['duration_days'] = 20, one['duration_days'] - 20
    if first_vps:
        a['metadata']['virtual_cpus'] = first_vps
    states[VM] = [a, b]
    return states


def engine(stage, profile, model, extra=(), store='1'):
    work = tempfile.mkdtemp(prefix='nfit-estimator-run-')
    try:
        shutil.copytree(stage, os.path.join(work, 'SYN0001'))
        res = subprocess.run([ENGINE, '-k', '--nmondir', os.path.join(work, 'SYN0001'), '--profile-label', profile, '--vm', VM,
                              '--local-timezone', ZONE] + FLAGS[profile] + list(model) + list(extra),
                             capture_output=True, text=True, timeout=170, env=dict(os.environ, NFIT_SAMPLE_STORE=store))
        assert res.returncode == 0, res.stderr[-1500:]
        out, objects, at, decoder = res.stdout, [], 0, json.JSONDecoder()
        while True:
            while at < len(out) and out[at].isspace():
                at += 1
            if at >= len(out):
                break
            obj, at = decoder.raw_decode(out, at)
            objects.append(obj)
        return objects[0] if len(objects) == 1 else objects
    finally:
        shutil.rmtree(work, ignore_errors=True)


def physc(out, profile):
    return out['metrics']['physc'][profile]


def trace(stage, profile):
    text = subprocess.run([sys.executable, TRACE, '--stage', stage, '--vm', VM, '--profile', profile, '--tz', ZONE,
                           '--local-hours', '--pooled'], capture_output=True, text=True, timeout=170).stdout
    get = lambda label: float(re.search(r'^  %s.*?: ([0-9.]+) cores' % label, text, re.M).group(1))
    return get('pooled-weighted'), get('pooled-equal')


class BaseEstimatorTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.root = tempfile.mkdtemp(prefix='nfit-estimator-')
        cls.plain = staged(cls.root, 'plain')
        cls.split = staged(cls.root, 'split', split_states())
        cls.lower = staged(cls.root, 'lower', split_states(first_vps=12))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.root, ignore_errors=True)

    def test_hybrid_shadow_equals_the_trace_in_both_passes(self):
        for profile in FLAGS:
            weighted, _ = trace(self.plain, profile)
            results = [physc(engine(self.plain, profile, ['--decay-over-states'], ['--estimator-shadow'], store), profile)
                       for store in ('1', '0')]
            self.assertEqual(results[0], results[1], profile + ': the two passes agree')
            e = results[0]['Estimator']
            self.assertEqual((e['name'], e['applied'], e['halfLifeDays']), ('pooled-weighted', 0, 30))
            self.assertAlmostEqual(float(e['value']), weighted, places=4, msg=profile)
            self.assertEqual(e['legacy'], '%.4f' % float(results[0]['BaseValue']), 'the shadow leaves the base value')

    def test_applied_with_estimator_pooled(self):
        shadow = physc(engine(self.plain, 'G3-95W15', ['--decay-over-states'], ['--estimator-shadow']), 'G3-95W15')
        applied = physc(engine(self.plain, 'G3-95W15', ['--decay-over-states'], ['--estimator', 'pooled']), 'G3-95W15')
        self.assertEqual(applied['Estimator']['applied'], 1)
        self.assertAlmostEqual(float(applied['BaseValue']), float(shadow['Estimator']['value']), places=4)
        self.assertEqual(applied['Estimator']['legacy'], shadow['Estimator']['legacy'])

    def test_a_harmless_state_split_changes_nothing(self):
        whole = physc(engine(self.plain, 'G3-95W15', ['--decay-over-states'], ['--estimator-shadow']), 'G3-95W15')['Estimator']
        split = physc(engine(self.split, 'G3-95W15', ['--decay-over-states'], ['--estimator-shadow']), 'G3-95W15')['Estimator']
        self.assertEqual(split['value'], whole['value'], 'hybrid pooled: the same weighted percentile')
        self.assertEqual(split['lowerCeilingStates'], 0)
        _, equal = trace(self.plain, 'G3-95W15')
        for stage in (self.plain, self.split):
            objects = engine(stage, 'G3-95W15', [], ['--estimator-shadow'])
            objects = objects if isinstance(objects, list) else [objects]
            mine = [o for o in objects if o.get('vmName') == VM]
            shadow = mine[-1]['debug']['estimator']['G3-95W15']
            self.assertEqual(shadow['name'], 'pooled-equal')
            self.assertAlmostEqual(float(shadow['value']), equal, places=4, msg='state-based shadow, ' + stage)

    def test_a_state_with_a_lower_ceiling_is_reported(self):
        e = physc(engine(self.lower, 'G3-95W15', ['--decay-over-states'], ['--estimator-shadow']), 'G3-95W15')['Estimator']
        self.assertEqual(e['lowerCeilingStates'], 1)

    def test_windowed_weights_windows_by_their_observed_share(self):
        out = physc(engine(self.plain, 'G3-95W15', ['--enable-windowed-decay'], ['--estimator', 'pooled']), 'G3-95W15')
        e = out['Estimator']
        self.assertEqual((e['name'], e['applied']), ('windowed-coverage', 1))
        self.assertAlmostEqual(float(out['BaseValue']), float(e['value']), places=4)
        self.assertNotEqual(e['value'], e['legacy'], 'the partial first and last windows weigh less')

    def test_nfit_profile_shadow_changes_no_figure(self):
        runs = {}
        for name, extra in (('legacy', []), ('shadow', ['--estimator-shadow'])):
            root = os.path.join(self.root, 'profile-' + name)
            for d in ('etc', 'stage', 'output', 'history'):
                os.makedirs(os.path.join(root, d))
            shutil.copy(PROFILE, os.path.join(root, 'nfit-profile'))
            shutil.copy(ENGINE, os.path.join(root, 'nfit'))
            shutil.copy(os.path.join(REPO, 'etc', 'nfit.profiles.cfg'), os.path.join(root, 'etc'))
            open(os.path.join(root, 'etc', 'nfit.seasonality.cfg'), 'w').close()
            with open(os.path.join(root, 'etc', 'nfit.vms.cfg'), 'w') as fh:
                fh.write('[GLOBAL]\ntimezone = %s\n' % ZONE)
            stage = os.path.join(root, 'stage', 'SYN0001')
            shutil.copytree(self.plain, stage)
            res = subprocess.run([os.path.join(root, 'nfit-profile'), '--nmondir', stage, '--runq-perc-behavior=match',
                                  '--decay-over-states'] + extra, cwd=root, capture_output=True, text=True, timeout=170)
            self.assertEqual(res.returncode, 0, res.stderr[-1500:])
            out = os.path.join(root, 'output')
            sized = [f for f in glob.glob(os.path.join(out, '*.csv')) if '.capacity-plan.' not in f and 'footprint' not in f]
            with open(sized[0]) as fh:
                rows = list(csv.reader(fh))
            with open(glob.glob(os.path.join(out, '*.proposal.*.json'))[0]) as fh:
                plan = json.load(fh)
            text = ''
            for f in glob.glob(os.path.join(out, '*.profiles.txt')) + glob.glob(os.path.join(out, '*.log')):
                with open(f) as fh:
                    text += fh.read()
            runs[name] = (rows, plan, text)
        self.assertEqual(runs['legacy'][0], runs['shadow'][0], 'the CSV is unchanged by the shadow')
        member = runs['shadow'][1]['members']['SYNTH_B']['profiles']
        for name, profile in member.items():
            e = profile['baseEstimator']
            self.assertEqual((e['name'], e['applied'], e['halfLifeDays']), ('pooled-weighted', False, 30), name)
            self.assertEqual(profile['entitlement'], runs['legacy'][1]['members']['SYNTH_B']['profiles'][name]['entitlement'])
        self.assertNotIn('baseEstimator', json.dumps(runs['legacy'][1]))
        self.assertIn('Base Estimator (shadow, not applied)', runs['shadow'][2])
        self.assertIn('  Base Estimator     How a profile', runs['shadow'][2])
        self.assertNotIn('Base Estimator', runs['legacy'][2])


if __name__ == '__main__':
    unittest.main()
