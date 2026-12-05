#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/planning_cycle_acceptance_test.py
# PURPOSE  : dev/planning-cycle-acceptance on the two-frame PowerHA fixture
#            (standby hanodeA on SYSHA1, primary hanodeB on SYSHA2), with a
#            redaction secret of its own.
#            - the two frames are found by pseudonym, analysed into one cycle
#              and finalised; with --both-orders both orders agree;
#            - the report names no frame and no LPAR, only pseudonyms;
#            - the capture the frames were cloned from is not written to;
#            - --read gives the role and pool checks again from a kept work tree,
#              running nothing and changing nothing;
#            - an unknown pseudonym stops the tool before anything is run, and so
#              does a run that does not say where the captures are.
# USAGE    : python3 test/planning_cycle_acceptance_test.py
# ==============================================================================
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import powerha_roles_test as H
import planning_cycle_test as P

TOOL = 'planning-cycle-acceptance'


def tree_hash(root):
    digest = hashlib.sha256()
    for folder, _, files in sorted(os.walk(root)):
        for name in sorted(files):
            path = os.path.join(folder, name)
            digest.update(os.path.relpath(path, root).encode())
            with open(path, 'rb') as fh:
                digest.update(fh.read())
    return digest.hexdigest()


@unittest.skipUnless(H.perl_ready(), 'perl with JSON and List::MoreUtils needed')
class PlanningCycleAcceptanceTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        # A stand-in repository (programs, etc/, dev tools) and a capture beside it.
        cls.root = tempfile.mkdtemp(prefix='cycle-accept-')
        cls.repo = os.path.join(cls.root, 'repo')
        _, cls.last = H.build(cls.repo, True, P.SHARE)
        cls.capture = os.path.join(cls.root, 'captures', 'one')
        os.makedirs(cls.capture)
        shutil.move(os.path.join(cls.repo, 'stage'), os.path.join(cls.capture, 'stage'))
        os.makedirs(os.path.join(cls.repo, 'dev'))
        for tool in (TOOL, 'nfit-redact', 'rationale-lint'):
            shutil.copy(os.path.join(H.REPO, 'dev', tool), os.path.join(cls.repo, 'dev', tool))
        secret = os.path.join(cls.root, 'secret')
        with open(secret, 'wb') as fh:
            fh.write(b'acceptance-test-secret-0123456789abcdef')
        os.chmod(secret, 0o600)
        cls.env = dict(os.environ, NFIT_REDACT_SECRET_FILE=secret)
        sys.path.insert(0, os.path.join(cls.repo, 'dev'))
        os.environ['NFIT_REDACT_SECRET_FILE'] = secret
        import importlib.machinery
        import importlib.util
        loader = importlib.machinery.SourceFileLoader('acceptance_tool', os.path.join(cls.repo, 'dev', TOOL))
        spec = importlib.util.spec_from_loader(loader.name, loader)
        module = importlib.util.module_from_spec(spec)
        loader.exec_module(module)
        cls.module = module
        name_of = module.namer()
        cls.standby, cls.primary = name_of('SYSHA1'), name_of('SYSHA2')

    def test_a_status_continued_below_its_row_is_read_whole(self):
        # acc10: a capped LPAR whose status ran onto a second line was not counted as "not applicable".
        table = ('LPARs of the Plan\n'
                 '  LPAR    Pool  Installed  This cycle  Full    Status\n'
                 '  vm_a    4     1.00 / 2   0.80 / 2    0.80 / 1  reduce entitlement; review: a VP increase\n'
                 '                                                   under review; not applicable: reduction protection\n'
                 '                                                   (capped LPAR: it cannot borrow from the pool)\n'
                 '  vm_b    4     1.00 / 2   1.00 / 2    1.00 / 2  no change\n'
                 '  Not on the frame at the analysis end (1, not counted): vm_c.')
        rows = self.module.table_rows(table, {'vm_a': 1, 'vm_b': 1})
        self.assertEqual(sorted(rows), ['vm_a', 'vm_b'])
        self.assertEqual(rows['vm_a'][1], 'reduce entitlement; review: a VP increase under review; not applicable: reduction protection '
                                          '(capped LPAR: it cannot borrow from the pool)')
        self.assertEqual(rows['vm_b'][1], 'no change')                                         # the note after the table is not a continuation
        self.assertEqual(rows['vm_a'][0].group(5), '0.80')

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.root, ignore_errors=True)

    def tool(self, *args):
        return subprocess.run([sys.executable, os.path.join(self.repo, 'dev', TOOL), '--captures', os.path.join(self.root, 'captures')] + list(args),
                              capture_output=True, text=True, timeout=400, env=self.env)

    def test_two_frames_both_orders(self):
        before = tree_hash(self.capture)
        run = self.tool(self.standby, self.primary, '--both-orders', '--enddate', self.last)
        self.assertEqual(run.returncode, 0, run.stdout[-2500:] + run.stderr[-800:])
        report = run.stdout
        self.assertIn('model hybrid-state-decay', report)
        self.assertIn('Result: all checks passed', report)
        self.assertNotIn('FAIL', report)
        self.assertRegex(report, r'\[ok\] standbys whose primary is on the other frame: 1')
        self.assertRegex(report, r'\[ok\] vm_[0-9a-f]{6} on %s, primary vm_[0-9a-f]{6}: \S+ / \d+ provisional, now \S+ / \d+; set from the primary\'s analysis'
                         % self.standby)
        self.assertIn('[ok] second finalisation: no output changed (8 files compared)', report)
        # The detail of each LPAR and the profiles file (v10 B9b), checked on every frame of both cycles.
        for wording in (r'the summary of each LPAR states the entitlement and VPs of its table row and its CSV row \(\d+ of \d+\)',
                        r'each summary is followed by the planning profile in full',
                        r'every other profile is whole in the profiles file, and no profile is written twice',
                        r"every profile of the profiles file is named in its LPAR's detail \(\d+\)",
                        r'the two files carry the same report identity and name each other',
                        r'the profiles file repeats no resolved recommendation and holds no marker',
                        r'one VP is written "1 VP"'):
            self.assertEqual(len(re.findall(r'\[ok\] frame sys_[0-9a-f]{6}: ' + wording, report)), 4, wording)
        self.assertRegex(report, r'Files: rationale \d+\.\d\d MB, \d+ lines; profiles file \d+\.\d\d MB, \d+ lines, \d+ profile blocks of \d+ LPARs\.')
        self.assertRegex(report, r'Detail of the LPARs: \d+ LPARs, \d+ open with a summary; VP target governor stated for \d+, not recorded for 0\.')
        self.assertIn('[ok] both orders give the same final entitlement, VPs and action for 1 standby', report)
        self.assertRegex(report, r'Planning cycle \S+: finalised')
        self.assertRegex(report, r'Cycle on disk: \d+ KB in \d+ files')
        for name in ('SYSHA1', 'SYSHA2', 'hanodeA', 'hanodeB'):
            self.assertNotIn(name, report)
            self.assertNotIn(name, run.stderr)
        self.assertEqual(tree_hash(self.capture), before)                              # the capture is not written to

    def test_a_fixed_standby_entitlement_for_the_run_is_checked_in_both_orders(self):
        # The standby's frame is given a fixed standby entitlement in the work tree's copy of the configuration only.
        with open(os.path.join(self.repo, 'etc', 'nfit.vms.cfg')) as fh:
            config = fh.read()
        run = self.tool(self.standby, self.primary, '--both-orders', '--enddate', self.last, '--standby-fixed', self.standby + '=0.15')
        self.assertEqual(run.returncode, 0, run.stdout[-3000:] + run.stderr[-800:])
        report = run.stdout
        self.assertIn('Result: all checks passed', report)
        self.assertNotIn('FAIL', report)
        self.assertIn('Fixed standby entitlement 0.15 for frame %s, in the work tree copy of nfit.vms.cfg only.' % self.standby, report)
        self.assertRegex(report, r'\[ok\] frame %s: standbys under the fixed standby entitlement 0\.15 asked for this run: 1 \(applied to 1, not applied to 0\)' % self.standby)
        self.assertRegex(report, r'Fixed standby policy, vm_[0-9a-f]{6} on %s \(primary vm_[0-9a-f]{6}, role inferred\): 0\.15 from the managed-system stanza; installed 1\.50 / 4, own workload needs \S+ on 2 VPs' % self.standby)
        self.assertRegex(report, r'VP requirements: strategic 2 \(run-queue width \S+, peak-throughput floor \S+, configured-burst floor \S+\); VPs that preserve the installed entitlement 2 ')
        self.assertRegex(report, r'reduction safety CLEAR \(.*\); 0\.15 carries at most 3 VPs')
        self.assertRegex(report, r'Guarantee check of the strategic pair: Yes \(.+\)')
        self.assertRegex(report, r'Sustained workload of vm_[0-9a-f]{6}: OBSERVED: PhysC at 0\.20 cores or more .* on \d+ day\(s\), 2 needed')      # the active node
        self.assertRegex(report, r'Comparison of the two nodes \(\S+ hours\): ACTIVE:vm_[0-9a-f]{6}; \d+ of \d+ blocks separated')
        self.assertRegex(report, r'Sustained workload: not observed: PhysC at 0\.20 cores or more \(median of the minute values of a 15-minute block\) for 2 hours or longer '
                                 r'on 0 day\(s\), 2 needed; longest run 0 hours; all hours, the current role period from \d\d \w+ 2026; PhysB not collected')
        self.assertIn('Sizing decision: fixed standby entitlement applied', report)
        self.assertRegex(report, r'\[ok\] vm_[0-9a-f]{6}: set to the fixed 0\.15 on 2 VPs \(installed 1\.50 / 4\)')
        self.assertRegex(report, r'\[ok\] vm_[0-9a-f]{6}: the VPs are no fewer than its workload needs \(2\) and no more than the fixed figure carries')
        self.assertRegex(report, r'\[ok\] vm_[0-9a-f]{6}: final at analysis, not pending in the cycle')
        # The active node of the pair is on the other frame; a PowerHA node the policy did not reach is listed with its role.
        self.assertRegex(report, r'PowerHA nodes of sys_[0-9a-f]{6} outside the fixed standby policy \(1\):\n\s+vm_[0-9a-f]{6} \(cluster with vm_[0-9a-f]{6}\): role active \(inferred; configured auto, inferred active\)')
        self.assertRegex(report, r'\[ok\] vm_[0-9a-f]{6}: finalisation left the fixed standby\'s entitlement, VPs and action unchanged')
        self.assertIn('[ok] both orders give the same final entitlement, VPs and action for 1 standby', report)
        for name in ('SYSHA1', 'SYSHA2', 'hanodeA', 'hanodeB'):
            self.assertNotIn(name, report)
        with open(os.path.join(self.repo, 'etc', 'nfit.vms.cfg')) as fh:
            self.assertEqual(fh.read(), config)                                         # the repository's configuration is not changed

    def test_a_fixed_figure_goes_with_the_vps_the_workload_needs(self):
        # 0.10 carries two VPs and the standby's workload needs two: set at once, past the step of 4 to 3.
        run = self.tool(self.standby, self.primary, '--enddate', self.last, '--standby-fixed', self.standby + '=0.10', '--keep', '--work', self.root)
        self.assertEqual(run.returncode, 0, run.stdout[-3000:] + run.stderr[-800:])
        self.assertRegex(run.stdout, r'\[ok\] vm_[0-9a-f]{6}: set to the fixed 0\.10 on 2 VPs \(installed 1\.50 / 4\)')
        # The kept results give the same lines again without a run, and the PowerHA nodes the policy did not reach.
        work = re.search(r'Work tree kept \(customer data\): (\S+)', run.stderr).group(1)
        again = subprocess.run([sys.executable, os.path.join(self.repo, 'dev', TOOL), '--read', work], capture_output=True, text=True, env=self.env)
        self.assertEqual(again.returncode, 0, again.stderr[-600:])
        self.assertIn('  Fixed standby entitlement (saved plans of both frames):', again.stdout)
        self.assertRegex(again.stdout, r'\[ok\] vm_[0-9a-f]{6}: set to the fixed 0\.10 on 2 VPs \(installed 1\.50 / 4\)')
        self.assertRegex(again.stdout, r'PowerHA nodes of %s outside the fixed standby policy \(1\):\n\s+vm_[0-9a-f]{6} \(cluster with vm_[0-9a-f]{6}\): role active \(inferred; configured auto, inferred active\)' % self.primary)
        self.assertIn('Result: all checks passed', again.stdout)
        self.assertIn('The workload supports fewer VPs; the previous limit came from preserving installed entitlement.', run.stdout)
        # The reading order of each rationale and its plan (v10 B9).
        report = run.stdout
        self.assertIn('Rationale layout and the CPU and Pool Plan (rationale, CSV; counts only):', report)
        for check in ('the plan stands before the detail of the LPARs, and Key Terminology after it', 'the summary counts the rows of the LPAR table',
                      'after finalisation the plan states the cycle as final', 'the frame check in the rationale is the one made on the finalised plans',
                      'each row of the LPAR table shows the entitlement and VPs of its CSV row',
                      'each pool is explained once, in its block (measured use, joint check, reduction), and in no section of its own'):
            self.assertEqual(len(re.findall(r'\[ok\] frame sys_[0-9a-f]{6}: %s' % re.escape(check), report)), 2, check)   # the two frames
        self.assertIn('Result: all checks passed', run.stdout)

    def test_a_fixed_figure_that_cannot_carry_the_workloads_vps_is_reported_as_not_applied(self):
        # 0.05 carries one VP and the workload needs two: not applied, and the node keeps its ordinary recommendation.
        # The same run asks for independent VIOS sizing on both frames (one stanza carries both settings on the standby's frame).
        run = self.tool(self.standby, self.primary, '--enddate', self.last, '--standby-fixed', self.standby + '=0.05',
                        '--vios-sizing', self.standby + '=independent', '--vios-sizing', self.primary + '=independent')
        self.assertEqual(run.returncode, 0, run.stdout[-3000:] + run.stderr[-800:])
        self.assertRegex(run.stdout, r'vios_sizing = independent for frame %s, in the work tree copy of nfit\.vms\.cfg only\.' % self.primary)
        self.assertRegex(run.stdout, r'VIOS sizing \(saved plans, final; CSV\):\s+Frame sys_[0-9a-f]{6}: no VIOS in the saved plan\.')
        self.assertRegex(run.stdout, r'\[ok\] frame %s: standbys under the fixed standby entitlement 0\.05 asked for this run: 1 \(applied to 0, not applied to 1\)' % self.standby)
        self.assertIn("Sizing decision: fixed standby entitlement not applied (width); the recommendation follows this node's workload", run.stdout)
        self.assertRegex(run.stdout, r'\[ok\] vm_[0-9a-f]{6}: fixed figure not applied \(width: its own workload needs 2 VPs and 0\.05 carries at most 1 '
                                     r'\(0\.05 processors per VP\)\); the recommendation \S+ on \d VPs? follows its workload \(installed 1\.50 / 4\)')
        self.assertIn('Result: all checks passed', run.stdout)

    def test_a_frame_outside_the_run_is_refused_for_a_fixed_entitlement(self):
        run = self.tool(self.standby, self.primary, '--standby-fixed', 'sys_000000=0.10')
        self.assertNotEqual(run.returncode, 0)
        self.assertIn('--standby-fixed takes one of the two frames', run.stderr)
        run = self.tool(self.standby, self.primary, '--vios-sizing', self.primary + '=largest')
        self.assertNotEqual(run.returncode, 0)
        self.assertIn('--vios-sizing takes one of the two frames and a policy', run.stderr)

    def test_the_saved_results_are_read_again_without_a_run(self):
        run = self.tool(self.standby, self.primary, '--enddate', self.last, '--model', 'state-based', '--keep', '--work', self.root)
        self.assertEqual(run.returncode, 0, run.stdout[-2500:] + run.stderr[-800:])
        report = run.stdout
        self.assertRegex(report, r"\[ok\] its floor is 25%% of 1\.5: the held target of vm_[0-9a-f]{6} on frame %s" % self.primary)
        self.assertRegex(report, r'\[ok\] both frames read the cluster alike: vm_[0-9a-f]{6} standby, vm_[0-9a-f]{6} active')
        self.assertIn('handovers seen: 1 sustained, 0 short', report)
        self.assertRegex(report, r'Latest role period: from \d\d \w{3} 2026 to the end of the evidence \(\d+ days\)')
        self.assertRegex(report, r'Sizing of vm_[0-9a-f]{6}: workload of 2026-09-01 to %s \(state-based\); \d+ days of it before the latest handover' % self.last)
        self.assertRegex(report, r'Handover treatment: vm_[0-9a-f]{6} reductions held since')
        self.assertIn('[ok] action and comments of every CSV row are those of the saved plan (2 of 2 rows)', report)
        self.assertRegex(report, r'Frame %s: 2 LPARs with a configuration state on %s, installed entitlement 3\.00; 0 whose last state ended earlier, installed entitlement 0\.00' % (self.standby, self.last))
        self.assertIn('Shared capacity reported by the default-pool LPARs still there: 32 by 2', report)
        self.assertRegex(report, r'Days with samples: (2 LPARs sampled on %s, installed entitlement 3\.00; 0 last sampled earlier, installed entitlement 0\.00|no sample store in the work tree; not checked\.)' % self.last)
        self.assertRegex(report, r'\[ok\] frame totals: block installed 3\.00, current cycle (\S+), target \S+; CSV rows counted \(2\) installed 3\.00, current cycle \1')
        work = re.search(r'Work tree kept \(customer data\): (\S+)', run.stderr).group(1)
        before = tree_hash(work)
        again = subprocess.run([sys.executable, os.path.join(self.repo, 'dev', TOOL), '--read', work], capture_output=True, text=True, env=self.env)
        self.assertEqual(again.returncode, 0, again.stderr[-600:])
        self.assertIn('read from the kept results (model state-based; nothing run)', again.stdout)
        self.assertIn('No standby under a fixed standby entitlement in these results.', again.stdout)
        self.assertIn(report[report.index('  Where each floor'):report.index('  [ok] second finalisation')], again.stdout)
        self.assertEqual(tree_hash(work), before)
        for name in ('SYSHA1', 'SYSHA2', 'hanodeA', 'hanodeB'):
            self.assertNotIn(name, again.stdout)
        # v10 step 2a: the layout of every file is checked, and a value is read under its heading.
        for frame in (self.standby, self.primary):
            self.assertIn('[ok] frame %s: the rationale passes the layout check' % frame, report)
            self.assertIn('[ok] frame %s: the profiles file passes the layout check' % frame, report)
            self.assertRegex(report, r'\[ok\] frame %s: in the LPAR table each pair stands under its heading \((\d+) of \1 rows\)' % frame)
            self.assertRegex(report, r'\[ok\] frame %s: in the tables of the other profiles each pair stands under its heading, as saved \((\d+) of \1 rows\)' % frame)
        self.assertIn('[ok] the footprint text passes the layout check', report)
        # v10 step 2b: the published CSV is reconciled with the table of the rationale, the saved plan and the pool file.
        for frame in (self.standby, self.primary):
            self.assertRegex(report, r'\[ok\] frame %s: Target EC and Target VP of each CSV row are the full pair of its table row \((\d+) of \1\)' % frame)
            self.assertRegex(report, r'\[ok\] frame %s: each "<profile> EC" and "<profile> VP" is that profile\'s own-workload target, as saved \((\d+) of \1\)' % frame)
            self.assertRegex(report, r'\[ok\] frame %s: the capped mode of each CSV row is the one saved with the plan, or Unknown' % frame)
            self.assertIn('[ok] frame %s: no CSV title has an underscore, CamelCase or " - "' % frame, report)
        self.assertRegex(report, r'Role: .*PowerHA standby 1')
        # v10 step 2b: the tool runs nfit-profile with its published titles, checks them, and reads the sections back by their working titles.
        for frame in (self.standby, self.primary):
            self.assertIn('[ok] frame %s: the file carries its published titles: the document title, then the Managed System, Shared Processor Pool and LPAR plans' % frame, report)
            self.assertIn('[ok] frame %s: every level-2 title ends in Summary, Actions, Recommendations, Checks, Evidence or Derivation' % frame, report)
            # The published pair is checked against the tier guarantee rule on its own figures, and the derivation shows the CSV's pair (v10 B9c).
            self.assertIn('[ok] frame %s: no published pair reduces the configuration below the tier guarantee rule, and every LPAR present states the check' % frame, report)
            self.assertRegex(report, r'\[ok\] frame %s: the pair of each derivation \("At a glance"\) is the pair of the CSV \(\d+ LPARs without a role\)' % frame)
            self.assertIn('[ok] frame %s: the working titles are read back from the published file' % frame, report)
        self.assertRegex(report, r'Guarantee check of the published pair, by LPAR: .*\bmet \d+')
        # The frame of the standby is finalised from its primary: its rationale no longer says that this is to come (v10 B9c).
        for frame in (self.standby, self.primary):
            self.assertIn('[ok] frame %s: the finalised rationale says nowhere that the finalisation is still to come' % frame, report)
        self.assertRegex(report, r'Finalisation notices: 2 section note\(s\) "Finalised"; 1 role entry marked as the calculation before it\.')
        self.assertRegex(report, r'\[ok\] frame %s: the Entitlement Totals table states the totals of the finalisation' % self.standby)
        self.assertRegex(report, r'Titles: \d+ numbered; level 1: LPAR Detail; LPAR Plan; Managed System Plan; Shared Processor Pool Plan; Terminology & Abbreviations Reference; VIOS & PowerHA Role Plan')
        self.assertRegex(report, r'\[ok\] second finalisation')                    # a published file is refreshed and comes out the same
        # A second run against the first, as a layout-only change: the same words in every file.
        second = self.tool(self.standby, self.primary, '--enddate', self.last, '--model', 'state-based', '--compare', work, '--layout-only')
        self.assertEqual(second.returncode, 0, "\n".join(l[:300] for l in second.stdout.splitlines() if 'FAIL' in l or 'Words of' in l or 'earlier:' in l or 'now    :' in l))
        for frame in (self.standby, self.primary):
            self.assertIn('[ok] frame %s: the rationale file holds the same words as in the earlier run (layout only)' % frame, second.stdout)
            self.assertIn('[ok] frame %s: the profiles file holds the same words as in the earlier run (layout only)' % frame, second.stdout)

    def test_the_words_of_a_file_are_compared_across_reflow(self):
        # Reflow and the dashed rule of a table header leave the words equal; a changed word does not.
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            def words(text):
                path = os.path.join(tmp, 'f.txt')
                with open(path, 'w') as fh:
                    fh.write(text)
                return self.module.parity_text(path)
            base = 'Identity 2026-11-01 10:00:00\nIn this file: x.\n  A    : one two three\n  LPAR  Pool\n  ----  ----\n  a     4\n'
            self.assertEqual(words(base), words('Other identity\nIn this file: x.\n  A : one two\n      three\n  LPAR  Pool\n  a        4\n'))
            self.assertNotEqual(words(base), words(base.replace('three', 'four')))
            self.assertEqual(words('In this file: see nfit-profile.sys_0a1b2c.state-based.20261128.profiles.txt and x.20261128.log\n'),
                             words('In this file: see nfit-profile.sys_0a1b2c.state-based.20261129.profiles.txt and x.20261129.log\n'))
            self.assertEqual(words('In this file: cycle 20261128T191030-6ec608 at 2026-11-28 19:10:30 UTC\n'), words('In this file: cycle 20261129T010203-abcdef at 2026-11-29 01:02:03 UTC\n'))

    def test_a_row_of_an_earlier_run_is_read_under_the_titles_of_today(self):
        old = {'VM': 'a', 'TIER': 'G3', 'Current - ENT': '1.00', 'NFIT - ENT': '0.80', 'NFIT - VCPU': '2', 'NFIT - Action': 'x', 'VM_Comments': '',
               'Peak': '1.2', 'Peak_P-99W1': '1.1', 'G3-95W15': '0.80', 'G3-95W15_rENT_Tactical': '0.80', 'G3-95W15_rVCPU_Tactical': '2', 'GrowthAdj': '0'}
        self.assertEqual(self.module.modern_row(old), {'VM': 'a', 'Tier': 'G3', 'Current EC': '1.00', 'Cycle EC': '0.80', 'Cycle VP': '2', 'Action': 'x', 'Flags': '',
                                                       'Peak PhysC': '1.2', 'Credible Peak': '1.1', 'G3-95W15 EC': '0.80', 'Growth Adj': '0'})
        new = {'VM': 'a', 'Cycle EC': '0.80', 'G3-95W15 EC': '0.80'}
        self.assertEqual(self.module.modern_row(new), new)

    def test_the_working_titles_are_read_back_from_a_published_file(self):
        R = '=' * 70
        published = '\n'.join([R, 'Processor & Shared Processor Pool Allocation Plan', R, 'In this file: Managed System Plan; Terminology & Abbreviations.', '',
                               '=' * 100, '1. Managed System Plan', '=' * 100, '', R, '1.1 Plan Summary', R,
                               "  See this managed system's plan at a glance: the period, the LPARs, the entitlement totals against the shared",
                               '  processor capacity, and what needs attention.', '', '  Period : x (see LPAR Entitled Capacity Summary)', '',
                               '=' * 100, '5. LPAR Detail', '=' * 100, "  Trace each LPAR's recommendation in sections 1 to 4 back to its workload.", '',
                               '#' * 70, '# 5. LPAR Detail: vm_a', '#' * 70, '', '5.1 LPAR Summary (planning profile G3-95W15)', R, '5.3 Planning Profile Derivation',
                               'Profile Processed : G3-95W15', '5.3.3 Run-Queue Pressure', '  as in 5.3.3, item 3; 15.3.3 is a figure', '5.4 Planning Profile Summary: G3-95W15',
                               '6. Terminology & Abbreviations Reference'])
        working = self.module.working_titles(published)
        self.assertEqual(working.split('\n'), [R, 'nFit Profile Rationale Log', R, 'In this file: CPU and Pool Plan; Key Terminology.', '', R, 'CPU and Pool Plan', R,
                                               '  Period : x (see Entitlement Totals)', '', '#' * 70, '# Rationale for VM: vm_a', '#' * 70, '',
                                               'Summary (planning profile G3-95W15)', R, 'Profile Processed : G3-95W15', 'Section B: Key Inputs & Configuration for Modifier Logic',
                                               '  as in Section B, item 3; 15.3.3 is a figure', 'Overall Summary for Profile: G3-95W15', 'Key Terminology Reference (Sections C, E, F)'])
        self.assertEqual(self.module.working_titles(working), working)
        self.assertEqual([n for n, _ in self.module.published_titles(published)], ['1', '1.1', '5', '5', '5.1', '5.3', '5.3.3', '5.4', '6'])

    def test_a_cell_is_read_under_its_heading(self):
        rows = self.module.headed_rows(['  LPAR   Pool  Installed  Status', '  app    20         1.50  reduce', '  viosA  4         12.00  no change',
                                        '                           continued'])
        self.assertEqual(rows[0], {'LPAR': 'app', 'Pool': '20', 'Installed': '1.50', 'Status': 'reduce'})
        self.assertEqual(rows[1]['Installed'], '12.00')
        self.assertIsNone(rows[2])                                                          # a continuation is not a row
        # A figure that has slipped out of its column stands under no heading.
        self.assertIsNone(self.module.headed_rows(['  LPAR   Pool  Installed  Status', '  app    20         1.50  reduce', '  viosA  4       12.00   no change'])[1])

    def test_an_unknown_frame_stops_the_tool(self):
        run = self.tool('sys_000000', self.primary)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn('sys_000000: no staged capture found', run.stderr)
        run = self.tool('SYSHA1', self.primary)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn('Expected two sys_ pseudonyms', run.stderr)

    def test_no_capture_location_is_built_in(self):
        run = subprocess.run([sys.executable, os.path.join(self.repo, 'dev', TOOL), self.standby, self.primary],
                             capture_output=True, text=True, env={k: v for k, v in self.env.items() if k != 'NFIT_CAPTURES'})
        self.assertNotEqual(run.returncode, 0)
        self.assertIn('Say where the staged captures are', run.stderr)


if __name__ == '__main__':
    unittest.main(verbosity=1)
