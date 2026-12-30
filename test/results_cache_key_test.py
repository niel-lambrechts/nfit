#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/results_cache_key_test.py
# PURPOSE  : The engine's results cache (30 December 2026): a stored result is used
#            for the same request only. Two synthetic LPARs, 30 days: 'demo' needs
#            much more CPU in its second configuration state than in its first,
#            'trend' rises by 0.02 cores a day.
#              1. requests that differ in one setting, run after each other in both
#                 orders on one staged system, return what each returns on staged
#                 data of its own: the estimator, its shadow, operating-day bounds,
#                 the growth horizon and the settings that were in the key before;
#                 with every model, and with and without the sample store;
#              2. the same request again uses the stored result; messages (-v, -q)
#                 make no other request of it;
#              3. a result of an earlier cache format is not used, and stays;
#              4. nfit-profile: Cycle EC, Cycle VP and the shadow report follow the
#                 estimator of the run, whichever ran first. Peak PhysC is the same.
# USAGE    : python3 test/results_cache_key_test.py
# ==============================================================================
import csv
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

SYSTEM = 'SYNK001'
ENGINE = os.environ.get('NFIT_ENGINE', os.path.join(ROOT, 'nfit'))
PROFILE = os.environ.get('NFIT_PROFILE', os.path.join(ROOT, 'nfit-profile'))
DATES = ('-s', '2026-01-02', '-ed', '2026-01-29')
HYBRID, WINDOWED, STATES = ('--decay-over-states',), ('--enable-windowed-decay',), ()
# Each group: a model, and requests of it that differ from each other in one setting.
GROUPS = {
    'hybrid': (HYBRID, ((), ('--estimator', 'pooled'), ('--estimator-shadow',), ('--operating-day-bounds',), ('--decay-half-life-days', '7'),
                        ('--analysis-reference-date', '2026-01-28'), ('--round', '0.5'), ('--include-states', '1'), ('--local-timezone', 'Africa/Johannesburg'))),
    'windowed': (WINDOWED, ((), ('--estimator', 'pooled'), ('--estimator-shadow',), ('--operating-day-bounds',), ('--process-window-size', '2'))),
    'states': (STATES, ((), ('--estimator-shadow',), ('--operating-day-bounds',), ('--enable-clipping-detection',))),
    'growth': (HYBRID + ('--enable-growth-prediction', '--vm', 'trend'), ((), ('--growth-projection-days', '90'), ('--growth-projection-days', '60'),
                                                           ('--max-growth-inflation-percent', '5'))),
}


@unittest.skipUnless(perl_ready(), 'perl with JSON and List::MoreUtils needed')
class ResultsCacheKeyTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix='results-key-'))
        cls.base = cls.tmp / 'base'
        (cls.base / 'input').mkdir(parents=True)
        (cls.base / 'etc').mkdir()
        shutil.copy2(ENGINE, cls.base / 'nfit')
        shutil.copy2(PROFILE, cls.base / 'nfit-profile')
        shutil.copy2(os.path.join(ROOT, 'nfit-stage-nmon'), cls.base)
        shutil.copy2(os.path.join(ROOT, 'etc', 'nfit.profiles.cfg'), cls.base / 'etc')
        (cls.base / 'etc' / 'nfit.vms.cfg').write_text('[GLOBAL]\ntimezone = UTC\n[demo]\ntier = G3\n')
        cls.env = dict({k: v for k, v in os.environ.items() if not k.startswith('NFIT_')}, TZ='UTC', LC_ALL='C')
        cls.capture('demo')
        cls.capture('trend')
        subprocess.run(['./nfit-stage-nmon', '--srcdir', 'input'], cwd=cls.base, env=cls.env, check=True, capture_output=True)

    @classmethod
    def capture(cls, vm):
        with open(cls.base / 'input' / f'{vm}.nmon', 'w') as fh:
            fh.write(f'AAA,host,{vm}\nAAA,SerialNumber,{SYSTEM}\nBBBL,04,VP,8\nBBBL,06,SMT,8\nBBBL,07,Capped,0\nBBBL,18,Pool,8\n')
            for i in range(30 * 144):
                t = datetime(2026, 1, 1) + timedelta(minutes=10 * i)
                night = t.hour >= 18 or t.hour < 6
                if vm == 'trend':
                    use, ec = 5 + 0.02 * t.day, 6
                else:
                    use, ec = (1 + 0.02 * t.day, 2) if t.day <= 24 else (4 + 0.02 * t.day, 3)
                use = 6.5 if i == 700 else use + (0.5 if night else 0)
                fh.write(f'ZZZZ,T{i + 1:05d},{t:%H:%M:%S,%d-%b-%Y}\nLPAR,T{i + 1:05d},{use:.2f},0,0,0,{ec}\nPROC,T{i + 1:05d},{1 + t.hour % 3}\n')

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def site(self):
        folder = Path(tempfile.mkdtemp(prefix='site-', dir=self.tmp)) / 'nfit'
        shutil.copytree(self.base, folder)
        return folder

    def engine(self, folder, *flags, store=True, program='./nfit'):
        env = self.env if store else dict(self.env, NFIT_SAMPLE_STORE='0')
        lpar = () if '--vm' in flags else ('--vm', 'demo')
        r = subprocess.run([program, '--mgsys', SYSTEM, *lpar, '--profile-label', 'probe', '-p', '95', '-k', '-batch', *DATES, *flags],
                           cwd=folder, env=env, capture_output=True, text=True, timeout=300)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        return [json.loads(line) for line in r.stdout.splitlines() if line.startswith('{')]

    @staticmethod
    def results(folder):
        return folder / 'stage' / SYSTEM / '.nfit.cache.results'

    def entries(self, folder):
        return json.loads(self.results(folder).read_text())

    def test_each_request_has_its_own_result(self):
        """The batch hours cross midnight, so that operating-day bounds take other readings than recorded dates."""
        for store in (True, False):
            for name, (model, requests) in GROUPS.items():
                control = {r: self.engine(self.site(), *model, *r, store=store) for r in requests}
                self.assertEqual(len({json.dumps(c, sort_keys=True) for c in control.values()}), len(requests), f'{name}: the requests must differ in their results')
                for order in (requests, requests[::-1]):
                    folder = self.site()
                    for request in order:
                        with self.subTest(group=name, request=request, first=order[0], store=store):
                            self.assertEqual(self.engine(folder, *model, *request, store=store), control[request])
                    self.assertEqual(len(self.entries(folder)), len(requests))

    def test_the_peak_is_the_same_for_every_estimator(self):
        folder = self.site()
        for request in ((), ('--estimator', 'pooled'), ('--estimator-shadow',), ()):
            peaks = [r['metadata'].get('peakPhyscFromLatestState') for r in self.engine(folder, *HYBRID, *request)]
            self.assertEqual([float(p) for p in peaks if p is not None], [6.5], request)

    def test_the_same_request_uses_the_stored_result(self):
        folder = self.site()
        request = (*HYBRID, '--estimator', 'pooled')
        first = self.engine(folder, *request)
        path = self.results(folder)
        marked = path.read_text().replace('"vmName" : "demo"', '"vmName" : "stored"')
        self.assertNotEqual(marked, path.read_text())
        path.write_text(marked)
        for messages in ((), ('-q',), ('-v',)):
            again = self.engine(folder, *request, *messages)
            self.assertEqual([r['vmName'] for r in again], ['stored'] * len(first), messages)
        self.assertEqual(path.read_text(), marked)
        self.assertEqual({r['vmName'] for r in self.engine(folder, *HYBRID)}, {'demo'})

    def test_a_result_of_an_earlier_format_is_not_used(self):
        folder = self.site()
        text = (folder / 'nfit').read_text()
        version = int(re.search(r'^my \$L2_CACHE_FORMAT_VERSION = (\d+);', text, re.M).group(1))
        self.assertGreaterEqual(version, 12)
        (folder / 'nfit-before').write_text(text.replace(f'$L2_CACHE_FORMAT_VERSION = {version};', f'$L2_CACHE_FORMAT_VERSION = {version - 1};'))
        os.chmod(folder / 'nfit-before', 0o755)
        control = self.engine(folder, *HYBRID, program='./nfit-before')
        path = self.results(folder)
        path.write_text(path.read_text().replace('"vmName" : "demo"', '"vmName" : "stored"'))
        before = self.entries(folder)
        samples = {p.name: p.read_bytes() for p in path.parent.glob('.nfit.cache.[ds]*')}
        self.assertEqual(self.engine(folder, *HYBRID), control)
        after = self.entries(folder)
        self.assertEqual({k: after[k] for k in before}, before)
        self.assertEqual(len(after), len(before) + 1)
        self.assertEqual({p.name: p.read_bytes() for p in path.parent.glob('.nfit.cache.[ds]*')}, samples)

    def plan(self, folder, *flags):
        output = folder / 'output'
        before = set(output.glob('*.csv'))
        r = subprocess.run(['./nfit-profile', '--mgsys', SYSTEM, *HYBRID, '--runq-perc-behavior=match', *flags],
                           cwd=folder, env=self.env, capture_output=True, text=True, timeout=300)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        report, = set(output.glob('*.csv')) - before
        with open(report) as fh:
            row, = (r for r in csv.DictReader(fh) if 'demo' in r.values())
        return {**{k: row[k] for k in ('Peak PhysC', 'Cycle EC', 'Cycle VP')}, 'shadow': 'Base Estimator (shadow' in report.with_suffix('.log').read_text()}

    def test_the_recommendation_follows_the_estimator_of_the_run(self):
        runs = ((), ('--estimator', 'pooled'), ('--estimator-shadow',))
        control = {r: self.plan(self.site(), *r) for r in runs}
        self.assertEqual({float(c['Peak PhysC']) for c in control.values()}, {6.5})
        self.assertNotEqual(control[runs[0]]['Cycle EC'], control[runs[1]]['Cycle EC'])
        self.assertEqual([control[r]['shadow'] for r in runs], [False, False, True])
        for order in (runs, runs[::-1]):
            folder = self.site()
            for run in order:
                with self.subTest(run=run, first=order[0]):
                    self.assertEqual(self.plan(folder, *run), control[run])


if __name__ == '__main__':
    unittest.main(verbosity=2)
