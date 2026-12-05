#!/usr/bin/env python3
# ==============================================================================
# End-to-end test for the PowerHA role evidence of nfit-profile (v10 stage
# 3.1b step 6c, report only): two synthetic managed systems, a cluster whose
# nodes sit on different systems, and a failover from one to the other. The
# run on one system reads its peer's cache read-only, reports the handover
# and the inferred roles in the rationale, records them in the stored
# proposal, and changes nothing in the CSV.
# ==============================================================================
import calendar
import glob
import json
import math
import os
import shutil
import subprocess
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, '..'))
TRACKED_ETC = ('nfit.profiles.cfg', 'nfit.profiles.cfg.default', 'nfit.mgsys.cfg.default', 'nfit.scenarios.cfg.default')
FIRST = calendar.timegm((2026, 9, 1, 0, 0, 0))
DAYS = 21
SWITCH = FIRST + 12 * 86400 + 10 * 3600            # day 12, 10:00 UTC
SYSTEMS = {'SYSHA1': ('hanodeA', 'app1'), 'SYSHA2': ('hanodeB',)}


def perl_ready():
    return (shutil.which('perl') is not None and
            subprocess.run(['perl', '-MJSON', '-MList::MoreUtils', '-e1'], capture_output=True).returncode == 0)


def level(vm, t):
    if vm == 'app1':
        return 0.8
    active = (t < SWITCH) == (vm == 'hanodeA')
    return 1.2 if active else 0.08


INSTALLED = {}   # LPAR -> installed entitlement, where a case needs another than 1.5


def build(root, with_peer, extra=''):
    os.makedirs(os.path.join(root, 'etc'))
    os.makedirs(os.path.join(root, 'output'))
    for prog in ('nfit', 'nfit-profile'):
        shutil.copy(os.path.join(REPO, prog), root)
    for name in TRACKED_ETC:
        src = os.path.join(REPO, 'etc', name)
        if os.path.exists(src):
            shutil.copy(src, os.path.join(root, 'etc', name))
    open(os.path.join(root, 'etc', 'nfit.seasonality.cfg'), 'w').close()
    with open(os.path.join(root, 'etc', 'nfit.vms.cfg'), 'w') as fh:
        fh.write('[hanodeA]\ntier = G2\n' + ('ha_peer = hanodeB\n' if with_peer else '') + '[hanodeB]\ntier = G2\n' + extra)
    last = time.strftime('%Y-%m-%d', time.gmtime(FIRST + DAYS * 86400 - 60))
    for serial, vms in SYSTEMS.items():
        cache = os.path.join(root, 'stage', serial)
        os.makedirs(cache)
        rows = ['Timestamp,VMName,PhysC,RunQ']
        for e in range(FIRST, FIRST + DAYS * 86400, 60):
            stamp = time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime(e))
            for vm in vms:
                c = level(vm, e) * (1 + 0.04 * math.sin(e / 911.0 + len(vm)))
                rows.append(f'{stamp},{vm},{c:.4f},{c * 2:.4f}')
        with open(os.path.join(cache, '.nfit.cache.data'), 'w') as fh:
            fh.write('\n'.join(rows) + '\n')
        with open(os.path.join(cache, '.nfit.cache.manifest'), 'w') as fh:
            fh.write(f'cache_build_status: success\ndata_start: 2026-09-01\ndata_end: {last} 23:59:00\n')
        states = {vm: [{'start_epoch': FIRST, 'end_epoch': FIRST + DAYS * 86400 - 60, 'duration_days': DAYS,
                        'metadata': {'proc_clock': '3800MHz', 'serial_number': serial, 'proc_type': 'PowerPC_POWER10',
                                     'proc_version': '2.0', 'max_cpu': 4, 'pool_id': 0, 'smt': 8, 'pool_cpu': 32,
                                     'entitlement': INSTALLED.get(vm, 1.5), 'capped': 0, 'virtual_cpus': 4}}] for vm in vms}
        with open(os.path.join(cache, '.nfit.cache.states'), 'w') as fh:
            json.dump(states, fh)
        with open(os.path.join(cache, '.nfit_stage_id'), 'w') as fh:
            fh.write('synthetic\n')
    return os.path.join(root, 'stage', 'SYSHA1'), last


def run(with_peer, extra='', systems=('SYSHA1',), last_flags=()):
    """Runs nfit-profile on each system in turn in one tree; returns the outputs of the last."""
    root = tempfile.mkdtemp(prefix='powerha-')
    cache, last = build(root, with_peer, extra)
    out = os.path.join(root, 'output')
    for serial in systems:
        for f in glob.glob(os.path.join(out, '*')):
            os.remove(f)
        cache = os.path.join(root, 'stage', serial)
        flags = list(last_flags) if serial == systems[-1] else []
        proc = subprocess.run(['perl', os.path.join(root, 'nfit-profile'), '--runq-perc-behavior=match',
                               '--enddate', last, '--nmondir', cache] + flags, capture_output=True, text=True, timeout=300, cwd=root)
    csvs = [f for f in glob.glob(os.path.join(out, '*.csv')) if '.decisions.' not in f]
    logs = glob.glob(os.path.join(out, '*.log'))
    result = {'root': root, 'cache': cache, 'proc': proc, 'csv': '', 'log': ''}
    if csvs:
        with open(csvs[0]) as fh:
            result['csv'] = fh.read()
    if logs:
        with open(logs[0], encoding='utf-8') as fh:
            result['log'] = fh.read()
    return result


@unittest.skipUnless(perl_ready(), 'perl with JSON and List::MoreUtils needed')
class PowerHARoleTests(unittest.TestCase):

    _without_csv = None

    @classmethod
    def setUpClass(cls):
        cls.with_peer = run(True)
        cls.without = run(False)
        PowerHARoleTests._without_csv = cls.without['csv']

    @classmethod
    def without_csv(cls):
        if cls._without_csv is None:
            r = run(False)
            cls._without_csv = r['csv']
            shutil.rmtree(r['root'], ignore_errors=True)
        return cls._without_csv

    @classmethod
    def tearDownClass(cls):
        for r in (cls.with_peer, cls.without):
            shutil.rmtree(r['root'], ignore_errors=True)

    def section(self):
        log = self.with_peer['log']
        import rationale_parts
        return ' '.join(rationale_parts.section(log, 'PowerHA Roles').split())

    def test_runs_succeed(self):
        for r in (self.with_peer, self.without):
            self.assertEqual(r['proc'].returncode, 0, r['proc'].stderr[-1500:])

    def test_handover_across_systems_is_reported(self):
        s = self.section()
        self.assertIn('hanodeA, hanodeB (compared on PhysC)', s)
        self.assertIn('Possible workload handover from hanodeA to hanodeB: 13 Sep 2026', s)
        self.assertIn('the new levels hold to the end of the period. PowerHA ownership not confirmed.', s)
        self.assertIn('hanodeB carried the workload; hanodeA was idle (standby-like)', ' '.join(s.split()))
        self.assertIn('Role of hanodeA: standby (inferred)', s)
        self.assertIn('Role of hanodeB: active (inferred)', s)

    def test_csv_is_unchanged(self):
        self.assertTrue(self.with_peer['csv'])
        # Reading the roles changes no figure: only the Role cell says what was read (v10 step 2b).
        with_peer, without = rows(self.with_peer['csv']), rows(self.without['csv'])
        strip = lambda table: {vm: {k: v for k, v in r.items() if k != 'Role'} for vm, r in table.items()}
        self.assertEqual(strip(with_peer), strip(without))
        self.assertEqual({vm: r['Role'] for vm, r in with_peer.items()}, {'hanodeA': 'PowerHA standby', 'app1': ''})
        self.assertEqual({r['Role'] for r in without.values()}, {''})

    def test_no_section_without_a_cluster(self):
        self.assertNotIn('\nPowerHA Roles\n', self.without['log'])

    def test_role_evidence_is_stored(self):
        paths = glob.glob(os.path.join(self.with_peer['cache'], '.nfit.store', 'proposals', 'v1', '*', '*.json'))
        self.assertTrue(paths, 'no stored proposal')
        with open(paths[0]) as fh:
            doc = json.load(fh)
        self.assertIn('roleEvidence', doc['members']['hanodeA'])
        self.assertNotIn('roleEvidence', doc['members']['app1'])
        evidence = doc['members']['hanodeA']['roleEvidence']
        self.assertEqual(evidence['detector'], 'ha-role-2')
        self.assertEqual(set(evidence['caches']), {'SYSHA1', 'SYSHA2'})
        self.assertEqual(evidence['role']['effective'], 'standby')
        self.assertTrue(any(t['sustained'] for t in evidence['transitions']))


def rows(text):
    import csv as _csv
    return {r['VM']: r for r in _csv.DictReader(text.splitlines())}


@unittest.skipUnless(perl_ready(), 'perl with JSON and List::MoreUtils needed')
class PowerHASizingTests(unittest.TestCase):
    """Step 6d: the sizing applied to the roles."""

    @classmethod
    def setUpClass(cls):
        share = '[GLOBAL]\nha_sizing = standby_share\n'
        cls.fallback = run(True, share)                              # the primary's system has not run
        INSTALLED['hanodeA'] = 0.20                                  # the standby installed below the fallback floor
        try:
            cls.fallback_low = run(True, share)
        finally:
            INSTALLED.clear()
        cls.other_settings = run(True, share, systems=('SYSHA2', 'SYSHA1'), last_flags=('--no-cut-protection',))
        cls.ordered = run(True, share, systems=('SYSHA2', 'SYSHA1'))  # it has: its proposal is used
        cls.took_over = run(True, '', systems=('SYSHA2',))           # independent; the node that took over
        INSTALLED['hanodeB'] = 0.30                                  # the same node, installed below what it needs
        try:
            cls.took_over_low = run(True, '', systems=('SYSHA2',))
        finally:
            INSTALLED.clear()

    @classmethod
    def tearDownClass(cls):
        for r in (cls.fallback, cls.fallback_low, cls.other_settings, cls.ordered, cls.took_over, cls.took_over_low):
            shutil.rmtree(r['root'], ignore_errors=True)

    def test_standby_floor_with_the_primary_installed_as_fallback(self):
        r = rows(self.fallback['csv'])['hanodeA']
        self.assertTrue(r['Action'].startswith('PowerHA standby for hanodeB (inferred): unresolved, the managed system of its primary has not been '
                                                      'analysed alongside it. Its entitlement is not reduced below 0.38 (25% of the primary\'s installed 1.50) and not increased.'),
                        r['Action'])
        self.assertIn('Takeover capacity not verified: analyse hanodeB with the same settings.', r['Action'])
        self.assertGreaterEqual(float(r['Cycle EC']), 0.38 - 1e-9)
        self.assertLessEqual(float(r['Cycle EC']), float(r['Current EC']) + 1e-9)
        self.assertIn('hanodeA: unresolved, the managed system of its primary has not been analysed alongside it.', ' '.join(self.fallback['log'].split()))

    def test_a_fallback_never_raises_a_standby(self):
        r = rows(self.fallback_low['csv'])['hanodeA']
        own = float(r[r['Planning Profile'] + ' EC'])
        self.assertIn('not reduced below 0.20', r['Action'])
        # Installed 0.20, the share of the primary's installed entitlement 0.38: nothing above the larger of installed and own workload.
        self.assertLessEqual(float(r['Cycle EC']), max(0.20, own) + 0.005)

    def test_a_plan_made_with_other_options_is_not_used(self):
        r = rows(self.other_settings['csv'])['hanodeA']
        self.assertTrue(r['Action'].startswith('PowerHA standby for hanodeB (inferred): unresolved, its saved plan was made with '
                                                      'other options.'), r['Action'])

    def test_standby_floor_from_the_primary_proposal(self):
        r = rows(self.ordered['csv'])['hanodeA']
        # hanodeB took over in the period: its reductions were held, so its
        # held pair (1.50 on 4 VPs), not its diluted target, is the reference.
        self.assertTrue(r['Action'].startswith('PowerHA standby for hanodeB (inferred): 25% of its 1.50 target '
                                                      '(its proposal for data ending 2026-09-21)'), r['Action'])
        self.assertIn('At failover it needs up to 1.50 entitlement and 4 VPs; takeover capacity not verified.', r['Action'])
        self.assertIn('Standby share sensitivity', self.ordered['log'])

    def test_profile_columns_keep_own_figures(self):
        self.assertEqual(rows(self.fallback['csv'])['hanodeA']['G2-98W10 EC'], rows(PowerHARoleTests.without_csv())['hanodeA']['G2-98W10 EC'])

    def test_node_that_took_over_has_reductions_held(self):
        r = rows(self.took_over['csv'])['hanodeB']
        own = float(r['G2-98W10 EC'])
        self.assertLess(own, 1.5)                                    # its own target would reduce it
        self.assertEqual((r['Cycle EC'], r['Cycle VP']), ('1.50', '4'))
        self.assertTrue(r['Action'].startswith('Reductions held: a possible workload handover to this node on 13 Sep 2026'),
                        r['Action'])

    def test_the_hold_blocks_decreases_and_keeps_a_needed_increase(self):
        r = rows(self.took_over_low['csv'])['hanodeB']
        own = float(r['G2-98W10 EC'])
        self.assertGreater(own, 0.30)                                # its own target is above what is installed
        self.assertGreater(float(r['Cycle EC']), 0.30)             # the increase is not suppressed by the hold
        self.assertEqual(r['Cycle VP'], '4')                      # and no VP is taken away
        self.assertTrue(r['Action'].startswith('Reductions held: a possible workload handover to this node on 13 Sep 2026'),
                        r['Action'])
        self.assertNotIn('No change.', r['Action'])
        self.assertIn('Raise entitlement 0.30 to', r['Action'])


if __name__ == '__main__':
    unittest.main(verbosity=1)
