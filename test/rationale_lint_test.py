#!/usr/bin/env python3
# ==============================================================================
# Unit tests for dev/rationale-lint (v10 step 2a): each kind of finding on a
# small text, what is not a finding, and the report without the lines' text.
# ==============================================================================
import importlib.machinery
import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
LINT = os.path.abspath(os.path.join(HERE, '..', 'dev', 'rationale-lint'))


def _load():
    loader = importlib.machinery.SourceFileLoader('rationale_lint', LINT)
    spec = importlib.util.spec_from_loader('rationale_lint', loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


class RationaleLintTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lint = _load()

    def kinds(self, text):
        return [(kind, n) for kind, n, _ in self.lint.lint(text)]

    def test_a_clean_text_has_no_finding(self):
        text = ('Title\n' + '=' * 70 + '\n'
                '  Period   : 2026-09-01 to 2026-09-30\n'
                '  LPARs    : 3 analysed, with a value that is continued on the next line of the block because it is long enough\n'
                '             to need it\n'
                '  Capacity : not assessed\n\n'
                '  LPAR   Pool  Installed  Status\n'
                '  app    20         1.50  reduce\n'
                '  viosA  4         12.00  no change\n')
        self.assertEqual(self.kinds(text), [])

    def test_a_line_over_the_width_is_found_and_a_path_is_not(self):
        over = '  ' + ' '.join(['word'] * 30)
        path = '  Written to /' + 'directory/' * 12 + 'file.txt'
        self.assertEqual(self.kinds('In this file: x\n' + over + '\n' + path + '\n'), [('width', 2)])

    def test_the_report_identity_is_not_measured(self):
        invocation = 'Invocation: ' + ' '.join(['--option value'] * 12)
        self.assertEqual(self.kinds(invocation + '\nIn this file: the plan.\n'), [])

    def test_values_of_a_block_begin_in_one_column(self):
        text = '  Period  : a\n  LPARs    : b\n  Capacity : c\n'
        self.assertEqual(self.kinds(text), [('label', 1)])
        # A new indent or an empty line begins another block.
        self.assertEqual(self.kinds('  Period : a\n\n  Capacity : c\n    Sub : d\n'), [])

    def test_a_continuation_stands_under_its_value(self):
        long = '  Label : ' + ' '.join(['value'] * 18)
        self.assertEqual(self.kinds(long + '\n            continued\n'), [('continuation', 2)])
        self.assertEqual(self.kinds(long + '\n          continued\n'), [])
        # A line far from the value column is content of its own.
        self.assertEqual(self.kinds(long + '\n                              Sub-heading:\n'), [])

    def test_cells_sit_in_their_columns(self):
        text = ('  LPAR   Pool  Installed  Status\n'
                '  app    20         1.50  reduce\n'
                '  viosA  4       12.00   no change\n')
        self.assertEqual(self.kinds(text), [('table', 3)])

    def test_the_report_names_no_line_unless_asked(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'r.log')
            with open(path, 'w') as fh:
                fh.write('  Period  : secret-name\n  LPARs    : b\n  Capacity : c\n')
            run = subprocess.run([sys.executable, LINT, path], capture_output=True, text=True)
            self.assertEqual(run.returncode, 1)
            self.assertIn('label 1 (lines 1)', run.stdout)
            self.assertNotIn('secret-name', run.stdout)
            shown = subprocess.run([sys.executable, LINT, '--show', path], capture_output=True, text=True)
            self.assertIn('secret-name', shown.stdout)
            clean = os.path.join(tmp, 'c.log')
            with open(clean, 'w') as fh:
                fh.write('  Period : a\n')
            self.assertEqual(subprocess.run([sys.executable, LINT, clean], capture_output=True, text=True).returncode, 0)


if __name__ == '__main__':
    unittest.main()
