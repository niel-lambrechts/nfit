#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/exclusion_rules_test.py
# PURPOSE  : nfit-forecast's _parse_exclusion_rules_canonical: an exclusion rule
#            whose dates cannot be read is reported and skipped, and the valid
#            rules beside it are kept (it stopped the run with a NameError on an
#            undefined name). Also: scope in lower case, a reversed range put in
#            order, identical rules once, a deterministic order. The method is
#            extracted with ast and run in isolation (pandas only).
# USAGE    : python3 test/exclusion_rules_test.py   (NFIT_FORECAST=<path> to test another copy)
# ==============================================================================
import ast
import contextlib
import io
import os
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
FORECAST = os.environ.get('NFIT_FORECAST') or os.path.abspath(os.path.join(HERE, '..', '..', 'nfit-forecast', 'nfit-forecast'))

try:
    import pandas as pd
except ImportError:          # the parser needs pandas; nothing else
    pd = None


def load():
    if pd is None or not os.path.exists(FORECAST):
        return None
    with open(FORECAST, encoding='utf-8') as fh:
        tree = ast.parse(fh.read())
    nodes = [n for c in tree.body if isinstance(c, ast.ClassDef)
             for n in c.body if isinstance(n, ast.FunctionDef) and n.name == '_parse_exclusion_rules_canonical']
    ns = {'pd': pd}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), FORECAST, 'exec'), ns)
    return ns.get('_parse_exclusion_rules_canonical')


PARSE = load()


class Holder:
    def __init__(self):
        self.log_messages = []


@unittest.skipUnless(PARSE, 'nfit-forecast or pandas unavailable')
class ExclusionRulesTests(unittest.TestCase):

    def parse(self, text):
        holder, out = Holder(), io.StringIO()
        with contextlib.redirect_stdout(out):
            rules = PARSE(holder, {'exclude_dates': text})
        return rules, holder.log_messages, out.getvalue()

    def test_an_unreadable_rule_is_reported_and_skipped(self):
        rules, log, printed = self.parse('vm1:2026-13-45, *:2026-03-01:2026-03-02')
        self.assertEqual(rules, [('*', '2026-03-01', '2026-03-02')])
        self.assertEqual(log, ["[WARN] Invalid exclusion rule syntax: 'vm1:2026-13-45'. Ignoring."])
        self.assertIn("Invalid exclusion rule syntax: 'vm1:2026-13-45'", printed)

    def test_normalised_and_ordered(self):
        rules, log, _ = self.parse('VM2:2026-02-10:2026-02-01\nvm2:2026-02-01:2026-02-10, all:2026-01-05')
        self.assertEqual(rules, [('all', '2026-01-05', '2026-01-05'), ('vm2', '2026-02-01', '2026-02-10')])
        self.assertEqual(log, [])

    def test_no_rules(self):
        self.assertEqual(self.parse('')[0], [])


if __name__ == '__main__':
    unittest.main()
