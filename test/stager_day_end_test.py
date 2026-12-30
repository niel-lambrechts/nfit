#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/stager_day_end_test.py
# PURPOSE  : The end of the last UTC day of a run of nfit-stage-influxdb (30
#            December 2026): the readings of its last second count, whatever their
#            fraction, and those of the next midnight belong to the next day. For
#            CPU, configuration and pool queries, for full runs, appends and
#            --pool-only, and whatever the length of the slices.
# USAGE    : python3 test/stager_day_end_test.py
# ==============================================================================
import gzip
import csv
import os
import types
import unittest

import stager_pool_test as pool
from stager_pool_test import DAY_NS, NS
from stager_selection_test import StagerCase

DAY = 86400 * NS
# Offsets from a midnight, and PhysC of the reading there.
EDGE = {-NS: 5.0, -NS // 2: 6.0, -1: 6.5, 0: 7.0, NS // 2: 7.5}


class DayEndTests(StagerCase):

    def setUp(self):
        super().setUp()
        self.fake.points = self.points('vmA')
        for day in (0, 1, 2):
            for offset, value in EDGE.items():
                for p in self.ALL[:3]:                                           # cpu_util, kernel and processor_pool of vmA
                    p = {**p, 'time_ns': DAY_NS + day * DAY + offset, 'fields': dict(p['fields'])}
                    if p['measurement'] == 'cpu_util':
                        p['fields']['physical_consumed'] = value
                    self.fake.points.append(p)

    def edges(self, stage=None):
        """The readings within a second of a midnight: [(time, PhysC)]"""
        with open(self.path('S1', '.nfit.cache.data', stage)) as fh:
            return [(row['Timestamp'][5:], float(row['PhysC'])) for row in csv.DictReader(fh) if float(row['PhysC']) >= 5]

    def pool_times(self, stage=None):
        with gzip.open(self.path('S1', self.st.POOL_OBSERVATIONS_FILE, stage), 'rt') as fh:
            times = [int(row['time_ns']) - DAY_NS for row in csv.DictReader(fh)]
        return [t for t in times if t in {day * DAY + offset for day in (0, 1, 2) for offset in EDGE}]

    FIRST = [('10-01 00:00:00', 7.0), ('10-01 00:00:00', 7.5), ('10-01 23:59:59', 5.0), ('10-01 23:59:59', 6.0), ('10-01 23:59:59', 6.5)]
    SECOND = [(ts.replace('10-01', '10-02'), v) for ts, v in FIRST]

    def test_each_reading_is_of_one_day(self):
        for name, days, expected in (('one', '--startd 2026-10-01 --endd 2026-10-01', self.FIRST), ('two', '--startd 2026-10-02 --endd 2026-10-02', self.SECOND),
                                     ('both', '--startd 2026-10-01 --endd 2026-10-02', self.FIRST + self.SECOND)):
            for hours in ('1', '7', '24', '1000'):
                with self.subTest(days=name, slice_hours=hours):
                    stage = os.path.join(self.tmp, name + hours)
                    self.stager(f'--mgsys S1 {days} --slice-hours {hours}', stage=stage)
                    self.assertEqual(self.edges(stage), expected)
                    self.assertEqual(len(self.pool_times(stage)), len(expected))
                    first = 0 if name != 'two' else DAY
                    last = DAY if name == 'one' else 2 * DAY
                    self.assertEqual((min(self.pool_times(stage)), max(self.pool_times(stage))), (first, last - 1))
                    self.assertEqual(self.manifest('S1', stage)['pool_window_ns'], f'[{DAY_NS + first}, {DAY_NS + last})')

    def test_append_and_pool_only(self):
        self.stager('--mgsys S1 --startd 2026-10-01 --endd 2026-10-01 --pool-capture off')
        self.stager('--mgsys S1 --append --endd 2026-10-02')
        self.assertEqual(self.edges(), self.FIRST + self.SECOND)
        self.stager('--mgsys S1 --pool-only')
        self.assertEqual((len(self.pool_times()), max(self.pool_times())), (10, 2 * DAY - 1))

    def test_configuration_queries(self):
        asked = []
        client = types.SimpleNamespace(query=lambda q: asked.append(q) or types.SimpleNamespace(items=lambda: []))
        source = pool.load(pool.STAGER, 'stager_day_end')
        for start, end, after in (('2026-10-01', '2026-10-01', '2026-10-02'), ('2026-12-01', '2026-12-31', '2027-01-01'), ('2028-02-28', '2028-02-28', '2028-02-29')):
            source.get_config_events_by_measurement(client, 1, ['entitlement'], 'cpu_util', '(host = \'vmA\')', start, end)
            self.assertIn(f"time >= '{start}T00:00:00Z' AND time < '{after}T00:00:00Z' GROUP BY time(6h)", asked[-1])
            self.assertIn(f"AND time < '{start}T00:00:00Z' GROUP BY", asked[-2])


if __name__ == '__main__':
    unittest.main(verbosity=2)
