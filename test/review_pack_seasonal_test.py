#!/usr/bin/env python3
# ==============================================================================
# Tests for dev/review-pack-seasonal: the three seasonal sections are cut from a
# rationale as written (title rules of 70 '='): the Event-Window Plan runs to the
# Seasonal Capacity Plan (it holds sections of its own), the others to the next section;
# a missing section is said to be missing.
# ==============================================================================
import importlib.machinery
import importlib.util
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
loader = importlib.machinery.SourceFileLoader('review_pack_seasonal', str(REPO / 'dev' / 'review-pack-seasonal'))
spec = importlib.util.spec_from_loader('review_pack_seasonal', loader)
R = importlib.util.module_from_spec(spec)
loader.exec_module(R)
RULE = '=' * 70


class ReviewPackSeasonalTests(unittest.TestCase):

    def test_three_sections_each_to_the_next(self):
        text = '\n'.join(['intro', '', 'Event-Window Evidence (event ev)', '  Past windows   : 3', '  At its VPs     : ...', '',
                          'other', RULE, 'Event-Window Plan (event ev)', RULE, '  plan line', RULE, 'Something Else', RULE,
                          'x', RULE, 'Seasonal Capacity Plan (event ev, occurrence 24 to 30 Nov)', RULE, '  capacity line', ''])
        got = R.sections(text)
        self.assertIn('  At its VPs     : ...', got)
        self.assertIn('  plan line', got)
        self.assertIn('Something Else', got)                  # a section of the plan (pool and VP checks, VIOS groups)
        self.assertNotIn('intro', got)
        self.assertIn('  capacity line', got)
        self.assertNotIn('not found', got)

    def test_a_missing_section_is_said_to_be_missing(self):
        self.assertIn('(Seasonal Capacity Plan: not found)', R.sections('Event-Window Evidence (event ev)\n  x\n\n'))


if __name__ == '__main__':
    unittest.main()
