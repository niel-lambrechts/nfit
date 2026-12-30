#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/engine_requests_test.py
# PURPOSE  : Requests that nfit and nfit-profile refuse (30 December 2026):
#              1. for every model: --estimator pooled without a decay model, an
#                 unknown estimator, a half-life below one day, a reference, start
#                 or end date that is no calendar date and, for nfit, operating-day
#                 bounds without both dates. The status is not zero and no file is
#                 added, removed or changed: staged data, results cache, history,
#                 reports and planning cycle;
#              2. the valid forms beside them are accepted;
#              3. nfit --nmondir with the staging directory of one managed system
#                 and --mgsys with the name of another. The staging root, the
#                 directory of the named system, also with a final slash or by a
#                 link, and the directory alone are accepted;
#              4. the help of nfit names every option it reads and no other.
# USAGE    : python3 test/engine_requests_test.py
# ==============================================================================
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

SYSTEM = 'SYNR001'
ENGINE = os.environ.get('NFIT_ENGINE', os.path.join(ROOT, 'nfit'))
PROFILE = os.environ.get('NFIT_PROFILE', os.path.join(ROOT, 'nfit-profile'))
HYBRID, WINDOWED = ('--decay-over-states',), ('--enable-windowed-decay',)
# A request, the model options it is refused with, and words of the message.
REFUSED = [
    (('--estimator', 'pooled'), ((),), '--estimator pooled needs'),
    (('--estimator', 'bogus'), ((), HYBRID, WINDOWED), '--estimator is legacy or pooled'),
    (('--decay-half-life-days', '0'), ((), HYBRID, WINDOWED), '--decay-half-life-days must be at least 1'),
    (('--decay-half-life-days', '-7'), (HYBRID,), '--decay-half-life-days must be at least 1'),
    (('--analysis-reference-date', '15/01/2026'), ((), HYBRID, WINDOWED), "'15/01/2026'. Use a calendar date"),
    (('--analysis-reference-date', '2026-02-30'), (HYBRID,), "'2026-02-30'. Use a calendar date"),
    (('--startdate', '2026-02-30'), (HYBRID,), "'2026-02-30'. Use a calendar date"),
    (('--enddate', '2026-01-32'), ((),), "'2026-01-32'. Use a calendar date"),
]
ENGINE_ONLY = [
    (('--operating-day-bounds',), ((), HYBRID, WINDOWED), '--operating-day-bounds needs'),
    (('--operating-day-bounds', '--startdate', '2026-01-02'), (HYBRID,), '--operating-day-bounds needs'),
    (('--operating-day-bounds', '--enddate', '2026-01-20'), (HYBRID,), '--operating-day-bounds needs'),
]
ACCEPTED = [(), ('--estimator-shadow',), (*HYBRID, '--estimator', 'pooled'), (*WINDOWED, '--estimator', 'pooled'), (*HYBRID, '--estimator', 'legacy'),
            (*HYBRID, '--decay-half-life-days', '1'), (*HYBRID, '--analysis-reference-date', '2026-01-20'), ('--startdate', '2026-01-02', '--enddate', '2026-01-20')]


@unittest.skipUnless(perl_ready(), 'perl with JSON and List::MoreUtils needed')
class EngineRequestsTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.dir = Path(tempfile.mkdtemp(prefix='engine-requests-'))
        for name in ('input', 'etc'):
            (cls.dir / name).mkdir()
        shutil.copy2(ENGINE, cls.dir / 'nfit')
        shutil.copy2(PROFILE, cls.dir / 'nfit-profile')
        shutil.copy2(os.path.join(ROOT, 'nfit-stage-nmon'), cls.dir)
        shutil.copy2(os.path.join(ROOT, 'etc', 'nfit.profiles.cfg'), cls.dir / 'etc')
        (cls.dir / 'etc' / 'nfit.vms.cfg').write_text('[GLOBAL]\ntimezone = UTC\n')
        (cls.dir / 'etc' / 'nfit.seasonality.cfg').write_text('[Global]\nmin_history_days = 15\n')
        cls.env = dict({k: v for k, v in os.environ.items() if not k.startswith('NFIT_')}, TZ='UTC', LC_ALL='C')
        with open(cls.dir / 'input' / 'demo.nmon', 'w') as fh:
            fh.write(f'AAA,host,demo\nAAA,SerialNumber,{SYSTEM}\nBBBL,04,VP,4\nBBBL,06,SMT,8\nBBBL,07,Capped,0\nBBBL,18,Pool,8\n')
            for i in range(20 * 48):
                t = datetime(2026, 1, 1) + timedelta(minutes=30 * i)
                fh.write(f'ZZZZ,T{i + 1:05d},{t:%H:%M:%S,%d-%b-%Y}\nLPAR,T{i + 1:05d},{1 + (t.hour * 7 + t.day) % 11 / 10:.2f},0,0,0,2\nPROC,T{i + 1:05d},2\n')
        for command in (('./nfit-stage-nmon', '--srcdir', 'input'), ('./nfit-profile', '--mgsys', SYSTEM, *HYBRID),
                        ('./nfit-profile', '--mgsys', SYSTEM, '--update-history', '--force')):
            r = cls.command(*command)
            if r.returncode != 0:
                raise AssertionError(r.stderr[-3000:])

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    @classmethod
    def command(cls, *args):
        return subprocess.run(args, cwd=cls.dir, env=cls.env, capture_output=True, text=True, timeout=300)

    def engine(self, *flags, system=('--mgsys', SYSTEM)):
        return self.command('./nfit', *system, '--profile-label', 'probe', *flags)

    def files(self):
        return {str(p.relative_to(self.dir)): (hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else 'directory') for p in self.dir.rglob('*')}

    def refused(self, run, words):
        before = self.files()
        r = run()
        self.assertNotEqual(r.returncode, 0, r.stdout[-500:])
        self.assertIn(words, r.stderr)
        self.assertEqual(r.stdout, '')
        self.assertEqual(self.files(), before)

    def test_the_engine_refuses(self):
        self.assertTrue((self.dir / 'stage' / SYSTEM / '.nfit.cache.results').is_file())
        for request, models, words in REFUSED + ENGINE_ONLY:
            for model in models:
                with self.subTest(request=request, model=model):
                    self.refused(lambda: self.engine(*model, *request), words)

    def test_nfit_profile_refuses(self):
        self.assertTrue((self.dir / 'history' / SYSTEM / 'nfit.hist.2026-01.json').is_file())
        for request, models, words in REFUSED:
            for model in models:
                for run in ((), ('--cycle', 'cycle')):
                    with self.subTest(request=request, model=model, run=run):
                        self.refused(lambda: self.command('./nfit-profile', '--mgsys', SYSTEM, *model, *run, *request), words)
            with self.subTest(request=request, run='--update-history'):
                self.refused(lambda: self.command('./nfit-profile', '--mgsys', SYSTEM, '--update-history', '--force', *request), words)

    def test_the_valid_requests_are_accepted(self):
        for request in ACCEPTED + [('--operating-day-bounds', '--startdate', '2026-01-02', '--enddate', '2026-01-20')]:
            with self.subTest(request=request):
                r = self.engine(*request)
                self.assertEqual(r.returncode, 0, r.stderr[-1500:])
                self.assertTrue(r.stdout.startswith('{'))
        for request in ACCEPTED:
            with self.subTest(program='nfit-profile', request=request):
                r = self.command('./nfit-profile', '--mgsys', SYSTEM, *request)
                self.assertEqual(r.returncode, 0, r.stderr[-1500:])

    def test_another_managed_system_than_the_one_named(self):
        stage = self.dir / 'stage'
        for directory, words in ((f'stage/{SYSTEM}', f'staging directory of {SYSTEM}'), (f'stage/{SYSTEM}/', f'staging directory of {SYSTEM}'),
                                 (str(stage / SYSTEM), f'staging directory of {SYSTEM}'), ('stage', 'does not hold it')):
            with self.subTest(directory=directory):
                self.refused(lambda: self.engine('--decay-over-states', system=('--nmondir', directory, '--mgsys', 'OTHER01')), words)
        self.refused(lambda: self.engine(system=('--nmondir', f'stage/{SYSTEM}', '--mgsys', f'{SYSTEM},OTHER01')), f'staging directory of {SYSTEM}')
        self.refused(lambda: self.engine(system=('--mgsys', 'OTHER01')), 'Could not find a valid cache directory')

    def test_the_named_managed_system(self):
        link = self.dir / 'current'
        link.symlink_to(Path('stage') / SYSTEM)
        control = json.loads(self.engine().stdout)
        for system in (('--nmondir', 'stage', '--mgsys', SYSTEM), ('--nmondir', f'stage/{SYSTEM}', '--mgsys', SYSTEM), ('--nmondir', f'stage/{SYSTEM}/', '--mgsys', SYSTEM),
                       ('--nmondir', 'current', '--mgsys', SYSTEM), ('--nmondir', f'stage/{SYSTEM}'), ('--nmondir', 'current')):
            with self.subTest(system=system):
                r = self.engine(system=system)
                self.assertEqual(r.returncode, 0, r.stderr[-1500:])
                self.assertEqual(json.loads(r.stdout), control)

    def test_the_help_and_the_parser_agree(self):
        source = (self.dir / 'nfit').read_text()
        block = re.search(r'^GetOptions\((.*?)^\) or die', source, re.M | re.S).group(1)
        read = [spec.split('|') for spec in re.findall(r"^\s*'([a-z][\w|-]*)[=:!]?[a-z]*'\s*=>", block, re.M)]
        self.assertGreater(len(read), 45)
        r = self.command('./nfit', '--help')
        self.assertEqual(r.returncode, 0)
        said = set(re.findall(r'(?<![\w(-])--?([a-z][a-z-]*[a-z]|[a-z](?![\w-]))', r.stderr))
        self.assertEqual([names for names in read if not said & set(names)], [], 'read, not in the help')
        self.assertEqual(sorted(said - {name for names in read for name in names}), [], 'in the help, not read')
        self.assertIn('--profile-label <name>', r.stderr)
        self.assertNotEqual(self.command('./nfit').returncode, 0)


if __name__ == '__main__':
    unittest.main(verbosity=2)
