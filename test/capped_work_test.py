#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/capped_work_test.py
# PURPOSE  : End to end (28 December 2026): a capped LPAR is not reduced below
#            its recurring served work, and what a reduction still takes from it
#            is counted. It cannot borrow, so its entitlement is the most it can
#            consume. Synthetic one-minute readings on one managed system.
#              - whole and fractional entitlements, the episode lengths of the
#                tiers, brief excursions, a lightly used LPAR, odd installed
#                entitlements, work outside the hours of the planning profile;
#              - uncapped LPARs: the figures of the program before the rule;
#              - pool observations missing and complete give the same answer, and
#                neither clears a capped reduction;
#              - too short a configuration, missing samples, five-minute samples;
#              - VIOS pairs and PowerHA standbys, sized after it;
#              - the three event models: the estimate stays, the recommendation
#                lowers no cap below recurring work; older results are made again;
#              - CSV, rationale and saved plan agree.
# USAGE    : python3 test/capped_work_test.py [class]
# ==============================================================================
import csv
import glob
import gzip
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

import cycle_finalise_test as Finaliser
import planning_cycle_test as Cycle
import powerha_roles_test as Cluster
from event_date_changes_test import DATES, ROOT, perl_ready

BEFORE = '3c8b02b'                  # the last commit that skipped capped LPARs
BASE = (1.0, 0.40, 2)               # PhysC, PhysB, run queue of an ordinary minute at 2.00 entitlement
LIGHT = (0.30, 0.12, 1)             # and at 1.00
POOL = ['time_ns', 'host', 'series_id', 'pool_id', 'phys_cpus_pool', 'idle_cores', 'busy_cores', 'scaled_busy_cores', 'max_cores',
        'global_pool_busy_cores', 'global_pool_tot_cores', 'max_capacity_cores', 'entitled_capacity_cores', 'max_capacity_raw',
        'entitled_capacity_raw', 'max_capacity', 'entitled_capacity']


def days(minutes, on=(3, 10, 17, 24), hour=9):
    return lambda t: t.day in on and 0 <= t.hour * 60 + t.minute - hour * 60 < minutes


def weekdays(minutes):
    return lambda t: t.weekday() < 5 and 0 <= t.hour * 60 + t.minute - 540 < minutes


def capped(when, peak, **more):
    return dict(dict(when=when, peak=peak, capped=1), **more)


class System:
    """Synthetic staged data of one managed system, analysed by the programs of this checkout."""

    def __init__(self, tmp, lpars, start=(2026, 6, 1), length=30, step=1, pool=False, vms='', profile=None):
        self.dir, self.lpars = tempfile.mkdtemp(prefix='capped-', dir=tmp), lpars
        self.cache = os.path.join(self.dir, 'stage', 'SYNC001')
        os.makedirs(self.cache)
        os.makedirs(os.path.join(self.dir, 'etc'))
        for item in ('nfit', 'nfit-profile', 'etc/nfit.profiles.cfg'):
            shutil.copy2(os.path.join(ROOT, item), os.path.join(self.dir, item))
        if profile:
            self.program(profile)
        with open(os.path.join(self.dir, 'etc', 'nfit.vms.cfg'), 'w') as fh:
            fh.write('[GLOBAL]\ntimezone = UTC\n' + (vms or '') + ''.join(f'[{n}]\ntier = {v.get("tier", "G3")}\n{v.get("cfg", "")}' for n, v in lpars.items()))
        begin = datetime(*start, tzinfo=timezone.utc)
        first, end = int(begin.timestamp()), begin + timedelta(days=length)
        states = {}
        for name, v in lpars.items():
            meta = dict(serial_number='SYNC001', virtual_cpus=v.get('vp', 4), smt=8, capped=v.get('capped', 0), max_cpu=4, pool_id=7, pool_cpu=64,
                        entitlement=v.get('ent', 2))
            changed = first + 86400 * v.get('since', 0)
            states[name] = [dict(start_epoch=changed, end_epoch=first + length * 86400 - 60, duration_days=length - v.get('since', 0), metadata=meta)]
            if v.get('since'):
                states[name].insert(0, dict(start_epoch=first, end_epoch=changed - 60, duration_days=v['since'], metadata=dict(meta, entitlement=3)))
        with open(os.path.join(self.cache, '.nfit.cache.states'), 'w') as fh:
            json.dump(states, fh)
        columns = 'Timestamp,VMName,PhysC,RunQ,PhysB'
        with open(os.path.join(self.cache, '.nfit.cache.manifest'), 'w') as fh:
            fh.write(f'cache_build_status: success\ndata_start: {begin:%Y-%m-%d}\ndata_end: {end - timedelta(minutes=step):%Y-%m-%d %H:%M:%S}\n'
                     f'data_schema_version: 2\ndata_columns: {columns}\ndata_revision: synthetic-1\n')
        with open(os.path.join(self.cache, '.nfit_stage_id'), 'w') as fh:
            fh.write('synthetic\n')
        observed = []
        with open(os.path.join(self.cache, '.nfit.cache.data'), 'w') as fh:
            print(columns, file=fh)
            for minute in range(0, length * 1440, step):
                t, total = begin + timedelta(minutes=minute), 0
                for name, v in lpars.items():
                    if v.get('missing') and v['missing'](t):
                        continue
                    c, b, q = v['peak'] if v['when'](t) else v.get('base', BASE)
                    total += c
                    print(f'{t:%Y-%m-%d %H:%M:%S},{name},{c},{q},{b}', file=fh)
                observed.append((int(t.timestamp() + 10) * 10**9, round(total, 4)))
        if pool:
            host = next(iter(lpars))
            with gzip.open(os.path.join(self.cache, '.nfit.cache.pool.observations.csv.gz'), 'wt') as fh:
                print(','.join(POOL), file=fh)
                for at, busy in observed:
                    row = dict.fromkeys(POOL, '')
                    row.update(time_ns=at, host=host, series_id='s' + host, pool_id=7, phys_cpus_pool=64, busy_cores=busy,
                               global_pool_busy_cores=busy, global_pool_tot_cores=128.0)
                    print(','.join(str(row[c]) for c in POOL), file=fh)

    def program(self, content):
        path = os.path.join(self.dir, 'nfit-profile')
        with open(path, 'wb') as fh:
            fh.write(content)
        os.chmod(path, 0o755)

    def run(self, *flags):
        """{ 'rows', 'plan' (the saved one), 'text' (the rationale), 'log' } of a run, or with an event's name before them."""
        for path in glob.glob(os.path.join(self.dir, 'output', '*')):
            os.unlink(path)
        env = dict({k: v for k, v in os.environ.items() if not k.startswith('NFIT_')}, TZ='UTC', LC_ALL='C', NFIT_RATIONALE_TITLES='working')
        r = subprocess.run(['./nfit-profile', '--nmondir', 'stage/SYNC001', '--runq-perc-behavior=match', *(flags or ('--decay-over-states',))],
                           cwd=self.dir, env=env, capture_output=True, text=True, timeout=900)
        if r.returncode:
            raise AssertionError(r.stdout[-1000:] + r.stderr[-3000:])
        out = {'log': r.stdout + r.stderr, 'text': ''}
        for path in glob.glob(os.path.join(self.dir, 'output', '*')):
            parts = os.path.basename(path).split('.')
            with open(path) as fh:
                if path.endswith('.csv'):
                    out['plan-csv' if 'capacity-plan' in path else 'rows', parts[2]] = {row['VM']: row for row in csv.DictReader(fh)}
                elif path.endswith('.json'):
                    out['plan', parts[2]] = json.load(fh)
                elif 'profiles' not in path:
                    out['text'] += fh.read()
        if ('rows', 'hybrid-state-decay') in out:
            out['rows'], out['plan'] = out['rows', 'hybrid-state-decay'], out['plan', 'hybrid-state-decay']
        return out


def before():
    r = subprocess.run(['git', '-C', ROOT, 'show', f'{BEFORE}:nfit-profile'], capture_output=True)
    return r.stdout if r.returncode == 0 else None


def flat(text):
    return ' '.join(text.split())


def section(text, title):
    """One part of the plan, from its heading to the next one."""
    at = text.index('\n' + title)
    end = re.search(r'\n={70}\n[^\n=]+\n={70}\n', text[at + len(title) + 80:])
    return flat(text[at:at + len(title) + 80 + end.start()] if end else text[at:])


P, F = (1.95, 1.75, 9), (0.95, 0.85, 4)      # recurring work at 2.00 and at 1.00 installed entitlement
ONE = dict(ent=1, base=LIGHT)


def ec(row, which='Cycle'):
    return float(row[f'{which} EC'])


def member(out, vm):
    return out['plan']['members'][vm]


def reduction(out, vm):
    return member(out, vm)['cappedReduction']


def exposure_part(out):
    return section(out['text'], 'Entitlement Cut Exposure')


class Case(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not perl_ready():
            raise unittest.SkipTest('the Perl of this machine cannot run nfit-profile')
        cls.tmp = tempfile.mkdtemp(prefix='capped-test-')

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def agrees(self, out, vm):
        """CSV, saved plan and Action give one recommendation, and the counts of the plan are those of its own figures."""
        row, r = out['rows'][vm], reduction(out, vm)
        self.assertAlmostEqual(r['installed'], member(out, vm)['installedEntitlement'], places=2)
        for which in ('cycle', 'target'):
            shown = ec(row, which.capitalize())
            if shown < r['installed'] - 0.005:
                self.assertAlmostEqual(r['exposure'][which]['entitlement'], shown, places=2)
            else:
                self.assertNotIn(which, r.get('exposure', {}))
        self.assertEqual(r['status'] == 'notReduced', 'Reduce entitlement' not in row['Action'] and ec(row, 'Target') >= r['installed'] - 0.005)


class Figures(Case):
    LPARS = {
        'whole': capped(days(30), P), 'daily': capped(weekdays(30), P), 'atcap': capped(weekdays(120), (2.0, 1.95, 24)),
        'frac95': capped(days(30), F, **ONE), 'frac100': capped(days(30), (1.0, 0.95, 6), **ONE),
        'brief': capped(days(8, on=(3,)), F, **ONE), 'light': capped(days(0), F, **ONE),
        'tier1': capped(days(8), P, tier='G1'), 'tier2': capped(days(12), P, tier='G2'), 'tier3': capped(days(12), P),
        'tier4': capped(days(20), P, tier='G4'), 'tier4long': capped(days(35), P, tier='G4'),
        'odd97': capped(days(30), (0.93, 0.8, 4), ent=0.97, base=LIGHT), 'odd198': capped(days(30), (1.96, 1.7, 9), ent=1.98),
        'precise': capped(days(30), (1.2345, 1.1, 5)), 'night': capped(days(30, hour=2), P, tier='O3'),
        'free': dict(when=weekdays(30), peak=P), 'freelow': dict(when=days(30), peak=F, **ONE)}

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.site = System(cls.tmp, cls.LPARS)
        cls.new = cls.site.run()

    def test_01_no_reduction_below_recurring_served_work(self):
        expected = {'whole': 1.95, 'daily': 1.95, 'atcap': 2.00, 'frac95': 0.95, 'frac100': 1.00, 'tier1': 1.95, 'tier2': 1.95, 'tier4long': 1.95,
                    'odd97': 0.95, 'odd198': 1.98, 'precise': 1.25, 'night': 1.95}
        for vm, want in expected.items():
            row = self.new['rows'][vm]
            self.assertEqual((ec(row), ec(row, 'Target')), (want, want), vm)
            self.assertIn('this LPAR is capped and held', row['Action'], vm)
            self.assertLess(reduction(self.new, vm)['work']['withoutProtection']['entitlement'], want, vm)
            self.agrees(self.new, vm)
        # The width of the VPs stays a matter of its own: a fraction of a core needs no second VP.
        self.assertEqual([self.new['rows'][vm]['Target VP'] for vm in ('frac95', 'frac100', 'whole')], ['1', '1', '2'])

    def test_02_what_does_not_recur_is_counted_not_protected(self):
        # Twelve minutes are an episode of tier 2, not of tier 3; twenty are one of tier 3, not of tier 4.
        for vm, count in {'brief': '8 minutes on 1 day', 'tier3': '48 minutes on 4 days', 'tier4': '80 minutes on 4 days'}.items():
            row, r = self.new['rows'][vm], reduction(self.new, vm)
            self.assertNotIn('recurring served work', row['Action'], vm)
            self.assertIn(count, row['Action'], vm)
            self.assertIn('Confirm that work before lowering the cap.', row['Action'], vm)
            self.assertEqual(r['status'], 'exposure', vm)
            self.assertEqual(r['exposure']['cycle']['readings'], int(count.split()[0]), vm)
            self.agrees(self.new, vm)
        self.assertEqual(ec(self.new['rows']['brief']), 0.30)

    def test_03_a_lightly_used_lpar_is_reduced_and_cleared(self):
        row, r = self.new['rows']['light'], reduction(self.new, 'light')
        self.assertEqual((ec(row), r['status'], r['exposure']['cycle']['readings'], r['readings']), (0.30, 'noExposure', 0, 43200))
        self.assertNotIn('capped', row['Action'])
        self.assertIn('light: 1.00 -> 0.30; assessed, no exposure: none of 43,200 measured minutes was above it.', exposure_part(self.new))

    def test_04_the_report_says_what_was_done_and_what_is_left(self):
        part = exposure_part(self.new)
        self.assertIn('frac95: 1.00 -> 0.95; recurring served work limits the reduction to 0.95 (the profile alone gives 0.65): 0.95 cores held for '
                      '15 consecutive minutes on at least 2 days', part)
        self.assertIn('frac100: entitlement kept at 1.00; recurring served work withholds the reduction', part)
        self.assertIn('brief: 1.00 -> 0.30; assessed, EXPOSURE: 8 minutes on 1 day above 0.30, of 43,200 measured; the highest 0.95.', part)
        self.assertIn('Review before lowering the cap: brief, tier3, tier4.', part)
        self.assertIn('Recurring Served Work of a Capped LPAR', self.new['text'])
        # An exposed reduction is no clearance: the summary of the LPAR asks for a review; a covered one does not.
        summary = section(self.new['text'], 'LPARs of the Plan (planning profile)')
        self.assertIn('review: capped, and used more than 0.30 in 8 minutes on 1 day', summary)
        self.assertEqual(summary.count('review: capped'), 3)

    def test_05_an_uncapped_lpar_is_sized_as_before(self):
        content = before()
        if content is None:
            self.skipTest('needs the git history')
        old = System(self.tmp, self.LPARS, profile=content).run()
        for vm in ('free', 'freelow'):
            # The minimum size of the pool is one figure of all its LPARs, the capped ones included.
            self.assertEqual(*[{k: v for k, v in o['rows'][vm].items() if k != 'Min Pool Size'} for o in (self.new, old)], vm)
            self.assertNotIn('cappedReduction', member(self.new, vm))
        # What does not recur, and light use, give the figures of before as well.
        for vm in ('brief', 'light', 'tier3', 'tier4'):
            for column in ('Cycle EC', 'Cycle VP', 'Target EC', 'Target VP'):
                self.assertEqual(self.new['rows'][vm][column], old['rows'][vm][column], (vm, column))
        self.assertEqual({vm: ec(old['rows'][vm]) for vm in ('whole', 'daily', 'atcap', 'frac95', 'frac100')},
                         {'whole': 1.40, 'daily': 1.75, 'atcap': 1.85, 'frac95': 0.65, 'frac100': 0.65})
        for vm, row in self.new['rows'].items():
            self.assertGreaterEqual(ec(row), ec(old['rows'][vm]), vm)

    def test_06_every_rounding_option_rounds_the_level_up(self):
        for flag, want in {'--round=0.10': {'whole': 2.00, 'frac95': 1.00, 'precise': 1.30, 'odd97': 0.97},
                           '--roundup=0.25': {'whole': 2.00, 'frac95': 1.00, 'precise': 1.25, 'odd97': 0.97}}.items():
            rows = self.site.run('--decay-over-states', flag)['rows']
            for vm, value in want.items():
                self.assertEqual((ec(rows[vm]), ec(rows[vm], 'Target')), (value, value), (flag, vm))


class PoolObservations(Case):
    def test_the_pool_neither_clears_nor_blocks_a_capped_reduction(self):
        lpars = {'work': capped(days(30), P), 'brief': capped(days(8, on=(3,)), F, **ONE), 'light': capped(days(0), F, **ONE),
                 'free': dict(when=lambda t: False, peak=P)}
        runs = [System(self.tmp, lpars, pool=pool).run() for pool in (False, True)]
        self.assertNotEqual(*[bool(re.search(r'no pool observations|not staged', section(o['text'], 'Entitlement Cut Exposure'), re.I)) for o in runs])
        for vm, status, figure in (('work', 'exposure', 1.95), ('brief', 'exposure', 0.30), ('light', 'noExposure', 0.30)):
            rows = [o['rows'][vm] for o in runs]
            self.assertEqual([ec(r) for r in rows], [figure] * 2, vm)
            self.assertEqual(rows[0]['Action'], rows[1]['Action'], vm)
            if vm == 'work':
                status = 'noExposure'       # nothing it did in the thirty days was above 1.95
            self.assertEqual([reduction(o, vm)['status'] for o in runs], [status] * 2, vm)
        for o in runs:
            self.assertIn('brief: 1.00 -> 0.30; assessed, EXPOSURE: 8 minutes on 1 day above 0.30', exposure_part(o))


class Evidence(Case):
    def test_01_a_recent_change_or_missing_samples_leave_it_unassessed(self):
        gap = lambda t: t.hour in (1, 2, 3, 4)
        out = System(self.tmp, {
            'recent': capped(weekdays(30), P, since=20), 'recentquiet': capped(days(0), P, since=20),
            'holes': capped(weekdays(30), P, missing=gap), 'holesquiet': capped(days(0), P, missing=gap),
            'later': capped(lambda t: t.day in (3, 4, 5) and t.hour == 9, (2.9, 2.5, 12), since=1)}).run()
        for vm, reason in (('recent', '10 days in its current configuration, 28 needed'), ('holes', '83% of its minutes sampled, 90% needed')):
            row, r = out['rows'][vm], reduction(out, vm)
            self.assertLess(ec(row), 1.95, vm)
            self.assertEqual((r['status'], r['gap']), ('exposure', reason), vm)
            self.assertIn('minutes on', row['Action'], vm)
            self.assertIn(f'The reduction is not checked against recurring work: {reason}.', row['Action'], vm)
            self.agrees(out, vm)
            quiet, q = out['rows'][vm + 'quiet'], reduction(out, vm + 'quiet')
            self.assertEqual((q['status'], q['gap']), ('insufficientEvidence', reason), vm)
            self.assertIn(f'the reduction is not checked against recurring work: {reason}. Confirm its busiest periods', quiet['Action'], vm)
            self.assertIn(f'INSUFFICIENT EVIDENCE to assess it: {reason}', exposure_part(out), vm)
        self.assertRegex(exposure_part(out), r'Capped reductions: \d+ assessed with no exposure, \d+ with exposure, 2 without enough evidence')

    def test_02_five_minute_samples_are_counted_and_never_called_minutes(self):
        out = System(self.tmp, {'work': capped(weekdays(30), P), 'quiet': capped(days(0), P)}, step=5).run()
        row, r = out['rows']['work'], reduction(out, 'work')
        self.assertLess(ec(row), 1.95)
        self.assertEqual((r['status'], r['gap'], r['cadenceMinutes']), ('exposure', '5-minute readings, one-minute readings needed', 5))
        self.assertIn('5-minute readings on', row['Action'])
        self.assertEqual(reduction(out, 'quiet')['status'], 'insufficientEvidence')


class Roles(Case):
    def rows(self, lpars, vms=''):
        out = System(self.tmp, lpars, vms=vms).run()
        return out, {n: (ec(r), ec(r, 'Target')) for n, r in out['rows'].items()}

    def pair(self, mode):
        return self.rows({'va': capped(days(30), P, cfg='lpar_type = vios\nvios_peer = vb\n'), 'vb': capped(days(0), P, cfg='lpar_type = vios\n')},
                         vms=f'vios_sizing = {mode}\n')

    def test_01_a_vios_pair_starts_from_the_protected_figures(self):
        out, got = self.pair('match_larger')
        self.assertEqual(got, {'va': (1.95, 1.95), 'vb': (1.95, 1.95)})
        out, got = self.pair('independent')
        self.assertEqual(got['va'], (1.95, 1.95))
        self.assertLess(got['vb'][0], 1.95)
        # A combined pair is sized to carry both: more than either had, by its takeover policy and not by the protection.
        out, got = self.pair('combined')
        self.assertGreater(got['va'][1], 2.0)
        self.assertEqual(reduction(out, 'va')['work']['entitlement'], 1.95)
        self.assertIn('Own target 1.95', out['rows']['va']['Action'])

    def ha(self, mode, **prim):
        return self.rows({'prim': capped(days(30), P, cfg='ha_peer = stby\nha_role = active\n' + mode),
                          'stby': capped(days(20, hour=3), F, cfg='ha_role = standby\n' + mode, **ONE)})

    def test_02_a_standby_share_is_a_share_of_the_protected_figure(self):
        out, got = self.ha('ha_sizing = standby_share\nstandby_share = 0.60\n')
        self.assertEqual(got, {'prim': (1.95, 1.95), 'stby': (1.17, 1.17)})
        self.agrees(out, 'prim')

    def test_03_a_fixed_standby_below_its_own_work_is_kept_and_flagged(self):
        out, got = self.ha('ha_sizing = standby_fixed\nstandby_entitlement = 0.50\n')
        self.assertEqual(got, {'prim': (1.95, 1.95), 'stby': (0.50, 0.50)})
        row = out['rows']['stby']
        self.assertIn('BELOW_PROTECTED_LEVEL', row['Action'] + row['Flags'] + out['text'])
        self.assertIn('80 minutes on 4 days', row['Action'])
        self.assertEqual(reduction(out, 'stby')['status'], 'exposure')


class Finalised(Case):
    """A standby on one frame and its primary on another, both capped: settled when the planning cycle is finalised."""

    def setUp(self):
        self.kept, Cluster.DAYS = Cluster.DAYS, 30
        self.addCleanup(setattr, Cluster, 'DAYS', self.kept)

    def cycle(self, settings, order):
        root = tempfile.mkdtemp(dir=self.tmp)
        _, last = Cluster.build(root, True, settings)
        for serial in Cluster.SYSTEMS:
            path = os.path.join(root, 'stage', serial, '.nfit.cache.states')
            with open(path) as fh:
                states = json.load(fh)
            for spans in states.values():
                spans[0]['metadata']['capped'] = 1
            with open(path, 'w') as fh:
                json.dump(states, fh)
        for serial in order:
            r = Cycle.analyse(root, serial, last)
            self.assertEqual(r.returncode, 0, r.stderr[-800:])
        r = Finaliser.finalise(root)
        self.assertEqual(r.returncode, 0, r.stderr[-800:])
        with open(Finaliser.outputs(root, 'SYSHA1')['plan']) as fh:
            return Cycle.standby_row(root), json.load(fh)['members']['hanodeA']['cappedReduction']

    def test_the_final_figures_are_checked_again_in_either_order(self):
        for settings, figure, status in ((Cycle.SHARE, '1.25', 'noExposure'),
                                         ('[GLOBAL]\nha_sizing = standby_fixed\nstandby_entitlement = 0.50\n', '0.50', 'exposure')):
            results = [self.cycle(settings, order) for order in (('SYSHA1', 'SYSHA2'), ('SYSHA2', 'SYSHA1'))]
            self.assertEqual(*results)
            row, r = results[0]
            self.assertEqual((row['Cycle EC'], row['Target EC'], r['status']), (figure, figure, status))
            self.assertNotIn('Provisional', row['Action'])
            self.assertEqual(row['Action'].count('Own target 1.25'), 1)
            self.assertEqual(row['Action'].count('This LPAR used more than the proposed 0.50 in'), 1 if status == 'exposure' else 0)
            self.assertEqual('BELOW_PROTECTED_LEVEL' in row['Flags'], status == 'exposure')


MODELS = {'sale': 'multiplicative_seasonal', 'trend': 'predictive_peak', 'recent': 'recency_decay'}
CLAMP = ('--enddate-clamp', 'last-complete-month-end')


class Events(Case):
    """One history of ninety days: an event at each month end, and capped work that recurs on ordinary Tuesdays only."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        event = lambda t: (t.month, t.day) in {(1, 28), (1, 29), (1, 30), (2, 25), (2, 26), (2, 27), (3, 25), (3, 26), (3, 27)}
        tuesday = lambda t: t.weekday() == 1 and t.hour == 9 and t.minute < 30 and not event(t)
        ordinary = (0.6, 0.3, 2)
        cls.site = System(cls.tmp, {'cap': capped(tuesday, P, base=ordinary), 'free': dict(when=tuesday, peak=P, base=ordinary),
                                    'busy': capped(lambda t: event(t) and 9 <= t.hour < 15, (1.98, 1.8, 9), base=ordinary)},
                          start=(2026, 1, 1), length=90, profile=before())
        with open(os.path.join(cls.site.dir, 'etc', 'nfit.seasonality.cfg'), 'w') as fh:
            fh.write('[Global]\nmin_history_days = 21\nseasonal_lookback_days = 29\n' + ''.join(
                f'\n[{name}]\nmodel = {model}\ndates = {DATES}\nbaseline_period_days = 10\nmin_historical_periods = 1\nmin_historical_peaks = 2\n'
                for name, model in MODELS.items()))
        cls.earlier = None
        cls.site.run(*CLAMP, '--decay-over-states')
        cls.site.run(*CLAMP, '--enable-windowed-decay')
        cls.site.run(*CLAMP, '--update-history')
        if before() is not None:
            cls.earlier = cls.site.run(*CLAMP, '--seasonal')
            with open(os.path.join(ROOT, 'nfit-profile'), 'rb') as fh:
                cls.site.program(fh.read())
        cls.new = cls.site.run(*CLAMP, '--seasonal')
        cls.again = cls.site.run(*CLAMP, '--seasonal')

    def test_01_the_estimate_stays_and_the_recommendation_is_protected(self):
        for name in MODELS:
            row = self.new['rows', name]['cap']
            self.assertLess(float(row['G3-95W15 EC']), 1.95, name)
            self.assertEqual((ec(row), ec(row, 'Target')), (1.95, 1.95), name)
            self.assertIn('Reduction limited to 1.95 (the profile alone gives', row['Action'], name)
            self.assertNotIn('capped', self.new['rows', name]['free']['Action'], name)
            member_ = self.new['plan', name]['members']['cap']
            self.assertEqual((member_['cappedReduction']['work']['level'], member_['cappedReduction']['status']), (1.95, 'noExposure'), name)
            if self.earlier:
                old = self.earlier['rows', name]
                self.assertEqual(old['cap']['G3-95W15 EC'], row['G3-95W15 EC'], name)
                self.assertLess(ec(old['cap']), 1.95, name)
                self.assertEqual(old['free'], self.new['rows', name]['free'], name)
        # The work of the event itself recurs too: a model that reads recent weeks takes nothing from it.
        self.assertEqual(ec(self.new['rows', 'recent']['busy']), 2.00)
        # An event that needs more than the cap is still given it.
        self.assertGreater(ec(self.new['rows', 'sale']['busy']), 2.00)

    def test_02_older_results_are_made_again_once(self):
        if not self.earlier:
            self.skipTest('needs the git history')
        self.assertGreaterEqual(self.new['log'].count('rule for capped LPARs changed'), 3)
        self.assertNotIn('rule for capped LPARs changed', self.again['log'])
        self.assertGreaterEqual(self.again['log'].count('unchanged since last analysis'), 3)

    def test_03_the_report_of_an_event_states_it(self):
        self.assertIn('Reductions of Capped LPARs (event sale)', self.new['text'])
        part = flat(self.new['text'][self.new['text'].index('Reductions of Capped LPARs (event sale)'):][:3000])
        self.assertIn('cap: 2.00 -> 1.95; recurring served work limits the reduction to 1.95', part)

    def test_04_a_standard_plan_from_before_the_rule_is_not_compared(self):
        if not self.earlier:
            self.skipTest('needs the git history')
        conflicts = lambda out: out['plan-csv', 'sale']['busy']['Normal Plan Conflict']
        self.assertIn('of 1.80', conflicts(self.earlier))
        self.assertEqual(conflicts(self.new), '')


if __name__ == '__main__':
    unittest.main(verbosity=2)
