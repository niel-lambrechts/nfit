#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/event_profile_changes_test.py
# PURPOSE  : End to end (26 December 2026): a profile is edited after an event was
#            measured on it. Its stored occurrences answer another question than
#            the profile asks now, so the plans that rest on it are withheld until
#            the months are measured again; another profile's edit changes nothing.
#            Records that state what each profile measured, and older ones that
#            state a fingerprint of the whole file, are both told apart, and a
#            forecast made before the edit is not reused. The method and the
#            checks are those of event_evidence_changes_test.py; each day is
#            twice as busy from 12:00 to 16:00, so that its percentiles differ.
# USAGE    : python3 test/event_profile_changes_test.py
# ==============================================================================
import glob
import json
import os
import unittest

import event_evidence_changes_test as E
from event_evidence_changes_test import BOTH, DATES

PROFILES = 'etc/nfit.profiles.cfg'
PLANNED = (PROFILES, '[G3-95W15]\nnfit_flags = -p 95 ', '[G3-95W15]\nnfit_flags = -p 50 ')
OTHER = (PROFILES, '[G1-99W5]\nnfit_flags = -p 99 ', '[G1-99W5]\nnfit_flags = -p 50 ')
BATCH = (PROFILES, '[B3-95W15]\nnfit_flags = -p 95 ', '[B3-95W15]\nnfit_flags = -p 50 ')
TIER = ('etc/nfit.vms.cfg', '', '[app1]\ntier = G3\n')
WEEKDAYS = (PROFILES, '[G3-95W15]\nnfit_flags = -p 95 -w 15 ', '[G3-95W15]\nnfit_flags = -p 95 -w 15 -online -no-weekends ')
FILTER = (PROFILES, '[G3-95W15]\nnfit_flags = -p 95 -w 15 --filter-above-perc 20 ', '[G3-95W15]\nnfit_flags = -p 95 -w 15 --filter-above-perc 90 ')
TWO_FILTERS = (PROFILES, '[G1-99W5]\nnfit_flags = -p 99 -w 5 --filter-above-perc 30 ', '[G1-99W5]\nnfit_flags = -p 99 -w 5 --filter-above-perc 35 ')


@unittest.skipUnless(E.perl_ready(), 'perl with JSON and List::MoreUtils needed')
class EventProfileChangesTests(E.EventEvidenceChangesTests):

    REASON, TAG, UNRESOLVED = 'what a profile measures changed after the event was measured.', '[EVENT_PROFILE_CHANGED]', 'event profile changed'
    CASES = {
        'percentile': ((DATES, ''), (DATES, '', PLANNED), BOTH, '2026-03'),
        'percentile, older records': ((DATES, ''), (DATES, '', PLANNED), BOTH, '2026-03'),
        'percentile, after a forecast': ((DATES, ''), (DATES, '', PLANNED), BOTH, '2026-03'),
        # Office hours on weekdays: the weekends, and the nights, are no part of the profile any more.
        'weekday hours': ((DATES, ''), (DATES, '', WEEKDAYS), BOTH, '2026-03'),
        # An older record does not state the low-load filter.
        'low-load filter, older records': ((DATES, ''), (DATES, '', FILTER), BOTH, '2026-03'),
        'two filters, older records': ((DATES, ''), (DATES, '', FILTER, TWO_FILTERS), BOTH, '2026-03'),
        'another profile': ((DATES, ''), (DATES, '', OTHER), (), ''),
        'another profile, older records': ((DATES, ''), (DATES, '', OTHER), (), ''),
        # Without a configured tier O3-95W15 and B3-95W15 choose the planning profile: here the edit turns G3 into O3.
        'a profile that chooses the plan': ((DATES, ''), (DATES, '', BATCH), BOTH, '2026-03'),
        'the same, with a tier': ((DATES, '', TIER), (DATES, '', TIER, BATCH), (), ''),
    }
    IN_FULL = ('percentile', 'weekday hours')

    @staticmethod
    def load(when):
        return E.EventEvidenceChangesTests_load(when) / (1 if 12 <= when.hour < 16 else 2)

    @classmethod
    def prepare(cls, name, site, before):
        if name.endswith('older records'):
            # As a build before this one wrote them: the fingerprint of the profile file, not what each profile measured.
            for path in glob.glob(os.path.join(site.dir, 'history', 'SYNS001', 'nfit.hist.2026-*.json')):
                with open(path) as fh:
                    data = json.load(fh)
                for month in data.values():
                    for event in month.get('SeasonalEventSnapshots', {}).values():
                        event['definitions'].pop('profiles', None)
                with open(path, 'w') as fh:
                    json.dump(data, fh)
        elif name.endswith('after a forecast'):
            E.configure(site, before)
            cls.before = E.forecast(site)

    def test_an_edit_that_concerns_no_past_reading_says_nothing(self):
        # The run names the other profile, whose own figures are concerned; the rows, planned on theirs, say nothing.
        for name, profile in (('another profile', 'G1-99W5'), ('another profile, older records', 'G1-99W5'), ('the same, with a tier', 'B3-95W15')):
            run = self.runs[name]['edited']
            self.assertRegex(run['log'], rf'sale in 2026-03 measured {profile} on another definition than now \(percentile 9[59], now 50\) for 1 LPAR\.')
            self.assertNotIn('G3-95W15 on another definition', run['log'])
            self.assertNotIn('measures changed after the event was measured.', ' '.join(run['rationale'].split()))

    def assert_withheld(self, run, event, month):
        # Two filters edited: which file the older record was made on cannot be established, and the row says so.
        unknown = 'cannot be shown to have measured' in run['log']
        self.REASON = 'the event cannot be shown to have been measured as its profile is defined now.' if unknown else type(self).REASON
        super().assert_withheld(run, event, month)

    def test_an_older_record_names_the_filter_only_where_it_is_established(self):
        action = {name: self.runs[f'{name}, older records']['edited']['trend', 'row']['Action'] for name in ('low-load filter', 'two filters')}
        self.assertIn('G3-95W15 is measured on another definition now (low-load filter 20, now 90) than in trend in 2026-01, 2026-02, 2026-03.', action['low-load filter'])
        self.assertIn('G3-95W15 cannot be shown to have been measured as now in trend in 2026-01, 2026-02, 2026-03 (the low-load filter then is not recorded)', action['two filters'])

    def test_a_profile_that_chooses_the_planning_profile_is_named_as_such(self):
        run = self.runs['a profile that chooses the plan']
        self.assertIn('B3-95W15 is measured on another definition now (percentile 95, now 50) than in trend in 2026-01, 2026-02, 2026-03, '
                      'and with no tier configured it helps to choose the planning profile.', run['edited']['trend', 'row']['Action'])

    def test_a_forecast_made_before_the_edit_is_not_reused(self):
        self.assertNotEqual(self.before['sale', 'plan']['Action'], 'withheld')
        self.assertNotIn('unchanged since last analysis', self.runs['percentile, after a forecast']['edited']['log'])

    def test_the_row_names_the_profile_the_difference_and_every_month(self):
        action = self.runs['percentile']['edited']['trend', 'row']['Action']
        self.assertIn('G3-95W15 is measured on another definition now (percentile 95, now 50) than in trend in 2026-01, 2026-02, 2026-03. '
                      'Measure 2026-01 and 2026-02 and 2026-03 again before changing the allocation.', action)


E.EventEvidenceChangesTests_load = E.EventEvidenceChangesTests.load
del E.EventEvidenceChangesTests                                                # imported for its checks, not to run again


if __name__ == '__main__':
    unittest.main()
