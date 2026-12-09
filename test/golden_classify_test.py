#!/usr/bin/env python3
# ==============================================================================
# Unit tests for dev/golden: the --classify listing (a changed cell outside
# the intended changes is listed even when more than 20 expected current-cycle
# cells changed before it), fresh timestamps on scratch copies, and
# capture --resume adding only the combinations a baseline lacks.
# ==============================================================================
import importlib.machinery
import importlib.util
import json
import os
import tempfile
import time
import unittest
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
GOLDEN = os.path.abspath(os.path.join(HERE, '..', 'dev', 'golden'))


def _load_golden():
    loader = importlib.machinery.SourceFileLoader('golden_harness', GOLDEN)
    spec = importlib.util.spec_from_loader('golden_harness', loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


class ClassifyCsvListing(unittest.TestCase):
    def test_unintended_cell_survives_the_listing_cap(self):
        golden = _load_golden()
        # The v10 layout: a column moved to the rationale and one added, so that
        # rVCPU_Tactical cells count as completed by the current-cycle pair.
        base = 'VM,TIER,NETT,P-99W1_rVCPU_Tactical\n' + ''.join(f'vm{i:02d},G3,0,1\n' for i in range(25)) + 'vmzz,O3,0,1\n'
        cur = ('VM,TIER,Planning Profile,P-99W1_rVCPU_Tactical\n' + ''.join(f'vm{i:02d},G3,G3-95W15,2\n' for i in range(25))
               + 'vmzz,O4,O4-90W15,1\n')
        c = golden.classify_csv(base, cur)
        self.assertEqual(c['cells'], 1)
        self.assertEqual(c['completed'], 25)
        self.assertEqual(c['cell_lines'], ['vmzz TIER: O3 -> O4'])
        self.assertEqual(len(c['completed_lines']), 20)


class _Out:
    def __init__(self):
        self.lines = []

    def say(self, text):
        self.lines.append(text)


class FigureCompare(unittest.TestCase):
    """--figures (v10 D2): what the planner is told, compared row by row whatever the layout."""

    OLD = ('VM,TIER,Hint,Planning Profile,Pattern,Current - ENT,Current - VCPU,NFIT - ENT,NFIT - VCPU,NFIT - Action,VM_Comments,'
           'G3-95W15,G3-95W15_rENT_Tactical,G3-95W15_rVCPU_Tactical\n'
           'a,G3,,G3-95W15,G,2.00,4,1.80,3,Reduce.,,1.80,1.80,3\n'
           'b,G3,,G3-95W15,G,1.00,2,1.00,2,No change.,,1.00,1.00,2\n'
           'c,G3,,G3-95W15,G,1.00,2,1.20,2,Raise.,,1.20,1.20,2\n'
           'd,G3,,G3-95W15,G,1.00,2,1.00,2,No change.,,1.00,1.00,2\n'
           'gone,G3,,G3-95W15,G,1.00,2,1.00,2,No change.,,1.00,1.00,2\n'
           '\nTotals,,,\n')
    NEW = ('VM,Role,Tier,Hint,Pattern,Planning Profile,Current EC,Current VP,Cycle EC,Cycle VP,Target EC,Target VP,Action,Flags,'
           'G3-95W15 EC,G3-95W15 VP\n'
           'a,,G3,,G,G3-95W15,2.00,4,1.80,3,1.80,3,Reduce entitlement.,,1.80,3\n'
           'b,,G3,,G,G3-95W15,1.00,2,1.00,2,1.20,2,Hold. Review VPs.,,1.20,2\n'
           'c,,G3,,G,G3-95W15,1.00,2,1.00,2,1.00,2,Hold.,,1.00,2\n'
           'd,,G3,,G,G3-95W15,1.00,2,1.00,2,1.00,2,Historic: moved.,[HISTORIC],1.00,2\n'
           'new,,G3,,G,G3-95W15,1.00,2,1.00,2,1.00,2,Hold.,,1.00,2\n')

    def test_a_renamed_title_and_an_added_name_column_are_presentation(self):
        # P99 PhysC is published as Credible Peak, and System Name is added at the end (4 December 2026).
        golden = _load_golden()
        base = 'VM,Cycle EC,P99 PhysC\nlpar1,0.50,0.31\n'
        same = golden.classify_csv(base, 'VM,Cycle EC,Credible Peak,System Name\nlpar1,0.50,0.31,FRAME-A\n')
        self.assertEqual((same['header'], same['cells']), (True, 0))
        moved = golden.classify_csv(base, 'VM,Cycle EC,Credible Peak,System Name\nlpar1,0.50,0.33,FRAME-A\n')
        self.assertEqual((moved['header'], moved['cells']), (True, 1))
        self.assertIn('Credible Peak: 0.31 -> 0.33', moved['cell_lines'][0])

    def test_layouts_are_read_as_figures(self):
        golden = _load_golden()
        old, new = golden.figure_rows(self.OLD), golden.figure_rows(self.NEW)
        self.assertEqual(set(old), {'a', 'b', 'c', 'd', 'gone'}, 'rows end at the first blank line')
        self.assertEqual((old['a']['cycleEC'], old['a']['cycleVP'], old['a']['targetEC'], old['a']['ownEC'], old['a']['ownVP']),
                         (1.8, 3, None, 1.8, None), 'the old layout publishes no Target EC and no target VPs')
        self.assertEqual((new['a']['cycleEC'], new['a']['targetVP'], new['a']['ownEC'], new['a']['ownVP']), (1.8, 3, 1.8, 3))

    def test_the_v9_layout_is_read_as_the_planner_applied_it(self):
        # The v9 CSV: no Planning Profile column, TIER names the family, NFIT - ENT left blank for its Excel formula
        # (CEILING of the planning profile to 0.05); the cycle VPs are the planning profile's tactical count.
        golden = _load_golden()
        v9 = ('VM,TIER,Hint,SystemType,Current - ENT,Current - VCPU,G3-95W15,G3-95W15_rVCPU,G3-95W15_rVCPU_Tactical,'
              'O1-99W5,O1-99W5_rVCPU,O1-99W5_rVCPU_Tactical,O3-95W15,O3-95W15_rVCPU,O3-95W15_rVCPU_Tactical,NFIT - ENT,VM_Comments\n'
              'a,G3,,,1.00,4,0.62,2,3,0.90,2,3,0.50,1,1,,\n'
              'b,O1,,PowerHA Standby,1.00,2,0.30,1,1,0.21,1,1,0.20,1,1,,\n'
              'c,O1,,,0.50,1,0.70,1,1,0.80,1,1,0.60,1,1,,\n'
              'd,,O1/2,,1.00,2,0.70,1,1,0.80,1,1,0.40,1,2,,\n'
              'e,,P,,1.00,2,0.70,1,1,0.80,1,1,0.40,1,2,,\n')
        rows = golden.figure_rows(v9)
        self.assertEqual((rows['a']['planning'], rows['a']['ownEC'], rows['a']['cycleEC'], rows['a']['cycleVP'], rows['a']['ownVP']),
                         ('G3-95W15', 0.62, 0.65, 3, 2))
        self.assertEqual(golden.planner_decision(rows['a'])['decision'], 'reduce')
        self.assertIsNone(rows['b']['cycleEC'], "a standby's figure came from its peer in the workbook: not verifiable")
        self.assertEqual((rows['c']['planning'], rows['c']['cycleEC']), ('O1-99W5', 0.8))
        self.assertEqual(golden.planner_decision(rows['c'])['decision'], 'raise')
        # No tier set: tier 3 with the Hint's time-of-day pattern (O, B), else G3, as the v9 code planned it.
        self.assertEqual((rows['d']['planning'], rows['d']['cycleEC'], rows['d']['cycleVP']), ('O3-95W15', 0.4, 2))
        self.assertEqual(rows['e']['planning'], 'G3-95W15')

    def test_the_decision_is_read_from_the_figures(self):
        golden = _load_golden()
        rows = golden.figure_rows(self.NEW)
        self.assertEqual(golden.planner_decision(rows['a'])['decision'], 'reduce')
        self.assertEqual(golden.planner_decision(rows['b']), {'decision': 'hold', 'modifiers': ['review']})
        self.assertEqual(golden.planner_decision(rows['d'])['decision'], 'historic')
        self.assertEqual(golden.planner_decision({'cycleEC': 2.0, 'cycleVP': 2, 'installedEC': 1.0, 'installedVP': 4,
                                                  'action': 'First raise the maximum of pool 7', 'flags': ''}),
                         {'decision': 'mixed', 'modifiers': ['pool prerequisite']})

    def test_only_a_rule_after_the_baseline_that_moves_the_quantity_explains_it(self):
        golden = _load_golden()
        since = {name: False for name, *_ in golden.RULES}
        since['contested level floor (B3)'] = True
        proposal = {'members': {
            # b: the target EC rose and the review modifier appeared; a later rule that moves EC is at work.
            'b': {'planningProfile': 'G3-95W15', 'profiles': {'G3-95W15': {
                'contestedFloor': {'applied': True}, 'currentCycle': {'binding': ['POOL_SIZE']}}}},
            # c: the cycle EC fell; only a rule present at the baseline is at work (context, no explanation).
            'c': {'planningProfile': 'G3-95W15', 'profiles': {'G3-95W15': {'currentCycle': {'binding': ['POOL_SIZE']}}}}}}
        f = golden.compare_figures(self.OLD, self.NEW, proposal, since)
        self.assertEqual((f['added'], f['missing'], f['historic']), (['new'], ['gone'], ['d']))
        self.assertEqual(f['unchanged'], 1, 'a: same figures and decision, wording aside')
        self.assertEqual(f['targetBasis'], {'planning profile column': 3}, 'compared on the own-workload target on both sides')
        self.assertEqual(f['roleTargets'], 0)
        by_vm = {m['vm']: m for m in f['material']}
        self.assertEqual(by_vm['b']['changes'], ['targetEC 1.0 -> 1.2', 'modifiers none -> review'])
        self.assertFalse(by_vm['b']['explained'], 'the rule on the row moves the target, not the review newly reported')
        self.assertEqual(by_vm['b']['uncovered'], ['review+'])
        self.assertEqual((by_vm['b']['rules'], by_vm['b']['context']), (['contested level floor (B3)'], ['pool maximum']))
        self.assertEqual(by_vm['c']['changes'], ['cycleEC 1.2 -> 1.0', 'targetEC 1.2 -> 1.0', 'decision raise -> hold'],
                         'a raise becoming a hold is material')
        self.assertFalse(by_vm['c']['explained'], 'a rule unchanged since the baseline is context, not an explanation')
        self.assertEqual(f['targetVPUnverifiable'], 3, 'the old layout publishes no target VPs')
        out = _Out()
        self.assertEqual(golden.report_figures(out, f, 20), 2)
        text = '\n'.join(out.lines)
        self.assertIn('UNEXPLAINED b: targetEC 1.0 -> 1.2; modifiers none -> review [not covered: review+]', text)
        self.assertIn('UNEXPLAINED c: cycleEC 1.2 -> 1.0', text)
        self.assertIn('(context: pool maximum)', text)
        self.assertIn('baseline action: Raise.', text)
        self.assertIn('newly historic: d', text)

    def test_a_rule_moves_only_its_own_quantity(self):
        golden = _load_golden()
        since = {name: True for name, *_ in golden.RULES}
        member = {'planningProfile': 'P', 'profiles': {'P': {'vpGovernor': 'usual VP range maximum (4 VPs): ...'}}}
        old = 'VM,Planning Profile,Current - ENT,Current - VCPU,NFIT - ENT,NFIT - VCPU,NFIT - Action,P\nx,P,1.00,4,1.00,4,Hold.,1.00\n'
        new = 'VM,Planning Profile,Current EC,Current VP,Cycle EC,Cycle VP,Target EC,Target VP,Action,P EC,P VP\nx,P,1.00,4,1.20,4,1.20,4,Raise.,1.20,4\n'
        f = golden.compare_figures(old, new, {'members': {'x': member}}, since)
        self.assertFalse(f['material'][0]['explained'], 'the VP range rule does not explain an entitlement change')

    def test_the_floor_at_the_supported_width_explains_an_entitlement_rise(self):
        golden = _load_golden()
        since = {name: (name.endswith('(B10)') or name.startswith('staging guard')) for name, *_ in golden.RULES}
        old = 'VM,Planning Profile,Current - ENT,Current - VCPU,NFIT - ENT,NFIT - VCPU,NFIT - Action,P\nx,P,1.00,5,0.33,5,Reduce.,0.33\n'
        new = ('VM,Planning Profile,Current EC,Current VP,Cycle EC,Cycle VP,Target EC,Target VP,Action,P EC,P VP\n'
               'x,P,1.00,5,0.61,4,0.60,3,Reduce.,0.60,3\n')

        def member(demand, range_maximum=2, binding=('RATIO_GUARD',)):
            width = {'state': 'targetAboveUsualRange', 'target': 3, 'poolSize': 120, 'guaranteeDemand': demand, 'capped': False}
            if range_maximum is not None:
                width['rangeMaximum'] = range_maximum
            return {'members': {'x': {'planningProfile': 'P', 'profiles': {'P': {
                'vpGovernor': 'peak-throughput protection (above the usual VP range maximum of 2 VPs)',
                'widthAboveRange': width, 'tierFloor': {'floor': 0.58, 'demand': demand, 'withheld': False},
                'currentCycle': {'binding': list(binding)}}}}}}
        m = golden.compare_figures(old, new, member(2.03), since)['material'][0]
        self.assertEqual(m['changes'], ['cycleEC 0.33 -> 0.61', 'cycleVP 5.0 -> 4.0', 'targetEC 0.33 -> 0.6'])
        self.assertTrue(m['explained'], 'the floor could not be met at 2 VPs (2.03 > 2.00) and is met at the supported width')
        self.assertEqual(m['rules'], ['usual VP range advisory (B10)', 'pool-borrowing floor at the supported VP width (B10)',
                                      'staging guard (VP:EC ratio)'], 'the staging guard stays visible for the cycle EC')
        self.assertIn("tier's pool-borrowing floor", m['context'])
        self.assertFalse(golden.compare_figures(old, new, member(1.90), since)['material'][0]['explained'],
                         'a floor feasible at the range maximum was not moved by B10')
        self.assertFalse(golden.compare_figures(old, new, member(2.03, range_maximum=None), since)['material'][0]['explained'],
                         'without the usual range maximum the earlier width cannot be established')
        self.assertFalse(golden.compare_figures(old, new, member(2.03, binding=()), since)['material'][0]['explained'],
                         'the interaction explains the own-workload target, not the cycle EC')
        # The same evidence with the target falling: the floor at a wider reach cannot lower the entitlement.
        down = 'VM,Planning Profile,Current - ENT,Current - VCPU,NFIT - ENT,NFIT - VCPU,NFIT - Action,P\nx,P,1.00,5,0.70,5,Reduce.,0.70\n'
        m = golden.compare_figures(down, new, member(2.03), since)['material'][0]
        self.assertIn('targetEC 0.7 -> 0.6', m['changes'])
        self.assertFalse(m['explained'], 'an own-workload target decrease is not explained by the floor')

    OLD_HEAD = 'VM,Planning Profile,Current - ENT,Current - VCPU,NFIT - ENT,NFIT - VCPU,NFIT - Action,P\n'
    NEW_HEAD = 'VM,Planning Profile,Current EC,Current VP,Cycle EC,Cycle VP,Target EC,Target VP,Action,P EC,P VP\n'
    RULE = '#' * 70

    def _logs(self, base_lines, cur_lines):
        """A baseline and a current rationale with one LPAR x on planning profile P."""
        base = '\n'.join([self.RULE, '# Rationale for VM: x', self.RULE, 'Profile Processed    : Q (other)', 'other profile',
                          'Profile Processed    : P (planning)'] + base_lines + [''])
        cur = '\n'.join([self.RULE, '# 5. LPAR Detail: x', self.RULE] + cur_lines + [''])
        return base, cur

    def _since(self, golden, *prefixes):
        return {name: any(name.startswith(p) for p in prefixes) for name, *_ in golden.RULES}

    def test_the_baseline_rationale_is_evidence_for_a_floor_that_was_infeasible(self):
        golden = _load_golden()
        old = self.OLD_HEAD + 'x,P,6.00,20,1.00,20,Reduce.,0.75\n'
        new = self.NEW_HEAD + 'x,P,6.00,20,8.60,19,8.60,9,Raise.,8.60,9\n'
        base, cur = self._logs(['  - Tier Guarantee Floor (dispatch budget)             : N/A cores',
                                '      Basis                                           : INFEASIBLE WIDTH: applicable demand 8.82',
                                '  - Recommended VCPUs (rVCPU)                          : 2 virtual processors',
                                '  - VP reduction safety                                : BLOCK',
                                '    Evidence                                            : strategic guarantee invariant failed; more'], [])
        member = {'planningProfile': 'P', 'profiles': {'P': {'recommendedVPs': 9, 'tierFloor': {'floor': 8.56, 'withheld': False},
                                                             'currentCycle': {'binding': []}}}}
        since = self._since(golden, 'usual VP range', 'pool-borrowing floor at the supported')
        m = golden.compare_figures(old, new, {'members': {'x': member}}, since, base, cur)['material'][0]
        self.assertTrue(m['explained'], m)
        self.assertTrue(m['follows'], 'this cycle sets the target itself, with no cycle limit: it follows the target')
        self.assertEqual(m['rules'], ['usual VP range advisory (B10)', 'pool-borrowing floor at the supported VP width (B10)'])
        # Without the baseline's record the saved plan alone does not show it.
        m = golden.compare_figures(old, new, {'members': {'x': member}}, since)['material'][0]
        self.assertEqual((m['explained'], m['uncovered']), (False, ['cycleEC', 'cycleVP', 'targetEC']))
        # A cycle EC that is not the target needs its own rule.
        staged = self.NEW_HEAD + 'x,P,6.00,20,5.41,19,8.60,9,Reduce.,8.60,9\n'
        m = golden.compare_figures(old, staged, {'members': {'x': member}}, since, base, cur)['material'][0]
        self.assertEqual(m['uncovered'], ['cycleEC'])

    def test_the_removed_maxcpu_limits_explain_only_their_own_changes(self):
        golden = _load_golden()
        since = self._since(golden, 'MaxCPU sanity', 'micro-partition VP width', 'floor iterated')
        # The sanity limit: the baseline cut 3.18 to 3.00; the target and this cycle rise, with a VP to carry it.
        base, cur = self._logs(['  - Limited by MaxCPU Sanity Check?                    : True'], [])
        old = self.OLD_HEAD + 'x,P,2.00,2,3.00,3,Raise.,3.00\n'
        new = self.NEW_HEAD + 'x,P,2.00,2,3.18,4,3.18,7,Raise.,3.18,7\n'
        member = {'planningProfile': 'P', 'profiles': {'P': {'currentCycle': {'binding': ['VP_WIDTH']}}}}
        m = golden.compare_figures(old, new, {'members': {'x': member}}, since, base, cur)['material'][0]
        self.assertEqual((m['explained'], m['rules']), (True, ['MaxCPU sanity limit removed from the target (F14)']))
        lower = self.NEW_HEAD + 'x,P,2.00,2,2.90,3,2.90,7,Raise.,2.90,7\n'
        self.assertFalse(golden.compare_figures(old, lower, {'members': {'x': member}}, since, base, cur)['material'][0]['explained'],
                         'removing a limit cannot lower the target')
        # The micro-partition width: a review of 2 VPs newly reported where the baseline held the range at MaxCPU 1.
        base, cur = self._logs(['  - LPAR MaxCPU (from VM config)                       : 1.00 cores',
                                '      * Virtual Processor Range (from rENT_P=0.14 cores): min 1 VPs, max 1 VPs'], [])
        old = self.OLD_HEAD + 'x,P,0.50,1,0.14,1,Reduce entitlement 0.50 to 0.14.,0.14\n'
        new = self.NEW_HEAD + 'x,P,0.50,1,0.14,1,0.14,2,Reduce entitlement 0.50 to 0.14. Review a VP increase to 2 (run-queue dispatch width).,0.14,2\n'
        member = {'planningProfile': 'P', 'profiles': {'P': {'currentCycle': {'binding': [], 'reviewVPs': 2}}}}
        m = golden.compare_figures(old, new, {'members': {'x': member}}, since, base, cur)['material'][0]
        self.assertEqual((m['changes'], m['explained']), (['modifiers none -> review'], True))
        wide = {'planningProfile': 'P', 'profiles': {'P': {'currentCycle': {'binding': [], 'reviewVPs': 4}}}}
        self.assertFalse(golden.compare_figures(old, new, {'members': {'x': wide}}, since, base, cur)['material'][0]['explained'],
                         'a review beyond the micro-partition width is not that rule')
        # The iteration: the baseline began at 1 VP (MaxCPU 1) and carried 0.75 to 2 VPs; the run begins at 2.
        base, cur = self._logs(['  - LPAR MaxCPU (from VM config)                       : 1.00 cores',
                                '      Entitlement / VP pair (before -> after)         : Ent 0.2232 / 1 VPs -> Ent 0.7500 / 2 VPs'],
                               ['      Entitlement / VP pair (before -> after) : Ent 0.2232 / 2 VPs -> Ent 0.5500 / 2 VPs'])
        old = self.OLD_HEAD + 'x,P,0.80,1,0.75,1,Reduce.,0.75\n'
        new = self.NEW_HEAD + 'x,P,0.80,1,0.72,1,0.55,2,Reduce.,0.55,2\n'
        member = {'planningProfile': 'P', 'profiles': {'P': {'currentCycle': {'binding': ['TIER_FLOOR']}}}}
        since["cut limited by the tier's pool-borrowing limit at this cycle's VPs (step 3b)"] = True
        m = golden.compare_figures(old, new, {'members': {'x': member}}, since, base, cur)['material'][0]
        self.assertEqual((m['explained'], m['rules']), (True, ['floor iterated from the width no longer held at MaxCPU (F14)',
                                                               "cut limited by the tier's pool-borrowing limit at this cycle's VPs (step 3b)"]))

    def test_the_width_reference_and_the_pool_prerequisite(self):
        golden = _load_golden()
        since = self._since(golden, 'dispatch width reference', 'pool raised before')
        base, cur = self._logs([], ['  - Dispatch width reference               : raised 0.1290 -> 0.7500 cores'])
        old = self.OLD_HEAD + 'x,P,0.83,1,0.13,1,Reduce.,0.13\n'
        new = self.NEW_HEAD + 'x,P,0.83,1,0.75,1,0.75,2,Reduce.,0.75,2\n'
        member = {'planningProfile': 'P', 'profiles': {'P': {'currentCycle': {'binding': []}}}}
        m = golden.compare_figures(old, new, {'members': {'x': member}}, since, base, cur)['material'][0]
        self.assertEqual((m['explained'], m['follows']), (True, True))
        other = self.NEW_HEAD + 'x,P,0.83,1,0.60,1,0.60,2,Reduce.,0.60,2\n'
        self.assertFalse(golden.compare_figures(old, other, {'members': {'x': member}}, since, base, cur)['material'][0]['explained'],
                         'the target is not the figure the reference raised to')
        # The pool prerequisite: explained where the member's entitlement rises this cycle behind the pool increase.
        first = 'First raise the maximum of pool 9 from 12 to at least 14 processing units (check licensing). Raise entitlement 1.00 to 2.10.'
        old = self.OLD_HEAD + 'x,P,1.00,3,2.10,3,Raise entitlement 1.00 to 2.10.,2.10\n'
        new = self.NEW_HEAD + f'x,P,1.00,3,2.10,3,2.10,3,{first},2.10,3\n'
        member = {'planningProfile': 'P', 'published': {'action': first}, 'profiles': {'P': {'currentCycle': {'binding': []}}}}
        m = golden.compare_figures(old, new, {'members': {'x': member}}, since)['material'][0]
        self.assertEqual((m['changes'], m['explained']), (['modifiers none -> pool prerequisite'], True))
        held = self.NEW_HEAD + f'x,P,1.00,3,1.00,3,2.10,3,{first},2.10,3\n'
        m = golden.compare_figures(old, held, {'members': {'x': member}}, since)['material'][0]
        self.assertFalse(m['explained'], 'an entitlement that does not rise this cycle does not wait for the pool')

    def test_a_vios_pair_explains_the_review_it_states_or_withdraws(self):
        golden = _load_golden()
        since = self._since(golden, 'VIOS pair sizing')
        old = self.OLD_HEAD + 'x,P,6.00,8,7.85,8,Raise entitlement 6.00 to 7.85. Review a VP increase to 9 (combined VIOS width).,3.30\n'
        new = self.NEW_HEAD + 'x,P,6.00,8,4.55,6,4.55,5,Reduce entitlement 6.00 to 4.55 and VPs 8 to 6.,3.30,4\n'
        member = {'planningProfile': 'P', 'role': {'type': 'viosPair'}, 'profiles': {'P': {'currentCycle': {'binding': []}}}}
        m = golden.compare_figures(old, new, {'members': {'x': member}}, since)['material'][0]
        self.assertIn('modifiers review -> none', m['changes'])
        self.assertTrue(m['explained'], m)
        plain = {'planningProfile': 'P', 'profiles': {'P': {'currentCycle': {'binding': []}}}}
        self.assertFalse(golden.compare_figures(old, new, {'members': {'x': plain}}, since)['material'][0]['explained'])

    def test_a_lower_entitlement_is_the_witness_s_only_where_the_plan_shows_it(self):
        golden = _load_golden()
        since = self._since(golden, 'recurring served work', 'entitlement at the wider target')
        old = self.OLD_HEAD + 'x,P,6.00,20,1.90,10,Reduce.,1.90\n'
        new = self.NEW_HEAD + 'x,P,6.00,20,0.43,10,0.43,10,Reduce.,0.43,10\n'

        def member(without):
            return {'planningProfile': 'P', 'profiles': {'P': {'entitlement': 0.43, 'recommendedVPs': 10, 'currentCycle': {'binding': []},
                    'episodeWitness': {'raisedTarget': True, 'withoutWitness': {'entitlement': without, 'VPs': 5}}}}}
        m = golden.compare_figures(old, new, {'members': {'x': member(1.90)}}, since)['material'][0]
        self.assertTrue(m['explained'], m)
        self.assertIn('entitlement at the wider target of recurring served work', m['rules'])
        m = golden.compare_figures(old, new, {'members': {'x': member(0.43)}}, since)['material'][0]
        self.assertEqual((m['explained'], m['uncovered']), (False, ['cycleEC', 'targetEC']),
                         'without the witness the entitlement was the same: the fall has another cause')

    def test_runs_are_kept_and_read_back_and_historic_rows_checked(self):
        golden = _load_golden()
        with tempfile.TemporaryDirectory() as tmp:
            keep = Path(tmp) / 'c1'
            res = {'outputs': {'csv': 'VM\nx\n', 'log': 'rationale\n'}, 'seconds': [12.5], 'proposal': {'members': {'x': {}}}}
            golden.keep_run(keep, 'frame', 'windowed', res)
            self.assertEqual(golden.kept_run(keep, 'frame', 'windowed'), res)
            self.assertIsNone(golden.kept_run(keep, 'frame', 'forensic'))
        proposal = {'members': {'gone': {'lastSampled': '2026-09-12'}, 'here': {'lastSampled': '2026-10-31'}, 'unknown': {}}}
        self.assertEqual(golden.historic_check(['gone', 'here', 'unknown'], proposal, '2026-10-31'),
                         {'confirmed': 1, 'unconfirmed': ['here', 'unknown']})

    def test_a_role_rule_does_not_explain_the_own_workload_target(self):
        golden = _load_golden()
        since = {name: True for name, *_ in golden.RULES}
        member = {'planningProfile': 'P', 'role': {'type': 'haStandby'}, 'profiles': {'P': {}}}
        old = 'VM,Planning Profile,Current - ENT,Current - VCPU,NFIT - ENT,NFIT - VCPU,NFIT - Action,P\nx,P,1.00,4,0.25,1,Reduce.,0.07\n'
        new = ('VM,Planning Profile,Current EC,Current VP,Cycle EC,Cycle VP,Target EC,Target VP,Action,P EC,P VP\n'
               'x,P,1.00,4,0.25,1,0.25,1,Reduce.,0.09,1\n')
        f = golden.compare_figures(old, new, {'members': {'x': member}}, since)
        self.assertEqual(f['roleTargets'], 1, 'the standby floor is published apart from the own-workload target')
        self.assertEqual(f['material'][0]['changes'], ['targetEC 0.07 -> 0.09'])
        self.assertFalse(f['material'][0]['explained'], "the standby's sizing does not move its own-workload target")

    def test_an_lpar_detail_block_under_either_title(self):
        golden = _load_golden()
        rule = '#' * 70
        log = '\n'.join(['intro', rule, '# Rationale for VM: x', rule, 'x line 1', 'x line 2', rule,
                         '# 5. LPAR Detail: y', rule, 'y line', ''])
        block = golden.lpar_detail(log, 'x')
        self.assertTrue(block.startswith(rule + '\n# Rationale for VM: x'))
        self.assertIn('x line 2', block)
        self.assertNotIn('y line', block)
        self.assertIn('y line', golden.lpar_detail(log, 'y'))
        self.assertEqual(golden.lpar_detail(log, 'z'), '')

    def test_the_v10_measurement_rules_explain_only_where_the_plan_shows_them(self):
        golden = _load_golden()
        since = self._since(golden, "profile hours on the site", "entitlement on the credible peak", "VP floor set by",
                            'growth trend over', 'falling trend', 'pooled Base PhysC', 'smoothing restart')
        old = self.OLD_HEAD + 'x,P,1.00,2,1.00,2,Hold.,1.00\n'
        rise = self.NEW_HEAD + 'x,P,1.00,2,1.20,2,1.20,2,Raise.,1.20,2\n'
        fall = self.NEW_HEAD + 'x,P,1.00,2,0.90,2,0.90,2,Reduce.,0.90,2\n'
        vp = self.NEW_HEAD + 'x,P,1.00,2,1.00,3,1.00,3,Raise VPs.,1.00,3\n'

        def plan(**profile):
            profile.setdefault('currentCycle', {'binding': []})
            return {'members': {'x': {'planningProfile': 'P', 'profiles': {'P': profile}}}}

        def explained(new, proposal, base='', cur=''):
            return golden.compare_figures(old, new, proposal, since, base, cur)['material'][0]

        # An all-hours profile with no growth and no applied estimator: no v10 measurement rule is at work.
        all_hours = plan(baseAnalysis={'growth': {'method': 'none'}, 'hours': {'text': 'all hours'}},
                         peakHours={'entitlement': {'view': 'Peak_P-99W1', 'hours': 'all hours'},
                                    'vpFloor': {'governing': 'all hours', 'profileHoursVPs': 2, 'allHoursVPs': 3}},
                         baseEstimator={'applied': False})
        self.assertFalse(explained(rise, all_hours)['explained'])
        self.assertFalse(explained(vp, all_hours)['explained'], 'the all-hours peak set the VP floor before step 3 as well')
        # Online hours on the site clock move what the profile reads, either way.
        online = plan(baseAnalysis={'growth': {'method': 'none'}, 'hours': {'text': 'online hours (08:00-17:00 SAST)'}})
        self.assertTrue(explained(fall, online)['explained'])
        # A falling trend that no longer lowers the profile raises the target, never lowers it.
        falling = plan(baseAnalysis={'growth': {'method': 'sen_slope_falling', 'applied': 0}, 'hours': {'text': 'all hours'}})
        m = explained(rise, falling)
        self.assertTrue(m['explained'], m)
        self.assertIn('falling trend no longer lowers the profile (v10 step 5)', m['rules'])
        self.assertFalse(explained(fall, falling)['explained'])
        # The trend over operating days moves it either way.
        trend = plan(baseAnalysis={'growth': {'method': 'sen_slope', 'applied': 0.05, 'operatingDays': {'kept': 80, 'leftOut': 1}},
                                   'hours': {'text': 'all hours'}})
        self.assertTrue(explained(fall, trend)['explained'])
        # The profile's own hours above the all-hours VP floor raise the VP target.
        floor = plan(peakHours={'entitlement': {'view': 'Peak_P-99W1@online', 'hours': 'online hours'},
                                'vpFloor': {'governing': 'profile hours', 'profileHoursVPs': 3, 'allHoursVPs': 2}})
        self.assertTrue(explained(vp, floor)['explained'])
        self.assertTrue(explained(fall, floor)['explained'], "the entitlement read the peak of the profile's own hours")
        # An applied pooled estimator moves the target; a shadow does not.
        self.assertTrue(explained(fall, plan(baseEstimator={'applied': True, 'value': 1.0}))['explained'])
        self.assertFalse(explained(fall, plan(baseEstimator={'applied': False, 'value': 1.0}))['explained'])
        # The smoothing: only a measured Base PhysC moved by at most 2% between the two rationales.
        def logs(before, after):
            base = '\n'.join([self.RULE, '# Rationale for VM: x', self.RULE, 'Profile Processed    : P (planning)',
                               f'  - Initial Base PhysC (pre-growth)        : {before:.4f} cores', ''])
            cur = '\n'.join([self.RULE, '# 5. LPAR Detail: x', self.RULE, 'Profile Processed    : Q (other)',
                              '  - Initial Base PhysC (pre-growth)        : 9.0000 cores', 'Profile Processed    : P (planning)',
                              f'  - Initial Base PhysC (pre-growth)        : {after:.4f} cores', ''])
            return base, cur
        small = self.NEW_HEAD + 'x,P,1.00,2,1.01,2,1.01,2,Raise.,1.01,2\n'
        self.assertTrue(golden.compare_figures(old, small, all_hours, since, *logs(1.0, 1.015))['material'][0]['explained'])
        self.assertFalse(golden.compare_figures(old, small, all_hours, since, *logs(1.0, 1.05))['material'][0]['explained'])
        self.assertFalse(golden.compare_figures(old, small, all_hours, since, *logs(1.0, 1.0))['material'][0]['explained'],
                         'an unchanged measurement does not explain a changed figure')
        self.assertFalse(golden.compare_figures(old, small, all_hours, since)['material'][0]['explained'],
                         'without both rationales there is no evidence')

    def test_a_raised_fixed_standby_explains_its_role_figures(self):
        golden = _load_golden()
        since = self._since(golden, 'fixed standby raised')
        old = self.OLD_HEAD + 'x,P,0.50,4,0.30,4,Reduce.,0.30\n'
        new = self.NEW_HEAD + 'x,P,0.50,4,0.20,4,0.20,4,Reduce.,0.30,4\n'
        raised = {'members': {'x': {'planningProfile': 'P', 'role': {'type': 'haStandbyFixed', 'raised': {'entitlement': 0.20, 'VPs': 4}},
                                    'profiles': {'P': {'currentCycle': {'binding': []}}}}}}
        m = golden.compare_figures(old, new, raised, since)['material'][0]
        self.assertTrue(m['explained'], m)
        self.assertEqual(m['rules'], ['fixed standby raised to the minimum for its VP width (R5)'])
        plain = {'members': {'x': {'planningProfile': 'P', 'role': {'type': 'haStandbyFixed'}, 'profiles': {'P': {'currentCycle': {'binding': []}}}}}}
        self.assertFalse(golden.compare_figures(old, new, plain, since)['material'][0]['explained'])

    def test_a_pattern_read_on_the_site_clock_and_a_vp_target_that_follows_the_entitlement(self):
        golden = _load_golden()
        since = self._since(golden, 'planning pattern read', 'growth trend over')
        head = 'VM,Planning Profile,Current EC,Current VP,Cycle EC,Cycle VP,Target EC,Target VP,Action,O3-95W15 EC,O3-95W15 VP,G3-95W15 EC,G3-95W15 VP\n'
        old = head + 'x,O3-95W15,6.00,20,2.71,10,0.95,3,Reduce.,0.95,3,0.65,5\n'
        new = head + 'x,G3-95W15,6.00,20,2.71,10,0.65,5,Reduce.,0.95,3,0.65,5\n'
        plan = {'members': {'x': {'planningProfile': 'G3-95W15', 'profiles': {'G3-95W15': {'currentCycle': {'binding': ['RATIO_GUARD']}}}}}}
        m = golden.compare_figures(old, new, plan, since)['material'][0]
        self.assertTrue(m['explained'], m)
        self.assertEqual(m['rules'], ["planning pattern read on the site's clock (v10 step 1a)"])
        same = head + 'x,O3-95W15,6.00,20,2.71,10,0.65,5,Reduce.,0.65,5,0.65,5\n'
        self.assertFalse(golden.compare_figures(old, same, plan, since)['material'][0]['explained'], 'the same pattern on both sides')
        # Growth raises the entitlement target; the delivery floor raises the VP target with it.
        old = self.OLD_HEAD.replace('NFIT - Action,P', 'NFIT - Action,Target EC,Target VP,P') + 'x,P,3.50,4,1.90,4,Reduce.,1.90,2,1.90\n'
        new = self.NEW_HEAD + 'x,P,3.50,4,2.16,4,2.16,3,Reduce.,2.16,3\n'

        def grown(governor):
            return {'members': {'x': {'planningProfile': 'P', 'profiles': {'P': {
                'vpGovernor': governor, 'currentCycle': {'binding': []},
                'baseAnalysis': {'growth': {'method': 'sen_slope', 'applied': 0.35, 'operatingDays': {'kept': 23, 'leftOut': 0}},
                                 'hours': {'text': 'all hours'}}}}}}}
        m = golden.compare_figures(old, new, grown('entitlement delivery floor'), since)['material'][0]
        self.assertTrue(m['explained'], m)
        self.assertTrue(m['vpFollows'])
        self.assertFalse(golden.compare_figures(old, new, grown('peak-throughput protection'), since)['material'][0]['explained'],
                         'a VP target set by another witness does not follow the entitlement')

    def test_the_p_peak_rule_explains_p_rows_vios_partners_and_following_standbys(self):
        golden = _load_golden()
        since = self._since(golden, 'P sized on the highest')
        head = 'VM,Planning Profile,Current EC,Current VP,Cycle EC,Cycle VP,Target EC,Target VP,Action,P-99W1 EC,P-99W1 VP\n'
        online = {'peakSelection': {'selected': {'view': 'Peak_P-99W1@online+no-weekends'}}, 'currentCycle': {'binding': []}}
        all_hours = {'peakSelection': {'selected': {'view': 'Peak_P-99W1'}}, 'currentCycle': {'binding': []}}
        old = head + 'p,P-99W1,6.00,12,6.52,12,6.52,7,Raise.,6.52,7\n'
        new = head + 'p,P-99W1,6.00,12,6.55,12,6.85,7,Raise.,6.85,7\n'
        plan = lambda profile: {'members': {'p': {'planningProfile': 'P-99W1', 'profiles': {'P-99W1': profile}}}}
        m = golden.compare_figures(old, new, plan(online), since)['material'][0]
        self.assertTrue(m['explained'], m)
        self.assertEqual(m['rules'], ['P sized on the highest eligible credible peak (P peak rule)'])
        self.assertFalse(golden.compare_figures(old, new, plan(all_hours), since)['material'][0]['explained'],
                         'P sized on all hours: the rule is not at work')
        # A VIOS pair sized on the larger member: the member on all hours moves with its partner.
        old = head + 'v1,P-99W1,4.00,8,4.38,8,4.38,5,Hold.,4.38,5\nv2,P-99W1,4.00,8,4.38,8,4.38,5,Hold.,4.38,5\n'
        new = head + 'v1,P-99W1,4.00,8,4.55,8,4.55,5,Raise.,4.38,5\nv2,P-99W1,4.00,8,4.55,8,4.55,5,Raise.,4.55,5\n'
        pair = {'members': {'v1': {'planningProfile': 'P-99W1', 'role': {'type': 'viosPair', 'partners': ['v2']}, 'profiles': {'P-99W1': all_hours}},
                            'v2': {'planningProfile': 'P-99W1', 'role': {'type': 'viosPair', 'partners': ['v1']}, 'profiles': {'P-99W1': online}}}}
        f = golden.compare_figures(old, new, pair, since)
        self.assertEqual([m['explained'] for m in f['material']], [True, True], 'the partner\'s P explains the pair')
        # A standby on 25% of its primary's target follows it; one whose target moved otherwise does not.
        head = 'VM,Planning Profile,Current EC,Current VP,Cycle EC,Cycle VP,Target EC,Target VP,Action,G1-99W5 EC,G1-99W5 VP\n'
        old = head + 's,G1-99W5,6.31,15,6.31,15,2.92,3,PowerHA standby for p: 25% of its 11.66 target = 2.92 entitlement.,1.00,2\n'
        new = head + 's,G1-99W5,6.31,15,6.31,15,3.18,4,PowerHA standby for p: 25% of its 12.70 target = 3.18 entitlement.,1.00,2\n'
        standby = {'members': {'s': {'planningProfile': 'G1-99W5', 'profiles': {'G1-99W5': {'currentCycle': {'binding': []}}},
                                     'role': {'type': 'haStandby', 'share': 0.25, 'primary': 'p', 'primaryTarget': {'entitlement': 12.7}}}}}
        m = golden.compare_figures(old, new, standby, since)['material'][0]
        self.assertTrue(m['explained'], m)
        self.assertTrue(m['standbyFollows'])
        odd = new.replace('3.18,4,', '3.40,4,')
        self.assertFalse(golden.compare_figures(old, odd, standby, since)['material'][0]['explained'], 'not the share of the new primary target')

    def test_growth_that_holds_the_vp_step_explains_the_cycle_vps(self):
        golden = _load_golden()
        since = self._since(golden, 'growth trend over', 'VP reduction held a step')
        head = 'VM,Planning Profile,Current EC,Current VP,Cycle EC,Cycle VP,Target EC,Target VP,Action,G3-95W15 EC,G3-95W15 VP\n'
        old = head + 'x,G3-95W15,10.00,15,4.83,10,4.83,7,Reduce.,4.83,7\n'
        new = head + 'x,G3-95W15,10.00,15,6.51,14,6.00,7,Reduce.,6.00,7\n'
        plan = {'members': {'x': {'planningProfile': 'G3-95W15', 'profiles': {'G3-95W15': {
            'currentCycle': {'binding': ['RATIO_GUARD']},
            'baseAnalysis': {'growth': {'method': 'sen_slope', 'applied': 1.1992, 'operatingDays': {'kept': 83, 'leftOut': 1}}}}}}}}
        since['staging guard (VP:EC ratio)'] = True
        cur = '\n'.join([self.RULE, '# 5. LPAR Detail: x', self.RULE, '    Basis : CAUTION: limited to 1 VP this cycle (positive growth',
                          '            adjustment 1.20 cores); immediate pair validated', ''])
        m = golden.compare_figures(old, new, plan, since, '', cur)['material'][0]
        self.assertTrue(m['explained'], m)
        self.assertIn('VP reduction held a step by growth over operating days (v10 step 5)', m['rules'])
        self.assertFalse(golden.compare_figures(old, new, plan, since, '', '')['material'][0]['explained'], 'without the rationale, no evidence')

    def test_rules_since_reads_git(self):
        golden = _load_golden()
        since = golden.rules_since('HEAD')
        self.assertEqual(set(since), {name for name, *_ in golden.RULES})
        self.assertTrue(all(v in (True, False, None) for v in since.values()))


class ScratchCopies(unittest.TestCase):
    def test_configuration_copies_get_fresh_timestamps(self):
        golden = _load_golden()
        with tempfile.TemporaryDirectory() as tmp:
            src, dst = Path(tmp, 'src'), Path(tmp, 'dst')
            src.mkdir()
            (src / 'nfit.profiles.cfg').write_text('x')
            (src / 'influxdb.conf').write_text('secret')
            old = time.time() - 30 * 86400
            os.utime(src / 'nfit.profiles.cfg', (old, old))
            golden.copy_nfit_config(src, dst)
            self.assertGreater((dst / 'nfit.profiles.cfg').stat().st_mtime, time.time() - 3600)
            self.assertFalse((dst / 'influxdb.conf').exists())


class CaptureResume(unittest.TestCase):
    def test_only_the_missing_combination_is_captured(self):
        golden = _load_golden()
        with tempfile.TemporaryDirectory() as tmp:
            root, stage = Path(tmp, 'golden'), Path(tmp, 'stage')
            (stage / 'sysA').mkdir(parents=True)
            dest = root / 'base'
            (dest / 'frozen' / 'etc').mkdir(parents=True)
            (dest / 'results' / 'sysA' / 'decay-states').mkdir(parents=True)
            (dest / 'results' / 'sysA' / 'decay-states' / 'ERROR.txt').write_text('cached run failed')
            meta = {'name': 'base', 'stage_dir': str(stage), 'enddate': '2026-10-31',
                    'runs': ['forensic', 'decay-states'],
                    'systems': {'sysA': {'data_identity': 'ID', 'runs': {'forensic': {'csv': 'f'}}}}}
            (dest / 'meta.json').write_text(json.dumps(meta))
            calls = []
            golden.GOLDEN_ROOT = root
            golden.data_identity = lambda sysdir: 'ID'
            golden.perl_env = lambda: {}

            def fake_execute(system, sysdir, run, enddate, exe_src, etc_src, env, **kw):
                calls.append((system, run, enddate, exe_src))
                return {'outputs': {'csv': 'c\n', 'log': 'l\n'}}
            golden.execute = fake_execute
            out = _Out()
            self.assertEqual(golden.resume_capture('base', out), 0)
            self.assertEqual(calls, [('sysA', 'decay-states', '2026-10-31', dest / 'frozen')])
            stored = json.loads((dest / 'meta.json').read_text())
            self.assertEqual(sorted(stored['systems']['sysA']['runs']), ['decay-states', 'forensic'])
            self.assertEqual(stored['systems']['sysA']['runs']['forensic'], {'csv': 'f'})
            rdir = dest / 'results' / 'sysA' / 'decay-states'
            self.assertFalse((rdir / 'ERROR.txt').exists())
            self.assertEqual((rdir / 'decay-states.csv').read_text(), 'c\n')
            # A second resume finds nothing to do.
            calls.clear()
            self.assertEqual(golden.resume_capture('base', _Out()), 0)
            self.assertEqual(calls, [])

    def test_changed_data_is_not_resumed(self):
        golden = _load_golden()
        with tempfile.TemporaryDirectory() as tmp:
            root, stage = Path(tmp, 'golden'), Path(tmp, 'stage')
            (stage / 'sysA').mkdir(parents=True)
            dest = root / 'base'
            (dest / 'frozen').mkdir(parents=True)
            meta = {'name': 'base', 'stage_dir': str(stage), 'enddate': '2026-10-31', 'runs': ['forensic'],
                    'systems': {'sysA': {'data_identity': 'OLD', 'runs': {}}}}
            (dest / 'meta.json').write_text(json.dumps(meta))
            golden.GOLDEN_ROOT = root
            golden.data_identity = lambda sysdir: 'NEW'
            golden.perl_env = lambda: {}
            golden.execute = lambda *a, **k: self.fail('must not run')
            out = _Out()
            self.assertEqual(golden.resume_capture('base', out), 1)
            self.assertTrue(any('not resumed' in line for line in out.lines))


class ProfileArgs(unittest.TestCase):
    def test_extra_options_and_reserved_ones(self):
        golden = _load_golden()
        self.assertEqual(golden.parse_profile_args('--no-cut-protection --pool-exposure'),
                         ['--no-cut-protection', '--pool-exposure'])
        self.assertEqual(golden.parse_profile_args(''), [])
        with self.assertRaises(ValueError):
            golden.parse_profile_args('--enddate=2026-10-31')
        with self.assertRaises(ValueError):
            golden.parse_profile_args('--nmondir /x')


class PoolEvidenceStaging(unittest.TestCase):
    def test_pool_observations_are_linked_and_identified(self):
        golden = _load_golden()
        self.assertIn('.nfit.cache.pool.observations.csv.gz', golden.STAGE_FILES)
        with tempfile.TemporaryDirectory() as tmp:
            sysdir = Path(tmp, 'stage', 'SYS1')
            sysdir.mkdir(parents=True)
            for name in ('.nfit.cache.data', '.nfit.cache.states'):
                (sysdir / name).write_text('x')
            old = golden.data_identity(sysdir)                      # a baseline taken before pool files
            self.assertNotIn('.nfit.cache.pool.observations.csv.gz', old)
            (sysdir / '.nfit.cache.pool.observations.csv.gz').write_bytes(b'pool')
            self.assertFalse(golden.data_changed(sysdir, old), 'a file the baseline did not record is not compared')
            new = golden.data_identity(sysdir)
            self.assertIn('.nfit.cache.pool.observations.csv.gz', new)
            (sysdir / '.nfit.cache.pool.observations.csv.gz').write_bytes(b'pool, changed')
            self.assertTrue(golden.data_changed(sysdir, new))

    def test_protection_summary(self):
        golden = _load_golden()
        evaluated = ('Cut Protection\n' + '=' * 70 + '\n  ...\n'
                     '  Summary: 3 planning-profile cuts, 2 limited by the protected level; 0.11 cores of entitlement kept.\n')
        self.assertEqual(golden.protection_summary(evaluated), 'reduction protection: 3 cut(s), 2 limited')
        missing = ('Cut Protection\n' + '=' * 70 + '\n  Recorded, not applied.\n\n'
                   '  Not evaluated: the cache holds no pool observations.\n')
        self.assertEqual(golden.protection_summary(missing), 'reduction protection: not evaluated (the cache holds no pool observations)')
        self.assertEqual(golden.protection_summary('no such section'), 'reduction protection: section absent')
        unavailable = '  Pool competition for entitlement cuts could not be checked: the CPU cache declares no PhysB column.\n'
        self.assertEqual(golden.protection_summary(unavailable), 'reduction protection: not run (the CPU cache declares no PhysB column)')


class PublishedSectionNames(unittest.TestCase):
    """A stored rationale carries the published titles: a change in a section whose text a release may change is
    intended under either title; the detail of an LPAR never is."""

    def test_published_titles_are_classified_as_the_working_ones(self):
        golden = _load_golden()
        R = '=' * 70
        def log(capacity, detail, term):
            return '\n'.join([R, '1.3 Managed System Shared Processor Capacity Summary', R, '  Balance %s' % capacity, '',
                              '#' * 70, '# 5. LPAR Detail: vm_a', '#' * 70, '  Detail %s' % detail, '',
                              '6. Terminology & Abbreviations Reference', '-' * 70, '  Term  %s' % term, ''])
        c = golden.classify_log(log('1.00', 'a', 'x'), log('2.00', 'a', 'y'))
        self.assertEqual((c['intended'], c['other']), (4, 0))
        c = golden.classify_log(log('1.00', 'a', 'x'), log('1.00', 'b', 'x'))
        self.assertEqual((c['intended'], c['other']), (0, 2))
        self.assertIn('Rationale for VM', c['sections'])


class RunDateStamp(unittest.TestCase):
    """The run date in the names of the rationale and profiles file is volatile:
    a run that crosses midnight agrees with its cached repeat, and a baseline
    stored before the rule existed compares equal under it."""

    def test_names_are_stamped_alike(self):
        golden = _load_golden()
        a = ('  planning profile are in the rationale, nfit-profile.sys_x.windowed-decay.20261203.log, with\n'
             '  nfit-profile.sys_x.windowed-decay.20261203.profiles.txt); Terminology\n')
        b = a.replace('20261203', '20261204-1')
        self.assertEqual(golden.canonical_lines(a), golden.canonical_lines(b))
        self.assertIn('windowed-decay.<RUNDATE>.log', golden.canonical_lines(a))
        self.assertEqual(golden.canonical_lines(golden.canonical_lines(a)), golden.canonical_lines(a))

    def test_other_dates_are_kept(self):
        golden = _load_golden()
        text = 'Analysis period: 20261001 to 20261031; file nfit-forecast.20261203.json\n'
        self.assertEqual(golden.canonical_lines(text), text)

    def test_stored_output_is_read_under_current_rules(self):
        golden = _load_golden()
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)
            folder = dest / 'results' / 'sys_x' / 'windowed'
            folder.mkdir(parents=True)
            (folder / 'windowed.log').write_text('see nfit-profile.sys_x.windowed-decay.20261128.profiles.txt\n',
                                                 encoding='utf-8')
            current = golden.canonical_lines('see nfit-profile.sys_x.windowed-decay.20261204.profiles.txt\n')
            self.assertEqual(golden.stored_output(dest, 'sys_x', 'windowed', 'log'), current)
            self.assertIsNone(golden.stored_output(dest, 'sys_x', 'windowed', 'txt'))


if __name__ == '__main__':
    unittest.main()
