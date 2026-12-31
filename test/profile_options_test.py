#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/profile_options_test.py
# PURPOSE  : The options of a workload profile (31 December 2026), read in one place
#            (_profile_options). One synthetic LPAR needs 2.40 cores at night, 2.80 on
#            the days of the week and 3.20 on the days of a weekend.
#              1. what a profile cannot take is refused, with the profile and the right
#                 way to write it, in every kind of run, and no file changes: other
#                 spellings, malformed, missing and contradictory values, options of a
#                 run, words of no option, and settings that are none;
#              2. -batch, -online and -no-weekends count wherever they stand: the
#                 calculated demand and the hours of the manifest are those of the usual
#                 order, for the three models, with and without the sample store; so do
#                 quoted lists, continuation lines, tabs and named calendars;
#              3. a profile whose hours were passed over before gets another fingerprint,
#                 the same in nfit-forecast, and every other profile keeps its own;
#              4. history made while the hours were passed over: seasonal runs name the
#                 other hours, for that profile only, also where an older record states no
#                 more than the fingerprint. --update-history --force and a seasonal run
#                 give what a clean history gives. With an unaffected file the stored
#                 forecasts stay as they are.
# USAGE    : python3 test/profile_options_test.py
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
from selected_demand_test import PERL_FINGERPRINT, forecast_block

SYSTEM = 'SYNO001'
ENGINE = os.environ.get('NFIT_ENGINE', os.path.join(ROOT, 'nfit'))
PROFILE = os.environ.get('NFIT_PROFILE', os.path.join(ROOT, 'nfit-profile'))
SUPPLIED = Path(ROOT, 'etc', 'nfit.profiles.cfg').read_text()
REST = '--filter-above-perc 20 --decay medium --runq-decay medium --runq-abs-perc "80,90" --runq-norm-perc "50,90" --enable-growth-prediction --max-growth-inflation-percent 15'
USUAL = '-p 95 -w 15 -batch ' + REST
REFUSED = [
    ('-p 95 -w 15 --batch', "'--batch' is not read. Write -batch."),
    ('-p 95 -w 15 --no-weekends', "'--no-weekends' is not read. Write -no-weekends."),
    ('-p 95 -w 15 -Online', "'-Online' is not read. Write -online."),
    ('-p 95 -w 15 -batch-extra', "'-batch-extra' is not an option of a profile"),
    ('-p 95 -w 15 -batch -online', '-online and -batch are both given'),
    ('-p=95 -w 15 -batch', "'-p=95' is not read. Write -p, a space and its value"),
    ('--percentile 95 -w 15', "'--percentile' is not read. Write -p"),
    ('-p 95 --window 15', "'--window' is not read. Write -w"),
    ('-w 15 -batch', '-p is not given'),
    ('-p -w 15', '-p has no value'),
    ('-p 950', "-p '950' is not valid. Use a percentile from 0 to 100."),
    ('-p 95th', "-p '95th' is not valid"),
    ('-p 95 -w 15m', "-w '15m' is not valid. Use whole minutes, 1 or more."),
    ('-p 95 -w 0', "-w '0' is not valid"),
    ('-p 95 -p 90', "-p is given twice, as '95' and '90'"),
    ('-p 95 90', "'90' belongs to no option"),
    ('-p 95 --filter-above-perc=20', "'--filter-above-perc=20' is not read. Write --filter-above-perc, a space"),
    ('-p 95 --filter-above-prec 20', "'--filter-above-prec' is not an option of a profile"),
    ('-p 95 --runq-abs-perc', '--runq-abs-perc has no value'),
    ('-p 95 --runq-abs-perc "80,x"', '--runq-abs-perc \'"80,x"\' is not valid'),
    ("-p 95 --runq-abs-perc '80,90'", "--runq-abs-perc ''80,90'' is not valid"),
    ('-p 95 --runq-norm-perc "50,90 -w 15', '--runq-norm-perc \'"50,90\' is not valid'),
    ('-p 95 --max-growth-inflation-percent 15.5', "--max-growth-inflation-percent '15.5' is not valid"),
    ('-p 95 --calendar cal-batch', 'Give the profile a line of its own: calendar = <name>'),
    ('-p 95 -batch --help', "'--help' is not an option of a profile"),
    ('-p 95 -batch --estimator pooled', "'--estimator' is not an option of a profile"),
    ('-p 95 --enable-windowed-decay', "'--enable-windowed-decay' is not an option of a profile"),
    ('-p 95 -w 15\ncalender = batch', "'calender' is not a setting of a profile"),
    ('-p 95 -w 15\ncsv_output = true\n-batch', "'-batch' belongs to no setting"),
]
# The same profile in other words.
SAME = ['-batch -p 95 -w 15 ' + REST, REST + ' -batch -w 15 -p 95', '"-batch -p 95 -w 15 ' + REST + '"', '"' + USUAL + '"', '-p 95\t-w 15\t-batch\t' + REST,
        '-batch\n    -p 95 -w 15\n    ' + REST, '-p 95 -w 15 -batch ' + REST.replace('"80,90"', '80, 90').replace('"50,90"', '"50, 90"').replace('percent 15', 'percent=15'),
        '-p 95 -w 15 -batch -batch ' + REST]
MODELS = ((), ('--decay-over-states',), ('--enable-windowed-decay',))
EVENT = '[Global]\nmin_history_days = 15\n\n[sale]\nmodel = multiplicative_seasonal\ndates = 2026-01-20:2026-01-21, 2026-02-17:2026-02-18\n' \
        'baseline_period_days = 7\nmin_historical_periods = 1\nmin_historical_peaks = 1\n'


@unittest.skipUnless(perl_ready(), 'perl with JSON and List::MoreUtils needed')
class ProfileOptionsTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix='profile-options-'))
        cls.env = dict({k: v for k, v in os.environ.items() if not k.startswith('NFIT_')}, TZ='UTC', LC_ALL='C')
        cls.base = cls.tmp / 'base'
        for name in ('input', 'etc'):
            (cls.base / name).mkdir(parents=True)
        for source, name in ((ENGINE, 'nfit'), (PROFILE, 'nfit-profile'), (os.path.join(ROOT, 'nfit-stage-nmon'), 'nfit-stage-nmon')):
            shutil.copy2(source, cls.base / name)
        (cls.base / 'etc' / 'nfit.vms.cfg').write_text('[GLOBAL]\ntimezone = UTC\n[demo]\ntier = B3\n')
        (cls.base / 'etc' / 'nfit.seasonality.cfg').write_text(EVENT)
        with open(cls.base / 'input' / 'demo.nmon', 'w') as fh:
            fh.write(f'AAA,host,demo\nAAA,SerialNumber,{SYSTEM}\nBBBL,04,VP,8\nBBBL,06,SMT,8\nBBBL,07,Capped,0\nBBBL,18,Pool,8\n')
            for i in range(59 * 48):
                t = datetime(2026, 1, 1) + timedelta(minutes=30 * i)
                use = 2.4 if t.hour >= 18 or t.hour < 6 else 3.2 if t.weekday() > 4 else 2.8
                fh.write(f'ZZZZ,T{i + 1:05d},{t:%H:%M:%S,%d-%b-%Y}\nLPAR,T{i + 1:05d},{use},0,0,0,2\nPROC,T{i + 1:05d},2\n')
        r = cls.command(cls.base, './nfit-stage-nmon', '--srcdir', 'input')
        assert r.returncode == 0, r.stderr

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    @classmethod
    def command(cls, folder, *args, **more):
        return subprocess.run(args, cwd=folder, env=dict(cls.env, **more), capture_output=True, encoding='utf-8', errors='replace', timeout=600)

    @staticmethod
    def text(flags, name='B3-95W15', settings=''):
        """The supplied profiles, with these flags for one of them."""
        text, count = re.subn(r'(?<=\[%s\]\n)nfit_flags = .*' % name, lambda m: settings + 'nfit_flags = ' + flags, SUPPLIED)
        assert count == 1
        return text

    def site(self, flags, **more):
        folder = Path(tempfile.mkdtemp(prefix='site-', dir=self.tmp)) / 'nfit'
        shutil.copytree(self.base, folder)
        (folder / 'etc' / 'nfit.profiles.cfg').write_text(self.text(flags, **more))
        return folder

    def run_profile(self, folder, *flags, **more):
        r = self.command(folder, './nfit-profile', '--mgsys', SYSTEM, *flags, **more)
        self.assertEqual(r.returncode, 0, r.stderr[-2500:])
        return r.stdout + r.stderr

    @staticmethod
    def files(folder):
        return {str(p.relative_to(folder)): hashlib.sha256(p.read_bytes()).hexdigest() for p in folder.rglob('*') if p.is_file()}

    # -- 1. refusals -------------------------------------------------------------------------
    def refused(self, folder, words, *run):
        before = self.files(folder)
        r = self.command(folder, './nfit-profile', '--mgsys', SYSTEM, *run)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('profile [B3-95W15]: ', r.stderr)
        self.assertIn(words, r.stderr)
        self.assertEqual(self.files(folder), before)

    def test_what_a_profile_cannot_take(self):
        folder = self.site(USUAL)
        for flags, words in REFUSED:
            with self.subTest(flags=flags):
                (folder / 'etc' / 'nfit.profiles.cfg').write_text(self.text(flags))
                self.refused(folder, words, '--decay-over-states')

    def test_every_kind_of_run_refuses(self):
        folder = self.history(self.site(USUAL))
        (folder / 'etc' / 'nfit.profiles.cfg').write_text(self.text(USUAL.replace('-batch', '--batch')))
        for run in (*MODELS, ('--decay-over-states', '--cycle', 'cycle'), ('--update-history', '--force'), ('--seasonal', '--force'), ('--apply-seasonality', 'sale'),
                    ('--remeasure-history', '2026-01')):
            with self.subTest(run=run):
                self.refused(folder, "'--batch' is not read. Write -batch.", *run)

    def test_the_engine_refuses_words_it_does_not_read(self):
        folder = self.site(USUAL)
        before = self.files(folder)
        for flags, words in ((('-online', '-batch'), '-online and -batch are both given'), (('--runq-abs-perc', '80,', '90'), "'90' belongs to no option")):
            with self.subTest(flags=flags):
                r = self.command(folder, './nfit', '--mgsys', SYSTEM, '--profile-label', 'probe', *flags)
                self.assertNotEqual(r.returncode, 0)
                self.assertIn(words, r.stderr)
                self.assertEqual(self.files(folder), before)

    # -- 2. one meaning ----------------------------------------------------------------------
    def plan(self, folder, *model, profile='B3-95W15', **more):
        before = set((folder / 'output').glob('*.csv')) if (folder / 'output').exists() else set()
        self.run_profile(folder, '--runq-perc-behavior=match', *model, **more)
        report, = set((folder / 'output').glob('*.csv')) - before
        with open(report) as fh:
            row, = csv.DictReader(fh)
        manifest = json.loads((folder / 'stage' / SYSTEM / '.nfit.engine.last_manifest').read_text())
        hours = {(t['metric'], t['time_filter'], int(t['no_weekends'])) for t in manifest.values() if isinstance(t, dict) and profile in t.get('profiles', {})}
        return row, hours

    def test_the_order_and_the_form_do_not_matter(self):
        batch = {(metric, 'batch', 0) for metric in ('PhysC', 'NormRunQ', 'AbsRunQ')}
        for model in MODELS:
            for store in ({}, {'NFIT_SAMPLE_STORE': '0'}):
                control, hours = self.plan(self.site(USUAL), *model, **store)
                self.assertEqual((control['Peak PhysC'], control['B3-95W15 EC'], control['Target EC'], hours), ('3.20', '2.40', '2.40', batch))
                for flags in (SAME if model == MODELS[1] and not store else SAME[:2]):
                    with self.subTest(model=model, store=store, flags=flags):
                        self.assertEqual(self.plan(self.site(flags), *model, **store), (control, batch))

    def test_weekdays_and_online_hours_first(self):
        for flags, usual, size, hours in (('-no-weekends -p 95 -w 15 ', '-p 95 -w 15 -no-weekends ', '2.80', ('PhysC', 'none', 1)),
                                          ('-online -no-weekends -p 95 -w 15 ', '-p 95 -w 15 -no-weekends -online ', '2.80', ('PhysC', 'online', 1)),
                                          ('-online -p 95 -w 15 ', '-p 95 -w 15 -online ', '3.20', ('PhysC', 'online', 0))):
            with self.subTest(flags=flags):
                control, _ = self.plan(self.site(usual + REST), *MODELS[1])
                row, found = self.plan(self.site(flags + REST), *MODELS[1])
                self.assertEqual(row, control)
                self.assertEqual(row['B3-95W15 EC'], size)
                self.assertIn(hours, found)

    def test_a_named_calendar(self):
        """The section of the supplied file that gives the standard batch hours, by its name."""
        control, _ = self.plan(self.site(USUAL), *MODELS[1])
        row, hours = self.plan(self.site('-p 95 -w 15 ' + REST, settings='calendar = batch\n'), *MODELS[1])
        self.assertEqual(row, control)
        self.assertIn(('PhysC', 'batch', 0), hours)
        folder = self.site('-batch -p 95 -w 15 ' + REST, settings='calendar = batch\n')
        r = self.command(folder, './nfit-profile', '--mgsys', SYSTEM)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('give its hours one way', r.stderr)

    # -- 3. the fingerprint ------------------------------------------------------------------
    def fingerprint(self, text):
        path = self.tmp / 'fingerprint.cfg'
        path.write_text(text)
        r = self.command(self.tmp, 'perl', '-e', PERL_FINGERPRINT, PROFILE, str(path))
        self.assertEqual(r.returncode, 0, r.stderr)
        block = forecast_block(None, None, None)
        if block is not None:
            self.assertEqual(block['profile_definitions_fingerprint'](str(path)), r.stdout.strip())
        return r.stdout.strip()

    def test_only_a_profile_with_hours_that_were_passed_over_changes_its_fingerprint(self):
        """The fingerprint of before: the name and the text of every profile."""
        def plain(text):
            flags = dict(re.findall(r'^\[([^\]:]+)\]\n(?:calendar.*\n)?nfit_flags = (.*(?:\n +\S.*)*)', text, re.M))
            parts = [f'{name}={re.sub(chr(92) + "s+", " ", value.strip())}' for name, value in flags.items()]
            peak = [p for p in parts if p.startswith('Peak_P-99W1=')][0]
            parts += [] if 'P-99W1' in flags else ['P-99W1=' + peak.split('=', 1)[1]]
            return 'flags-1:' + hashlib.md5('|'.join(sorted(parts, key=lambda p: p.split('=')[0]) + ['@dates=operating-day-1']).encode()).hexdigest()
        supplied = re.sub(r'\n[ \t]*[#;].*|\s*[#;].*', '', '\n' + SUPPLIED)
        self.assertEqual(self.fingerprint(SUPPLIED), plain(supplied))
        for flags in SAME:
            same = self.fingerprint(self.text(flags))
            before = plain(re.sub(r'\n[ \t]*[#;].*|\s*[#;].*', '', '\n' + self.text(flags)))
            with self.subTest(flags=flags):
                passed_over = flags.lstrip('"').startswith('-batch') or '\t-batch' in flags
                (self.assertNotEqual if passed_over else self.assertEqual)(same, before)

    # -- 4. history --------------------------------------------------------------------------
    def history(self, folder):
        self.run_profile(folder, '--update-history', '--force')
        self.run_profile(folder, '--seasonal')
        return folder

    @staticmethod
    def stored(folder):
        """What history holds, without when and from which definitions it was made; the series kept apart left out."""
        def tidy(value):
            if isinstance(value, dict):
                return {k: tidy(v) for k, v in value.items() if not re.search(r'updated|generated|timestamp|epoch|fingerprint|definition|TacticalValues|growthRationale', k, re.I)}
            if isinstance(value, list):
                return [tidy(v) for v in value]
            return round(value, 9) if isinstance(value, float) else value
        return {p.name: tidy(json.loads(p.read_text())) for p in sorted((folder / 'history' / SYSTEM).glob('nfit.hist.*.json'))}

    def before_the_correction(self, folder):
        """History as the earlier build made it: a copy of the program passes over the hours in the same places."""
        program = folder / 'nfit-profile'
        now = program.read_text()
        old, count = re.subn(r"\$profile->\{before\} = \{ %\$profile, flags => \$read \};\n.*?any-place\";\n", '$profile->{flags} = $read;\n', now, flags=re.S)
        self.assertEqual(count, 1)
        program.write_text(old)
        self.history(folder)
        program.write_text(now)
        return folder

    def test_history_made_from_other_hours(self):
        flags = '-batch -p 95 -w 15 ' + REST
        clean = self.stored(self.history(self.site(flags)))
        folder = self.before_the_correction(self.site(flags))
        self.assertNotEqual(self.stored(folder), clean)
        months = sorted((folder / 'history' / SYSTEM).glob('nfit.hist.*.json'))
        kept = {p: p.read_text() for p in months}
        words = r'measured B3-95W15 on another definition than now \(hours 00:00-24:00, now 18:00-06:00\)'
        for older in (False, True):
            for p, text in kept.items():
                data = json.loads(text)
                if older:                       # records from before the measurements were stated: the fingerprint only
                    for month in data.values():
                        for snapshot in (month.get('SeasonalEventSnapshots') or {}).values():
                            for name in ('profiles', 'lpar_profiles'):
                                (snapshot.get('definitions') or {}).pop(name, None)
                p.write_text(json.dumps(data))
            said = self.run_profile(folder, '--seasonal')
            with self.subTest(older=older):
                self.assertIn('Hours read wherever they stand in nfit_flags: B3-95W15.', said)
                self.assertNotIn('unchanged since last analysis', said)
                self.assertRegex(said, words)
                self.assertEqual(set(re.findall(r'measured (\S+) on another definition', said)), {'B3-95W15'})
        self.run_profile(folder, '--update-history', '--force')
        said = self.run_profile(folder, '--seasonal')
        self.assertNotRegex(said, words)
        self.assertEqual(self.stored(folder), clean)
        self.assertIn('unchanged since last analysis', self.run_profile(folder, '--seasonal'))

    def test_an_unaffected_history_is_left_alone(self):
        folder = self.before_the_correction(self.site(USUAL))
        months = {p.name: p.read_bytes() for p in (folder / 'history' / SYSTEM).glob('nfit.hist.*.json')}
        said = self.run_profile(folder, '--seasonal')
        self.assertIn('unchanged since last analysis', said)
        self.assertNotIn('Hours read wherever', said)
        self.assertEqual({p.name: p.read_bytes() for p in (folder / 'history' / SYSTEM).glob('nfit.hist.*.json')}, months)


if __name__ == '__main__':
    unittest.main(verbosity=2)
