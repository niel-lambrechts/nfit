#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/older_event_evidence_test.py
# PURPOSE  : End to end (27 December 2026): forecasts stored by the nfit-profile
#            before event evidence was stated (77092ac, from this repository's own
#            history) and by the present one, on the same measured history, as
#            nfit-forecast's tournament reads them. Two LPARs on a level load,
#            whose measured ratio is exactly 1; one has its occurrences excluded.
#              1. the multiplicative forecast of a level load is a candidate from
#                 both writers; that of the excluded LPAR from neither;
#              2. a predictive event with three occurrences is one where it asks
#                 for three and not where it asks for four, whatever date its
#                 record names;
#              3. an event never measured, and a weekly one, give none;
#              4. what is left out says why, and the figures read are the same.
# USAGE    : python3 test/older_event_evidence_test.py
# ==============================================================================
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta

from event_date_changes_test import ROOT, Site, perl_ready
from tournament_test import T

WRITER = '77092ac'                                # the last commit before the statement
ONE_A_MONTH = 'dates = 2026-01-28, 2026-02-25, 2026-03-25, 2026-04-29\nduration_days = 1\n'
EXCLUDED = 'exclude_dates = %s\n' % ', '.join(f'app2:{day}:{day}' for day in ('2026-01-28', '2026-02-25', '2026-03-25'))
EVENTS = {
    'level': ('multiplicative_seasonal', ONE_A_MONTH + EXCLUDED),
    'three': ('predictive_peak', ONE_A_MONTH + EXCLUDED + 'min_historical_peaks = 3\n'),
    'four': ('predictive_peak', ONE_A_MONTH + 'min_historical_peaks = 4\n'),
    'weekly': ('multiplicative_seasonal', 'period = weekly\nday_of_week = wed\nduration_days = 1\n')}
UNMEASURED = {'fresh': ('multiplicative_seasonal', ONE_A_MONTH), 'fresh_trend': ('predictive_peak', ONE_A_MONTH + 'min_historical_peaks = 2\n')}
LPARS = ('app1', 'app2')


def earlier_program():
    """The earlier nfit-profile, or None where this is no checkout with its history."""
    show = subprocess.run(['git', '-C', ROOT, 'show', f'{WRITER}:nfit-profile'], capture_output=True)
    return show.stdout if show.returncode == 0 and show.stdout else None


def configure(site, events):
    with open(os.path.join(site.dir, 'etc', 'nfit.seasonality.cfg'), 'w') as fh:
        fh.write('[Global]\nmin_history_days = 21\nseasonal_lookback_days = 29\n')
        for name, (model, lines) in events.items():
            fh.write(f'\n[{name}]\nmodel = {model}\n{lines}baseline_period_days = 10\nmin_historical_periods = 1\n')


@unittest.skipUnless(T and perl_ready() and earlier_program(), 'nfit-forecast, perl with JSON or the earlier nfit-profile not available')
class OlderEventEvidenceTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix='older-evidence-')
        first = Site(cls.tmp)
        os.makedirs(os.path.join(first.dir, 'input'))
        for lpar in LPARS:
            with open(os.path.join(first.dir, 'input', f'{lpar}.nmon'), 'w') as fh:
                fh.write(f'AAA,host,{lpar}\nAAA,SerialNumber,SYNS001\nBBBL,04,VP,4\nBBBL,06,SMT,8\nBBBL,07,Capped,0\nBBBL,18,Pool,8\n')
                for sample in range(90 * 96):
                    when = datetime(2026, 1, 1) + timedelta(minutes=15 * sample)
                    key = f'T{sample + 1:05d}'
                    fh.write(f'ZZZZ,{key},{when:%H:%M:%S,%d-%b-%Y}\nLPAR,{key},1.0,0,0,0,2\nPROC,{key},1\n')
        first.run('./nfit-stage-nmon', '--srcdir', 'input')
        configure(first, EVENTS)
        first.measure()                                                      # one measured history for both writers
        cls.stated = {}
        for writer in ('earlier', 'current'):
            site = Site(cls.tmp, os.path.join(first.dir, 'stage'))
            shutil.copytree(os.path.join(first.dir, 'history'), os.path.join(site.dir, 'history'))
            if writer == 'earlier':
                with open(os.path.join(site.dir, 'nfit-profile'), 'wb') as fh:
                    fh.write(earlier_program())
            configure(site, {**EVENTS, **UNMEASURED})
            site.profile('--seasonal')
            with open(os.path.join(site.dir, 'history', 'SYNS001', 'nfit.hist.2026-03.json')) as fh:
                raw = json.load(fh)
            cls.stated[writer] = {}
            for event, (model, _lines) in {**EVENTS, **UNMEASURED}.items():
                record = raw['2026-03']['SeasonalEventSnapshots'][event]['ModelForecasts'][model]
                entry = T['_tournament_stated'](raw['2026-03']['SeasonalEventSnapshots'], 'ad', event, [event])[model]
                cls.stated[writer][event] = (record, entry, T['tournament_live_pool'](raw, 'ad', event)['pool'])

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def candidates(self, writer, event):
        record, entry, pool = self.stated[writer][event]
        model = {**EVENTS, **UNMEASURED}[event][0]
        read = {vm: by_profile['G3-95W15'] for vm, by_profile in (entry['forecasts'] or {}).items() if 'G3-95W15' in by_profile}
        self.assertEqual({vm: by_profile['G3-95W15'][model] for vm, by_profile in pool.items() if model in by_profile.get('G3-95W15', {})}, read)
        return read

    def test_only_the_present_writer_states_the_evidence(self):
        states = lambda writer: ['event_evidence' in entry for event in self.stated[writer].values() for vm in LPARS
                                 for entry in (event[0][vm].get('components') or {}).values()]
        self.assertFalse(any(states('earlier')))
        self.assertTrue(all(states('current')))

    def test_a_measured_ratio_of_one_is_a_candidate_from_both_writers(self):
        for writer in self.stated:
            record = self.stated[writer]['level'][0]
            self.assertEqual([record[vm]['components']['G3-95W15']['seasonal_multiplier'] for vm in LPARS], [1, 1], writer)
            self.assertEqual(self.candidates(writer, 'level'), {'app1': 1.0}, writer)             # not the LPAR without an occurrence of its own

    def test_a_predictive_record_is_a_candidate_only_with_its_projection(self):
        for writer in self.stated:
            self.assertEqual(self.candidates(writer, 'three'), {'app1': 1.0}, writer)
            self.assertEqual(self.candidates(writer, 'four'), {}, writer)
            self.assertEqual(self.stated[writer]['four'][1]['statedTarget'], '2026-04-29', writer)      # named, and no forecast for it

    def test_an_event_without_a_measured_occurrence_gives_no_candidate(self):
        for writer in self.stated:
            for event in ('weekly', 'fresh', 'fresh_trend'):
                self.assertEqual(self.candidates(writer, event), {}, (writer, event))

    def test_what_is_left_out_says_why_and_both_writers_agree(self):
        why = {'earlier': T['ZONE2_UNVERIFIED'], 'current': T['ZONE2_NO_EVIDENCE']}
        for event in {**EVENTS, **UNMEASURED}:
            left = {writer: self.stated[writer][event][1]['leftOut'] for writer in self.stated}
            for writer in left:
                self.assertEqual(set(left[writer].values()) - {why[writer]}, set(), (writer, event))
            self.assertEqual(set(left['earlier']), set(left['current']), event)
            self.assertEqual(self.stated['earlier'][event][1]['forecasts'] or {}, self.stated['current'][event][1]['forecasts'] or {}, event)
        self.assertEqual(self.stated['earlier']['four'][1]['reason'], why['earlier'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
