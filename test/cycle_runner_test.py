#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/cycle_runner_test.py
# PURPOSE  : scripts/run-nfit-cycle-parallel with --update-history (v10 R6): the
#            history needs the results of both decay models, so the analysis of
#            the model(s) the cycle did not run is made first for each system,
#            outside the cycle; a failed one is named and that history is not
#            run. Driven by a stub nfit-profile (NFIT_PROFILE_CMD) that records
#            each command; nothing is analysed.
# USAGE    : python3 test/cycle_runner_test.py
# ==============================================================================
import os
import shutil
import stat
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
RUNNER = os.path.join(HERE, '..', 'scripts', 'run-nfit-cycle-parallel')

STUB = r'''#!/bin/bash
# Records its arguments; fails where FAIL_ON (a word of the arguments and a system name) matches.
echo "$*" >> "$STUB_LOG"
if [ -n "${FAIL_ON:-}" ]; then
    set -- $FAIL_ON
    case " $(tail -n 1 "$STUB_LOG") " in *" $1 "*"/$2 "*) exit 1 ;; esac
fi
case " $* " in *" --finalise-cycle "*)
    echo "Planning cycle T: finalised"
    times=$(grep -c -e '--finalise-cycle' "$STUB_LOG")
    if [ -n "${CYCLE_FILE:-}" ]; then echo "finalisation $times" > "$CYCLE_FILE"; fi     # other files each time
    if [ "${FAIL_REPEAT:-}" = 1 ] && [ "$times" -gt 1 ]; then exit 1; fi ;;
esac
exit 0
'''


class RunnerHistoryTests(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='runner-')
        self.stage = os.path.join(self.tmp, 'stage')
        for name in ('A', 'B'):
            os.makedirs(os.path.join(self.stage, name))
        self.stub = os.path.join(self.tmp, 'nfit-profile')
        with open(self.stub, 'w') as fh:
            fh.write(STUB)
        os.chmod(self.stub, os.stat(self.stub).st_mode | stat.S_IXUSR)
        self.log = os.path.join(self.tmp, 'calls.log')
        self.cycle = os.path.join(self.tmp, 'cycle')

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_runner(self, *args, fail_on=None, **stub):
        env = dict(os.environ, NFIT_PROFILE_CMD=self.stub, STUB_LOG=self.log, FAIL_ON=fail_on or '', **stub)
        r = subprocess.run(['bash', RUNNER, '--stage', self.stage, '--cycle', self.cycle, '--jobs', '1'] + list(args),
                           capture_output=True, text=True, env=env, timeout=120)
        with open(self.log) as fh:
            calls = [line.split() for line in fh.read().splitlines()]
        return r, calls

    def of(self, calls, name):
        """The calls for one system, in order, as (kind, model flag)."""
        out = []
        for c in calls:
            if f'{self.stage}/{name}' not in c:
                continue
            kind = 'history' if '--update-history' in c else 'cycle' if '--cycle' in c else 'analysis'
            model = next((f for f in c if f in ('--decay-over-states', '--enable-windowed-decay')), 'state')
            out.append((kind, model))
        return out

    def test_hybrid_cycle_runs_the_windowed_analysis_before_the_history(self):
        r, calls = self.run_runner('--update-history')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        for name in ('A', 'B'):
            self.assertEqual(self.of(calls, name), [('cycle', '--decay-over-states'), ('analysis', '--enable-windowed-decay'),
                                                    ('history', 'state')], name)
        prereq = next(c for c in calls if '--enable-windowed-decay' in c)
        self.assertNotIn('--cycle', prereq)                            # outside the cycle
        self.assertIn('--runq-perc-behavior=match', prereq)
        self.assertIn('first the windowed analysis it needs, outside the cycle', r.stdout)

    def test_windowed_and_state_cycles(self):
        r, calls = self.run_runner('--model', 'windowed', '--update-history')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.of(calls, 'A'), [('cycle', '--enable-windowed-decay'), ('analysis', '--decay-over-states'), ('history', 'state')])
        os.remove(self.log)
        shutil.rmtree(self.cycle, ignore_errors=True)
        r, calls = self.run_runner('--model', 'state', '--update-history')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.of(calls, 'A'), [('cycle', 'state'), ('analysis', '--decay-over-states'),
                                               ('analysis', '--enable-windowed-decay'), ('history', 'state')])
        self.assertIn('first the hybrid and windowed analysis it needs', r.stdout)

    def test_no_history_no_extra_analysis(self):
        r, calls = self.run_runner()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.of(calls, 'A'), [('cycle', '--decay-over-states')])

    def test_a_failed_prerequisite_is_named_and_its_history_not_run(self):
        r, calls = self.run_runner('--update-history', fail_on='--enable-windowed-decay B')
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.of(calls, 'B'), [('cycle', '--decay-over-states'), ('analysis', '--enable-windowed-decay')])
        self.assertEqual(self.of(calls, 'A')[-1], ('history', 'state'))     # the other system goes on
        with open(self.cycle + '.logs/failed.txt') as fh:
            self.assertIn('B: history-windowed failed', fh.read())

    def test_nothing_after_the_cycle_runs_when_the_finalisation_fails(self):
        # A cycle refused (its configuration changed, for one) leaves the history alone (26 December 2026).
        after = ('--update-history', '--seasonal', '--forecast', 'ev')
        r, calls = self.run_runner(*after, fail_on='--finalise-cycle cycle')
        self.assertEqual(r.returncode, 1)
        self.assertIn('Finalisation FAILED', r.stdout)
        self.assertIn('After the cycle: not run, because the cycle is not finalised; no history was written', r.stdout)
        self.assertEqual(self.of(calls, 'A'), [('cycle', '--decay-over-states')])
        self.assertEqual(self.of(calls, 'B'), [('cycle', '--decay-over-states')])

    def test_nothing_after_the_cycle_runs_when_an_analysis_fails(self):
        r, calls = self.run_runner('--update-history', '--seasonal', fail_on='--cycle B')
        self.assertEqual(r.returncode, 1)
        self.assertIn('Not finalised: 1 step(s) failed', r.stdout)
        self.assertIn('After the cycle: not run', r.stdout)
        self.assertEqual(self.of(calls, 'A'), [('cycle', '--decay-over-states')])

    def test_nothing_after_the_cycle_runs_when_the_second_finalisation_disagrees(self):
        after = ('--verify-repeat', '--update-history', '--seasonal', '--forecast', 'ev')
        for stub, message in (({'FAIL_REPEAT': '1'}, 'Second finalisation: FAILED (see finalise-repeat.out)'),
                              ({'CYCLE_FILE': os.path.join(self.cycle, 'cycle-summary.csv')},
                               'Second finalisation: cycle files changed: the cycle does not repeat (see finalise-repeat.out)')):
            os.makedirs(self.cycle, exist_ok=True)
            if os.path.exists(self.log):
                os.unlink(self.log)
            r, calls = self.run_runner(*after, **stub)
            self.assertEqual(r.returncode, 1, message)
            self.assertIn(message, r.stdout)
            self.assertIn('After the cycle: not run, because the cycle is not finalised and verified; no history was written', r.stdout)
            self.assertEqual(self.of(calls, 'A'), [('cycle', '--decay-over-states')], message)
            self.assertEqual(self.of(calls, 'B'), [('cycle', '--decay-over-states')], message)

    def test_a_verified_cycle_goes_on(self):
        r, calls = self.run_runner('--verify-repeat', '--seasonal')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('Second finalisation: cycle files unchanged', r.stdout)
        self.assertEqual(len([c for c in calls if '--seasonal' in c]), 2)

    def test_the_seasonal_run_alone_follows_a_finalised_cycle(self):
        r, calls = self.run_runner('--seasonal')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(len([c for c in calls if '--seasonal' in c]), 2)

    def test_config_reaches_the_history_update(self):
        # The history update reads the VM configuration as the analyses do (config-all.csv warning, 11 Dec).
        config = os.path.join(self.tmp, 'config-all.csv')
        with open(config, 'w') as fh:
            fh.write('header\n')
        r, calls = self.run_runner('--config', config, '--update-history')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        history = [c for c in calls if '--update-history' in c]
        prereq = [c for c in calls if '--enable-windowed-decay' in c]
        self.assertTrue(history and prereq)
        for c in history + prereq:
            self.assertIn('--config', c)
            self.assertEqual(c[c.index('--config') + 1], config)



class RunnerExpectedSystemsTests(unittest.TestCase):
    """--cycle-systems (22 December 2026): the expected estate reaches every analysis, selects the systems when --systems
    is absent, bounds --systems, and a cycle never silently keeps a different list. Errors name no managed system."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='runner-expected-')
        self.stage = os.path.join(self.tmp, 'stage')
        for name in ('A', 'B', 'C'):
            os.makedirs(os.path.join(self.stage, name))
        self.stub = os.path.join(self.tmp, 'nfit-profile')
        with open(self.stub, 'w') as fh:
            fh.write(STUB)
        os.chmod(self.stub, os.stat(self.stub).st_mode | stat.S_IXUSR)
        self.log = os.path.join(self.tmp, 'calls.log')
        self.cycle = os.path.join(self.tmp, 'cycle')
        self.listed = self.write_list('expected.txt', 'A\nB\n')

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write_list(self, name, text):
        path = os.path.join(self.tmp, name)
        with open(path, 'w') as fh:
            fh.write(text)
        return path

    def run_runner(self, *args):
        env = dict(os.environ, NFIT_PROFILE_CMD=self.stub, STUB_LOG=self.log, FAIL_ON='')
        r = subprocess.run(['bash', RUNNER, '--stage', self.stage, '--cycle', self.cycle, '--jobs', '1'] + list(args),
                           capture_output=True, text=True, env=env, timeout=120)
        calls = []
        if os.path.exists(self.log):
            with open(self.log) as fh:
                calls = [line.split() for line in fh.read().splitlines()]
        return r, calls

    def analysed(self, calls):
        return sorted(os.path.basename(c[c.index('--nmondir') + 1]) for c in calls if '--cycle' in c and '--nmondir' in c)

    def test_the_list_selects_the_systems_and_reaches_every_analysis(self):
        r, calls = self.run_runner('--cycle-systems', self.listed)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.analysed(calls), ['A', 'B'])                     # C is staged but not expected
        for c in calls:
            if '--nmondir' in c:
                self.assertEqual(c[c.index('--cycle-systems') + 1], self.listed)
        self.assertIn('expected systems (--cycle-systems): 2', r.stdout)

    def test_systems_may_choose_part_of_the_list(self):
        r, calls = self.run_runner('--cycle-systems', self.listed, '--systems', 'B')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.analysed(calls), ['B'])

    def test_a_system_outside_the_list_is_refused_without_its_name(self):
        r, calls = self.run_runner('--cycle-systems', self.listed, '--systems', 'A C')
        self.assertEqual(r.returncode, 2)
        self.assertEqual(calls, [])
        self.assertIn('--systems: name 2 is not on the --cycle-systems list', r.stderr)
        self.assertNotRegex(r.stdout + r.stderr, r'\bC\b')

    def test_a_line_that_is_not_one_name_is_refused(self):
        for text, line in (('A\nB C\n', 2), ('# estate\nA\n', 1), ('A\nB/x\n', 2)):
            r, calls = self.run_runner('--cycle-systems', self.write_list('bad.txt', text))
            self.assertEqual(r.returncode, 2, text)
            self.assertIn('--cycle-systems: line %d is not one managed system name' % line, r.stderr)
            self.assertEqual(calls, [])

    def test_blank_lines_spaces_carriage_returns_and_a_missing_final_newline_are_accepted(self):
        r, calls = self.run_runner('--cycle-systems', self.write_list('loose.txt', '\n  A  \r\n\nB'))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.analysed(calls), ['A', 'B'])

    def test_an_empty_or_missing_list_is_refused(self):
        r, _ = self.run_runner('--cycle-systems', self.write_list('empty.txt', '\n \n'))
        self.assertEqual(r.returncode, 2)
        self.assertIn('the file names no managed system', r.stderr)
        r, _ = self.run_runner('--cycle-systems', os.path.join(self.tmp, 'absent.txt'))
        self.assertEqual(r.returncode, 2)
        self.assertIn('--cycle-systems: file not found or not readable', r.stderr)

    def test_a_cycle_holding_another_list_is_refused_and_the_same_list_accepted(self):
        os.makedirs(self.cycle)
        with open(os.path.join(self.cycle, 'expected-systems'), 'w') as fh:
            fh.write('A\nC\n')
        r, calls = self.run_runner('--cycle-systems', self.listed)
        self.assertEqual(r.returncode, 2)
        self.assertIn('the cycle already holds a different list of expected systems', r.stderr)
        self.assertEqual(calls, [])
        with open(os.path.join(self.cycle, 'expected-systems'), 'w') as fh:
            fh.write('B\n A\n')                                                # the same names, another order
        r, calls = self.run_runner('--cycle-systems', self.listed)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_listed_system_that_is_not_staged_fails_and_is_named_in_the_log_only(self):
        r, calls = self.run_runner('--cycle-systems', self.write_list('more.txt', 'A\nB\nD\n'))
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.analysed(calls), ['A', 'B'])
        self.assertNotIn('--finalise-cycle', ' '.join(' '.join(c) for c in calls))   # not finalised, as for --systems
        with open(self.cycle + '.logs/failed.txt') as fh:
            self.assertIn('D: expected (--cycle-systems) and not staged under --stage', fh.read())
        self.assertNotRegex(r.stdout + r.stderr, r'\bD\b')

    def test_a_resume_with_every_system_registered_records_the_list(self):
        os.makedirs(os.path.join(self.cycle, 'runs'))
        with open(os.path.join(self.cycle, 'cycle.json'), 'w') as fh:
            fh.write('{}')
        for name in ('A', 'B'):
            with open(os.path.join(self.cycle, 'runs', name + '.hybrid-state-decay.json'), 'w') as fh:
                fh.write('{}')
        r, calls = self.run_runner('--cycle-systems', self.listed)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.analysed(calls), [])
        with open(os.path.join(self.cycle, 'expected-systems')) as fh:
            self.assertEqual(fh.read(), 'A\nB\n')

    def test_without_the_option_nothing_changes(self):
        r, calls = self.run_runner()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.analysed(calls), ['A', 'B', 'C'])
        self.assertFalse(any('--cycle-systems' in c for c in calls))


if __name__ == '__main__':
    unittest.main(verbosity=1)
