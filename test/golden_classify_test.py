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

    def test_layouts_are_read_as_figures(self):
        golden = _load_golden()
        old, new = golden.figure_rows(self.OLD), golden.figure_rows(self.NEW)
        self.assertEqual(set(old), {'a', 'b', 'c', 'd', 'gone'}, 'rows end at the first blank line')
        self.assertEqual((old['a']['cycleEC'], old['a']['cycleVP'], old['a']['targetEC'], old['a']['ownEC'], old['a']['ownVP']),
                         (1.8, 3, None, 1.8, None), 'the old layout publishes no Target EC and no target VPs')
        self.assertEqual((new['a']['cycleEC'], new['a']['targetVP'], new['a']['ownEC'], new['a']['ownVP']), (1.8, 3, 1.8, 3))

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
        self.assertTrue(by_vm['b']['explained'])
        self.assertEqual((by_vm['b']['rules'], by_vm['b']['context']), (['contested level floor (B3)'], ['pool maximum']))
        self.assertEqual(by_vm['c']['changes'], ['cycleEC 1.2 -> 1.0', 'targetEC 1.2 -> 1.0', 'decision raise -> hold'],
                         'a raise becoming a hold is material')
        self.assertFalse(by_vm['c']['explained'], 'a rule unchanged since the baseline is context, not an explanation')
        self.assertEqual(f['targetVPUnverifiable'], 3, 'the old layout publishes no target VPs')
        out = _Out()
        self.assertEqual(golden.report_figures(out, f, 20), 1)
        text = '\n'.join(out.lines)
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
        self.assertEqual(golden.protection_summary(evaluated), 'cut protection: 3 cut(s), 2 limited')
        missing = ('Cut Protection\n' + '=' * 70 + '\n  Recorded, not applied.\n\n'
                   '  Not evaluated: the cache holds no pool observations.\n')
        self.assertEqual(golden.protection_summary(missing), 'cut protection: not evaluated (the cache holds no pool observations)')
        self.assertEqual(golden.protection_summary('no such section'), 'cut protection: section absent')
        unavailable = '  Pool competition for entitlement cuts could not be checked: the CPU cache declares no PhysB column.\n'
        self.assertEqual(golden.protection_summary(unavailable), 'cut protection: not run (the CPU cache declares no PhysB column)')


if __name__ == '__main__':
    unittest.main()
