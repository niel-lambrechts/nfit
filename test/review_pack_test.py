#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/review_pack_test.py
# PURPOSE  : dev/review-pack on a small synthetic work tree (frame SYSRP1,
#            LPARs apprp1, apprp2, viosrp1), with a redaction secret of its own:
#            - the plan, an ordinary LPAR with an EC and VP change, a VIOS, the
#              reference and the cycle report are cut at their published titles
#              and name no frame and no LPAR, only pseudonyms;
#            - nothing is cut from a tree whose frame is not staged, or for an
#              LPAR outside its configuration states (the filter would not know
#              the name, and the audit uses the same vocabulary);
#            - a named Shared Processor Pool stops the tool unless allowed;
#            - a rationale under its working titles stops the tool.
# USAGE    : python3 test/review_pack_test.py
# ==============================================================================
import csv
import hashlib
import hmac
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
TOOL = os.path.join(REPO, 'dev', 'review-pack')
NAMES = ('SYSRP1', 'apprp1', 'apprp2', 'viosrp1')
BANNER = '#' * 70
RULE = '=' * 70


def detail(name):
    return [BANNER, '# 5. LPAR Detail: %s' % name, BANNER, '', '5.1 LPAR Summary (planning profile P-99W1)',
            '  Status : %s on SYSRP1' % name, '']


def rationale(pool_name=None, working=False):
    if working:
        return '\n'.join([RULE, 'nFit Profile Rationale Log', RULE, '', '# Rationale for VM: apprp1', 'Key Terminology Reference (Sections C, E, F)']) + '\n'
    pool = '  Shared Processor Pool 20' + (' (%s)' % pool_name if pool_name else '')
    lines = [RULE, 'Processor & Shared Processor Pool Allocation Plan', RULE, 'Managed System : SYSRP1', '',
             '=' * 100, '1. Managed System Plan', '=' * 100, '', RULE, '1.1 Plan Summary', RULE, '  LPARs : apprp1, apprp2, viosrp1', '',
             '=' * 100, '2. Shared Processor Pool Plan', '=' * 100, '', RULE, '2.1 Shared Processor Pool Allocation Summary', RULE, pool, '']
    for name in ('apprp1', 'apprp2', 'viosrp1'):
        lines += detail(name)
    lines += ['6. Terminology & Abbreviations Reference', '-' * 70, '  PhysC   Physical CPU consumed', '']
    return '\n'.join(lines) + '\n'


class ReviewPackTests(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='review-pack-test-')
        self.secret = os.path.join(self.tmp, 'private', 'redact.secret')
        os.makedirs(os.path.dirname(self.secret))
        with open(self.secret, 'w') as fh:
            fh.write('review-pack-test-secret-' + 'x' * 40)
        self.work = self.tree('work')

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def pseudonym(self, term, category):
        key = open(self.secret).read().strip().encode()
        return '%s_%s' % (category, hmac.new(key, term.lower().encode(), hashlib.sha256).hexdigest()[:6])

    def tree(self, name, staged=('apprp1', 'apprp2', 'viosrp1'), text=None):
        work = os.path.join(self.tmp, name)
        for folder in ('cycle-1/runs', 'etc', 'stage/SYSRP1'):
            os.makedirs(os.path.join(work, folder))
        open(os.path.join(work, 'etc', 'nfit.vms.cfg'), 'w').close()
        with open(os.path.join(work, 'cycle-1', 'cycle.json'), 'w') as fh:
            fh.write('{}')
        with open(os.path.join(work, 'stage', 'SYSRP1', '.nfit.cache.states'), 'w') as fh:
            json.dump({vm: [{'metadata': {'serial_number': 'SYSRP1'}}] for vm in staged}, fh)
        with open(os.path.join(work, 'rationale.log'), 'w') as fh:
            fh.write(rationale() if text is None else text)
        with open(os.path.join(work, 'rationale.csv'), 'w', newline='') as fh:
            out = csv.writer(fh, quoting=csv.QUOTE_ALL)
            out.writerow(['VM', 'Role', 'Capped', 'Current EC', 'Current VP', 'Cycle EC', 'Cycle VP', 'Action'])
            out.writerow(['apprp1', '', 'No', '1.00', '2', '1.00', '2', 'No change.'])
            out.writerow(['apprp2', '', 'No', '1.50', '4', '0.80', '2', 'Reduce entitlement 1.50 to 0.80 and VPs 4 to 2.'])
            out.writerow(['viosrp1', 'VIOS', 'No', '2.00', '4', '1.40', '3', 'Aligned with its VIOS partner.'])
        with open(os.path.join(work, 'cycle-1', 'cycle-footprint.txt'), 'w') as fh:
            fh.write('Estate Processor Allocation Plan\n  SYSRP1 | apprp2 | viosrp1\n')
        with open(os.path.join(work, 'cycle-1', 'runs', 'SYSRP1.hybrid-state-decay.json'), 'w') as fh:
            json.dump({'system': 'SYSRP1', 'outputs': [{'kind': 'csv', 'path': os.path.join(work, 'rationale.csv')},
                                                       {'kind': 'rationale', 'path': os.path.join(work, 'rationale.log')}]}, fh)
        return work

    def run_tool(self, work, *extra):
        out = os.path.join(self.tmp, 'out-' + os.path.basename(work) + '-' + str(len(extra)))
        env = dict(os.environ, NFIT_REDACT_SECRET_FILE=self.secret)
        done = subprocess.run([sys.executable, TOOL, work, self.pseudonym('SYSRP1', 'sys'), '--out', out] + list(extra),
                              capture_output=True, text=True, env=env, timeout=120)
        return done, out

    def files(self, out):
        return sorted(os.listdir(out)) if os.path.isdir(out) else []

    def test_the_pack_is_cut_at_its_titles_and_names_nobody(self):
        done, out = self.run_tool(self.work)
        self.assertEqual(done.returncode, 0, done.stderr)
        sys_p, app_p, vios_p = self.pseudonym('SYSRP1', 'sys'), self.pseudonym('apprp2', 'vm'), self.pseudonym('viosrp1', 'vm')
        self.assertEqual(self.files(out), ['1-plan-%s.txt' % sys_p, '2-lpar-%s.txt' % app_p, '3-lpar-%s.txt' % vios_p,
                                           '4-terminology.txt', '5-cycle-footprint.txt'])
        text = {name: open(os.path.join(out, name)).read() for name in self.files(out)}
        for name, content in text.items():
            for term in NAMES:
                self.assertNotIn(term.lower(), content.lower(), '%s names a frame or an LPAR' % name)
        for term in NAMES:
            self.assertNotIn(term.lower(), (done.stdout + done.stderr).lower())
        # The ordinary LPAR is the one whose EC and VPs both change; the plan stops before the first LPAR detail.
        self.assertTrue(text['2-lpar-%s.txt' % app_p].startswith(BANNER + '\n# 5. LPAR Detail: %s\n' % app_p))
        self.assertIn('2.1 Shared Processor Pool Allocation Summary', text['1-plan-%s.txt' % sys_p])
        self.assertNotIn('5. LPAR Detail', text['1-plan-%s.txt' % sys_p])
        self.assertTrue(text['4-terminology.txt'].startswith('6. Terminology & Abbreviations Reference'))
        self.assertIn('Audit: no confidential term found.', done.stdout)

    def test_nothing_is_cut_from_a_frame_that_is_not_staged(self):
        work = self.tree('unstaged')
        shutil.rmtree(os.path.join(work, 'stage'))
        done, out = self.run_tool(work)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('not staged in the work tree', done.stderr)
        self.assertEqual(self.files(out), [])

    def test_nothing_is_cut_for_an_lpar_outside_the_configuration_states(self):
        work = self.tree('partial', staged=('apprp1', 'viosrp1'))
        done, out = self.run_tool(work)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('not in the configuration states', done.stderr)
        self.assertEqual(self.files(out), [])

    def test_a_named_pool_stops_the_tool_unless_allowed(self):
        work = self.tree('named', text=rationale(pool_name='POOLRPX'))
        done, out = self.run_tool(work)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('pool names are not redacted', done.stderr)
        self.assertEqual(self.files(out), [])
        done, out = self.run_tool(work, '--allow-pool-names')
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_a_rationale_under_its_working_titles_stops_the_tool(self):
        work = self.tree('working', text=rationale(working=True))
        done, out = self.run_tool(work)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('published titles', done.stderr)
        self.assertEqual(self.files(out), [])


if __name__ == '__main__':
    unittest.main()
