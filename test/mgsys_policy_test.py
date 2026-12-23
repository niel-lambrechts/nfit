#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/mgsys_policy_test.py
# PURPOSE  : Managed-system defaults in nfit.vms.cfg (v10 B14), on the two-frame
#            PowerHA fixture (standby hanodeA on SYSHA1, primary hanodeB on
#            SYSHA2).
#            - a policy set for the standby's managed system gives the standby
#              the row that the same policy in [GLOBAL] gives, whichever frame
#              is analysed first: both frames read the same policy, so the
#              primary's plan is matched;
#            - a policy set for the active node's managed system does not size
#              the standby: the policy is that of the node that is standby;
#            - the rationale names the standby and where its policy came from;
#            - a PowerHA policy value that cannot be read stops the run before
#              any analysis, with every such setting listed;
#            - a fixed standby entitlement (v10 B13) inherited from the standby's
#              managed system is set together with the VPs the node's own
#              workload needs, in one change: the VP floor that preserves the
#              installed entitlement and the per-cycle step cap are not needs
#              for VPs; the own-workload requirement stays on the row; no
#              primary plan is awaited and finalisation leaves the row as it
#              is, in either order of analysis; the plan keeps the trace;
#            - an ordinary LPAR of the same frame is sized as without it;
#            - a fixed policy with no entitlement for the standby stops the run.
# USAGE    : python3 test/mgsys_policy_test.py
# ==============================================================================
import csv
import io
import re
import os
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
import cycle_finalise_test as F

ON_STANDBY_FRAME = '[GLOBAL]\nha_sizing = independent\n[MGSYS:SYSHA1]\nha_sizing = standby_share\n'
ON_ACTIVE_FRAME = '[MGSYS:SYSHA2]\nha_sizing = standby_share\n'
# The fixed standby entitlement on the node's own VP width (B13): standby_vps = own, set for the standby's managed system.
FIXED = '[GLOBAL]\nha_sizing = standby_share\n[MGSYS:SYSHA1]\nha_sizing = standby_fixed\nstandby_entitlement = %s\nstandby_vps = own\n'
# The same without standby_vps: the built-in default, match_primary (14 December 2026).
FIXED_MATCHED = '[GLOBAL]\nha_sizing = standby_share\n[MGSYS:SYSHA1]\nha_sizing = standby_fixed\nstandby_entitlement = %s\n'


def cycle(config, order):
    root = tempfile.mkdtemp(prefix='mgsys-')
    _, last = H.build(root, True, config)
    runs = [P.analyse(root, serial, last) for serial in order]
    return root, runs, F.finalise(root)


def rationale(root, serial):
    return P.text(F.outputs(root, serial)['rationale'])


@unittest.skipUnless(H.perl_ready(), 'perl with JSON and List::MoreUtils needed')
class ManagedSystemPolicyTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.roots = []

    @classmethod
    def tearDownClass(cls):
        for root in cls.roots:
            shutil.rmtree(root, ignore_errors=True)

    def run_cycle(self, config, order):
        root, runs, done = cycle(config, order)
        self.roots.append(root)
        for run in runs + [done]:
            self.assertEqual(run.returncode, 0, run.stderr[-800:])
        return root

    def test_the_standbys_managed_system_sets_its_policy_in_either_order(self):
        roots = [self.run_cycle(ON_STANDBY_FRAME, order) for order in (('SYSHA2', 'SYSHA1'), ('SYSHA1', 'SYSHA2'))]
        rows = [P.standby_row(root) for root in roots]
        self.assertEqual(rows[0], rows[1])
        self.assertTrue(rows[0]['Action'].startswith(F.RESOLVED), rows[0]['Action'])
        # The same policy in [GLOBAL] gives the same row.
        self.assertEqual(rows[0], P.standby_row(self.run_cycle(P.SHARE, ('SYSHA2', 'SYSHA1'))))
        text = rationale(roots[0], 'SYSHA1')
        self.assertIn("set for the standby hanodeA in its managed system's configuration stanza", ' '.join(text.split()))

    def test_the_active_nodes_managed_system_does_not_size_the_standby(self):
        root = self.run_cycle(ON_ACTIVE_FRAME, ('SYSHA2', 'SYSHA1'))
        row = P.standby_row(root)
        self.assertNotIn('PowerHA standby for', row['Action'])
        self.assertIn('Sizing policy: independent, each node on its own workload (ha_sizing = independent, set for the standby hanodeA by the built-in default)',
                      ' '.join(rationale(root, 'SYSHA1').split()))

    def test_a_fixed_standby_entitlement_is_set_with_the_workloads_width_and_is_final_at_analysis(self):
        # The standby is installed at 1.50 on 4 VPs; its own workload needs 1.24 on 2 VPs (the state-based model measures
        # its one configuration state; 23 December 2026); reduction safety is CLEAR. Ordinary sizing would step the VPs 4 to
        # 3 (the tier's cap, towards the VPs that preserve 1.50). Neither is a need for VPs: the fixed 0.10 is set on the
        # 2 VPs the workload needs, in one coordinated change.
        roots = [self.run_cycle(FIXED % '0.10', order) for order in (('SYSHA2', 'SYSHA1'), ('SYSHA1', 'SYSHA2'))]
        rows = [P.standby_row(root) for root in roots]
        self.assertEqual(rows[0], rows[1])
        row = rows[0]
        self.assertEqual((row['Current EC'], row['Current VP'], row['Cycle EC'], row['Cycle VP']), ('1.50', '4', '0.10', '2'))
        # The own-workload figure is taken from the row and checked against the node's planning-profile column and the
        # saved plan.
        said = re.match(r"PowerHA standby for hanodeB \(inferred\): fixed standby entitlement 0\.10 \(its managed system's default\)\. "
                        r'Its own workload needs (\d\.\d\d), above the standby allocation\. '
                        r'The workload supports fewer VPs; the previous limit came from preserving installed entitlement\. '
                        r'Entitlement and VPs are assessed together\.', row['Action'])
        self.assertTrue(said, row['Action'])
        own = said.group(1)
        self.assertEqual(own, '1.24')
        self.assertEqual(row['G2-98W10 EC'], own)                                       # the planning profile of a G2 node
        self.assertIn('entitlement 1.50 to 0.10', row['Action'])
        self.assertIn('VPs 4 to 2', row['Action'])
        self.assertIn('Capacity at takeover is arranged outside nFit and is not verified.', row['Action'])
        self.assertNotIn('Provisional', row['Action'])
        self.assertIn('[STANDBY_FIXED]', row['Flags'])
        for root in roots:
            member = P.load(F.outputs(root, 'SYSHA1')['plan'])['members']['hanodeA']
            self.assertNotIn('pendingRole', member)
            role, policy = member['role'], member['standbyPolicy']
            self.assertEqual((role['type'], role['fixedEntitlement'], role['source'], role['managedSystem'], role['entitlement'], role['VPs']),
                             ('haStandbyFixed', 0.10, 'mgsys', 'SYSHA1', 0.10, 2))
            self.assertEqual((policy['applied'], policy['transition'], policy['fixedEntitlement']), (True, True, 0.10))
            self.assertEqual(policy['ownRequirement'], {'entitlement': float(own), 'VPs': 2})
            trace = policy['trace']
            # What held the VPs in ordinary sizing was the installed entitlement and the step cap, not the workload.
            self.assertEqual((trace['strategicVPs'], trace['widthVPs'], trace['entitlementPreservingVPs'], trace['vpStep'], trace['safetyState'], trace['carriesVPs']),
                             (2, 2, 2, 3, 'CLEAR', 2))
            self.assertIn('current entitlement floor', trace['entitlementPreservingGovernedBy'])
            self.assertEqual((member['published']['entitlement'], str(member['published']['VPs'])), ('0.10', '2'))
            # The frame's totals count the fixed figure.
            with open(F.outputs(root, 'SYSHA1')['csv']) as fh:
                total = sum(float(r['Cycle EC']) for r in csv.DictReader(fh) if r['Cycle EC'])
            self.assertAlmostEqual(float(F.summary_row(root, 'SYSHA1')['Cycle EC']), total, places=2)
            # The full figure of the frame is the fixed figure itself, not one raised to a VP minimum.
            self.assertAlmostEqual(float(F.summary_row(root, 'SYSHA1')['Target EC']), total, places=2)
            # The known single-takeover check (v10 B8) finds the primary's target in the plan its frame registered in this
            # cycle, whichever frame was analysed first. A reporting dependency: the row above is the same in both orders.
            with open(os.path.join(root, 'cycle', 'cycle-footprint.csv'), newline='') as fh:
                frame, = [r for r in csv.DictReader(fh) if r['System'] == 'SYSHA1' and r['Model'] == 'state-based']
            primary = P.load(F.outputs(root, 'SYSHA2')['plan'])['members']['hanodeB']
            target = float(primary['profiles'][primary['planningProfile']]['entitlement'])
            # A primary whose reductions are held counts at its held pair, as it does for a share standby's floor.
            if (primary.get('role') or {}).get('type') == 'haHold':
                target = max(target, float(primary['role']['entitlement']))
            self.assertEqual((frame['Takeover Standbys'], frame['Takeover Known']), ('1', '1'))
            self.assertEqual(frame['Takeover Largest Target EC'], '%.2f' % (target - 0.10))
            footprint = ' '.join(P.text(os.path.join(root, 'cycle', 'cycle-footprint.txt')).split())
            # The footprint states the check in a few lines; the whole check is in the frame's rationale, made on the final plans (v10 B9b).
            self.assertIn('known single takeover; standby: 1; requirement known for: 1; largest increment this cycle: %.2f' % (target - 0.10), footprint)
            self.assertIn('Detail : 1.3 Managed System Shared Processor Capacity Summary, in the rationale of this managed system', footprint)
            whole = ' '.join(rationale(root, 'SYSHA1').split())
            self.assertIn('the largest known increment is hanodeA taking over from hanodeB: requirement %.2f (the target of hanodeB in its plan of this planning cycle (frame SYSHA2))' % target, whole)
            self.assertNotIn('planned, at least', whole)                                # its 2 VPs can carry the 1.50 it would take over
            self.assertIn('It does not verify that a takeover would perform', whole)
        text = ' '.join(rationale(roots[0], 'SYSHA1').split())
        self.assertIn("Sizing policy: fixed standby entitlement of 0.10 (its managed system's default) while the node is standby", text)
        self.assertIn("(ha_sizing = standby_fixed, set for the standby hanodeA in its managed system's configuration stanza)", text)
        self.assertIn('own workload requirement %s on 2 VPs, above' % own, text)
        self.assertIn('the workload supports fewer VPs than the step that preserved the installed entitlement', text)
        self.assertIn('does not report whether', text)
        # standby_vps = own: the VPs are the node's own, and the frame check names the standby as narrower than its primary.
        self.assertIn("Standby VPs: its own; the standby keeps the VPs its own sizing gives it, which may be fewer than its primary's: VPs must then be "
                      "added at takeover (standby_vps = own, set in its managed system's configuration stanza).", text)
        self.assertIn('The VPs are the width its own workload needs.', text)
        cycle_vps, target_vps = self.primary_vps(roots[0])
        self.assertIn("Standby VP width: 1 of the 1 standby whose primary's VPs are known keeps fewer VPs than the primary. Until VPs are added at takeover, "
                      'the workload cannot run at the width it has on the primary: hanodeA for hanodeB: this cycle 2 against %d, at target 2 against %d '
                      '(standby_vps = own).' % (cycle_vps, target_vps), text)
        self.assertNotIn('STANDBY_VPS', row['Flags'])
        self.assertEqual(P.load(F.outputs(roots[0], 'SYSHA1')['plan'])['members']['hanodeA']['role']['standbyVPs']['policy'], 'own')

    def primary_vps(self, root):
        # The primary's VPs of this cycle and at target, as its own plan holds them (a held primary counts at its held pair).
        primary = P.load(F.outputs(root, 'SYSHA2')['plan'])['members']['hanodeB']
        target = int(primary['profiles'][primary['planningProfile']]['recommendedVPs'])
        if (primary.get('role') or {}).get('type') == 'haHold':
            target = max(target, int(primary['role']['VPs']))
        return int(primary['published']['VPs']), target

    def test_a_fixed_standby_keeps_its_primarys_vps_by_default_in_either_order(self):
        # standby_vps is not set: match_primary. The standby (1.50 on 4 VPs; its own workload needs 2 VPs) keeps the VPs its
        # primary has, this cycle and at target, and the fixed 0.10 is raised to the minimum entitlement for them. The
        # primary is on the other frame: the width is set at the finalisation, whichever frame was analysed first.
        roots = [self.run_cycle(FIXED_MATCHED % '0.10', order) for order in (('SYSHA2', 'SYSHA1'), ('SYSHA1', 'SYSHA2'))]
        rows = [P.standby_row(root) for root in roots]
        self.assertEqual(rows[0], rows[1])
        row = rows[0]
        cycle_vps, target_vps = self.primary_vps(roots[0])
        self.assertGreater(cycle_vps, 2)                                                # the fixture's primary is wider than the standby's own 2 VPs
        self.assertEqual((int(row['Cycle VP']), int(row['Target VP'])), (cycle_vps, target_vps))
        self.assertEqual((row['Cycle EC'], row['Target EC']), ('%.2f' % max(0.10, 0.05 * cycle_vps), '%.2f' % max(0.10, 0.05 * target_vps)))
        self.assertIn('Standby VPs (standby_vps = match_primary): keeps %d VPs this cycle and %d VPs at target to match its primary hanodeB (%d and %d); '
                      'its own sizing gives 2 VPs.' % (cycle_vps, target_vps, cycle_vps, target_vps), row['Action'])
        self.assertIn('raised to %.2f, the minimum entitlement for a width of %d VPs' % (0.05 * target_vps, target_vps), row['Action'])
        self.assertIn('entitlement and %d VPs; capacity at takeover is arranged outside nFit and is not verified.' % target_vps, row['Action'])
        self.assertNotIn('Provisional', row['Action'])
        for tag in ('[STANDBY_VPS_MATCHED]', '[STANDBY_FIXED_RAISED]', '[STANDBY_FIXED]'):
            self.assertIn(tag, row['Flags'])
        self.assertNotIn('[STANDBY_VPS_UNKNOWN]', row['Flags'])
        for root in roots:
            member = P.load(F.outputs(root, 'SYSHA1')['plan'])['members']['hanodeA']
            self.assertNotIn('pendingRole', member)
            role = member['role']
            self.assertEqual((role['type'], role['fixedEntitlement'], role['VPs'], role['targetVPs']), ('haStandbyFixed', 0.10, cycle_vps, target_vps))
            self.assertEqual(role['standbyVPs'], {'policy': 'match_primary', 'source': 'built-in', 'basis': 'plan', 'primaryCycleVPs': cycle_vps,
                                                  'primaryTargetVPs': target_vps, 'primaryInstalledVPs': 4, 'ownTargetVPs': 2, 'matched': True})
            self.assertEqual(member['finalisation']['state'], 'resolved')
            self.assertEqual((member['published']['entitlement'], int(member['published']['VPs'])), (row['Cycle EC'], cycle_vps))
            # The frame's totals count the figures as finalised.
            with open(F.outputs(root, 'SYSHA1')['csv']) as fh:
                total = sum(float(r['Cycle EC']) for r in csv.DictReader(fh) if r['Cycle EC'])
            self.assertAlmostEqual(float(F.summary_row(root, 'SYSHA1')['Cycle EC']), total, places=2)
            text = ' '.join(rationale(root, 'SYSHA1').split())
            self.assertIn("Standby VPs: match its primary; the standby keeps at least the primary's VPs, this cycle and at target, so that a takeover does "
                          'not depend on adding VPs (standby_vps = match_primary, set by the built-in default).', text)
            self.assertIn("Standby VP width: the standby whose primary's VPs are known keeps at least its primary's VPs, this cycle and at target.", text)
            # The entry of the analysis is marked as superseded, and no longer says that the finalisation is to come.
            self.assertIn('hanodeA: before finalisation - superseded (final figures: Cycle Finalisation): its VPs waited for the plan of hanodeB '
                          '(standby_vps = match_primary); until then its VPs are not reduced below 4', text)
            self.assertNotIn('when the planning cycle is finalised (standby_vps', text.split('Key Terminology')[0])
            self.assertIn('Standby VPs standby_vps: the VP width of a node sized as a PowerHA standby', text)      # Key Terminology

    def test_a_standby_beside_its_primary_on_one_frame_keeps_its_vps_at_the_analysis(self):
        # Both nodes on one managed system: the primary's plan is this run's, so the width is final at the analysis.
        # The primary works at 3 cores on 4 VPs; the standby is idle on 0.40 and 4 VPs, and its own workload needs 1 VP.
        saved = (H.SYSTEMS, H.level, dict(H.INSTALLED))
        H.SYSTEMS = {'SYSHA1': ('hanodeA', 'hanodeB', 'app1')}
        H.level = lambda vm, t: 0.8 if vm == 'app1' else (0.05 if vm == 'hanodeA' else 3.0)
        H.INSTALLED = {'hanodeA': 0.4}
        try:
            runs = {name: H.run(True, config) for name, config in (
                ('matched', '[GLOBAL]\nha_sizing = standby_fixed\nstandby_entitlement = 0.10\n'),
                ('own', '[GLOBAL]\nha_sizing = standby_fixed\nstandby_entitlement = 0.10\nstandby_vps = own\n'),
                ('independent', '[GLOBAL]\nha_sizing = independent\nstandby_vps = match_primary\n'))}
        finally:
            H.SYSTEMS, H.level, H.INSTALLED = saved
        rows = {}
        for name, run in runs.items():
            self.roots.append(run['root'])
            self.assertEqual(run['proc'].returncode, 0, run['proc'].stderr[-800:])
            rows[name] = {r['VM']: r for r in csv.DictReader(io.StringIO(run['csv']))}
        primary = rows['matched']['hanodeB']
        cycle_vps, target_vps = int(primary['Cycle VP']), int(primary['Target VP'])
        self.assertGreater(target_vps, 1)
        row = rows['matched']['hanodeA']
        self.assertEqual((int(row['Cycle VP']), int(row['Target VP'])), (cycle_vps, target_vps))
        self.assertEqual((row['Cycle EC'], row['Target EC']), ('%.2f' % (0.05 * cycle_vps), '%.2f' % (0.05 * target_vps)))
        self.assertIn('Standby VPs (standby_vps = match_primary): keeps %d VPs this cycle and %d VPs at target to match its primary hanodeB (%d and %d); '
                      'its own sizing gives 1 VP.' % (cycle_vps, target_vps, cycle_vps, target_vps), row['Action'])
        self.assertNotIn('Provisional', row['Action'])
        self.assertIn('[STANDBY_VPS_MATCHED]', row['Flags'])
        text = ' '.join(runs['matched']['log'].split())
        self.assertIn("Standby VP width: the standby whose primary's VPs are known keeps at least its primary's VPs, this cycle and at target.", text)
        self.assertIn('The VPs are no fewer than its primary needs (below).', text)
        # standby_vps = own: the fixed 0.10 on the node's own 1 VP, as before the rule; the row and the frame check say what a takeover needs.
        own = rows['own']['hanodeA']
        self.assertEqual((own['Cycle EC'], own['Cycle VP'], own['Target EC'], own['Target VP']), ('0.10', '1', '0.10', '1'))
        self.assertIn('Standby VPs (standby_vps = own): it keeps 1 VP this cycle and 1 VP at target; its primary hanodeB has %d and %d. '
                      'The VPs it lacks must be added at takeover.' % (cycle_vps, target_vps), own['Action'])
        self.assertNotIn('STANDBY_VPS', own['Flags'])
        self.assertIn("Standby VP width: 1 of the 1 standby whose primary's VPs are known keeps fewer VPs than the primary.", ' '.join(runs['own']['log'].split()))
        # The primary is sized the same with either setting.
        self.assertEqual(rows['own']['hanodeB'], primary)
        # ha_sizing = independent: standby_vps does not apply; each node is sized on its own workload.
        plain = rows['independent']['hanodeA']
        self.assertLess(int(plain['Target VP']), target_vps)
        self.assertNotIn('Standby VPs', plain['Action'])
        self.assertNotIn('STANDBY_VPS', plain['Flags'])
        self.assertNotIn('Standby VPs:', ' '.join(runs['independent']['log'].split()))

    def test_a_share_standby_keeps_its_primarys_vps_by_default(self):
        root = self.run_cycle(ON_STANDBY_FRAME, ('SYSHA1', 'SYSHA2'))
        row = P.standby_row(root)
        cycle_vps, target_vps = self.primary_vps(root)
        self.assertEqual((int(row['Cycle VP']), int(row['Target VP'])), (cycle_vps, target_vps))
        self.assertIn('Standby VPs (standby_vps = match_primary): keeps %d VPs this cycle and %d VPs at target to match its primary hanodeB' % (cycle_vps, target_vps),
                      row['Action'])
        self.assertIn('[STANDBY_VPS_MATCHED]', row['Flags'])
        role = P.load(F.outputs(root, 'SYSHA1')['plan'])['members']['hanodeA']['role']
        self.assertEqual((role['type'], role['standbyVPs']['policy'], role['standbyVPs']['basis'], role['standbyVPs']['matched']),
                         ('haStandby', 'match_primary', 'plan', True))
        # standby_vps = own for the standby itself: the VPs of its own sizing, and the row says what a takeover then needs.
        own = self.run_cycle(ON_STANDBY_FRAME + '[hanodeA]\nstandby_vps = own\n', ('SYSHA1', 'SYSHA2'))
        own_row = P.standby_row(own)
        self.assertLess(int(own_row['Target VP']), target_vps)
        self.assertEqual(own_row['Cycle EC'], row['Cycle EC'])                          # the entitlement is the share's, with either setting
        self.assertIn('Standby VPs (standby_vps = own): it keeps', own_row['Action'])
        self.assertIn('The VPs it lacks must be added at takeover.', own_row['Action'])
        self.assertNotIn('STANDBY_VPS', own_row['Flags'])

    def test_the_other_lpar_of_the_frame_is_sized_as_without_the_setting(self):
        # app1 is an ordinary LPAR on the standby's frame: the managed-system stanza does not touch it.
        with_fixed = self.run_cycle(FIXED % '0.10', ('SYSHA2', 'SYSHA1'))
        without = self.run_cycle(P.SHARE, ('SYSHA2', 'SYSHA1'))
        rows = []
        for root in (with_fixed, without):
            with open(F.outputs(root, 'SYSHA1')['csv']) as fh:
                rows.append(next(r for r in csv.DictReader(fh) if r['VM'] == 'app1'))
        self.assertEqual(rows[0], rows[1])
        self.assertNotIn('standbyPolicy', P.load(F.outputs(with_fixed, 'SYSHA1')['plan'])['members']['app1'])

    def test_an_inferred_standby_that_carries_sustained_workload_keeps_its_ordinary_sizing(self):
        # An unequal active-active pair: the larger node leads throughout, so the role evidence reads the smaller one
        # as standby; it runs at 1.3 cores all day. The fixed allocation is withheld and the node is sized as without it.
        def working(vm, t):
            if vm == 'app1':
                return 0.8
            return 3.0 if ((t < H.SWITCH) == (vm == 'hanodeA')) else 1.3
        saved = H.level
        H.level = working
        try:
            fixed = [self.run_cycle(FIXED % '0.10', order) for order in (('SYSHA2', 'SYSHA1'), ('SYSHA1', 'SYSHA2'))]
            plain = self.run_cycle('[GLOBAL]\nha_sizing = independent\n', ('SYSHA2', 'SYSHA1'))
        finally:
            H.level = saved
        rows = [P.standby_row(root) for root in fixed]
        self.assertEqual(rows[0], rows[1])
        row, ordinary = rows[0], P.standby_row(plain)
        self.assertEqual((row['Cycle EC'], row['Cycle VP']), (ordinary['Cycle EC'], ordinary['Cycle VP']))
        self.assertGreater(float(row['Cycle EC']), 1.0)
        self.assertTrue(row['Action'].startswith(ordinary['Action']), row['Action'])
        said = row['Action'][len(ordinary['Action']):].strip()
        self.assertTrue(said.startswith("Workload-bearing node; idle-standby sizing not applied. Recommendation follows this node's workload. "
                                        "Not applied: fixed standby entitlement 0.10 (its managed system's default). "
                                        'The comparison of the two nodes reads this node as the standby: kept as a diagnostic, not used for its sizing. '
                                        'Evidence: PhysC at 0.20 cores or more (15-minute medians) for 2 hours or longer without a break on '), said)
        self.assertRegex(said, r'on \d+ days; 2 needed; longest run [\d.]+ hours; all hours, its current role period from 13 Sep 2026; PhysB not collected\. '
                               r'Sustained workload is observed on both nodes of this cluster in this period\. '
                               r'Which node owns the resource groups is not verified, and no takeover requirement is stated\.$')
        self.assertIn('[STANDBY_FIXED_NOT_APPLIED]', row['Flags'])
        self.assertNotIn('[STANDBY_FIXED]', row['Flags'])
        member = P.load(F.outputs(fixed[0], 'SYSHA1')['plan'])['members']['hanodeA']
        self.assertNotEqual((member.get('role') or {}).get('type'), 'haStandbyFixed')
        policy = member['standbyPolicy']
        self.assertEqual((policy['applied'], policy['notApplied']['kind'], policy['roleSource']), (False, 'workload', 'inferred'))
        work = policy['sustainedWorkload']
        self.assertEqual((work['metric'], work['cores'], work['hours'], work['daysNeeded'], work['observed'], work['assessed'], work['bothNodes'],
                          work['physB'], work['profileHours'], work['period']), ('PhysC', 0.2, 2, 2, True, True, True, None, 'none', 'role'))
        self.assertGreaterEqual(work['days'], 7)
        self.assertIn('workload-bearing node', ' '.join(rationale(fixed[0], 'SYSHA1').split()))
        self.assertEqual((member['roleEvidence']['sizing']['treatment'], member['roleEvidence']['sizing']['withheld']), ('none', 'workload'))
        # Every node's record carries its own finding; the inferred role is left as it is (sizing eligibility only).
        proof = member['roleEvidence']
        self.assertEqual((proof['role']['inferred'], proof['role']['effective'], proof['ownWorkload']['observed'], proof['ownWorkload']['bothNodes']),
                         ('standby', 'standby', True, True))
        self.assertNotIn('busyShare', proof['ownWorkload'])
        self.assertNotIn('candidate', proof['latestPeriod'])
        partner = P.load(F.outputs(fixed[0], 'SYSHA2')['plan'])['members']['hanodeB']['roleEvidence']
        self.assertEqual((partner['role']['effective'], partner['ownWorkload']['observed']), ('active', True))

    def test_a_small_node_beside_a_large_one_is_judged_on_its_own_workload(self):
        # 0.30 cores all day beside 3.0: a tenth of the pair's consumption, and sustained workload all the same.
        def working(vm, t):
            if vm == 'app1':
                return 0.8
            return 3.0 if ((t < H.SWITCH) == (vm == 'hanodeA')) else 0.30
        saved = H.level
        H.level = working
        try:
            root = self.run_cycle(FIXED % '0.10', ('SYSHA2', 'SYSHA1'))
        finally:
            H.level = saved
        row = P.standby_row(root)
        self.assertIn('Workload-bearing node; idle-standby sizing not applied.', row['Action'])
        self.assertIn('[STANDBY_FIXED_NOT_APPLIED]', row['Flags'])
        self.assertGreater(float(row['Cycle EC']), 0.25)                           # its own workload, not 0.10

    def test_a_share_floor_is_not_laid_under_a_workload_bearing_inferred_standby(self):
        # hanodeA runs at 0.30 beside hanodeB at 3.9, with no handover: the comparison reads it as the standby, and a
        # quarter of its partner's target (about 1.0) would be laid under it. Sustained workload is observed
        # on it, so no idle-standby sizing applies: it is sized as without the policy, in the analysis and after the
        # finalisation of the cycle, in either order.
        def working(vm, t):
            if vm == 'app1':
                return 0.8
            return 0.30 if vm == 'hanodeA' else 3.9
        saved = H.level
        H.level = working
        try:
            cycles = [cycle(P.SHARE, order) for order in (('SYSHA1', 'SYSHA2'), ('SYSHA2', 'SYSHA1'))]
            plain, _, _ = cycle('[GLOBAL]\nha_sizing = independent\n', ('SYSHA1', 'SYSHA2'))
        finally:
            H.level = saved
        for root, _, _ in cycles:
            self.addCleanup(shutil.rmtree, root, True)
        self.addCleanup(shutil.rmtree, plain, True)
        ordinary = P.standby_row(plain)
        rows = []
        for root, runs, done in cycles:
            self.assertEqual([r.returncode for r in runs] + [done.returncode], [0, 0, 0], done.stderr[-600:])
            row = P.standby_row(root)                                                # after the finalisation
            rows.append((row['Cycle EC'], row['Cycle VP'], row['Action']))
            self.assertEqual((row['Cycle EC'], row['Cycle VP']), (ordinary['Cycle EC'], ordinary['Cycle VP']))
            self.assertLess(float(row['Cycle EC']), 0.85)                          # its own workload (0.76 this cycle); the floor is about 1.0
            self.assertTrue(row['Action'].startswith(ordinary['Action']), row['Action'])
            self.assertIn("Workload-bearing node; idle-standby sizing not applied. Recommendation follows this node's workload. "
                          'Not applied: standby share (25% of the target of hanodeB, the built-in default). '
                          'The comparison of the two nodes reads this node as the standby: kept as a diagnostic, not used for its sizing.', row['Action'])
            self.assertNotIn('failover', row['Action'])
            self.assertIn('[STANDBY_SHARE_NOT_APPLIED]', row['Flags'])
            member = P.load(F.outputs(root, 'SYSHA1')['plan'])['members']['hanodeA']
            self.assertNotIn('pendingRole', member)
            self.assertNotEqual((member.get('role') or {}).get('type'), 'haStandby')
            proof = member['roleEvidence']
            self.assertEqual((proof['role']['inferred'], proof['role']['effective'], proof['sizing']['treatment'], proof['sizing']['withheld'],
                              proof['sizing']['policyWithheld']), ('standby', 'standby', 'none', 'workload', 'standby_floor'))
            policy = member['standbyPolicy']
            self.assertEqual((policy['type'], policy['applied'], policy['notApplied']['kind'], policy['roleSource'], policy['sustainedWorkload']['observed']),
                             ('share', False, 'workload', 'inferred', True))
            self.assertEqual(P.registration(root, 'SYSHA1').get('pending') or [], [])   # nothing for the finalisation to set
            # It is counted with the ordinary LPARs of its frame, in the totals and in the footprint, not among the standbys.
            self.assertNotIn('estateRole', member)
            totals = P.registration(root, 'SYSHA1')['totals']
            self.assertEqual((totals['All']['Count'], (totals.get('Standby') or {}).get('Count', 0), totals['ExclStandby']['Count']), (2, 0, 2))
            with open(F.outputs(root, 'SYSHA1')['csv']) as fh:
                total = sum(float(r['Cycle EC']) for r in csv.DictReader(fh) if r['Cycle EC'])
            self.assertAlmostEqual(float(F.summary_row(root, 'SYSHA1')['Cycle EC']), total, places=2)
            footprint = P.text(os.path.join(root, 'cycle', 'cycle-footprint.txt'))
            self.assertRegex(footprint, r'SYSHA1\s+2\s')                              # both LPARs of the frame are counted
            self.assertNotRegex(footprint.split('SYSHA2')[0].split('SYSHA1')[-1], r'of which PowerHA standbys')
        self.assertEqual(rows[0], rows[1])

    def test_a_configured_standby_keeps_its_share_floor_whatever_it_runs(self):
        # The same workload with ha_role = standby: the customer's statement. The share of the partner's target is laid
        # under the node as before.
        def working(vm, t):
            if vm == 'app1':
                return 0.8
            return 0.30 if vm == 'hanodeA' else 3.9
        saved = H.level
        H.level = working
        try:
            root, runs, done = cycle('[hanodeA]\nha_role = standby\n' + P.SHARE, ('SYSHA2', 'SYSHA1'))
        finally:
            H.level = saved
        self.addCleanup(shutil.rmtree, root, True)
        self.assertEqual([r.returncode for r in runs] + [done.returncode], [0, 0, 0], done.stderr[-600:])
        row = P.standby_row(root)
        member = P.load(F.outputs(root, 'SYSHA1')['plan'])['members']['hanodeA']
        self.assertEqual((member['role']['type'], member['roleEvidence']['role']['source'], member['roleEvidence']['sizing']['treatment']),
                         ('haStandby', 'configured', 'standby_floor'))
        self.assertGreater(float(row['Cycle EC']), 0.90)                           # the floor: a quarter of about 4
        self.assertTrue(row['Action'].startswith('PowerHA standby for hanodeB (configured): 25% of its '), row['Action'])
        self.assertNotIn('Workload-bearing', row['Action'])
        self.assertNotIn('NOT_APPLIED', row['Flags'])
        self.assertNotIn('standbyPolicy', member)
        self.assertEqual(member.get('estateRole'), 'standby')                         # a configured standby is counted as one

    def test_the_finding_does_not_need_the_partners_data(self):
        # The partner's frame is not staged here: no role can be inferred, and the node's own finding is still made.
        def working(vm, t):
            return 0.8 if vm == 'app1' else 1.3
        saved = H.level
        H.level = working
        try:
            root = tempfile.mkdtemp(prefix='nfit-mgsys-')
            self.addCleanup(shutil.rmtree, root, True)
            _, last = H.build(root, True, FIXED % '0.10')
        finally:
            H.level = saved
        shutil.rmtree(os.path.join(root, 'stage', 'SYSHA2'))
        run = P.analyse(root, 'SYSHA1', last)
        self.assertEqual(run.returncode, 0, run.stderr[-800:])
        member = P.load(F.outputs(root, 'SYSHA1')['plan'])['members']['hanodeA']
        proof = member['roleEvidence']
        self.assertEqual((proof['role']['effective'], proof['reason']), ('unknown', 'no samples for hanodeB in this period'))
        self.assertEqual((proof['ownWorkload']['observed'], proof['ownWorkload']['period'], proof['ownWorkload']['bothNodes']), (True, 'whole', False))
        self.assertNotIn('standbyPolicy', member)                                     # no standby role: no standby allocation
        self.assertNotIn('STANDBY_FIXED', P.standby_row(root)['Flags'])

    def coarse_tree(self, config):
        """The two frames sampled every 15 minutes: no role can be inferred and no node's own workload can be assessed.
        A VM configuration file names hanodeA as the standby (supplementary, not timestamped)."""
        root = tempfile.mkdtemp(prefix='nfit-mgsys-')
        self.addCleanup(shutil.rmtree, root, True)
        _, last = H.build(root, True, config)
        for serial in ('SYSHA1', 'SYSHA2'):
            path = os.path.join(root, 'stage', serial, '.nfit.cache.data')
            with open(path) as fh:
                lines = fh.read().splitlines()
            kept = [lines[0]] + [line for line in lines[1:] if line[14:16] in ('00', '15', '30', '45')]
            with open(path, 'w') as fh:
                fh.write('\n'.join(kept) + '\n')
        vm_config = os.path.join(root, 'vm-config.csv')
        with open(vm_config, 'w') as fh:
            fh.write('hostname,serial,systemtype,procpool_name,procpool_id,entitledcpu,maxcpu\n'
                     'hanodeA,SYSHA1,PowerHA Standby (ACTIVE),DefaultPool,0,1.5,4\nhanodeB,SYSHA2,PowerHA Primary (ACTIVE),DefaultPool,0,1.5,4\n')
        return root, last, vm_config

    def test_a_standby_named_only_by_the_vm_configuration_keeps_its_sizing_where_its_workload_is_not_assessed(self):
        # v10 A4-1: a role from the VM configuration file does not stand in for workload evidence. With ha_role = auto the
        # fixed standby entitlement is withheld where the node's own workload could not be assessed.
        root, last, vm_config = self.coarse_tree(FIXED % '0.10')
        run = P.analyse(root, 'SYSHA1', last, '--config', vm_config)
        self.assertEqual(run.returncode, 0, run.stderr[-800:])
        member = P.load(F.outputs(root, 'SYSHA1')['plan'])['members']['hanodeA']
        proof = member['roleEvidence']
        self.assertEqual(proof['role']['effective'], 'standby')
        self.assertIn('not timestamped', proof['role']['source'])
        self.assertFalse(proof['ownWorkload']['assessed'])
        policy = member['standbyPolicy']
        self.assertEqual((policy['type'], policy['applied'], policy['notApplied']['kind']), ('fixed', False, 'evidence'))
        self.assertIn('whether this node carries workload could not be assessed', policy['notApplied']['cause'])
        self.assertIn('its standby role is not configured (ha_role = standby)', policy['notApplied']['cause'])
        row = P.standby_row(root)
        own = member['profiles'][member['planningProfile']]['currentCycle']
        self.assertEqual((float(row['Cycle EC']), int(row['Cycle VP'])), (float(own['entitlement']), int(own['VPs'])))      # its ordinary pair
        self.assertGreater(float(row['Cycle EC']), 0.10)
        self.assertIn('[STANDBY_FIXED_NOT_APPLIED]', row['Flags'])
        self.assertNotIn('[STANDBY_FIXED]', row['Flags'])
        self.assertIn('Fixed standby entitlement 0.10 (its managed system\'s default) not applied: whether this node carries workload could not be assessed',
                      row['Action'])

    def test_a_configured_standby_takes_the_fixed_figure_though_its_workload_is_not_assessed(self):
        # The customer's own statement of the role (ha_role = standby) is policy: it is applied as before.
        root, last, vm_config = self.coarse_tree(FIXED % '0.10' + '[hanodeA]\nha_role = standby\n')
        run = P.analyse(root, 'SYSHA1', last, '--config', vm_config)
        self.assertEqual(run.returncode, 0, run.stderr[-800:])
        member = P.load(F.outputs(root, 'SYSHA1')['plan'])['members']['hanodeA']
        self.assertEqual((member['roleEvidence']['role']['source'], member['standbyPolicy']['applied']), ('configured', True))
        self.assertEqual(float(P.standby_row(root)['Cycle EC']), 0.10)

    def test_a_configured_standby_keeps_the_customers_policy_and_the_mismatch_is_reported(self):
        # ha_role = standby is the customer's statement: the fixed figure is applied where it can be set, and the
        # sustained workload on the node is reported as a mismatch. The settings of the test are set for the node.
        def working(vm, t):
            if vm == 'app1':
                return 0.8
            return 0.30 if vm == 'hanodeA' else 3.0                                 # no handover: the roles hold throughout
        saved = H.level
        H.level = working
        try:
            root = self.run_cycle('[hanodeA]\nha_role = standby\nstandby_work_cores = 0.25\nstandby_work_hours = 3\nstandby_work_days = 5\n' + FIXED % '0.10',
                                  ('SYSHA2', 'SYSHA1'))
        finally:
            H.level = saved
        row = P.standby_row(root)
        member = P.load(F.outputs(root, 'SYSHA1')['plan'])['members']['hanodeA']
        policy = member['standbyPolicy']
        self.assertEqual((policy['roleSource'], policy['applied'], policy.get('workloadMismatch')), ('configured', True, True))
        self.assertEqual((policy['sustainedWorkload']['cores'], policy['sustainedWorkload']['hours'], policy['sustainedWorkload']['daysNeeded'],
                          policy['sustainedWorkload']['source']), (0.25, 3, 5, {'cores': 'lpar', 'hours': 'lpar', 'days': 'lpar'}))
        self.assertEqual(row['Cycle EC'], '0.10')
        self.assertIn('[STANDBY_FIXED]', row['Flags'])
        self.assertIn('[STANDBY_WORKLOAD_MISMATCH]', row['Flags'])
        self.assertIn('This node is configured as the standby and sustained workload is observed on it (PhysC at 0.25 cores or more (15-minute medians) '
                      'for 3 hours or longer without a break on ', row['Action'])
        self.assertIn('the fixed standby entitlement is applied as configured; check the role.', row['Action'])

    def test_a_configured_active_node_that_works_is_not_called_quiet(self):
        # Both nodes configured active; the comparison still reads the smaller one as the lesser of the two. The note
        # says what the evidence shows (it works) and does not call it a quiet node.
        def working(vm, t):
            if vm == 'app1':
                return 0.8
            return 3.0 if ((t < H.SWITCH) == (vm == 'hanodeA')) else 1.3
        saved = H.level
        H.level = working
        try:
            root = self.run_cycle('ha_role = active\n[hanodeA]\nha_role = active\n' + FIXED % '0.10', ('SYSHA2', 'SYSHA1'))
        finally:
            H.level = saved
        member = P.load(F.outputs(root, 'SYSHA1')['plan'])['members']['hanodeA']
        role = member['roleEvidence']['role']
        self.assertEqual((role['configured'], role['inferred'], role['effective'], role['source']), ('active', 'standby', 'active', 'configured'))
        self.assertTrue(role['note'].startswith('its partner leads in the comparison of the two nodes, and sustained workload is observed on this node '
                                                '(PhysC at 0.20 cores or more (15-minute medians) for 2 hours or longer without a break on '), role['note'])
        self.assertTrue(role['note'].endswith('consistent with both nodes active'), role['note'])
        self.assertNotIn('quiet', role['note'])
        self.assertNotIn('standbyPolicy', member)                                     # an active node is not a standby: no fixed figure
        self.assertNotIn('[STANDBY_FIXED', P.standby_row(root)['Flags'])

    def test_a_fixed_policy_without_an_entitlement_for_the_standby_stops_the_run(self):
        # The file check accepts another managed system's entitlement for an LPAR stanza; the standby's own frame has none.
        root = tempfile.mkdtemp(prefix='mgsys-')
        self.roots.append(root)
        _, last = H.build(root, True, '[MGSYS:ELSEWHERE]\nstandby_entitlement = 0.20\n[hanodeA]\nha_sizing = standby_fixed\n')
        run = subprocess.run(['perl', os.path.join(root, 'nfit-profile'), '--runq-perc-behavior=match', '--enddate', last,
                              '--nmondir', os.path.join(root, 'stage', 'SYSHA1')], capture_output=True, text=True, timeout=300, cwd=root)
        self.assertEqual(run.returncode, 2, run.stderr[-600:])
        self.assertIn('ha_sizing = standby_fixed applies to the standby hanodeA on managed system SYSHA1 and no standby_entitlement is set for it', run.stderr)

    def test_an_unreadable_policy_value_stops_the_run(self):
        root = tempfile.mkdtemp(prefix='mgsys-')
        self.roots.append(root)
        _, last = H.build(root, True, '[GLOBAL]\nha_sizing = sometimes\n[MGSYS:SYSHA1]\nha_peer = hanodeB\n')
        run = subprocess.run(['perl', os.path.join(root, 'nfit-profile'), '--enddate', last, '--nmondir', os.path.join(root, 'stage', 'SYSHA1')],
                             capture_output=True, text=True, timeout=120, cwd=root)
        self.assertEqual(run.returncode, 2, run.stderr[-600:])
        self.assertIn("[GLOBAL]: ha_sizing must be one of independent, standby_share, standby_fixed; 'sometimes' is not", run.stderr)
        self.assertIn("[MGSYS:SYSHA1]: 'ha_peer' is an LPAR setting", run.stderr)
        # standby_vps is a PowerHA policy too: a value that cannot be read is never replaced by the default.
        root = tempfile.mkdtemp(prefix='mgsys-')
        self.roots.append(root)
        _, last = H.build(root, True, '[GLOBAL]\nstandby_vps = primary\n')
        run = subprocess.run(['perl', os.path.join(root, 'nfit-profile'), '--enddate', last, '--nmondir', os.path.join(root, 'stage', 'SYSHA1')],
                             capture_output=True, text=True, timeout=120, cwd=root)
        self.assertEqual(run.returncode, 2, run.stderr[-600:])
        self.assertIn("[GLOBAL]: standby_vps must be one of match_primary, own; 'primary' is not", run.stderr)
        self.assertIn('no analysis was made', run.stderr)
        self.assertFalse([f for f in os.listdir(os.path.join(root, 'output')) if f.endswith('.csv')] if os.path.isdir(os.path.join(root, 'output')) else [])


if __name__ == '__main__':
    unittest.main()
