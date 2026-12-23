#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/cycle_finalise_test.py
# PURPOSE  : Finalising a planning cycle (v10 C7 with B11), on the two-frame
#            PowerHA fixture (standby hanodeA on SYSHA1, primary hanodeB on
#            SYSHA2).
#            - the standby's final row is the same whichever frame was analysed
#              first, and is the row of one analysis that had the primary's plan
#              at hand (only the named source of the plan differs);
#            - CSV, rationale, saved plan and cycle summary agree; the rationale
#              marks its earlier figures provisional;
#            - a second finalisation writes the same bytes, and recognises the
#              outputs of the first as its own;
#            - a cycle is reusable: finalised with the primary's frame missing
#              (standby unresolved, cycle INCOMPLETE, exit 0), then again once
#              that frame has joined, with the complete result;
#            - the allocation footprint (B11) is written with the summary: frame
#              figures equal the sums of the final CSV, the shared capacity and
#              its check are stated, hybrid-state-decay leads, no fit wording;
#            - each model is finalised on its own;
#            - an analysis begun and not completed is not used; an expected
#              frame that is missing is listed;
#            - an output edited since the analysis is left alone (exit 5);
#              a changed capture or configuration file closes the cycle (exit 4)
#              and nothing is rewritten.
# USAGE    : python3 test/cycle_finalise_test.py
# ==============================================================================
import csv
import gzip
import json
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

RESOLVED = ('PowerHA standby for hanodeB (inferred): 25% of its 1.50 target (its plan in this planning cycle) = 0.38 entitlement; '
            'its own workload needs more.')


def finalise(root, cycle='cycle'):
    return subprocess.run(['perl', os.path.join(root, 'nfit-profile'), '--finalise-cycle', os.path.join(root, cycle)],
                          capture_output=True, text=True, timeout=120, cwd=root)


def new_root(order, *flags):
    root = tempfile.mkdtemp(prefix='finalise-')
    _, last = H.build(root, True, P.SHARE)
    runs = [P.analyse(root, serial, last, *flags) for serial in order]
    return root, last, runs


def outputs(root, serial, model='state-based'):
    return {o['kind']: o['path'] for o in P.registration(root, serial, model)['outputs']}


def hashes(root, serial, model='state-based'):
    return {kind: P.sha(path) for kind, path in outputs(root, serial, model).items()}


def summary(root):
    with open(os.path.join(root, 'cycle', 'cycle-summary.csv')) as fh:
        return list(csv.DictReader(fh))


def summary_row(root, frame):
    return next(r for r in summary(root) if r['System'] == frame)


def status(root):
    return P.text(os.path.join(root, 'cycle', 'cycle-status.txt'))


@unittest.skipUnless(H.perl_ready(), 'perl with JSON and List::MoreUtils needed')
class CycleFinaliseTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.roots = {}
        cls.done = {}
        for name, order in (('primary_first', ('SYSHA2', 'SYSHA1')), ('standby_first', ('SYSHA1', 'SYSHA2'))):
            root, cls.last, runs = new_root(order)
            assert all(r.returncode == 0 for r in runs), runs[-1].stderr[-600:]
            cls.roots[name] = root
            cls.done[name] = finalise(root)

    @classmethod
    def tearDownClass(cls):
        for root in cls.roots.values():
            shutil.rmtree(root, ignore_errors=True)

    def test_the_final_row_does_not_depend_on_the_order_of_analysis(self):
        for run in self.done.values():
            self.assertEqual(run.returncode, 0, run.stderr[-800:])
        first, second = P.standby_row(self.roots['primary_first']), P.standby_row(self.roots['standby_first'])
        self.assertEqual(first, second)
        self.assertTrue(first['Action'].startswith(RESOLVED), first['Action'])
        self.assertNotIn('Provisional', first['Action'])
        # One analysis outside a cycle, with the primary's plan at hand, gives the same row.
        root = tempfile.mkdtemp(prefix='finalise-')
        try:
            H.build(root, True, P.SHARE)
            for serial in ('SYSHA2', 'SYSHA1'):
                run = subprocess.run(['perl', os.path.join(root, 'nfit-profile'), '--runq-perc-behavior=match', '--enddate', self.last,
                                      '--nmondir', os.path.join(root, 'stage', serial)], capture_output=True, text=True, timeout=300, cwd=root)
                self.assertEqual(run.returncode, 0, run.stderr[-600:])
            path, = [os.path.join(root, 'output', f) for f in os.listdir(os.path.join(root, 'output'))
                     if 'SYSHA1' in f and f.endswith('.csv') and '.decisions.' not in f]
            with open(path) as fh:
                single = next(r for r in csv.DictReader(fh) if r['VM'] == 'hanodeA')
        finally:
            shutil.rmtree(root, ignore_errors=True)
        single['Action'] = single['Action'].replace('its proposal for data ending ' + self.last, 'its plan in this planning cycle')
        self.assertEqual(first, single)

    def test_the_outputs_agree(self):
        root = self.roots['standby_first']
        row = P.standby_row(root)
        files = outputs(root, 'SYSHA1')
        plan = P.load(files['plan'])
        member = plan['members']['hanodeA']
        self.assertEqual(plan['cycle']['state'], 'final')
        self.assertEqual(plan['cycle']['provisionalPlan'], P.registration(root, 'SYSHA1')['plan'])
        self.assertNotIn('pendingRole', member)
        self.assertNotIn('unresolved', member['role'])
        self.assertEqual(member['role']['primaryTarget']['source'], 'cycle')
        self.assertEqual(('%.2f' % member['role']['entitlement'], str(member['role']['VPs'])), (row['Cycle EC'], row['Cycle VP']))
        self.assertEqual((member['published']['entitlement'], str(member['published']['VPs']), member['published']['action']),
                         (row['Cycle EC'], row['Cycle VP'], row['Action']))
        # The final plan is kept in the cycle by content, and in the frame's own store for later analyses.
        done = P.load(os.path.join(root, 'cycle', 'finalised.json'))
        final = done['written']['SYSHA1.state-based']['final']
        self.assertEqual(final, P.sha(files['plan']))
        with gzip.open(os.path.join(root, 'cycle', 'final', final + '.json.gz'), 'rb') as fh:
            self.assertEqual(fh.read(), P.text(files['plan'], 'rb'))
        self.assertTrue(os.path.exists(os.path.join(root, 'stage', 'SYSHA1', '.nfit.store', 'proposals', 'v1', 'state-based', final + '.json')))
        # The provisional plan stays in the cycle as it was registered.
        with gzip.open(os.path.join(root, 'cycle', 'plans', plan['cycle']['provisionalPlan'] + '.json.gz'), 'rt') as fh:
            self.assertEqual(json.load(fh)['cycle']['state'], 'provisional')
        # The rationale: one block, after the summary of the plan (v10 B9), naming the same pair.
        rationale = P.text(files['rationale'])
        self.assertEqual(rationale.count('Cycle Finalisation (planning cycle %s)' % done['cycle']), 1)
        begin = rationale.index('Cycle Finalisation (planning cycle')
        block = rationale[begin:rationale.index('[End of Cycle Finalisation]') + len('[End of Cycle Finalisation]')]
        self.assertIn('they replace the provisional', block)
        self.assertRegex(block, r'hanodeA: \S+ / \d+ provisional, now %s / %s\.' % (row['Cycle EC'], row['Cycle VP']))
        self.assertLess(rationale.index('\nCPU and Pool Plan\n'), begin)
        self.assertLess(begin, rationale.index('\nRecommended Actions'))
        # The plan itself is made again from the final plan: it states the cycle as final and carries the final pair.
        import rationale_parts
        summary_block = rationale_parts.section(rationale, 'CPU and Pool Plan')
        self.assertIn('Planning cycle : %s: final ' % done['cycle'], ' '.join(summary_block.split()) + ' ')
        self.assertNotIn('provisional until the cycle is finalised', rationale_parts.plan(rationale).split('Cycle Finalisation')[0])
        self.assertRegex(rationale_parts.section(rationale, 'LPARs of the Plan'),
                         r'\n  hanodeA\s+\S+\s+\S+ / \d+\s+%s / %s\s' % (row['Cycle EC'], row['Cycle VP']))
        # The summary: each frame on its own, with what the registration and the block state.
        rows = {r['System']: r for r in summary(root)}
        self.assertEqual(set(rows), {'SYSHA1', 'SYSHA2'})
        self.assertEqual([rows[f]['State'] for f in ('SYSHA1', 'SYSHA2')], ['final', 'final'])
        self.assertEqual((rows['SYSHA1']['Standbys Resolved'], rows['SYSHA1']['Standbys Unresolved']), ('1', '0'))
        self.assertEqual(rows['SYSHA1']['Capture Check'], 'size and time (weaker)')
        self.assertIn('current cycle %s, target %s.' % (rows['SYSHA1']['Cycle EC'], rows['SYSHA1']['Target EC']), block)
        with open(files['csv']) as fh:
            total = sum(float(r['Cycle EC']) for r in csv.DictReader(fh))
        self.assertAlmostEqual(total, float(rows['SYSHA1']['Cycle EC']), places=2)
        text = status(root)
        self.assertRegex(text, r'^Planning cycle \S+: finalised\n')
        self.assertIn('No list of expected frames was given: this is not stated to be the whole estate.', text)
        self.assertIn('state-based: 2 frames final; standbys across frames: 1 set, 0 unresolved', text)
        self.assertIn(text.splitlines()[0], self.done['standby_first'].stderr)

    def test_the_allocation_footprint(self):
        root = self.roots['standby_first']
        cycle = os.path.join(root, 'cycle')
        text = P.text(os.path.join(cycle, 'cycle-footprint.txt'))
        self.assertRegex(text, r'^Estate Processor Allocation Plan\nPlanning cycle \S+: finalised\n')
        self.assertIn('No list of expected frames was given: this is not stated to be the whole estate.', text)
        self.assertRegex(text, r'Model: hybrid-state-decay \(primary view\)\n-+\n  Not analysed in this cycle\.')
        self.assertLess(text.index('Model: hybrid-state-decay'), text.index('Model: state-based'))
        self.assertRegex(text, r'Shared capacity +: 32 \(agreed by 2 LPARs\) \| Current EC: ')
        self.assertRegex(' '.join(text.split()), r'Assessment : the entitlements of the LPARs analysed are within the shared capacity reported')
        self.assertNotRegex(text, r'(?i)\bfits\b|procure|consolidat|spare')
        # Every frame final with its shared capacity agreed and within it: the estate assurance is justified (defect of 21 December 2026).
        block = re.search(r'Model: state-based.*?\nCapacity requiring attention\n(.*?)\n\n', text, re.S)
        self.assertIsNotNone(block)
        self.assertEqual(' '.join(block.group(1).split()), 'None: every managed system holds its plan within its shared processor capacity.')
        with open(os.path.join(cycle, 'cycle-footprint.csv')) as fh:
            frames = {r['System']: r for r in csv.DictReader(fh)}
        self.assertEqual(set(frames), {'SYSHA1', 'SYSHA2'})
        row = frames['SYSHA1']
        with open(outputs(root, 'SYSHA1')['csv']) as fh:
            published = list(csv.DictReader(fh))
        # The frame figures are the sums of what the final CSV shows; the standby is counted once, at its final figure.
        self.assertAlmostEqual(float(row['Current EC']), sum(float(r['Current EC']) for r in published), places=2)
        self.assertAlmostEqual(float(row['Cycle EC']), sum(float(r['Cycle EC']) for r in published), places=2)
        self.assertEqual((row['Current VP'], row['Cycle VP']),
                         (str(sum(int(r['Current VP']) for r in published)), str(sum(int(r['Cycle VP']) for r in published))))
        self.assertEqual(row['Standby Cycle EC'], P.standby_row(root)['Cycle EC'])
        self.assertEqual((row['Shared Capacity'], row['Shared Capacity Check'], row['State']), ('32', 'agreed by 2 LPARs', 'final'))
        self.assertAlmostEqual(float(row['Cycle Balance']), 32 - float(row['Cycle EC']), places=2)
        self.assertEqual(row['Target EC'], summary_row(root, 'SYSHA1')['Target EC'])                 # one figure in both cycle files
        self.assertEqual((row['LPARs'], row['LPARs Left'], row['LPARs Left Current EC']), ('2', '0', '0.00'))
        members = P.load(outputs(root, 'SYSHA1')['plan'])['members']
        self.assertEqual({m.get('lastSampled') for m in members.values()}, {self.last})          # from the engine's sample store
        self.assertEqual(members['hanodeA'].get('estateRole'), 'standby')
        with open(os.path.join(cycle, 'cycle-pools.csv')) as fh:
            pools = list(csv.DictReader(fh))
        self.assertEqual([(p['System'], p['Pool ID'], p['Pool Size']) for p in pools], [('SYSHA1', '0 (default)', '32'), ('SYSHA2', '0 (default)', '32')])
        self.assertEqual(pools[0]['Target EC'], row['Target EC'])                                      # D-024: totals and pool sums agree
        plan = P.load(outputs(root, 'SYSHA1')['plan'])
        self.assertEqual(plan['frame']['sharedProcessors']['status'], 'agreed')
        # Order of analysis does not change it, and a repeat writes the same bytes.
        other = os.path.join(self.roots['primary_first'], 'cycle')
        strip = lambda t: re.sub(r'\d{8}T\d{6}-[0-9a-f]{6}', 'CYCLE', t)
        for name in ('cycle-footprint.csv', 'cycle-pools.csv'):
            self.assertEqual(strip(P.text(os.path.join(cycle, name))), strip(P.text(os.path.join(other, name))), name)
        before = {name: P.text(os.path.join(cycle, name), 'rb') for name in ('cycle-footprint.txt', 'cycle-footprint.csv', 'cycle-pools.csv')}
        self.assertEqual(finalise(root).returncode, 0)
        self.assertEqual({name: P.text(os.path.join(cycle, name), 'rb') for name in before}, before)

    def test_names_groups_pool_names_and_pool_reporting_reach_the_cycle_reports(self):
        # QA check-in of 4 December 2026: a finalisation reads nfit.vms.cfg for the names and groups of the managed systems
        # (D-060), and the cycle reports state the pool names, the pool reporting and the tier review as the rationale does.
        root = tempfile.mkdtemp(prefix='finalise-names-')
        steady = H.level
        # app1 near idle with short recurring bursts: a Very Peaky shape, so its Hint points to tier 1 or 2 (tier review).
        H.level = lambda vm, t: (2.0 if (int(t // 60) % 600) < 2 else 0.02) if vm == 'app1' else steady(vm, t)
        try:
            _, last = H.build(root, True, '[GLOBAL]\nha_sizing = standby_share\ngroup_name = DC North\n[MGSYS:SYSHA1]\nname = HA-ONE\n')
            # app1 reports no Shared Processor Pool; hanodeA, on the same frame, does (the reporting control).
            states_path = os.path.join(root, 'stage', 'SYSHA1', '.nfit.cache.states')
            states = P.load(states_path)
            for state in states['app1']:
                del state['metadata']['pool_id']
            with open(states_path, 'w') as fh:
                json.dump(states, fh)
            config = os.path.join(root, 'config.csv')
            with open(config, 'w') as fh:
                fh.write('hostname,serial,systemtype,procpool_name,procpool_id,entitledcpu,maxcpu\n'
                         'hanodeA,SYSHA1,9105-42A,DefaultPool,0,1.5,4\napp1,SYSHA1,9105-42A,,,1.5,4\nhanodeB,SYSHA2,9105-42A,DefaultPool,0,1.5,4\n')
            runs = [P.analyse(root, serial, last, '--config', config) for serial in ('SYSHA1', 'SYSHA2')]
            self.assertTrue(all(r.returncode == 0 for r in runs), runs[-1].stderr[-600:])
            self.assertEqual(finalise(root).returncode, 0)
            cycle = os.path.join(root, 'cycle')
            with open(os.path.join(cycle, 'cycle-footprint.csv')) as fh:
                frames = {r['System']: r for r in csv.DictReader(fh)}
            self.assertEqual([(frames[f]['Group'], frames[f]['System Name']) for f in ('SYSHA1', 'SYSHA2')], [('DC North', 'HA-ONE'), ('DC North', '')])
            with open(os.path.join(cycle, 'cycle-pools.csv')) as fh:
                pools = list(csv.DictReader(fh))
            self.assertEqual({(r['Group'], r['System Name'], r['System'], r['Pool ID'], r['Pool Name']) for r in pools},
                             {('DC North', 'HA-ONE', 'SYSHA1', '0 (default)', 'DefaultPool'), ('DC North', '', 'SYSHA2', '0 (default)', 'DefaultPool')})
            text = P.text(os.path.join(cycle, 'cycle-footprint.txt'))
            flat = ' '.join(text.split())
            self.assertRegex(text, r'(?m)^  HA-ONE +2 ')
            self.assertRegex(text, r'(?m)^    Serial number +: SYSHA1$')
            # The group subtotal is the sum of its frames.
            group = re.search(r'(?m)^  DC North +2 of 2 +(\d+) +([\d.]+) +([\d.]+) +([\d.]+) ', text)
            self.assertIsNotNone(group, text)
            self.assertEqual(int(group.group(1)), sum(int(frames[f]['LPARs']) for f in frames))
            for i, column in ((2, 'Current EC'), (3, 'Cycle EC'), (4, 'Target EC')):
                self.assertAlmostEqual(float(group.group(i)), sum(float(frames[f][column]) for f in frames), places=2)
            # The pool reporting of the estate is the count of the frame's Sizing Actions.
            rationale = ' '.join(P.text(outputs(root, 'SYSHA1')['rationale']).split())
            stated = re.search(r'Pool reporting: (\d+) LPARs? (?:has|have) CPU samples and no staged pool observations \(([^)]*)\)', rationale)
            self.assertIsNotNone(stated)
            self.assertEqual((stated.group(1), stated.group(2)), ('1', 'app1'))
            self.assertIn('HA-ONE: check the pool reporting of 1 LPAR with CPU samples and no staged pool observations.', flat)
            self.assertNotIn('check the pool reporting', ' '.join(l for l in text.splitlines() if l.lstrip().startswith('SYSHA2')))
            # The tier review names exactly the LPARs the CSV gives no tier and a higher-priority hint.
            with open(outputs(root, 'SYSHA1')['csv']) as fh:
                rows = list(csv.DictReader(fh))
            higher = lambda h: h == 'P' or (bool(re.findall(r'\d', h)) and all(int(d) < 3 for d in re.findall(r'\d', h)))
            expected = sorted(r['VM'] for r in rows if not r['Tier'].strip() and higher(r['Hint']))
            review = re.search(r'Tier review: \d+ LPARs? .*? nor any figure of this plan\. .*?(?= \d+\. | No additional)', rationale)
            named = sorted(re.findall(r'\b(hanode[AB]|app1) \(', review.group(0))) if review else []
            self.assertEqual((named, expected), (['app1'], ['app1']))
            plan = P.load(outputs(root, 'SYSHA1')['plan'])
            self.assertEqual(sorted(l[0] for l in (plan.get('reporting', {}).get('tierReview') or {}).get('lpars', [])), expected)
            self.assertEqual(plan['reporting']['poolReporting'], {'missing': ['app1'], 'control': 'hanodeA'})
        finally:
            H.level = steady
            shutil.rmtree(root, ignore_errors=True)

    def test_the_plan_of_every_frame_is_final_after_finalisation(self):
        # v10 B9: no rationale of the cycle still calls its plan provisional, also on the frame where no figure changed;
        # the frame check of each is the one made on the finalised plans, as in the footprint.
        import rationale_parts
        root = self.roots['primary_first']
        cycle_id = P.load(os.path.join(root, 'cycle', 'finalised.json'))['cycle']
        for serial in ('SYSHA1', 'SYSHA2'):
            rationale = P.text(outputs(root, serial)['rationale'])
            summary_block = ' '.join(rationale_parts.section(rationale, 'CPU and Pool Plan').split())
            self.assertRegex(summary_block, r'Planning cycle : %s: final\b' % re.escape(cycle_id), serial)
            self.assertNotIn('provisional until the cycle is finalised', summary_block, serial)
            frame = ' '.join(rationale_parts.section(rationale, 'Default Pool and Frame Check').split())
            self.assertIn('Made on the finalised plans of the planning cycle.', frame, serial)
            self.assertNotIn('A planning cycle makes this check again on its finalised plans.', rationale, serial)
            self.assertEqual(rationale.count('\nCPU and Pool Plan\n'), 1, serial)
            self.assertEqual(rationale.count('\nDefault Pool and Frame Check\n'), 1, serial)
            self.assertEqual(rationale.count('\nLPARs of the Plan (planning profile)\n'), 1, serial)
            self.assertNotIn('\x01', rationale)
            pools = rationale_parts.section(rationale, 'Pools of the Plan')
            default = re.search(r'(?ms)^  Default Shared Processor Pool \(ID 0\)\n.*', pools)
            self.assertIsNotNone(default, serial)                                     # the fixture's LPARs are in the default pool
            self.assertIn('    Joint Check', default.group(0), serial)                # its joint check is stated with the pools
        self.assertNotIn('Cycle Finalisation (planning cycle', P.text(outputs(root, 'SYSHA2')['rationale']))   # no figure of that frame changed
        # The footprint leads with the frames and what needs attention.
        footprint = P.text(os.path.join(root, 'cycle', 'cycle-footprint.txt'))
        self.assertIn('Recommended Managed System Actions:', footprint)
        self.assertIn('This cycle: EC net = Cycle EC less Current EC; Unallocated = shared capacity less the Cycle EC.', footprint)
        # EC net signed (a reduction with a minus), Unallocated without a sign (review of 14 December 2026).
        self.assertRegex(footprint, r'\n  SYSHA1\s+\d+\s+\d+\.\d\d\s+\d+\.\d\d\s+\d+\.\d\d\s+-\d+\.\d\d\s+\d+\.\d\d  none\n')
        # The state-based model measures each configuration state (23 December 2026): on this one-state capture the
        # PowerHA nodes need 1.24 each, as in the hybrid model (the windowed fallback, before, gave 0.80 and 0.91).
        self.assertIn('At full target, 2.06 of the 3.30 units carry workload; 1.24 are PowerHA standbys.', ' '.join(footprint.split()))
        self.assertRegex(footprint, r'\n    of which workload\s+1\s+1\.50\s+0\.82\s+0\.82\n    of which PowerHA standbys\s+1\s+1\.50\s+1\.24\s+1\.24\n')

    def test_a_second_finalisation_changes_nothing(self):
        root = self.roots['primary_first']
        before = {serial: hashes(root, serial) for serial in ('SYSHA1', 'SYSHA2')}
        recorded = P.load(os.path.join(root, 'cycle', 'finalised.json'))['written']
        # The frame with a standby is rewritten; of the other frame the rationale alone, whose plan states the cycle as final (v10 B9).
        self.assertEqual(set(recorded), {'SYSHA1.state-based', 'SYSHA2.state-based'})
        # The profiles file holds each profile's own-workload calculation, which no finalisation changes: it is not rewritten (v10 B9b).
        self.assertEqual(sorted(recorded['SYSHA1.state-based']['outputs'].values()), sorted(v for k, v in before['SYSHA1'].items() if k != 'profiles'))
        registered = {o['kind']: o['sha256'] for o in P.registration(root, 'SYSHA1')['outputs']}
        self.assertNotEqual(registered['csv'], before['SYSHA1']['csv'])               # the row was replaced
        other = {o['kind']: o['sha256'] for o in P.registration(root, 'SYSHA2')['outputs']}
        self.assertEqual({k: v for k, v in other.items() if k != 'rationale'}, {k: v for k, v in before['SYSHA2'].items() if k != 'rationale'})
        self.assertEqual(list(recorded['SYSHA2.state-based']['outputs'].values()), [before['SYSHA2']['rationale']])
        self.assertNotIn('final', recorded['SYSHA2.state-based'])
        summary_before = P.text(os.path.join(root, 'cycle', 'cycle-summary.csv'), 'rb')
        again = finalise(root)
        self.assertEqual(again.returncode, 0, again.stderr[-800:])
        self.assertEqual({serial: hashes(root, serial) for serial in ('SYSHA1', 'SYSHA2')}, before)
        self.assertEqual(P.text(os.path.join(root, 'cycle', 'cycle-summary.csv'), 'rb'), summary_before)
        self.assertEqual(P.load(os.path.join(root, 'cycle', 'finalised.json'))['written'], recorded)
        self.assertEqual(len(os.listdir(os.path.join(root, 'cycle', 'final'))), 1)


@unittest.skipUnless(H.perl_ready(), 'perl with JSON and List::MoreUtils needed')
class CycleReuseTests(unittest.TestCase):

    def setUp(self):
        self.roots = []

    def tearDown(self):
        for root in self.roots:
            shutil.rmtree(root, ignore_errors=True)

    def root(self, order, *flags):
        root, last, runs = new_root(order, *flags)
        self.roots.append(root)
        for run in runs:
            self.assertEqual(run.returncode, 0, run.stderr[-600:])
        return root, last

    def test_a_cycle_finalised_early_and_again_when_complete(self):
        root, last = self.root(('SYSHA1',))
        with open(os.path.join(root, 'expected.txt'), 'w') as fh:
            fh.write('SYSHA1\nSYSHA2\n')
        shutil.copy(os.path.join(root, 'expected.txt'), os.path.join(root, 'cycle', 'expected-systems'))
        early = finalise(root)
        self.assertEqual(early.returncode, 0, early.stderr[-800:])                     # processed, though incomplete
        self.assertRegex(early.stderr, r'Planning cycle \S+: INCOMPLETE')
        self.assertIn('Frames analysed: 1. Frames expected: 2.', early.stderr)
        self.assertIn('expected and not analysed: SYSHA2', early.stderr)
        row = P.standby_row(root)
        self.assertTrue(row['Action'].startswith("PowerHA standby for hanodeB (inferred): unresolved, hanodeB's frame is not analysed in "
                                                        "this cycle. Its entitlement is not reduced below 0.38 (25% of the primary's installed 1.50) and not increased."), row['Action'])
        self.assertLessEqual(float(row['Cycle EC']), float(row['Current EC']) + 1e-9)
        rows = {r['System']: r for r in summary(root)}
        self.assertEqual((rows['SYSHA1']['State'], rows['SYSHA1']['Standbys Unresolved']), ('standbys unresolved', '1'))
        self.assertEqual(rows['SYSHA2']['State'], 'not analysed')
        plan = P.load(outputs(root, 'SYSHA1')['plan'])
        self.assertEqual(plan['members']['hanodeA']['role']['unresolved'], "hanodeB's frame is not analysed in this cycle")
        # The primary's frame joins the same cycle: the earlier finalisation is marked out of date.
        run = P.analyse(root, 'SYSHA2', last)
        self.assertEqual(run.returncode, 0, run.stderr[-600:])
        self.assertIn('The cycle was finalised before this analysis', run.stderr)
        self.assertIn('OUT OF DATE: an analysis joined the cycle after this finalisation.', status(root))
        done = finalise(root)
        self.assertEqual(done.returncode, 0, done.stderr[-800:])
        self.assertRegex(done.stderr, r'Planning cycle \S+: finalised')
        self.assertNotIn('OUT OF DATE', status(root))
        row = P.standby_row(root)
        self.assertTrue(row['Action'].startswith(RESOLVED), row['Action'])
        rationale = P.text(outputs(root, 'SYSHA1')['rationale'])
        self.assertEqual(rationale.count('Cycle Finalisation (planning cycle'), 1)     # the earlier block is replaced
        self.assertNotIn('unresolved, hanodeB', rationale[rationale.index('Cycle Finalisation (planning cycle'):])
        # ... and it is the result of a cycle that was complete from the start.
        whole, _ = self.root(('SYSHA2', 'SYSHA1'))
        self.assertEqual(finalise(whole).returncode, 0)
        self.assertEqual(P.standby_row(whole), row)

    def test_each_model_is_finalised_on_its_own(self):
        root, last = self.root(('SYSHA1', 'SYSHA2'))
        run = P.analyse(root, 'SYSHA1', last, '--decay-over-states')                   # the second model: the standby's frame only
        self.assertEqual(run.returncode, 0, run.stderr[-600:])
        done = finalise(root)
        self.assertEqual(done.returncode, 0, done.stderr[-800:])
        self.assertRegex(done.stderr, r'Planning cycle \S+: INCOMPLETE')
        self.assertIn('state-based: 2 frames final; standbys across frames: 1 set, 0 unresolved', done.stderr)
        self.assertIn('hybrid-state-decay: 1 frame standbys unresolved; standbys across frames: 0 set, 1 unresolved', done.stderr)
        rows = {(r['System'], r['Model']): r for r in summary(root)}
        self.assertEqual(len(rows), 3)                                                # nothing is added across models
        self.assertEqual(rows[('SYSHA1', 'hybrid-state-decay')]['State'], 'standbys unresolved')
        with open(outputs(root, 'SYSHA1', 'hybrid-state-decay')['csv']) as fh:
            other = next(r for r in csv.DictReader(fh) if r['VM'] == 'hanodeA')
        self.assertIn("unresolved, hanodeB's frame is not analysed in this cycle", other['Action'])    # another model's plan is not borrowed
        self.assertTrue(P.standby_row(root)['Action'].startswith(RESOLVED))

    def test_an_analysis_begun_and_not_completed_is_not_used(self):
        root, last = self.root(('SYSHA1', 'SYSHA2'))
        marker = os.path.join(root, 'cycle', 'runs', 'SYSHA2.state-based.started')
        with open(marker, 'w') as fh:
            json.dump({'token': 'a-later-attempt', 'started': '2026-11-25T00:00:00Z'}, fh)
        done = finalise(root)
        self.assertEqual(done.returncode, 0, done.stderr[-800:])
        self.assertRegex(done.stderr, r'Planning cycle \S+: INCOMPLETE')
        self.assertIn("unresolved, the analysis of hanodeB's frame was not completed in this cycle", P.standby_row(root)['Action'])
        rows = {r['System']: r for r in summary(root)}
        self.assertEqual(rows['SYSHA2']['State'], 'analysis not completed')
        self.assertEqual(P.load(os.path.join(root, 'cycle', 'finalised.json'))['incomplete'], ['SYSHA2.state-based'])

    def test_an_edited_output_is_left_alone(self):
        root, last = self.root(('SYSHA1', 'SYSHA2'))
        path = outputs(root, 'SYSHA1')['csv']
        with open(path, 'a') as fh:
            fh.write('"edited by hand"\n')
        edited = hashes(root, 'SYSHA1')
        done = finalise(root)
        self.assertEqual(done.returncode, 5, done.stderr[-800:])
        self.assertEqual(hashes(root, 'SYSHA1'), edited)                               # CSV, rationale and plan as they were
        self.assertIn('outputs changed since the analysis; not rewritten', done.stderr)
        self.assertRegex(done.stderr, r'Planning cycle \S+: INCOMPLETE')
        self.assertNotIn('closed', P.load(os.path.join(root, 'cycle', 'cycle.json')))

    def test_a_changed_input_closes_the_cycle(self):
        for change in ('capture', 'peer capture', 'configuration'):
            root, last = self.root(('SYSHA1', 'SYSHA2'))
            before = hashes(root, 'SYSHA1')
            if change == 'configuration':
                with open(os.path.join(root, 'etc', 'nfit.vms.cfg'), 'a') as fh:
                    fh.write('# edited\n')
                expect = r'cannot be finalised: changed since its analyses: nfit\.vms\.cfg \(changed\)\.'
            else:
                serial = 'SYSHA1' if change == 'capture' else 'SYSHA2'
                os.utime(os.path.join(root, 'stage', serial, '.nfit.cache.data'), (1, 1))
                expect = r'cannot be finalised: changed since its analyses: the staged data of frame %s\.' % serial
            done = finalise(root)
            self.assertEqual(done.returncode, 4, (change, done.stderr[-600:]))
            self.assertRegex(done.stderr, expect)
            self.assertIn('The cycle is closed and nothing was rewritten. Start a new cycle.', done.stderr)
            self.assertEqual(hashes(root, 'SYSHA1'), before)
            self.assertFalse(os.path.exists(os.path.join(root, 'cycle', 'finalised.json')))
            self.assertIn('closed', P.load(os.path.join(root, 'cycle', 'cycle.json')))
            again = finalise(root)
            self.assertEqual(again.returncode, 4)
            self.assertRegex(again.stderr, r'Planning cycle \S+ is closed')

    def test_what_is_not_a_cycle(self):
        root = tempfile.mkdtemp(prefix='finalise-')
        self.roots.append(root)
        H.build(root, True, P.SHARE)
        done = finalise(root, 'nothing-here')
        self.assertEqual(done.returncode, 4)
        self.assertIn('is not a planning cycle of this nFit', done.stderr)
        run = subprocess.run(['perl', os.path.join(root, 'nfit-profile'), '--finalise-cycle', os.path.join(root, 'cycle'),
                              '--nmondir', os.path.join(root, 'stage', 'SYSHA1')], capture_output=True, text=True, cwd=root)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn('--finalise-cycle takes the cycle directory only: it runs no analysis', run.stderr)


if __name__ == '__main__':
    unittest.main(verbosity=1)
