#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/net_adjustment_test.py
# PURPOSE  : Net Adjustment in Base Demand (5.3.1; 25 December 2026) is the
#            change from the Initial Base PhysC the report shows (before
#            growth) to the Final Recommendation. Synthetic one-minute January
#            captures, O3 planning profile, hybrid model:
#            - growth only: 4.00 cores rising 0.02 a day (EC 5, 12 VPs):
#              4.5800 -> 5.1800, +0.6000 (+13.1%), the growth applied;
#            - run-queue uplift only: capped at EC 2 on 4 VPs, 2.00 cores,
#              RunQ 40: 2.0000 -> 2.8000, +0.8000 (+40.0%), no growth;
#            - both: the same LPAR rising 0.02 a day to the cap: +1.1000
#              (+55.0%), of which 0.3000 growth;
#            - unchanged: 1.00 core rising 0.005 a day (below the growth
#              threshold): +0.0000.
# USAGE    : python3 test/net_adjustment_test.py
# ==============================================================================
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

# One-minute January capture; $d is the day (0 = 1 January); PhysC is held at or below a capped LPAR's entitlement.
GENERATOR = r'''
  my ($host, $serial, $expr, $runq, $ent, $vps, $capped) = @ARGV;
  print "AAA,host,$host\nAAA,SerialNumber,$serial\nBBBL,04,VP,$vps\nBBBL,06,SMT,8\nBBBL,07,Capped,$capped\nBBBL,18,Pool,16\n";
  for (0 .. 31*1440-1) {
    my $d = int($_ / 1440);
    my $cpu = eval $expr;
    $cpu = $ent if ($capped && $cpu > $ent);
    my $t = sprintf "T%05d", $_+1;
    my $when = strftime "%H:%M:%S,%d-%b-%Y", gmtime(1767225600+60*$_);
    print "ZZZZ,$t,$when\nLPAR,$t,$cpu,0,0,0,$ent\nPROC,$t,$runq\n";
  }'''

CAPTURES = {
    'LAB601': ('grow01', '(4 + 0.02 * $d)', 1, 5, 12, 0),
    'LAB602': ('press02', '2.0', 40, 2, 4, 1),
    'LAB603': ('both03', '(1.6 + 0.02 * $d)', 40, 2, 4, 1),
    'LAB604': ('small04', '(1 + 0.005 * $d)', 1, 5, 12, 0),
}


def perl_ready():
    if not shutil.which('perl'):
        return False
    return subprocess.run(['perl', '-MJSON', '-MList::MoreUtils', '-e', '1'], capture_output=True).returncode == 0


@unittest.skipUnless(perl_ready(), 'perl with JSON and List::MoreUtils needed')
class NetAdjustmentTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix='net-adjustment-')
        cls.env = dict(os.environ, TZ='UTC', LC_ALL='C')
        cls.env.pop('NFIT_RATIONALE_TITLES', None)          # the published titles, as a planner reads them
        for item in PROGRAMS:
            dest = os.path.join(cls.tmp, item)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            shutil.copy2(os.path.join(ROOT, item), dest)
        with open(os.path.join(cls.tmp, 'etc', 'nfit.vms.cfg'), 'w') as fh:
            fh.write('[GLOBAL]\ntimezone = UTC\n' + ''.join(f'[{c[0]}]\ntier = O3\n' for c in CAPTURES.values()))
        os.makedirs(os.path.join(cls.tmp, 'input'))
        for serial, (host, expr, runq, ent, vps, capped) in CAPTURES.items():
            with open(os.path.join(cls.tmp, 'input', host + '.nmon'), 'w') as fh:
                subprocess.run(['perl', '-MPOSIX=strftime', '-e', GENERATOR, host, serial, expr, str(runq), str(ent), str(vps), str(capped)],
                               stdout=fh, check=True, env=cls.env)
        cls.run_tool(['./nfit-stage-nmon', '--srcdir', 'input'])
        cls.blocks = {}
        for serial in CAPTURES:
            cls.run_tool(['./nfit-profile', '--runq-perc-behavior=match', '--enddate-clamp', 'last-complete-month-end',
                          '--decay-over-states', '--nmondir', os.path.join('stage', serial)])
            log, = [p for p in glob.glob(os.path.join(cls.tmp, 'output', f'nfit-profile.{serial}.*.log'))
                    if re.search(r'\.\d{8}(-\d+)?\.log$', p)]
            with open(log, encoding='utf-8') as fh:
                text = fh.read()
            # The planning profile's derivation: from its Base Demand to the end of its Workload Growth line.
            start = text.index('5.3.1 Base Demand')
            cls.blocks[serial] = ' '.join(text[start:start + 6000].split())

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    @classmethod
    def run_tool(cls, args):
        r = subprocess.run(args, cwd=cls.tmp, env=cls.env, capture_output=True, text=True, timeout=600)
        if r.returncode != 0:
            raise AssertionError(' '.join(args) + '\n' + r.stdout + r.stderr)
        return r

    def check(self, serial, base, final, net, growth):
        block = self.blocks[serial]
        self.assertIn(f'Initial Base PhysC for Profile : {base} cores', block, serial)
        self.assertIn(f'Final Recommendation : {final} cores', block, serial)
        self.assertIn(f'Net Adjustment : {net}', block, serial)
        self.assertIn(f'Growth Adjustment Applied : {growth} cores', block, serial)

    def test_growth_only(self):
        self.check('LAB601', '4.5800', '5.180', '+0.6000 cores (Change: +13.1%)', '+0.6000')

    def test_run_queue_uplift_only(self):
        self.check('LAB602', '2.0000', '2.800', '+0.8000 cores (Change: +40.0%)', '+0.0000')

    def test_growth_and_uplift(self):
        self.check('LAB603', '2.0000', '3.100', '+1.1000 cores (Change: +55.0%)', '+0.3000')

    def test_unchanged(self):
        self.check('LAB604', '1.1450', '1.145', '+0.0000 cores (Change: +0.0%)', '+0.0000')


if __name__ == '__main__':
    unittest.main()
