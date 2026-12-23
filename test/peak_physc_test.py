#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/peak_physc_test.py
# PURPOSE  : The Peak PhysC invariant (23 December 2026). Peak PhysC is the
#            highest eligible, unsmoothed PhysC reading of the LPAR over the
#            analysis period, across all configuration states and hours; never
#            a smoothed value, a profile percentile, the Credible Peak or the
#            peak used for sizing; a measured zero is not a missing value.
#            Synthetic one-minute January captures (RunQ 1 unless stated, SMT 8,
#            12 VPs), each model of the three:
#            - the sizing guide's ledger01: Peak PhysC 7.20 beside Credible Peak
#              0.82 (hybrid, state-based) or 1.41 (windowed);
#            - an early spike: 0.80, one 9.60 reading at 01:58 on 6 January
#              (outside the online hours), EC 4.00 for ten days then 5.00:
#              Peak PhysC 9.60 at that minute, Credible Peak 0.80;
#            - every PhysC and RunQ reading zero: Peak PhysC 0.00, not empty;
#            - an impossible reading (50 cores on 12 VPs, excluded at read):
#              Peak PhysC stays 9.60;
#            - the engine's raw peak removed from its output (a wrapper around
#              the engine): Peak PhysC empty and the rationale states the gap,
#              no smoothed value in its place;
#            - a second run served from the engine results cache: the same;
#            the CSV and the rationale (5.2) agree in every case.
# USAGE    : python3 test/peak_physc_test.py
# ==============================================================================
import csv
import glob
import os
import re
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..'))
PROGRAMS = ('nfit', 'nfit-profile', 'nfit-stage-nmon', 'etc/nfit.profiles.cfg')
MODELS = {'hybrid': ['--decay-over-states'], 'state': [], 'windowed': ['--enable-windowed-decay']}

# One-minute January capture of one LPAR: Perl expressions for PhysC, RunQ and EC at minute $_ ($when: "HH:MM:SS,DD-Mon-YYYY").
GENERATOR = r'''
  print "AAA,host,%(host)s\nAAA,SerialNumber,%(serial)s\n";
  print "BBBL,04,VP,12\nBBBL,06,SMT,8\nBBBL,07,Capped,0\nBBBL,18,Pool,16\n";
  for (0 .. 31*1440-1) {
    my $t = sprintf "T%%05d", $_+1;
    my $when = strftime "%%H:%%M:%%S,%%d-%%b-%%Y", gmtime(1767225600+60*$_);
    my $cpu = %(cpu)s;
    my $rq = %(rq)s;
    my $ent = %(ent)s;
    print "ZZZZ,$t,$when\nLPAR,$t,$cpu,0,0,0,$ent\nPROC,$t,$rq\n";
  }'''

CAPTURES = {
    'LAB201': dict(host='ledger01', cpu=r'($when =~ /^10:[01]\d:00,(06|20)-/ ? 7.2 : 0.8)', rq='($cpu > 1 ? 9 : 1)', ent='4'),
    'LAB202': dict(host='spike02', cpu=r'($when eq "01:58:00,06-Jan-2026" ? 9.6 : 0.8)', rq='1', ent='($_ < 10*1440 ? 4 : 5)'),
    'LAB203': dict(host='zero03', cpu='0', rq='0', ent='4'),
    'LAB204': dict(host='fault04', cpu=r'($when eq "01:58:00,06-Jan-2026" ? 9.6 : $when eq "03:00:00,12-Jan-2026" ? 50 : 0.8)', rq='1',
                   ent='($_ < 10*1440 ? 4 : 5)'),
}

# The engine with its raw peak removed from the output: what the profiler does when the evidence is missing.
WRAPPER = r'''#!/usr/bin/env python3
import json, os, subprocess, sys
here = os.path.dirname(os.path.abspath(__file__))
r = subprocess.run(['perl', os.path.join(here, 'nfit.real')] + sys.argv[1:], capture_output=True, text=True)
out = r.stdout
if '--manifest' in sys.argv:
    lines = []
    for line in out.splitlines():
        try:
            doc = json.loads(line)
        except ValueError:
            lines.append(line)
            continue
        if isinstance(doc, dict) and isinstance(doc.get('metadata'), dict):
            doc['metadata'].pop('peakPhyscFromLatestState', None)
            doc['metadata'].pop('peakTimestampFromLatestState', None)
        lines.append(json.dumps(doc))
    out = '\n'.join(lines) + '\n'
sys.stdout.write(out)
sys.stderr.write(r.stderr)
sys.exit(r.returncode)
'''


def perl_ready():
    if not shutil.which('perl'):
        return False
    return subprocess.run(['perl', '-MJSON', '-MList::MoreUtils', '-e', '1'], capture_output=True).returncode == 0


@unittest.skipUnless(perl_ready(), 'perl with JSON and List::MoreUtils needed')
class PeakPhysCTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix='peak-physc-')
        cls.env = dict(os.environ, TZ='UTC', LC_ALL='C', NFIT_STAGE_TIMINGS='1')   # the engine states a results-cache hit
        cls.env.pop('NFIT_RATIONALE_TITLES', None)          # the published titles, as a planner reads them
        cls.root = os.path.join(cls.tmp, 'root')
        for item in PROGRAMS:
            dest = os.path.join(cls.root, item)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            shutil.copy2(os.path.join(ROOT, item), dest)
        with open(os.path.join(cls.root, 'etc', 'nfit.vms.cfg'), 'w') as fh:
            fh.write('[GLOBAL]\ntimezone = UTC\n' + ''.join(f'[{c["host"]}]\ntier = O3\n' for c in CAPTURES.values()))
        os.makedirs(os.path.join(cls.root, 'input'))
        for serial, capture in CAPTURES.items():
            with open(os.path.join(cls.root, 'input', serial + '.nmon'), 'w') as fh:
                subprocess.run(['perl', '-MPOSIX=strftime', '-e', GENERATOR % dict(capture, serial=serial)], stdout=fh, check=True,
                               env=cls.env)
        cls.run_tool(cls.root, ['./nfit-stage-nmon', '--srcdir', 'input'])
        # A second tree whose engine loses the raw peak on its way to the profiler.
        cls.gap = os.path.join(cls.tmp, 'gap')
        shutil.copytree(cls.root, cls.gap, symlinks=True)
        os.rename(os.path.join(cls.gap, 'nfit'), os.path.join(cls.gap, 'nfit.real'))
        with open(os.path.join(cls.gap, 'nfit'), 'w') as fh:
            fh.write(WRAPPER)
        os.chmod(os.path.join(cls.gap, 'nfit'), 0o755)
        cls.results = {}

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    @classmethod
    def run_tool(cls, root, args):
        r = subprocess.run(args, cwd=root, env=cls.env, capture_output=True, text=True, timeout=600)
        if r.returncode != 0:
            raise AssertionError(' '.join(args) + '\n' + r.stdout + r.stderr)
        return r

    @classmethod
    def analyse(cls, serial, model, root=None, name=None):
        """One analysis: (CSV row, rationale, stderr), its reports moved apart."""
        root = root or cls.root
        key = (root, serial, model, name)
        if key in cls.results:
            return cls.results[key]
        r = cls.run_tool(root, ['./nfit-profile', '--runq-perc-behavior=match', '--enddate-clamp', 'last-complete-month-end',
                                *MODELS[model], '--nmondir', os.path.join('stage', serial)])
        out = os.path.join(root, 'out', '-'.join(x for x in (serial, model, name) if x))
        os.makedirs(out)
        for item in os.listdir(os.path.join(root, 'output')):
            shutil.move(os.path.join(root, 'output', item), os.path.join(out, item))
        csv_path, = [p for p in glob.glob(os.path.join(out, '*.csv')) if re.search(r'\.\d{8}(-\d+)?\.csv$', p)]
        with open(csv_path, newline='') as fh:
            row = next(r for r in csv.DictReader(fh) if r['VM'] == CAPTURES[serial]['host'])
        log, = [p for p in glob.glob(os.path.join(out, '*.log')) if re.search(r'\.\d{8}(-\d+)?\.log$', p)]
        with open(log, encoding='utf-8') as fh:
            text = fh.read()
        cls.results[key] = (row, text, r.stderr)
        return cls.results[key]

    @staticmethod
    def stated(text):
        """The Peak PhysC line of the rationale's LPAR context (5.2)."""
        found = re.findall(r'^\s*Peak PhysC\s*: (.*)$', text, re.M)
        return found[0].strip() if found else None

    def check(self, serial, peak, credible, at=None):
        for model in MODELS:
            row, text, _ = self.analyse(serial, model)
            self.assertEqual(row['Peak PhysC'], peak, model)
            if credible is not None:
                self.assertEqual(row['Credible Peak'], credible[model] if isinstance(credible, dict) else credible, model)
            expected = '%s cores, the highest reading' % peak + (' (at %s)' % at if at else '')
            self.assertEqual(self.stated(text) if at else (self.stated(text) or '').split(' (at ')[0], expected, model)

    def test_the_sizing_guide_example(self):
        self.check('LAB201', '7.20', {'hybrid': '0.82', 'state': '0.82', 'windowed': '1.41'})

    def test_an_early_spike_outside_the_planning_hours(self):
        self.check('LAB202', '9.60', '0.80', at='2026-01-06T01:58:00')

    def test_a_measured_zero_is_a_peak(self):
        self.check('LAB203', '0.00', None)

    def test_an_impossible_reading_is_no_peak(self):
        self.check('LAB204', '9.60', None, at='2026-01-06T01:58:00')

    def test_missing_raw_evidence_is_a_gap_not_a_substitute(self):
        for model in MODELS:
            row, text, _ = self.analyse('LAB201', model, root=self.gap)
            self.assertEqual(row['Peak PhysC'], '', model)                              # not 6.95, the smoothed peak
            self.assertEqual(self.stated(text), 'not reported: the engine found no eligible reading', model)
            self.assertEqual(row['Credible Peak'], {'hybrid': '0.82', 'state': '0.82', 'windowed': '1.41'}[model], model)

    def test_a_result_served_from_the_cache_keeps_it(self):
        first, _, _ = self.analyse('LAB202', 'hybrid')
        again, text, err = self.analyse('LAB202', 'hybrid', name='again')
        self.assertIn('engine results cache hit', err, 'served from the cache')
        self.assertEqual(again['Peak PhysC'], first['Peak PhysC'])
        self.assertEqual(self.stated(text), '9.60 cores, the highest reading (at 2026-01-06T01:58:00)')


if __name__ == '__main__':
    unittest.main()
