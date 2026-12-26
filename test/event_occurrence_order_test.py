#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/event_occurrence_order_test.py
# PURPOSE  : End to end (26 December 2026): two occurrences of an event in one
#            month. History holds one observation per event and month, of the
#            first occurrence listed that ends in it. An edit that puts another
#            one first is withheld until the month is measured again; one that
#            does not changes nothing. The method, the data and the checks are
#            those of event_evidence_changes_test.py: each plan is held against
#            that of a history measured on the edited calendar.
# USAGE    : python3 test/event_occurrence_order_test.py
# ==============================================================================
import unittest

import event_evidence_changes_test as E
from event_evidence_changes_test import BOTH, DATES

EARLIER, MARCH = '2026-03-16:2026-03-18', '2026-03-25:2026-03-27'
EARLIER_FIRST = DATES.replace(MARCH, f'{EARLIER}, {MARCH}')
EARLIER_LAST = DATES.replace(MARCH, f'{MARCH}, {EARLIER}')


@unittest.skipUnless(E.perl_ready(), 'perl with JSON and List::MoreUtils needed')
class EventOccurrenceOrderTests(E.EventEvidenceChangesTests):

    CASES = {
        'another listed first': ((DATES, ''), (EARLIER_FIRST, ''), BOTH, '2026-03'),
        'the two put in another order': ((EARLIER_LAST, ''), (EARLIER_FIRST, ''), BOTH, '2026-03'),
        'and back': ((EARLIER_FIRST, ''), (EARLIER_LAST, ''), BOTH, '2026-03'),
        'another listed after it': ((DATES, ''), (EARLIER_LAST, ''), (), ''),
        'the months in another order': ((DATES, ''), (', '.join(reversed(DATES.split(', '))), ''), (), ''),
    }
    IN_FULL = ('another listed first', 'and back')

    def test_the_report_is_made_from_the_last_occurrence_whatever_the_order(self):
        # The multiplicative model is run once for each occurrence of the month; its plan is for the next one, in April.
        for name in ('another listed after it', 'and back'):
            self.assertEqual(self.runs[name]['edited']['sale', 'plan']['Occurrence Start'], '2026-04-27', name)


del E.EventEvidenceChangesTests                                                # imported for its checks, not to run again


if __name__ == '__main__':
    unittest.main()
