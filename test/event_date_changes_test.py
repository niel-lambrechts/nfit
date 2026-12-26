#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/event_date_changes_test.py
# PURPOSE  : End to end (26 December 2026): an event's past dates are corrected
#            after its occurrences were measured. January to March 2026, one
#            LPAR, a sale each month, and a busy day on 25 March that the first
#            calendar puts inside the March sale and the corrected one outside.
#              1. corrected: the March occurrence is not read, the event's CSV
#                 and Seasonal Capacity Plan withhold the change, the run and the
#                 rationale say why, and history keeps the observation;
#              2. a repeat says so again and makes nothing again;
#              3. a result stored before the check existed is made again;
#              4. only a date added for the future: nothing is withheld;
#              5. the occurrence taken off the calendar: nothing is withheld, and
#                 the forecast is the one of a history that never held it;
#              6. measured again on the corrected dates: the plan is the one of a
#                 history made on them from the start.
#            Both seasonal models that read history are run (multiplicative and
#            predictive peak).
# USAGE    : python3 test/event_date_changes_test.py
# ==============================================================================
import csv
import glob
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..'))
PROGRAMS = ('nfit', 'nfit-profile', 'nfit-stage-nmon', 'etc/nfit.profiles.cfg')
DATES = '2026-01-28:2026-01-30, 2026-02-25:2026-02-27, 2026-03-25:2026-03-27, 2026-04-27:2026-04-29'
CORRECTED = DATES.replace('2026-03-25:', '2026-03-26:')
REMOVED = DATES.replace('2026-03-25:2026-03-27, ', '')
FUTURE = DATES + ', 2026-05-27:2026-05-29'
MODELS = {'sale': 'multiplicative_seasonal', 'trend': 'predictive_peak'}
TEXT = 'in 2026-03 was measured over 2026-03-25 to 2026-03-27; its dates are now 2026-03-26 to 2026-03-27'


def perl_ready():
    if not shutil.which('perl'):
        return False
    return subprocess.run(['perl', '-MJSON', '-MList::MoreUtils', '-e', '1'], capture_output=True).returncode == 0


class Site:
    """A copy of the programs with the staged capture, one calendar at a time."""

    def __init__(self, base, stage=None):
        self.dir = tempfile.mkdtemp(prefix='site-', dir=base)
        for item in PROGRAMS:
            dest = os.path.join(self.dir, item)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            shutil.copy2(os.path.join(ROOT, item), dest)
        with open(os.path.join(self.dir, 'etc', 'nfit.vms.cfg'), 'w') as fh:
            fh.write('[GLOBAL]\ntimezone = UTC\n')
        if stage:
            shutil.copytree(stage, os.path.join(self.dir, 'stage'))
        self.env = dict({k: v for k, v in os.environ.items() if not k.startswith('NFIT_')}, TZ='UTC', LC_ALL='C')

    def calendar(self, dates):
        with open(os.path.join(self.dir, 'etc', 'nfit.seasonality.cfg'), 'w') as fh:
            fh.write('[Global]\nmin_history_days = 21\nseasonal_lookback_days = 29\n')
            for event, model in MODELS.items():
                fh.write(f'\n[{event}]\nmodel = {model}\ndates = {dates}\nbaseline_period_days = 10\nmin_historical_periods = 1\nmin_historical_peaks = 2\n')

    def run(self, *cmd):
        r = subprocess.run(cmd, cwd=self.dir, env=self.env, capture_output=True, text=True, timeout=600)
        if r.returncode != 0:
            raise AssertionError(' '.join(cmd) + '\n' + r.stdout[-1000:] + r.stderr[-3000:])
        return r.stdout + r.stderr

    def profile(self, *flags):
        return self.run('./nfit-profile', '--nmondir', 'stage/SYNS001', '--runq-perc-behavior=match',
                        '--enddate-clamp', 'last-complete-month-end', *flags)

    def measure(self, *flags):
        for model in ('--decay-over-states', '--enable-windowed-decay'):
            self.profile(model)
        return self.profile('--update-history', *flags)

    def seasonal(self):
        """One seasonal run of March: its log, and the rows of each event's CSV and plan it wrote."""
        for path in glob.glob(os.path.join(self.dir, 'output', '*')):
            os.unlink(path)
        out = {'log': self.profile('--seasonal')}
        for event in MODELS:
            for kind, pattern in (('row', f'*.{event}.2026-03.*.csv'), ('plan', f'*.{event}.capacity-plan.2026-03.*.csv')):
                files = glob.glob(os.path.join(self.dir, 'output', pattern))
                if files:
                    with open(files[0]) as fh:
                        out[event, kind] = next(csv.DictReader(fh))
        out['rationale'] = ''
        for path in glob.glob(os.path.join(self.dir, 'output', '*seasonal*.log')):
            with open(path) as fh:
                out['rationale'] += fh.read()
        return out

    def march(self):
        with open(os.path.join(self.dir, 'history', 'SYNS001', 'nfit.hist.2026-03.json')) as fh:
            return json.load(fh)

    def write_march(self, data):
        with open(os.path.join(self.dir, 'history', 'SYNS001', 'nfit.hist.2026-03.json'), 'w') as fh:
            json.dump(data, fh)


@unittest.skipUnless(perl_ready(), 'perl with JSON and List::MoreUtils needed')
class EventDateChangesTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix='event-changes-')
        site = Site(cls.tmp)
        os.makedirs(os.path.join(site.dir, 'input'))
        with open(os.path.join(site.dir, 'input', 'app1.nmon'), 'w') as fh:
            fh.write('AAA,host,app1\nAAA,SerialNumber,SYNS001\nBBBL,04,VP,4\nBBBL,06,SMT,8\nBBBL,07,Capped,0\nBBBL,18,Pool,8\n')
            for sample in range(90 * 96):
                when = datetime(2026, 1, 1) + timedelta(minutes=15 * sample)
                day = f'{when:%Y-%m-%d}'
                load = 3.6 if day == '2026-03-25' else 1.2 if day[5:] in ('01-28', '01-29', '01-30', '02-25', '02-26', '02-27', '03-26', '03-27') else 0.4
                key = f'T{sample + 1:05d}'
                fh.write(f'ZZZZ,{key},{when:%H:%M:%S,%d-%b-%Y}\nLPAR,{key},{load},0,0,0,2\nPROC,{key},1\n')
        site.run('./nfit-stage-nmon', '--srcdir', 'input')
        site.calendar(DATES)
        site.measure()
        measured = site.march()
        cls.before = site.seasonal()
        site.calendar(FUTURE)
        cls.future = site.seasonal()
        site.calendar(CORRECTED)
        cls.corrected = site.seasonal()
        cls.repeat = site.seasonal()
        cls.kept = site.march() if cls.corrected else None
        cls.measured = measured
        # As a build without the check stored it: the same calendar, no word of the change in the fingerprint.
        old = site.march()
        for event, model in MODELS.items():
            old['2026-03']['SeasonalEventSnapshots'][event]['ModelForecasts'][model]['_meta']['fingerprints']['dependencies'] = 'deps-1:' + '0' * 32
        site.write_march(old)
        cls.unaware = site.seasonal()
        site.calendar(REMOVED)
        cls.removed = site.seasonal()
        site.calendar(CORRECTED)
        site.measure('--force')
        cls.again = site.seasonal()
        stage = os.path.join(site.dir, 'stage')
        for name, dates in (('clean', CORRECTED), ('never', REMOVED)):
            control = Site(cls.tmp, stage)
            control.calendar(dates)
            control.measure()
            setattr(cls, name, control.seasonal())

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    FIGURES = ('Event EC', 'Event VP', 'Plan EC', 'Plan VP', 'Additional EC', 'Action', 'Unresolved')

    def figures(self, run, event):
        return [run[event, 'plan'][name] for name in self.FIGURES]

    def assert_withheld(self, run, event):
        row, plan = run[event, 'row'], run[event, 'plan']
        self.assertEqual((row['Cycle EC'], row['Cycle VP']), (row['Current EC'], row['Current VP']))
        self.assertEqual((row['Target EC'], row['Target VP'], row['Flags']), ('', '', '[EVENT_DATES_CHANGED]'))
        self.assertTrue(row['Action'].startswith('Event window: Withheld: '), row['Action'])
        self.assertIn(f'{event} {TEXT}. Measure 2026-03 again', row['Action'])
        # The two events share their dates, so each also overlaps the other.
        self.assertEqual((plan['Action'], plan['Unresolved']), ('withheld', 'event dates changed; overlapping event'))
        self.assertEqual((plan['Plan EC'], plan['Plan VP'], plan['Additional EC'], plan['Additional VP']), ('', '', '', ''))
        self.assertTrue(plan['Event EC'])                                   # the estimate, provisional

    def test_before_the_correction_the_plan_raises_the_allocation(self):
        for event in MODELS:
            self.assertNotIn('withheld', self.before[event, 'plan'].values(), event)
        self.assertEqual(self.before['sale', 'plan']['Action'], 'increase')

    def test_a_corrected_date_withholds_the_recommendation(self):
        for event in MODELS:
            self.assert_withheld(self.corrected, event)
            self.assertIn(f'SYNS001: {event} {TEXT}. Measure 2026-03 again: until then', self.corrected['log'])
            self.assertIn('Withheld (1 LPAR): the event\'s dates or exclusions changed after it was measured.', self.corrected['rationale'])
        self.assertIn('Event dates', self.corrected['rationale'])

    def test_the_observation_is_kept_as_measured(self):
        for event in MODELS:
            before, after = (h['2026-03']['SeasonalEventSnapshots'][event] for h in (self.measured, self.kept))
            self.assertEqual(before['results'], after['results'])
            self.assertEqual((after['periodStartDate'], after['periodEndDate']), ('2026-03-25', '2026-03-27'))
            self.assertIn(f'{event} 2026-03', after['ModelForecasts'][MODELS[event]]['_meta']['eventDatesChanged'])

    def test_a_repeat_says_so_and_makes_nothing_again(self):
        self.assertEqual(self.repeat['log'].count('unchanged since last analysis'), 2)
        for event in MODELS:
            self.assertIn(f'SYNS001: {event} {TEXT}', self.repeat['log'])

    def test_a_result_stored_before_the_check_is_made_again(self):
        for event in MODELS:
            self.assert_withheld(self.unaware, event)

    def test_a_date_added_for_the_future_withholds_nothing(self):
        self.assertNotIn('was measured over', self.future['log'])
        for event in MODELS:
            self.assertEqual(self.figures(self.future, event), self.figures(self.before, event), event)

    def test_an_occurrence_taken_off_the_calendar_is_as_if_never_measured(self):
        for event in MODELS:
            self.assertIn(f'{event} in 2026-03 was measured over 2026-03-25 to 2026-03-27; its dates are now without that occurrence', self.removed['log'])
            self.assertEqual((event, 'plan') in self.removed, (event, 'plan') in self.never)
            if (event, 'plan') in self.never:
                self.assertEqual(self.figures(self.removed, event), self.figures(self.never, event), event)
                self.assertEqual(self.removed[event, 'row']['Flags'], self.never[event, 'row']['Flags'])

    def test_measured_again_the_plan_is_that_of_a_clean_history(self):
        self.assertNotIn('was measured over', self.again['log'])
        for event in MODELS:
            self.assertEqual(self.figures(self.again, event), self.figures(self.clean, event), event)
            self.assertEqual(self.again[event, 'row']['Cycle EC'], self.clean[event, 'row']['Cycle EC'], event)
            self.assertNotEqual(self.clean[event, 'plan']['Action'], 'withheld')


if __name__ == '__main__':
    unittest.main()
