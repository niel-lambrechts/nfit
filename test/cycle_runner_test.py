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
case " $* " in *" --finalise-cycle "*) echo "Planning cycle T: finalised" ;; esac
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

    def run_runner(self, *args, fail_on=None):
        env = dict(os.environ, NFIT_PROFILE_CMD=self.stub, STUB_LOG=self.log, FAIL_ON=fail_on or '')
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


if __name__ == '__main__':
    unittest.main(verbosity=1)
