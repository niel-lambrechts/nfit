"""The reading order of a rationale and its CPU and Pool Plan (v10 B9), through real runs.

  standard   three LPARs in one pool (two VIOS, one ordinary): the plan comes first, then the role
             sections, the detail of each LPAR, and Key Terminology last; no part marker is left;
             the counts of the summary are those of the LPAR table; each row of the table is the
             CSV row; a VIOS raised to its partner counts as an increase, not as a cut; the
             per-LPAR block refers to the plan; the default pool is not said to be unassessed.
  seasonal   a seasonal run saves no such plan: its sections keep their order, Key Terminology
             moves to the end, and its checks no longer say findings are tagged in the CSV (D-020).

The plan of a finalised planning cycle is tested in cycle_finalise_test.py.
"""
import csv
import glob
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import member_exposure_test as mx
import rationale_parts as rp
import vios_independent_test as vi
import width_evidence_test as we


@unittest.skipUnless(mx.perl_ready(), 'Perl modules required')
class PlanLayoutTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.root = tempfile.mkdtemp(prefix='plan-layout-')
        os.makedirs(os.path.join(cls.root, 'etc'))
        os.makedirs(os.path.join(cls.root, 'output'))
        for prog in ('nfit', 'nfit-profile'):
            shutil.copy(os.path.join(mx.REPO, prog), cls.root)
        for name in mx.TRACKED_ETC:
            src = os.path.join(mx.REPO, 'etc', name)
            if os.path.exists(src):
                shutil.copy(src, os.path.join(cls.root, 'etc', name))
        open(os.path.join(cls.root, 'etc', 'nfit.seasonality.cfg'), 'w').close()
        with open(os.path.join(cls.root, 'etc', 'nfit.vms.cfg'), 'w') as fh:
            fh.write(vi.BASE)
        saved = we.minute_of
        we.minute_of = vi.minute_of
        try:
            cache = we.build(cls.root, 'SYNPL', vi.LPARS)
        finally:
            we.minute_of = saved
        proc = subprocess.run(['perl', os.path.join(cls.root, 'nfit-profile'), '--nmondir', cache, '--runq-perc-behavior=match'],
                              cwd=cls.root, capture_output=True, text=True, timeout=280)
        assert proc.returncode == 0, proc.stderr[-1500:]
        log, = [f for f in glob.glob(os.path.join(cls.root, 'output', '*.log')) if 'state-based' in f]
        with open(log, encoding='utf-8') as fh:
            cls.log = fh.read()
        cls.log_name = os.path.basename(log)
        cls.log_path = log
        with open(rp.profiles_path(log), encoding='utf-8') as fh:
            cls.profiles = fh.read()
        path, = [f for f in glob.glob(os.path.join(cls.root, 'output', '*.csv')) if 'state-based' in f and '.decisions.' not in f]
        with open(path) as fh:
            cls.rows = {r['VM']: r for r in csv.DictReader(fh)}
        # The same analysis with -v: every clean result is listed.
        for old in glob.glob(os.path.join(cls.root, 'output', '*')):
            os.remove(old)
        shutil.rmtree(os.path.join(cache, '.nfit.store', 'proposals'), ignore_errors=True)
        proc = subprocess.run(['perl', os.path.join(cls.root, 'nfit-profile'), '--nmondir', cache, '--runq-perc-behavior=match', '-v'],
                              cwd=cls.root, capture_output=True, text=True, timeout=280)
        assert proc.returncode == 0, proc.stderr[-1500:]
        log, = [f for f in glob.glob(os.path.join(cls.root, 'output', '*.log')) if 'state-based' in f]
        with open(log, encoding='utf-8') as fh:
            cls.log_v = fh.read()
        path, = [f for f in glob.glob(os.path.join(cls.root, 'output', '*.csv')) if 'state-based' in f and '.decisions.' not in f]
        with open(path) as fh:
            cls.rows_v = {r['VM']: r for r in csv.DictReader(fh)}

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.root, ignore_errors=True)

    def test_the_file_is_in_its_reading_order(self):
        self.assertNotIn('\x01', self.log)                                             # no part marker is left
        marks = ['nFit Profile Rationale Log', '\nIn this file: CPU and Pool Plan', '\nCPU and Pool Plan\n', '\nRecommended Actions',
                 '\nDefault Pool and Frame Check\n', '\nEntitlement Totals\n', '\nPools of the Plan\n', '\nLPARs of the Plan (planning profile)\n',
                 '\nEntitlement and VP Count\n', '\nEntitlement Cut Exposure\n', '\nCut Protection\n', '\nVP Width Evidence', '\nVIOS Pairs\n', '\nAdaptive Threshold Calculation',
                 '\nKey Terminology Reference', "\nAnalysis for System 'SYNPL' completed at:"]
        at = [self.log.index(m) for m in marks]
        self.assertEqual(at, sorted(at), [m.strip() for m in marks])
        for title in ('CPU and Pool Plan', 'Recommended Actions', 'Pools of the Plan', 'Key Terminology Reference', 'Cut Protection\n'):
            self.assertEqual(self.log.count('\n' + title), 1, title)                   # each once
        for title in ('Pool and VP Checks', 'Pool Use', 'Joint Check of Entitlement Reductions', 'Pool Reduction Candidates'):
            self.assertNotIn('\n' + title + '\n', self.log, title)                     # a pool is explained in its block only
        # The plan stands before the long detail: within the first hundred lines of the file.
        self.assertLess(self.log[:self.log.index('\nCPU and Pool Plan\n')].count('\n'), 100)
        self.assertGreater(self.log[:self.log.index('\nKey Terminology Reference')].count('\n'), 500)
        self.assertIn('Key Terminology (definitions and methodology), at the end of this file', ' '.join(self.log[:4000].split()))

    def test_the_counts_of_the_summary_are_those_of_the_table(self):
        summary = ' '.join(rp.section(self.log, 'CPU and Pool Plan').split())
        table = rp.section(self.log, 'LPARs of the Plan')
        rows = {m.group(1): m for m in re.finditer(r'^  (\S+)\s+(\S+)\s+(\S+) / (\d+)\s+(\S+) / (\d+)\s+(\S+) / (\d+)\s+(.*)$', table, re.M) if m.group(1) in self.rows}
        self.assertEqual(sorted(rows), ['app', 'viosA', 'viosB'])
        self.assertIn('model state-based Planning cycle : not part of a planning cycle LPARs : 3 analysed', summary)
        counted = re.search(r'EC change : raised: (\d+); reduced: (\d+); unchanged: (\d+) .*?VP change : added: (\d+); removed: (\d+); unchanged: (\d+) \(LPARs; Cycle VP against Current VP\) '
                            r'For attention : (?:none \(each LPAR\'s status is in its row\)|(?P<review>\d+) LPARs? for review before the change; (?P<assessed>\d+) not assessed \(evidence missing\); '
                            r'(?P<held>\d+) reductions? held back; (?P<na>\d+) checks? not applicable) ', summary)
        self.assertIsNotNone(counted, summary)
        status = rp.table_status(table, self.rows)                                    # a long status is read whole
        up = sum(1 for m in rows.values() if float(m.group(5)) > float(m.group(3)) + 0.005)
        down = sum(1 for m in rows.values() if float(m.group(5)) < float(m.group(3)) - 0.005)
        more = sum(1 for m in rows.values() if int(m.group(6)) > int(m.group(4)))
        fewer = sum(1 for m in rows.values() if int(m.group(6)) < int(m.group(4)))
        self.assertEqual([int(v) for v in counted.groups()[:6]] + [int(counted.group(k) or 0) for k in ('held', 'review', 'assessed', 'na')],
                         [up, down, 3 - up - down, more, fewer, 3 - more - fewer, sum('held' in s for s in status.values()),
                          sum('review:' in s for s in status.values()), sum('not assessed:' in s for s in status.values()),
                          sum('not applicable:' in s for s in status.values())])
        self.assertEqual((up, down), (1, 2))                                           # the VIOS raised to its partner is an increase, not a cut
        self.assertRegex(summary, r'Shared Processor Pools : user-defined: 1; within capacity: 1; short: 0; reduction candidates for review: 1\b')
        self.assertRegex(summary, r'Allocation balance : not assessed \(no LPAR of the default Shared Processor Pool reports the shared capacity of the managed system\) Scope of that check : ')
        self.assertNotIn('can be configured', summary)                                # a check with a scope, never that verdict
        # Each row is the CSV row.
        for vm, m in rows.items():
            self.assertEqual((m.group(5), m.group(6)), (self.rows[vm]['Cycle EC'], self.rows[vm]['Cycle VP']), vm)
            self.assertEqual((float(m.group(3)), m.group(4)), (float(self.rows[vm]['Current EC']), self.rows[vm]['Current VP']), vm)
        self.assertRegex(status['viosB'], r'^raise entitlement; VIOS, match_larger with viosA$')
        self.assertRegex(status['viosA'], r'^reduce entitlement and VPs; more in later cycles; VIOS, match_larger with viosB$')
        total = sum(float(r['Cycle EC']) for r in self.rows.values())
        self.assertIn('Allocation (EC) : Current allocation: 4.50 | Cycle allocation: %.2f | Target allocation:' % total, summary)

    def test_each_lpar_opens_with_its_summary_and_its_planning_profile(self):
        # v10 B9b: under each banner the resolved recommendation, as the LPAR table and the CSV state it; then the planning profile in full.
        table = rp.section(self.log, 'LPARs of the Plan')
        rows = {m.group(1): m for m in re.finditer(r'^  (\S+)\s+(\S+)\s+(\S+) / (\d+)\s+(\S+) / (\d+)\s+(\S+) / (\d+)\s+(.*)$', table, re.M) if m.group(1) in self.rows}
        details = dict(re.findall(r'\n#{70}\n# Rationale for VM: (\S+)\n#{70}\n(.*?)(?=\n#{70}\n# Rationale for VM: |\nKey Terminology Reference)', self.log, re.S))
        self.assertEqual(sorted(details), ['app', 'viosA', 'viosB'])
        for vm, detail in details.items():
            m = re.match(r'\nSummary \(planning profile (\S+?)[;)].*\n  Allocation +Current +Cycle +Target\n'
                         r'  Entitled Capacity \(EC\) +(\S+) +(\S+) +(\S+)\n  Virtual Processors \(VP\) +(\S+) +(\S+) +(\S+)\n', detail)
            self.assertIsNotNone(m, detail[:400])
            row = rows[vm]
            self.assertEqual((m.group(2), m.group(5), m.group(3), m.group(6), m.group(4), m.group(7)), row.group(3, 4, 5, 6, 7, 8), vm)     # the LPAR table
            self.assertEqual((m.group(3), m.group(6)), (self.rows[vm]['Cycle EC'], self.rows[vm]['Cycle VP']), vm)                  # the CSV
            summary = ' '.join(detail[:detail.index('\n\n', 1)].split())
            # The status of the table; a role is stated once, on its own line of the summary (v10 B9c).
            self.assertIn('Status : ' + re.sub(r'; VIOS, .*$', '', rp.table_status(table, self.rows)[vm]), summary)
            self.assertIn('Action : ' + ' '.join(self.rows[vm]['Action'].split()), summary)
            self.assertRegex(summary, r'VP target : \d+ VPs?( for its own workload, before the role)?; governed by \S')                     # recorded, never invented
            # The order: summary, context, the planning profile in full, the sizing hint, the other profiles.
            marks = ['Summary (planning profile', 'LPAR context (the same for every profile of this LPAR)', 'Profile Processed', 'Section A:', 'Section F:',
                     'Overall Summary for Profile: ' + m.group(1), 'Sizing Hint Pressure Assessment (inputs of the tier and pattern hint', 'Other profiles:']
            at = [detail.index(mark) for mark in marks]
            self.assertEqual(at, sorted(at), vm)
            self.assertEqual(re.findall(r'^Profile Processed\s+: (\S+)', detail, re.M), [m.group(1)], vm)                                # that profile only
            self.assertEqual(detail.count('Overall Summary for Profile:'), 1, vm)
        self.assertIn('Role : VIOS, match_larger with viosA', ' '.join(details['viosB'].split()))
        self.assertIn('for its own workload, before the role', ' '.join(details['viosB'].split()))

    def test_both_files_pass_the_layout_check(self):
        # v10 step 2a: one line width, values of a block in one column, continuations under their value, cells in their columns.
        lint = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'dev', 'rationale-lint')
        run = subprocess.run([sys.executable, lint, '--show', self.log_path, rp.profiles_path(self.log_path)], capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stdout[-3000:])
        self.assertEqual(run.stdout.count('no finding'), 2)

    def test_the_other_profiles_are_whole_in_the_profiles_file(self):
        names = lambda text: re.findall(r'^# Rationale for VM: (\S+)\n#{70}\n(.*?)(?=\n#{70}\n# Rationale for VM: |\nKey Terminology Reference|\Z)', text, re.M | re.S)
        main, beside = dict(names(self.log)), dict(names(self.profiles))
        self.assertEqual(sorted(beside), sorted(main))
        for vm in main:
            here = re.findall(r'^Profile Processed\s+: (\S+)', main[vm], re.M)
            there = re.findall(r'^Profile Processed\s+: (\S+)', beside[vm], re.M)
            self.assertEqual(len(there), 16, vm)                                       # every other profile, the measurement-only peak among them
            self.assertEqual(len(set(here + there)), 17, vm)                           # each profile once across the two files
            self.assertRegex(beside[vm], r'VP Calculation +: measurement only \(MEASUREMENT_ONLY\)')
            # Each block is whole: its sections and its summary.
            self.assertEqual(beside[vm].count('\nSection F: VCPU Recommendation'), 15, vm)
            self.assertEqual(beside[vm].count('\nOverall Summary for Profile: '), 15, vm)
            # The context of the LPAR stands in both files, so that the profiles file can be read alone.
            context = re.search(r'LPAR context \(the same for every profile of this LPAR\)\n(?:  .*\n)+', main[vm]).group(0)
            self.assertIn(context, beside[vm])
            self.assertRegex(context, r'  VM Tier +: \S')
            self.assertNotRegex(context, r'Dispatch Budget|Profile Tier Policy Applied|Event-Time')                # facts of a profile stay with the profile
            self.assertEqual(len(re.findall(r'^Dispatch Budget +: ', beside[vm], re.M)), 15, vm)
            # The table of the other profiles: named for what the figures are; the peak as a measurement.
            table = main[vm][main[vm].index('Other profiles:'):]
            self.assertRegex(table, r'\n  Profile +Target \(EC / VP\) +Cycle \(EC / VP\) *\n')
            listed = re.findall(r'^  ([A-Z]\S+) +\d+\.\d\d / \d+ +\S+ / \S+$', table, re.M)
            unlisted = re.search(r'Reference profiles, not in the CSV or the saved plan \(csv_output = false\): ([^;]*); their derivation is in the profiles file\.', ' '.join(table.split()))
            named = listed + (unlisted.group(1).split(', ') if unlisted else []) + ['Peak_P-99W1']
            self.assertEqual(sorted(named), sorted(there), vm)                       # every profile of the profiles file is accounted for in the rationale
            self.assertRegex(table, r'\n  Peak_P-99W1 +measurement only: the Credible Measured Peak the sizing refers to, not a recommendation')
        # The pair: the same report identity, each naming the other; no resolved recommendation is repeated in the profiles file.
        identity = self.log[:self.log.index('\nIn this file:')]
        self.assertTrue(self.profiles.startswith(identity))
        self.assertIn('are in the rationale, %s, with Key Terminology at its end' % self.log_name, ' '.join(self.profiles.split()))
        self.assertIn('other profiles is in %s)' % os.path.basename(rp.profiles_path(self.log_name)), ' '.join(self.log[:6000].split()))
        self.assertNotIn('Summary (planning profile', self.profiles)
        self.assertNotIn('CPU and Pool Plan\n', self.profiles.replace('see CPU and Pool Plan', ''))
        self.assertNotIn('\x01', self.profiles)

    def test_the_detail_refers_to_the_plan_and_nothing_contradicts_it(self):
        self.assertRegex(' '.join(self.log.split()), r'Frame, pool and role checks : see CPU and Pool Plan \(LPARs of the Plan\) for the resolved recommendation of the planning profile')
        checks = ' '.join(rp.section(self.log, 'Entitlement and VP Count').split())
        self.assertNotIn('the default pool (0) is not assessed', self.log)
        self.assertIn('is tagged in the CSV (Flags) as [VP_MISMATCH]. A pool short at its maximum is in Pools of the Plan, tagged [POOL_SHORTFALL].', checks)   # a standard run writes the tags

    def test_each_pool_is_explained_in_one_block(self):
        pools = rp.section(self.log, 'Pools of the Plan')
        blocks = re.findall(r'(?ms)^  Shared Processor Pool (\d+)\n(.*?)(?=^  Shared Processor Pool |^  Default Shared Processor Pool |\Z)', pools)
        self.assertEqual([b[0] for b in blocks], ['20'])
        block = ' '.join(blocks[0][1].split())
        self.assertRegex(block, r'^Verdict : .*? Check : Within capacity \(maximum: 32; minimum pool size required this cycle: \d+, at target: \d+\) '
                                r'Allocation \(EC\) : 3 LPARs \| Current: 4\.50 \| Cycle: \d\.\d\d \| Target: \d\.\d\d \| Change, current to cycle: [-+]?\d\.\d\d '
                                r'Measured Utilisation : Median: [\d.]+ cores \| P95: [\d.]+ cores \| P99: [\d.]+ cores \| Peak: [\d.]+ cores \| never at its maximum \(100% of \d+ days observed\)\. '
                                r'Joint Check : Complete \(EC reductions replayed together: 2; LPAR-minutes with the pool full while others were busy: 0; no exposure this cycle or at target, '
                                r'in or outside profile hours\) Reduction Review : Candidate \(maximum: 32 to \d+ processing units; conditional\) For planner review, not an instruction')
        # The pool is named in no other section of the plan but the actions, which refer to its block.
        elsewhere = rp.plan(self.log).replace(pools, '').replace(rp.section(self.log, 'Recommended Actions'), '')
        self.assertNotRegex(elsewhere, r'(?m)^\s*(?:Shared Processor )?Pool 20\b')
        # The methods are in Key Terminology, not in the plan.
        self.assertNotIn('It is not a simulation of how PowerVM dispatches', rp.plan(self.log))
        self.assertIn('Protected level (measured by reduction protection in profile hours), against the final figures:', rp.section(self.log, 'LPARs of the Plan'))

    def test_clean_results_are_counted_and_listed_with_v(self):
        # Without -v: a reduction with no objection, a cut with no pool competition and an LPAR with nothing observed near a
        # width are counted. What was not evaluated is never among them: it keeps its line.
        exposure, protection, width = (rp.section(self.log, t) for t in ('Entitlement Cut Exposure', 'Cut Protection', 'VP Width Evidence'))
        # viosB is capped: the pool has no say in it, and its published figures are no reduction (its partner is larger).
        self.assertNotIn('viosB', exposure)
        self.assertIn('  No objection from the pool evidence: 2 reductions (each is listed in a verbose rationale, nfit-profile -v).', exposure)
        self.assertNotIn(': reduce entitlement from', exposure)
        self.assertIn('2 saw no contested minute in the period, so nothing limits them (each is listed in a verbose rationale, nfit-profile -v).', ' '.join(protection.split()))
        self.assertNotIn('no contested minute observed (', protection)
        self.assertIn('viosB P-99W1: 1.00 -> 0.50; not applicable: capped LPAR (it never uses CPU above its entitlement, so pool contention does not affect the reduction).', ' '.join(protection.split()))
        self.assertIn('1 is capped and outside the check.', ' '.join(protection.split()))   # the known cause, stated     # not assessed is not clean
        self.assertIn('Fewer VPs proposed, with no minute observed near the installed or a proposed width: 2 LPARs (each is listed in a verbose rationale, nfit-profile -v).', ' '.join(width.split()))
        # A capped LPAR keeps its lines: with its planning profile, in its detail (v10 B9b); the plan says where.
        self.assertNotIn('viosB (capped at 1.00, 2 VPs', width)
        self.assertIn('Assessed, with no VP increase under review: 1 LPAR; the width evidence of each is with its planning profile, in its detail.', ' '.join(width.split()))
        detail = self.log[self.log.index('# Rationale for VM: viosB'):]
        self.assertRegex(detail, r'Overall Summary for Profile: P-99W1\n(?:.*\n)*?VP width evidence \(planning profile; diagnostic, changes no figure; Key Terminology, '
                                 r'Width evidence\)\nviosB \(capped at 1\.00, 2 VPs')
        self.assertNotIn('    app (4 VPs', width)
        # With -v every block is written, and no figure differs.
        exposure_v, protection_v, width_v = (rp.section(self.log_v, t) for t in ('Entitlement Cut Exposure', 'Cut Protection', 'VP Width Evidence'))
        self.assertEqual(len(re.findall(r'(?m)^  \S+: reduce entitlement from [\d.]+ to [\d.]+ processing units \(', exposure_v)), 2)
        self.assertNotIn('each is listed in a verbose rationale', exposure_v)
        self.assertEqual(protection_v.count('no contested minute observed ('), 2)
        self.assertIn('    app (4 VPs', width_v)
        self.assertNotIn('each is listed in a verbose rationale', width_v)
        self.assertEqual(self.rows_v, self.rows)
        self.assertGreater(rp.plan(self.log_v).count('\n'), rp.plan(self.log).count('\n'))
        # The summary, the pool blocks and the LPAR table are the same with and without -v.
        for title in ('CPU and Pool Plan', 'Pools of the Plan', 'LPARs of the Plan'):
            self.assertEqual(rp.section(self.log_v, title), rp.section(self.log, title), title)

    def test_a_seasonal_run_keeps_its_order_with_key_terminology_last(self):
        import event_window_vios_test as ev
        fixture = mx.MemberExposureTests
        fixture.roots = []
        try:
            log = ev.EventWindowViosTests.seasonal.__func__(type('Run', (), {'fixture': fixture}), '')['log']
        finally:
            fixture.tearDownClass()
        self.assertNotIn('\x01', log)
        self.assertNotIn('\nCPU and Pool Plan\n', log)
        order = [log.index(m) for m in ('nFit Profile Rationale Log', '\nIn this file: the detail of each LPAR; Key Terminology', '\nPool and VP Checks\n',
                                         '\nKey Terminology Reference', '\nAnalysis for System')]
        self.assertEqual(order, sorted(order))
        checks = ' '.join(rp.section(log, 'Pool and VP Checks').split())
        self.assertIn('They change no figure in the CSV. ', checks)
        self.assertNotIn('tagged in the CSV', checks)                                  # D-020: a seasonal run writes no such tags
        self.assertIn('the default pool (0) and the frame are checked in the Event-Window Plan', checks)   # seasonal: there, on the event figures (D-053)
        self.assertNotIn('Frame, pool and role checks', log)


if __name__ == '__main__':
    unittest.main()
