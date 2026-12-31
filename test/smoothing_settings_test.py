#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/smoothing_settings_test.py
# PURPOSE  : Smoothing settings that are not valid (31 December 2026): --avg-method,
#            --decay and --runq-decay.
#              1. in nfit.profiles.cfg: an unknown, missing, doubled or malformed value,
#                 another way of writing the option, a misspelt option, and a
#                 continuation line that reads as a key. nfit-profile names the
#                 profile, the option and its value, ends with a status other than 0
#                 and changes no file, in every kind of run: the three models, a
#                 planning cycle, history, seasonal runs and a repair;
#              2. nfit refuses them as options and in a manifest;
#              3. valid settings are accepted in the forms that were read before, and
#                 mean the same. Peak PhysC is the same with every setting, with and
#                 without the sample store;
#              4. the options nfit-profile knows are those that nfit reads.
# USAGE    : python3 test/smoothing_settings_test.py
# ==============================================================================
import csv
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from event_date_changes_test import ROOT, perl_ready

SYSTEM = 'SYNM001'
ENGINE = os.environ.get('NFIT_ENGINE', os.path.join(ROOT, 'nfit'))
PROFILE = os.environ.get('NFIT_PROFILE', os.path.join(ROOT, 'nfit-profile'))
LEVELS = 'low, medium, high, very-high or extreme'
FLAGS = '-p 95 -w 15 --filter-above-perc 20 {} --runq-abs-perc "80,90" --runq-norm-perc "50,90"'
# What stands in the flags of the profile G3-95W15, and words of the message.
REFUSED = [
    ('--avg-method emma', "--avg-method 'emma' is not valid. Use sma or ema."),
    ('--avg-method none', "--avg-method 'none' is not valid. Use sma or ema."),
    ('--avg-method ema-bad', "--avg-method 'ema-bad' is not valid"),
    ('--avg-method "ema"', "--avg-method '\"ema\"' is not valid"),
    ('--avg-method=emma', "'--avg-method=emma' is not read"),
    ('--avg-method=sma', "'--avg-method=sma' is not read"),
    ('--avg_method sma', "'--avg_method' is not read"),
    ('--avg-method', '--avg-method has no value. Use sma or ema.'),
    ('--decay meduim', f"--decay 'meduim' is not valid. Use {LEVELS}."),
    ('--decay high,', "--decay 'high,' is not valid"),
    ('--decay high low', "--decay takes one value, and 'low' follows 'high'"),
    ('--decay high --decay low', "--decay is given twice, as 'high' and 'low'"),
    ('--decay --runq-decay low', f'--decay has no value. Use {LEVELS}.'),
    ('--decay=high', "'--decay=high' is not read"),
    ('-decay high', "'-decay' is not read"),
    ('\u2013decay high', 'decay\' is not read'),
    ('--Decay high', "'--Decay' is not read"),
    ('--decya high', "'--decya' is not an option of nfit"),
    ('--runq-decay meduim', f"--runq-decay 'meduim' is not valid. Use {LEVELS}."),
    ('--runq-decay=low', "'--runq-decay=low' is not read"),
    ('--runq-decay none', "--runq-decay 'none' is not valid"),
]
MODELS = ((), ('--decay-over-states',), ('--enable-windowed-decay',))
RUNS = [*MODELS, ('--decay-over-states', '--cycle', 'cycle'), ('--update-history',), ('--update-history', '--force'), ('--seasonal',), ('--seasonal', '--force'),
        ('--apply-seasonality', 'sale'), ('--remeasure-history', '2026-01')]
# Forms that were read before, and the setting each one is.
SAME = [('', '--avg-method ema --decay medium --runq-decay medium'), ('--avg-method EMA --decay Medium', '--avg-method ema --decay medium'),
        ('--avg-method SMA', '--avg-method sma'), ('--decay high', '--decay high --runq-decay high'), ('--decay high --decay high', '--decay high'),
        ('--decay very-high --runq-decay extreme --enable-windowed-decay --runq-avg-method=sma', '--decay very-high --runq-decay extreme')]


@unittest.skipUnless(perl_ready(), 'perl with JSON and List::MoreUtils needed')
class SmoothingSettingsTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix='smoothing-settings-'))
        cls.dir = cls.tmp / 'nfit'
        for name in ('input', 'etc'):
            (cls.dir / name).mkdir(parents=True)
        shutil.copy2(ENGINE, cls.dir / 'nfit')
        shutil.copy2(PROFILE, cls.dir / 'nfit-profile')
        shutil.copy2(os.path.join(ROOT, 'nfit-stage-nmon'), cls.dir)
        cls.supplied = Path(ROOT, 'etc', 'nfit.profiles.cfg').read_text()
        cls.config(cls.supplied)
        (cls.dir / 'etc' / 'nfit.vms.cfg').write_text('[GLOBAL]\ntimezone = UTC\n[demo]\ntier = G3\n')
        (cls.dir / 'etc' / 'nfit.seasonality.cfg').write_text(
            '[Global]\nmin_history_days = 15\n\n[sale]\nmodel = multiplicative_seasonal\ndates = 2026-01-20:2026-01-21\nbaseline_period_days = 7\n'
            'min_historical_periods = 1\nmin_historical_peaks = 1\n')
        cls.env = dict({k: v for k, v in os.environ.items() if not k.startswith('NFIT_')}, TZ='UTC', LC_ALL='C')
        with open(cls.dir / 'input' / 'demo.nmon', 'w') as fh:
            fh.write(f'AAA,host,demo\nAAA,SerialNumber,{SYSTEM}\nBBBL,04,VP,8\nBBBL,06,SMT,8\nBBBL,07,Capped,0\nBBBL,18,Pool,8\n')
            for i in range(31 * 96):
                t = datetime(2026, 1, 1) + timedelta(minutes=15 * i)
                fh.write(f'ZZZZ,T{i + 1:05d},{t:%H:%M:%S,%d-%b-%Y}\nLPAR,T{i + 1:05d},{3.5 if i % 4 == 0 else 0.5},0,0,0,2\nPROC,T{i + 1:05d},{1 + i % 7 * (1 + i // 96 % 3)}\n')
        for command in (('./nfit-stage-nmon', '--srcdir', 'input'), ('./nfit-profile', '--mgsys', SYSTEM, *MODELS[1]),
                        ('./nfit-profile', '--mgsys', SYSTEM, '--update-history', '--force'), ('./nfit-profile', '--mgsys', SYSTEM, '--seasonal')):
            r = cls.command(*command)
            if r.returncode != 0:
                raise AssertionError(r.stderr[-3000:])

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    @classmethod
    def config(cls, text):
        (cls.dir / 'etc' / 'nfit.profiles.cfg').write_text(text, encoding='utf-8')

    @classmethod
    def command(cls, *args, **more):
        return subprocess.run(args, cwd=cls.dir, env=dict(cls.env, **more), capture_output=True, encoding='utf-8', errors='replace', timeout=300)

    def profile(self, flags):
        """The supplied profiles, with these flags for G3-95W15."""
        text, count = re.subn(r'(?<=\[G3-95W15\]\n)nfit_flags = .*', lambda m: 'nfit_flags = ' + flags, self.supplied)
        self.assertEqual(count, 1)
        self.config(text)
        self.addCleanup(self.config, self.supplied)

    def files(self):
        return {str(p.relative_to(self.dir)): hashlib.sha256(p.read_bytes()).hexdigest() for p in self.dir.rglob('*') if p.is_file()}

    def refused(self, command, *words):
        before = self.files()
        r = self.command(*command)
        self.assertNotEqual(r.returncode, 0, r.stderr[-1500:])
        for text in words:
            self.assertIn(text, r.stderr)
        self.assertEqual(self.files(), before)

    def test_profiles_that_are_refused(self):
        for setting, words in REFUSED:
            with self.subTest(setting=setting):
                self.profile(FLAGS.format(setting))
                self.refused(('./nfit-profile', '--mgsys', SYSTEM, *MODELS[1]), 'profile [G3-95W15]: ', words)
        for setting, words in (('--decay', '--decay has no value'), ('--avg-method emma', "--avg-method 'emma' is not valid")):
            with self.subTest(setting=setting, place='last'):
                self.profile(FLAGS.format('') + ' ' + setting)
                self.refused(('./nfit-profile', '--mgsys', SYSTEM, *MODELS[1]), 'profile [G3-95W15]: ', words)

    def test_a_continuation_line_that_reads_as_a_key(self):
        for line in ('--avg-method=sma', '--max-growth-inflation-percent=15 --decay high'):
            with self.subTest(line=line):
                self.profile(FLAGS.format('') + '\n    ' + line)
                self.refused(('./nfit-profile', '--mgsys', SYSTEM, *MODELS[1]), 'profile [G3-95W15]: ', f"'{line}' is not read as options")

    def test_every_error_is_named_at_once(self):
        self.profile(FLAGS.format('--avg-method emma --decay meduim'))
        path = self.dir / 'etc' / 'nfit.profiles.cfg'
        path.write_text(path.read_text().replace('[G4-90W15]\nnfit_flags =', '[G4-90W15]\nnfit_flags = --runq-decay hihg'))
        self.refused(('./nfit-profile', '--mgsys', SYSTEM), "profile [G3-95W15]: --avg-method 'emma'", "profile [G3-95W15]: --decay 'meduim'",
                     "profile [G4-90W15]: --runq-decay 'hihg'")

    def test_every_kind_of_run_refuses(self):
        self.assertTrue((self.dir / 'history' / SYSTEM / 'nfit.hist.2026-01.json').is_file())
        self.assertTrue((self.dir / 'stage' / SYSTEM / '.nfit.cache.results').is_file())
        self.profile(FLAGS.format('--avg-method emma'))
        for run in RUNS:
            with self.subTest(run=run):
                self.refused(('./nfit-profile', '--mgsys', SYSTEM, *run), "profile [G3-95W15]: --avg-method 'emma' is not valid")

    def engine(self, *flags, store=True):
        r = self.command('./nfit', '--mgsys', SYSTEM, *flags, **({} if store else {'NFIT_SAMPLE_STORE': '0'}))
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        return [json.loads(line) for line in r.stdout.splitlines()]

    def test_the_engine_refuses(self):
        for flags, words in ((('--avg-method', 'emma'), "profile 'probe': --avg-method 'emma' is not valid. Use sma or ema."),
                             (('--avg-method', 'none'), "--avg-method 'none' is not valid"), (('--avg-method=',), 'avg-method requires an argument'),
                             (('--avg-method', 'ema-bad'), "--avg-method 'ema-bad' is not valid"),
                             (('--decay', 'meduim'), f"--decay 'meduim' is not valid. Use {LEVELS}."),
                             (('--decay', '--runq-decay', 'low'), "--decay '--runq-decay' is not valid"), (('--decay',), 'decay requires an argument'),
                             (('--runq-decay', 'meduim'), f"--runq-decay 'meduim' is not valid. Use {LEVELS}."),
                             (('--runq-avg-method', 'emma'), "--runq-avg-method must be 'none', 'sma', or 'ema'")):
            for model in MODELS:
                with self.subTest(flags=flags, model=model):
                    self.refused(('./nfit', '--mgsys', SYSTEM, '--profile-label', 'probe', *model, *flags), words)

    def manifest(self, **change):
        entry = {'metric': 'PhysC', 'method': 'ema', 'window': 15, 'decay': 'medium', 'filter_perc': 0, 'time_filter': 'none', 'no_weekends': 0,
                 'profiles': {'probe': {'percentiles': [95], 'calculate_peak': 1}}}
        entry.update(change)
        path = self.tmp / 'manifest.json'
        path.write_text(json.dumps({'t': {k: v for k, v in entry.items() if v is not None}}))
        return '--manifest', str(path)

    def test_a_manifest_is_refused(self):
        for change, words in (({'method': 'emma'}, "PhysC of profile 'probe': method 'emma' is not valid. Use sma or ema."),
                              ({'method': 'none'}, "method 'none' is not valid. Use sma or ema."), ({'method': None}, "method '' is not valid"),
                              ({'decay': 'meduim'}, f"PhysC of profile 'probe': decay 'meduim' is not valid. Use {LEVELS}."),
                              ({'metric': 'AbsRunQ', 'method': 'emma'}, "AbsRunQ of profile 'probe': method 'emma' is not valid. Use none, sma or ema."),
                              ({'metric': 'NormRunQ', 'decay': 'meduim'}, "NormRunQ of profile 'probe': decay 'meduim' is not valid")):
            with self.subTest(change=change):
                self.refused(('./nfit', '--mgsys', SYSTEM, '--decay-over-states', *self.manifest(**change)), words)

    def test_valid_requests_of_the_engine(self):
        for store in (True, False):
            with self.subTest(store=store):
                control = self.engine('--profile-label', 'probe', store=store)
                self.assertEqual(self.engine('--profile-label', 'probe', '--avg-method', 'EMA', '--decay', 'Medium', store=store), control)
                self.assertNotEqual(self.engine('--profile-label', 'probe', '--decay', 'very-high', store=store), control)
                queue = ('--profile-label', 'probe', '-w', '60', '--runq-abs-perc', '90')
                figures = [json.dumps(self.engine(*queue, '--runq-avg-method', m, store=store), sort_keys=True) for m in ('none', 'sma', 'ema')]
                self.assertEqual(len(set(figures)), 3)
                self.assertEqual(self.engine(*self.manifest(decay=None), store=store), self.engine(*self.manifest(), store=store))
                self.assertTrue(self.engine(*self.manifest(metric='AbsRunQ', method='none'), store=store))

    def figures(self, flags, *model, **more):
        self.profile(flags)
        output = self.dir / 'output'
        before = set(output.glob('*.csv'))
        r = self.command('./nfit-profile', '--mgsys', SYSTEM, *model, **more)
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        report, = set(output.glob('*.csv')) - before
        with open(report) as fh:
            row, = csv.DictReader(fh)
        return row

    def test_valid_profiles_mean_the_same_as_before(self):
        for model in MODELS[:2]:
            for flags, plain in (SAME if model else SAME[:2]):
                with self.subTest(model=model, flags=flags):
                    self.assertEqual(self.figures(FLAGS.format(flags), *model), self.figures(FLAGS.format(plain), *model))
        self.assertEqual(self.figures('"' + FLAGS.format('') + ' --decay high"'), self.figures(FLAGS.format('--decay high')))
        self.assertEqual(self.figures(FLAGS.format('') + '\n    --decay high'), self.figures(FLAGS.format('--decay high')))

    def test_the_peak_does_not_depend_on_the_smoothing(self):
        sizes = set()
        for store in ({}, {'NFIT_SAMPLE_STORE': '0'}):
            for setting in ('--avg-method sma', '--decay low', '--decay medium', '--decay extreme'):
                row = self.figures(FLAGS.format(setting), *MODELS[1], **store)
                self.assertEqual(float(row['Peak PhysC']), 3.5, setting)
                sizes.add((setting, row['Target EC']))
        self.assertEqual(len(sizes), 4, 'both reading paths give the same size for a setting')
        self.assertGreater(len({size for _, size in sizes}), 1)

    def test_the_options_known_are_those_of_the_engine(self):
        block = re.search(r'^GetOptions\((.*?)^\) or die', (self.dir / 'nfit').read_text(), re.M | re.S).group(1)
        read = {name for spec in re.findall(r"^\s*'([a-z][\w|-]*)[=:!]?[a-z]*'\s*=>", block, re.M) for name in spec.split('|')}
        known = re.search(r'my %of_nfit = map \{.*?\} qw\((.*?)\);', (self.dir / 'nfit-profile').read_text(), re.S).group(1).split()
        self.assertEqual(sorted(known), sorted(read))


if __name__ == '__main__':
    unittest.main(verbosity=2)
