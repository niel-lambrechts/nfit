#!/usr/bin/env python3
# ==============================================================================
# The peak profile's normalised RunQ from the engine (v10 D-047). The profile
# smooths PhysC on 'high' and RunQ on 'low'; on this series the two smoothings
# give different percentiles. With the request nfit-profile builds (one
# NormRunQ transform per profile, on the RunQ smoothing), every fresh engine
# process gives the low-smoothing figures, whatever Perl's hash order, on both
# the state-based and the windowed-decay paths. A manifest that still holds two
# NormRunQ transforms for the profile (as before the fix) gives one answer
# whatever the hash order.
# ==============================================================================
import json
import os
import random
import subprocess
import unittest
import paired_engine_test as pe

PEAK = 'Peak_P-99W1'
PEAK_FLAGS = ('-p 99.75 -w 1 --filter-above-perc 30 --decay high --runq-decay low --runq-abs-perc "90,99.75" '
              '--runq-norm-perc "50,90" --enable-growth-prediction --max-growth-inflation-percent 15')
SEEDS = ('0', '1', '2', '3', '7', '11')
PERCENTILES = ('P25', 'P50', 'P75', 'P90', 'P99.75')

# Prints the manifest nfit-profile's build_transform_manifest makes of one profile (with --runq-perc-behavior match).
BUILD = r'''
use strict; use warnings; use JSON;
my ($src, $name, $flags) = @ARGV;
open my $fh, '<', $src or die; my $s = do { local $/; <$fh> }; close $fh;
my $subs = join("\n", map { $s =~ /^(sub $_\s*\{.*?^\})/ms ? $1 : die "could not extract $_\n" } qw(_profile_options build_transform_manifest));
eval "package UUT; use Scalar::Util qw(looks_like_number); "
   . "our (\$DEFAULT_AVG_METHOD, \$DEFAULT_DECAY_LEVEL, \$DEFAULT_NFIT_RUNQ_AVG_METHOD, \$MANDATORY_PEAK_PROFILE_FOR_HINT, "
   . "\$runq_perc_behavior_mode) = ('ema', 'medium', 'ema', 'Peak_P-99W1', 'match'); $subs 1;" or die $@;
print JSON->new->canonical->encode(UUT::build_transform_manifest([ { name => $name, flags => $flags } ], 'ema', 'match'));
'''


def series():
    """Ten days at one minute: steady consumption, a run queue with bursts of a few minutes and slow swells."""
    random.seed(23)
    rows, burst, swell = [], 0, 0
    for i in range(10 * 1440):
        hour = (i // 60) % 24
        c = (1.6 if 8 <= hour < 18 else 0.8) * (1 + random.gauss(0, 0.05))
        if burst == 0 and random.random() < 0.01:
            burst = random.randint(2, 6)
        if swell == 0 and random.random() < 0.002:
            swell = random.randint(40, 90)
        q = c * 8 * 0.4 + (random.uniform(20, 40) if burst else 0) + (6 if swell else 0)
        burst -= 1 if burst else 0
        swell -= 1 if swell else 0
        rows.append((pe.T0 - 8 * 3600 + i * 60, round(c, 4), round(c / 2, 4), round(q, 2)))
    return rows


@unittest.skipUnless(pe.perl_ready(), 'perl with JSON and List::MoreUtils needed')
class RunQTransformTests(unittest.TestCase):
    setUp, tearDown = pe.PairedEngineTests.setUp, pe.PairedEngineTests.tearDown
    cache = pe.PairedEngineTests.cache

    @classmethod
    def setUpClass(cls):
        cls.rows = series()
        src = os.environ.get('NFIT_PROFILE') or os.path.join(pe.REPO, 'nfit-profile')
        r = subprocess.run(['perl', '-e', BUILD, src, PEAK, PEAK_FLAGS], capture_output=True, text=True, timeout=60)
        assert r.returncode == 0, r.stderr[-800:]
        cls.built = json.loads(r.stdout)

    def normrunq_keys(self, manifest):
        return sorted(k for k, t in manifest.items() if t['metric'] == 'NormRunQ' and PEAK in t['profiles'])

    def run_engine(self, manifest, seed, *flags):
        """A fresh engine process on a fresh results cache, under one hash seed: the peak profile's NormRunQ."""
        d = getattr(self, '_stage', None) or self.cache(self.rows)
        self._stage = d
        results = os.path.join(d, '.nfit.cache.results')
        if os.path.exists(results):
            os.remove(results)
        path = os.path.join(self.root, 'manifest.json')
        with open(path, 'w') as fh:
            json.dump(manifest, fh)
        days = sorted({pe.ts(self.rows[0][0])[:10], pe.ts(self.rows[-1][0])[:10]})
        cmd = ['perl', os.path.join(self.root, 'nfit'), '--nmondir', d, '--manifest', path, '-q',
               '--startdate', days[0], '--enddate', days[-1]] + list(flags)
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=170, env=dict(os.environ, PERL_HASH_SEED=seed))
        self.assertEqual(r.returncode, 0, r.stderr[-800:])
        objs = [json.loads(line) for line in r.stdout.splitlines() if line.strip()]
        self.assertTrue(objs, 'the engine returned results')
        return [((o.get('metrics') or {}).get('runq') or {}).get('normalized', {}).get(PEAK) for o in objs]

    def only(self, decay):
        """The built manifest with the peak profile's NormRunQ transform on the given smoothing alone."""
        m = json.loads(json.dumps(self.built))
        (key,) = self.normrunq_keys(m)
        t = m.pop(key)
        t['decay'] = decay
        m[key.replace(':low:', ':%s:' % decay)] = t
        return m

    def test_the_request_holds_one_normrunq_transform_on_the_runq_smoothing(self):
        keys = self.normrunq_keys(self.built)
        self.assertEqual(len(keys), 1)
        self.assertEqual(self.built[keys[0]]['decay'], 'low')

    def check_path(self, *flags):
        low = self.run_engine(self.only('low'), '0', *flags)
        high = self.run_engine(self.only('high'), '0', *flags)
        self.assertTrue(all(v and all(p in v for p in PERCENTILES) for v in low), 'the low reference holds every percentile')
        self.assertNotEqual([v['P99.75'] for v in low], [v.get('P99.75') for v in high],
                            'the fixture tells the two smoothings apart')
        for seed in SEEDS:
            got = self.run_engine(self.built, seed, *flags)
            self.assertEqual([{p: v.get(p) for p in PERCENTILES} for v in got],
                             [{p: v[p] for p in PERCENTILES} for v in low], 'hash seed %s: the low-smoothing figures' % seed)
        # A manifest made before the fix (the mirror transform on the PhysC decay beside the profile's own): one
        # answer whatever the hash order.
        legacy = json.loads(json.dumps(self.built))
        (key,) = self.normrunq_keys(legacy)
        legacy[key.replace(':low:', ':high:')] = dict(legacy[key], decay='high', profiles={PEAK: {'percentiles': [99.75]}})
        answers = {json.dumps(self.run_engine(legacy, seed, *flags), sort_keys=True) for seed in SEEDS}
        self.assertEqual(len(answers), 1, 'a manifest with two NormRunQ transforms for the profile: one answer')

    def test_state_based_path(self):
        self.check_path()

    def test_windowed_decay_path(self):
        self.check_path('--enable-windowed-decay')


if __name__ == '__main__':
    unittest.main()
