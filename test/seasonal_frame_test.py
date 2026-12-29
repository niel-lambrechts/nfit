#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/seasonal_frame_test.py
# PURPOSE  : End to end (27 December 2026): the frame and pool totals of an event
#            plan count every shared-processor LPAR on the frame once. Two LPARs,
#            January to March 2026, on a frame of 4 shared processors; each needs
#            more than 2.00 for the event, so together they never fit.
#              1. a missing pool ID leaves the total and the verdict as they are;
#              2. no pool ID at all: no size, no verdict, and the total stated;
#              3. an event limited to one LPAR: the other counts as installed, in
#                 the frame and in its user-defined pool;
#              4. dedicated processors are not counted;
#              5. an unknown entitlement: no fit is claimed;
#              6. an LPAR no longer sampled at the analysis end is not counted.
#            The figures of the LPARs are the same in all of them.
# USAGE    : python3 test/seasonal_frame_test.py
# ==============================================================================
import csv
import glob
import hashlib
import json
import os
import re
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta

from event_date_changes_test import DATES, Site, perl_ready

EVENT_DAYS = ('01-28', '01-29', '01-30', '02-25', '02-26', '02-27', '03-25', '03-26', '03-27')
SIZE = 4.0


def restate(folder):
    """Writes the revisions of the data and the states into the manifest after a test changed them: a cache is read by its manifest."""
    path = os.path.join(folder, '.nfit.cache.manifest')
    with open(path) as fh:
        text = fh.read()
    for key, name in (('data_revision', '.nfit.cache.data'), ('states_revision', '.nfit.cache.states')):
        with open(os.path.join(folder, name), 'rb') as fh:
            text = re.sub(rf'(?m)^{key}: .*$', f'{key}: sha256:{hashlib.sha256(fh.read()).hexdigest()}', text)
    with open(path, 'w') as fh:
        fh.write(text)


def capture(site, name, last=None):
    with open(os.path.join(site.dir, 'input', f'{name}.nmon'), 'w') as fh:
        fh.write(f'AAA,host,{name}\nAAA,SerialNumber,SYNS001\nBBBP,01,Pool,"Shared Pool ID: 0"\n'
                 'BBBL,04,VP,4\nBBBL,06,SMT,8\nBBBL,07,Capped,0\nBBBL,18,Pool,4\n')
        for sample in range(90 * 96):
            when = datetime(2026, 1, 1) + timedelta(minutes=15 * sample)
            if last and f'{when:%Y-%m-%d}' > last:
                break
            key = f'T{sample + 1:05d}'
            load = 3.0 if f'{when:%m-%d}' in EVENT_DAYS else 0.4
            fh.write(f'ZZZZ,{key},{when:%H:%M:%S,%d-%b-%Y}\nLPAR,{key},{load},0,0,0,2\nPROC,{key},1\n')


class Case:
    """One seasonal run on changed configuration states: change(states), and the LPARs the event names."""

    def __init__(self, site, change=None, vms=None):
        states = os.path.join(site.dir, 'stage', 'SYNS001', '.nfit.cache.states')
        with open(states) as fh:
            original = fh.read()
        data = json.loads(original)
        if change:
            change({name: data[name][-1]['metadata'] for name in data})
        with open(states, 'w') as fh:
            json.dump(data, fh)
        restate(os.path.dirname(states))
        with open(os.path.join(site.dir, 'etc', 'nfit.seasonality.cfg'), 'w') as fh:
            fh.write('[Global]\nmin_history_days = 21\nseasonal_lookback_days = 29\n\n[trend]\nmodel = predictive_peak\n'
                     f'dates = {DATES}\nbaseline_period_days = 10\nmin_historical_peaks = 2\n' + (f'vms = {vms}\n' if vms else ''))
        for path in glob.glob(os.path.join(site.dir, 'output', '*')):
            os.unlink(path)
        site.profile('--seasonal', '--force')
        with open(states, 'w') as fh:
            fh.write(original)
        restate(os.path.dirname(states))
        text = ''
        for path in glob.glob(os.path.join(site.dir, 'output', '*seasonal*.log')):
            with open(path) as fh:
                text += fh.read()
        self.window = re.search(r'(?ms)^Event requirements by pool and for the frame.*?^  Not assessed', text)[0]
        self.plan = re.search(r'(?ms)^Seasonal Capacity Plan \(event trend, occ.*?^  Post-event', text)[0]
        self.window_text, self.plan_text = (' '.join(part.split()) for part in (self.window, self.plan))
        with open(glob.glob(os.path.join(site.dir, 'output', '*.capacity-plan.*.csv'))[0]) as fh:
            self.rows = {row['VM']: row for row in csv.DictReader(fh)}
        with open(glob.glob(os.path.join(site.dir, 'output', '*.proposal.*.json'))[0]) as fh:
            self.saved = json.load(fh)

    def frame(self):
        """Members and guarantees of the Frame row."""
        row = re.search(r'(?m)^  Frame +(\d+) +(\S+) +(\d+\.\d+)', self.window)
        return int(row[1]), row[2], float(row[3])


@unittest.skipUnless(perl_ready(), 'perl with JSON and List::MoreUtils needed')
class SeasonalFrameTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix='seasonal-frame-')
        sites = {}
        for kind, last in (('both', None), ('left', '2026-03-18')):
            site = sites[kind] = Site(cls.tmp)
            os.makedirs(os.path.join(site.dir, 'input'))
            capture(site, 'app1')
            capture(site, 'app2', last)
            site.run('./nfit-stage-nmon', '--srcdir', 'input')
            site.calendar(DATES)
            site.measure()

        def without_pool(*names):
            return lambda meta: [meta[name].pop('pool_id') for name in names]

        def user_pool(meta):
            for name in meta:
                meta[name].update(pool_id='7', pool_cpu=4)

        site = sites['both']
        cls.known = Case(site)
        cls.missing = Case(site, without_pool('app2'))
        cls.unknown = Case(site, without_pool('app1', 'app2'))
        cls.limited = Case(site, vms='app1')
        cls.limited_missing = Case(site, without_pool('app2'), vms='app1')
        cls.pool = Case(site, user_pool, vms='app1')
        cls.dedicated = Case(site, lambda meta: meta['app2'].update(shared_enabled=0))
        cls.no_entitlement = Case(site, lambda meta: meta['app2'].pop('entitlement'), vms='app1')
        cls.left = Case(sites['left'])
        cls.limited_left = Case(sites['left'], vms='app1')
        cls.need = float(cls.known.rows['app1']['Plan EC'])

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def assert_short(self, case, total, members=2):
        self.assertEqual(case.frame(), (members, f'{SIZE:.2f}', round(total, 2)))
        self.assertIn('Frame: the guarantees alone exceed the shared processors.', case.window_text)
        self.assertIn(f'({total:.2f} processing units, installed allocations kept) exceed the shared processors ({SIZE:.2f}) by {total - SIZE:.2f}', case.plan_text)
        self.assertNotIn('fit the shared processors', case.window_text + case.plan_text)

    def test_the_fixture(self):
        self.assertTrue(2 < self.need <= SIZE < self.need + 2, self.need)

    def test_a_missing_pool_id_changes_no_total(self):
        self.assert_short(self.known, 2 * self.need)
        self.assert_short(self.missing, 2 * self.need)
        for case in (self.missing, self.unknown):
            self.assertEqual({vm: (row['Plan EC'], row['Plan VP'], row['Action']) for vm, row in case.rows.items()},
                             {vm: (row['Plan EC'], row['Plan VP'], row['Action']) for vm, row in self.known.rows.items()})
        for text in (self.missing.window_text, self.missing.plan_text):
            self.assertIn('Pool not known: 1 LPAR (app2). Counted for the frame.', text)
        self.assertNotIn('Pool not known', self.known.window_text + self.known.plan_text)

    def test_no_pool_id_at_all(self):
        self.assertEqual(self.unknown.frame(), (2, 'unknown', round(2 * self.need, 2)))
        self.assertIn(f'Frame: {2 * self.need:.2f} processing units of entitlement planned for 2 shared-processor LPARs; '
                      'whether the frame has enough processors for them is not checked', self.unknown.plan_text)
        self.assertNotIn('fit the shared processors', self.unknown.window_text + self.unknown.plan_text)

    def test_an_event_limited_to_one_lpar_counts_the_other_as_installed(self):
        for case in (self.limited, self.limited_missing):
            self.assertEqual(list(case.rows), ['app1'])
            self.assert_short(case, self.need + 2)
            self.assertIn('Counted at the installed entitlement: 1 LPAR outside this event (2.00 processing units).', case.plan_text)

    def test_and_in_its_user_defined_pool(self):
        units = int(self.need + 2 + 0.999)
        self.assertIn(f"raise pool 7's maximum to at least {units} first (calculated requirement {self.need + 2:.2f})", self.pool.rows['app1']['Pool Prerequisite'])
        saved, = self.pool.saved['context']['capacityPlan']['pools']
        self.assertEqual((saved['pool'], saved['requirement'], saved['members']), (7, round(self.need + 2, 2), ['app1', 'app2']))
        self.assertEqual(set(self.pool.saved['members']), {'app1'})

    def test_dedicated_processors_are_not_counted(self):
        self.assertEqual(self.dedicated.frame(), (1, f'{SIZE:.2f}', self.need))
        self.assertIn(f'the planned entitlements of 1 shared-processor LPAR ({self.need:.2f} processing units) fit the shared processors', self.dedicated.plan_text)

    def test_an_unknown_entitlement_settles_nothing(self):
        self.assertIn('Frame: not assessed', self.no_entitlement.window_text)
        self.assertIn('Frame: not settled.', self.no_entitlement.plan_text)
        self.assertIn('the entitlement of app2 is not known', self.no_entitlement.plan_text)

    def test_an_lpar_no_longer_sampled_is_not_counted(self):
        self.assertEqual(self.left.frame()[0], 1)
        self.assertIn('the planned entitlements of 1 shared-processor LPAR', self.left.plan_text)
        self.assertNotIn('Counted at the installed entitlement', self.limited_left.plan_text)
        for text in (self.left.window_text, self.left.plan_text, self.limited_left.plan_text):
            self.assertIn('Not counted: 1 LPAR no longer sampled at the analysis end (app2, last on 18 Mar 2026).', text)
        self.assertIn('not sampled at the analysis end', self.left.rows['app2']['Unresolved'])
        self.assertEqual(self.left.rows['app1']['Unresolved'], '')


if __name__ == '__main__':
    unittest.main()
