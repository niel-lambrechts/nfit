#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/stage_nmon_revision_test.py
# PURPOSE  : What the manifest of nfit-stage-nmon says of the staged data (29
#            December 2026), and what follows from it, through the complete
#            programs, on synthetic captures.
#            - data_revision and states_revision are the digests of the files, as
#              nfit-stage-influxdb writes them; the window is that of the data;
#            - the same readings give the same revisions, whatever the names, the
#              order, the packing and the copies of the captures; another reading or
#              another setting gives other revisions;
#            - stored results are used again for the same data and never for others;
#              history and seasonal results are those of a clean start;
#            - caches staged before are read as they were;
#            - the data stay NMON data for every program, also with a UTC clock;
#            - no file name, folder or process of the recording is written down.
# USAGE    : python3 test/stage_nmon_revision_test.py
# ==============================================================================
import glob
import gzip
import hashlib
import json
import os
import pathlib
import re
import shutil
import subprocess
import unittest
from datetime import timedelta

from stage_nmon_overlap_test import T0, OverlapCase, reading, recording
from stage_nmon_publish_test import AT_STEP, influx_stager
from stage_nmon_runq_test import ROOT

BEFORE = 'fa96f05'       # the last commit without revisions
REVISIONS = ('data_revision', 'states_revision', 'source_revision')
COMMAND = ('AAA,progname,topas_nmon', 'AAA,version,TOPAS-NMON', 'AAA,AIX,7.2.5.1',
           'AAA,command,/usr/bin/topas_nmon -ftdT -s 60 -c 1440 -o /private/place -m /private/other -r secret -y PCPU=on -youtput_dir=/private/third -ystart_time=00:00:02,Jun01,2026 -K')


class RevisionCase(OverlapCase):

    def manifest(self, folder='DEMO001'):
        with open(os.path.join(self.dir, 'stage', folder, '.nfit.cache.manifest')) as fh:
            return dict(line.rstrip('\n').split(': ', 1) for line in fh)

    def revisions(self):
        m = self.manifest()
        return [m[k] for k in REVISIONS]

    def run_program(self, *cmd, code=0):
        env = dict({k: v for k, v in os.environ.items() if not k.startswith('NFIT_')}, TZ='UTC', LC_ALL='C')
        r = subprocess.run(cmd, cwd=self.dir, env=env, capture_output=True, text=True, timeout=600)
        self.assertEqual(r.returncode == 0, code == 0, r.stderr[-1500:])
        return r

    def nfit(self):
        return json.loads(self.run_program('./nfit', '--nmondir', 'stage/DEMO001', '-p', '95', '--profile-label', 'X').stdout)['metrics']['physc']['X']['P95']

    def table(self, *flags, pattern='*state-based*.csv'):
        for old in glob.glob(os.path.join(self.dir, 'output', '*')):
            os.unlink(old)
        self.run_program('./nfit-profile', '--nmondir', 'stage/DEMO001', *flags)
        return {re.sub(r'\d{6,}', 'N', os.path.basename(p)): pathlib.Path(p).read_text() for p in glob.glob(os.path.join(self.dir, 'output', pattern))}


class ManifestTests(RevisionCase):

    def test_what_the_manifest_says(self):
        self.put({'a.nmon': recording(T0 + timedelta(minutes=5), 100, more=COMMAND), 'b.nmon': recording(T0 + timedelta(hours=3), 50, step=300, more=COMMAND[:3]),
                  'copy/a.nmon': recording(T0 + timedelta(minutes=5), 100, more=COMMAND), 'c.nmon': recording(T0 + timedelta(hours=9), 3, what=lambda t: reading(t, use=False))})
        m = self.manifest()
        self.assertEqual(list(m), ['cache_build_status', 'build_timestamp', 'data_start', 'data_end', 'staged_by', 'timestamp_clock', 'cpu_scope', 'data_revision', 'states_revision', 'source_type', 'source_files',
                                   'source_copies', 'source_lpars', 'source_revision', 'nmon_intervals_s', 'nmon_programs', 'nmon_options'])
        for key, name in (('data_revision', '.nfit.cache.data'), ('states_revision', '.nfit.cache.states')):
            self.assertEqual(m[key], 'sha256:' + hashlib.sha256(pathlib.Path(self.dir, 'stage', 'DEMO001', name).read_bytes()).hexdigest())
        # The last rows have a run queue only: the window ends with the last consumption.
        self.assertEqual((m['data_start'], m['data_end'], self.rows()[-1][0]), ('2026-06-01', '2026-06-01 07:05:00', '2026-06-01 09:02:00'))
        self.assertEqual((m['source_type'], m['source_files'], m['source_copies'], m['source_lpars']), ('nmon', '4', '1', '1'))
        self.assertEqual((m['nmon_intervals_s'], m['nmon_programs']), ('60 (2); 300 (1)', 'topas_nmon TOPAS-NMON AIX 7.2.5.1 (2)'))
        self.assertEqual(m['nmon_options'], '-K -c 1440 -ftdT -m -o -r -s 60 -y PCPU=on (1)')
        text = pathlib.Path(self.dir, 'stage', 'DEMO001', '.nfit.cache.manifest').read_text()
        self.assertEqual([w for w in ('private', 'secret', 'start_time', 'a.nmon', 'demo01') if w in text], [])

    def test_the_other_stager_reads_it_the_same_way(self):
        influx = influx_stager()
        if influx is None:
            self.skipTest('nfit-stage-influxdb cannot be loaded here')
        for more, clock in (((), 'host-local'), (('AAA,gmt,1',), 'UTC')):
            self.put({'a.nmon': recording(T0, 60, more=more)})
            folder = os.path.join(self.dir, 'stage', 'DEMO001')
            m = self.manifest()
            self.assertEqual(influx.revision_manifest_lines(*(os.path.join(folder, n) for n in ('.nfit.cache.data', '.nfit.cache.states'))), [f'{k}: {m[k]}' for k in REVISIONS[:2]])
            known = influx.scan_cache_manifests(os.path.join(self.dir, 'stage'))['DEMO001']
            self.assertEqual((known['data_start'], known['data_end'], known['timestamp_clock']), ('2026-06-01', '2026-06-01 00:59:00', clock))
            # A window and a UTC clock do not make it a cache InfluxDB data can be added to.
            self.assertTrue(influx.nmon_staged_cache(folder))

    def test_the_same_readings_give_the_same_revisions(self):
        a, b = recording(T0, 300), recording(T0 + timedelta(hours=6), 300)
        self.put({'a.nmon': a, 'b.nmon': b})
        first, built = self.revisions(), self.manifest()['build_timestamp']
        for files in ({'b.nmon': a, 'a.nmon': b}, {'x/1.nmon.gz': b, '2.nmon': a.replace('\n', '\r\n')}, {'a.nmon': a, 'b.nmon': b, 'c.nmon': a}):
            self.put(files)
            self.assertEqual(self.revisions(), first)
        # Cut in another way, the readings are the same and the captures are not.
        self.put({'a.nmon': recording(T0, 200), 'b.nmon': recording(T0 + timedelta(minutes=200), 100), 'c.nmon': b})
        self.assertEqual(self.revisions()[:2], first[:2])
        self.assertNotEqual(self.revisions()[2], first[2])
        self.assertTrue(built)

    def test_another_reading_or_setting_gives_another_revision(self):
        def one(**changed):
            return lambda t: reading(t, **(changed if t == T0 + timedelta(minutes=30) else {}))
        self.put({'a.nmon': recording(T0, 60)})
        first = self.revisions()
        for changed, (data, states) in (({'use': 1.23}, (True, False)), ({'queue': 77}, (True, False)), ({'ec': '2.50'}, (False, True)), ({'vps': 9}, (False, True))):
            self.put({'a.nmon': recording(T0, 60, what=one(**changed))})
            now = self.revisions()
            self.assertEqual((now[0] != first[0], now[1] != first[1], now[2] != first[2]), (data, states, True), changed)

    def test_csv_files(self):
        for order in (1, -1):
            for name, factor in (('pc.csv', 1), ('rq.csv', 3)):
                with open(os.path.join(self.dir, name), 'w') as fh:
                    fh.write('Time,vmA\n' + ''.join(f'2026-06-01 {h:02d}:00:00,{h * factor}\n' for h in list(range(24))[::order]))
            r = subprocess.run(['./nfit-stage-nmon', '-pc', 'pc.csv', '-rq', 'rq.csv', '--cleanup'], cwd=self.dir, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            m = self.manifest('csv_analysis')
            seen = [m[k] for k in REVISIONS[:2]] if order == 1 else seen
            self.assertEqual([m[k] for k in REVISIONS[:2]], seen)
            self.assertEqual(m['data_revision'], 'sha256:' + hashlib.sha256(pathlib.Path(self.dir, 'stage', 'csv_analysis', '.nfit.cache.data').read_bytes()).hexdigest())
            self.assertEqual((m['data_start'], m['data_end'], m['source_type'], m['source_files'], m['source_lpars']), ('2026-06-01', '2026-06-01 23:00:00', 'csv', '2', '1'))

    def test_a_file_that_is_not_what_the_manifest_says_is_not_published(self):
        self.put({'a.nmon': recording(T0, 60)})
        before = self.content()
        for name, key in (('.nfit.cache.data', 'data_revision'), ('.nfit.cache.states', 'states_revision')):
            code = AT_STEP.replace("kill 'KILL', $$ if $ENV{ACT} eq 'kill';", f"open my $g, '>>', 'stage/DEMO001/.work/{name}' or die; print {{$g}} ' '; close $g; return;")
            r = subprocess.run(['perl', '-e', code, '--', '--srcdir', 'demo', '--cleanup'], cwd=self.dir, env=dict(os.environ, STEP='work_written', ACT='', TZ='UTC'), capture_output=True, text=True)
            self.assertEqual((r.returncode, self.content()), (1, before), r.stderr)
            self.assertIn(f"{key} does not match '{name}' of the new cache.", r.stderr)


class ResultTests(RevisionCase):

    def test_stored_results_follow_the_data(self):
        self.put({'a.nmon': recording(T0, 600)})
        first = self.nfit()
        results = os.path.join(self.dir, 'stage', 'DEMO001', '.nfit.cache.results')
        stored = pathlib.Path(results).read_bytes()
        # The same data again: the stored results are used.
        r = self.stage('--cleanup', '--preserve-results')
        self.assertEqual((r.returncode, self.nfit(), pathlib.Path(results).read_bytes()), (0, first, stored), r.stderr)
        # Other data of the same size, staged within the same second: they are not.
        def higher(t):
            return reading(t, use=round(level_of(t) + 1, 2))
        self.write(recording(T0, 600, what=higher), name='a.nmon')
        for flags in (('--preserve-results',), ()):
            r = self.stage('--cleanup', *flags)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertAlmostEqual(self.nfit(), first + 1, places=2)

    def test_a_cache_staged_before_is_read_as_it_was(self):
        old = subprocess.run(['git', '-C', ROOT, 'show', f'{BEFORE}:nfit-stage-nmon'], capture_output=True)
        if old.returncode:
            self.skipTest('needs the git history')
        captures = {f'{d}.nmon': recording(T0 + timedelta(days=d), 288, step=300) for d in range(8)}
        self.put(captures)
        now = self.table()
        with open(os.path.join(self.dir, 'nfit-stage-nmon'), 'wb') as fh:
            fh.write(old.stdout)
        self.put(captures)
        self.assertNotIn('data_revision', self.manifest())
        self.assertEqual(self.table(), now)

    def test_pool_observations_beside_utc_captures_are_not_used(self):
        self.put({f'{d}.nmon': recording(T0 + timedelta(days=d), 288, step=300, more=('AAA,gmt,1',)) for d in range(3)})
        self.assertEqual(self.manifest()['timestamp_clock'], 'UTC')
        with gzip.open(os.path.join(self.dir, 'stage', 'DEMO001', '.nfit.cache.pool.observations.csv.gz'), 'wt') as fh:
            fh.write('time_ns,host,series_id,pool_id\n')
        open(os.path.join(self.dir, 'etc', 'nfit.seasonality.cfg'), 'w').close()
        r = self.run_program('./nfit-profile', '--nmondir', 'stage/DEMO001', '--update-history', '--min-history-days', '1', '--force')
        self.assertIn('were staged from InfluxDB and its CPU data from NMON files. The pool observations are not used', r.stderr)

    def test_history_and_events(self):
        with open(os.path.join(self.dir, 'etc', 'nfit.seasonality.cfg'), 'w') as fh:
            fh.write('[Global]\nmin_history_days = 1\nseasonal_lookback_days = 10\n[ev]\nmodel = recency_decay\npriority = 10\ndates = 2026-07-01:2026-07-01, 2026-08-01:2026-08-01\n'
                     'baseline_period_days = 14\nmin_historical_years = 0\nmin_historical_peaks = 1\nmin_historical_periods = 1\n')
        def update():
            # An update expects the results of the two decay models; which ones is not looked at.
            with open(os.path.join(self.dir, 'stage', 'DEMO001', '.nfit.cache.results'), 'w') as fh:
                json.dump({'a': [{'analysisType': 'hybrid_decay_aggregated'}], 'b': [{'analysisType': 'windowed_decay_aggregated'}]}, fh)
            return self.run_program('./nfit-profile', '--nmondir', 'stage/DEMO001', '--update-history', '--min-history-days', '1')
        folder = pathlib.Path(self.dir, 'history', 'DEMO001')

        def analysis():
            months = {name.split('.')[2]: json.loads(text) for name, text in ((p.name, p.read_text()) for p in sorted(folder.glob('nfit.hist.*.json')))}
            return {m: {k: months[m][m]['MonthlyWorkloadAnalysis']['demo01'][k] for k in ('ProfileValues', 'DailyProfileSeries', 'DailyPeakSeries', 'DailyCoverage', 'RunQMetrics')} for m in months}
        days = {f'{d:02d}.nmon': recording(T0 + timedelta(days=d), 96, step=900) for d in range(64)}
        self.put(dict(list(days.items())[:50]))
        update()
        kept = {p.name: p.read_bytes() for p in folder.glob('nfit.hist.*.json')}
        # The same data staged again: the history is up to date, and stays as it is.
        self.put(dict(list(days.items())[:50]))
        r = update()
        self.assertIn('History is up to date', r.stderr)
        self.assertEqual({p.name: p.read_bytes() for p in folder.glob('nfit.hist.*.json')}, kept)
        # More data: the month in progress is completed, and the event is measured.
        self.put(days)
        update()
        event = self.table('--apply-seasonality', 'ev', pattern='*.ev.*.csv')
        grown = analysis()
        shutil.rmtree(folder)
        shutil.rmtree(os.path.join(self.dir, 'stage'))
        self.put(days)
        update()
        self.assertEqual((grown, len(event)), (analysis(), 1))
        self.assertEqual(self.table('--apply-seasonality', 'ev', pattern='*.ev.*.csv'), event)


def level_of(t):
    return float(reading(t)[0].split(',')[1])


if __name__ == '__main__':
    unittest.main(verbosity=2)
