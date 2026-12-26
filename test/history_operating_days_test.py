#!/usr/bin/env python3
"""History on operating days (v10 step 6, the writer), end to end with nfit-profile --update-history.

On the synthetic fixture with the site's time zone:
  - a fresh build writes every month on operating days (Metadata.DateBasis) with each day's coverage;
  - stored months on recorded dates that the staged data fully covers are rewritten once (DateBasisMigration) and then
    equal a fresh build from the same readings; a month the data does not fully cover is kept as stored; blocks the
    rewrite does not build, and an LPAR without staged readings, survive; the update reports the counts;
  - an immediate repeat rebuilds nothing and leaves every partition byte-identical;
  - an interrupted migration resumes with the first month not yet rewritten;
  - a month first built from data that stops mid-day and then updated from the full data equals a single full build;
  - every series names its measurement definition, held in the month's registry; when a profile's definition changes
    inside a month, the stored series is left as it was and the new days go to a side block under the new definition;
  - each LPAR holds a daily credible peak per view (all hours, the standard online and batch hours, and its own hours
    where it is rebound), keyed by definition, with coverage.
"""
import concurrent.futures
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
FIXTURE = os.path.join(HERE, 'fixtures', 'stage-schema2', 'SYN0001')
PROFILE = os.environ.get('NFIT_PROFILE', os.path.join(REPO, 'nfit-profile'))
ENGINE = os.environ.get('NFIT_ENGINE', os.path.join(REPO, 'nfit'))
ZONE = 'Africa/Johannesburg'
L2 = {'a': [{'analysisType': 'hybrid_decay_aggregated'}], 'b': [{'analysisType': 'windowed_decay_aggregated'}]}


def make_root(base, name, keep=None, vms_extra=''):
    root = os.path.join(base, name)
    for d in ('etc', 'stage', 'output', 'history'):
        os.makedirs(os.path.join(root, d))
    shutil.copy(PROFILE, os.path.join(root, 'nfit-profile'))
    shutil.copy(ENGINE, os.path.join(root, 'nfit'))
    shutil.copy(os.path.join(REPO, 'etc', 'nfit.profiles.cfg'), os.path.join(root, 'etc'))
    open(os.path.join(root, 'etc', 'nfit.seasonality.cfg'), 'w').close()
    with open(os.path.join(root, 'etc', 'nfit.vms.cfg'), 'w') as fh:
        fh.write('[GLOBAL]\ntimezone = %s\n' % ZONE + vms_extra)
    stage = os.path.join(root, 'stage', 'SYN0001')
    stage_data(stage, keep)
    return root


def stage_data(stage, keep=None):
    """(Re)stage the fixture, every line or those keep(timestamp) selects."""
    if os.path.isdir(stage):
        shutil.rmtree(stage)
    shutil.copytree(FIXTURE, stage)
    with open(os.path.join(stage, '.nfit.cache.manifest'), 'a') as fh:
        fh.write('timestamp_clock: UTC\n')
    with open(os.path.join(stage, '.nfit.cache.results'), 'w') as fh:
        json.dump(L2, fh)
    if keep:
        with open(os.path.join(FIXTURE, '.nfit.cache.data')) as src, open(os.path.join(stage, '.nfit.cache.data'), 'w') as dst:
            dst.write(next(src))
            dst.writelines(line for line in src if keep(line[:19]))


def update(root, *flags):
    res = subprocess.run(['perl', os.path.join(root, 'nfit-profile'), '--update-history', '--min-history-days', '1',
                          '--nmondir', os.path.join(root, 'stage', 'SYN0001')] + list(flags),
                         capture_output=True, text=True, timeout=280, cwd=root)
    assert res.returncode == 0, res.stderr[-1500:]
    return res.stderr


def months(root):
    out = {}
    for f in sorted(glob.glob(os.path.join(root, 'history', 'SYN0001', 'nfit.hist.*.json'))):
        key = re.search(r'(\d{4}-\d{2})', os.path.basename(f)).group(1)
        with open(f) as fh:
            out[key] = json.load(fh)[key]
    return out


def write_month(root, key, month):
    os.makedirs(os.path.join(root, 'history', 'SYN0001'), exist_ok=True)
    with open(os.path.join(root, 'history', 'SYN0001', 'nfit.hist.%s.json' % key), 'w') as fh:
        json.dump({key: month}, fh)


def as_legacy(month, probe=False):
    """A stored month as written before v10: no date basis, no coverage (optionally with blocks the rewrite keeps)."""
    month = json.loads(json.dumps(month))
    for vm in month['MonthlyWorkloadAnalysis'].values():
        vm.pop('DailyCoverage', None)
    for key in ('DateBasis', 'DataEnd', 'DateBasisMigration'):
        month['Metadata'].pop(key, None)
    if probe:
        month['ZoneThreeProbe'] = {'kept': True}
        month['Metadata']['ProbeKey'] = 'kept'
        month['MonthlyWorkloadAnalysis']['GHOST'] = json.loads(json.dumps(month['MonthlyWorkloadAnalysis']['SYNTH_A']))
    return month


def digests(root):
    out = {}
    for f in glob.glob(os.path.join(root, 'history', 'SYN0001', 'nfit.hist.*.json')):
        with open(f, 'rb') as fh:
            out[f] = hashlib.md5(fh.read()).hexdigest()
    return out


def daily(month):
    return {vm: {k: v.get(k) for k in ('DailyProfileSeries', 'DailyPeakSeries', 'DailyCoverage')}
            for vm, v in month['MonthlyWorkloadAnalysis'].items()}


class HistoryOperatingDaysTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.base = tempfile.mkdtemp(prefix='nfit-hist-opday-')
        pool = concurrent.futures.ThreadPoolExecutor(max_workers=3)
        cls.fresh = make_root(cls.base, 'fresh')
        # Data to 16:33 local on 15 October (14:33 UTC).
        cls.cut = make_root(cls.base, 'cut', keep=lambda ts: ts < '2026-10-15 14:33')
        # SYNTH_B's online hours rebound to its own calendar.
        cls.rebound = make_root(cls.base, 'rebound', vms_extra='\n[CALENDAR:extended]\nhours = 07:00-19:00\ndays = mon-sun\n'
                                                               '\n[SYNTH_B]\nonline_calendar = extended\n')
        first = [pool.submit(update, cls.fresh), pool.submit(update, cls.cut), pool.submit(update, cls.rebound)]
        cls.fresh_log = first[0].result()
        first[1].result()
        first[2].result()
        cls.fresh_months = months(cls.fresh)

        # Stored months on recorded dates; and the same with October already rewritten (an interrupted migration).
        cls.legacy = make_root(cls.base, 'legacy')
        cls.resume = make_root(cls.base, 'resume')
        for key, month in cls.fresh_months.items():
            write_month(cls.legacy, key, as_legacy(month, probe=(key == '2026-10')))
            write_month(cls.resume, key, month if key == '2026-10' else as_legacy(month))
        stage_data(os.path.join(cls.cut, 'stage', 'SYN0001'))          # the full data staged since
        # The same history, analysed again after one profile's percentile was edited.
        cls.changed = make_root(cls.base, 'changed')
        for key, month in cls.fresh_months.items():
            write_month(cls.changed, key, month)
        cfg = os.path.join(cls.changed, 'etc', 'nfit.profiles.cfg')
        with open(cfg) as fh:
            text = fh.read()
        text, n = re.subn(r'(\[G3-95W15\]\s*\nnfit_flags = -p )95 ', r'\g<1>94 ', text)
        assert n == 1
        with open(cfg, 'w') as fh:
            fh.write(text)
        # And after another profile was narrowed to weekdays: with everything staged, and with Wednesday 14 October missing.
        cls.narrowed = {}
        for name, keep in (('whole', None), ('short', lambda ts: not '2026-10-13 22:00' <= ts < '2026-10-14 22:00')):
            root = cls.narrowed[name] = make_root(cls.base, 'narrowed-' + name, keep=keep)
            for key, month in cls.fresh_months.items():
                write_month(root, key, month)
            cfg = os.path.join(root, 'etc', 'nfit.profiles.cfg')
            with open(cfg) as fh:
                text = fh.read()
            text, n = re.subn(r'(\[G3-95W15\]\s*\nnfit_flags = -p 95 -w 15 )', r'\g<1>-online -no-weekends ', text)
            assert n == 1
            with open(cfg, 'w') as fh:
                fh.write(text)
        third = [pool.submit(update, root, '--force') for root in cls.narrowed.values()]
        second = [pool.submit(update, r) for r in (cls.legacy, cls.resume, cls.cut)] + [pool.submit(update, cls.changed, '--force')]
        cls.legacy_log, cls.resume_log, _, cls.changed_log = [f.result() for f in second]
        cls.narrowed_logs = [f.result() for f in third]
        cls.legacy_digests = digests(cls.legacy)
        cls.repeat_log = update(cls.legacy)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.base, ignore_errors=True)

    def test_a_short_replay_cannot_shorten_a_stored_legacy_month(self):
        root = make_root(self.base, 'short-replay', keep=lambda ts: ts < '2026-10-15 14:33')
        key = '2026-10'
        stored = as_legacy(self.fresh_months[key])
        write_month(root, key, stored)
        self.assertIn('2026-10 is on recorded dates and not fully staged', update(root))
        kept = months(root)[key]
        self.assertEqual(kept['Metadata']['ProcessedDays'], 31)
        self.assertEqual(kept['Metadata']['ProcessedEndDate'], '2026-10-31')
        self.assertNotIn('DateBasisMigration', kept['Metadata'])
        self.assertEqual(daily(kept), daily(stored))

    def test_growth_only_publication_is_selective_and_repeatable(self):
        root = make_root(self.base, 'growth-only')
        for month, data in self.fresh_months.items():
            write_month(root, month, data)
        cache = os.path.join(root, 'stage', 'SYN0001', '.nfit.cache.results')
        change = {'DailySeries': {'2026-10-15': 2.0}, 'BaseValue': 2.0, 'FinalValue': 2.1,
                  'growthRationale': {'sen_slope': 0.12345}}
        with open(cache, 'w') as fh:
            json.dump(dict(L2, growth=[{'vmName': 'SYNTH_A', 'analysisType': 'windowed_decay_aggregated',
                                        'metrics': {'physc': {'G1-99W5': change}}}]), fh)

        def state():
            return {os.path.basename(path): (os.stat(path).st_ino, os.stat(path).st_mtime_ns, digest)
                    for path, digest in digests(root).items()}

        old = state()
        log = update(root)
        new = state()
        target = 'nfit.hist.2026-10.json'
        self.assertEqual([name for name in new if old[name] != new[name]], [target])
        self.assertIn('History partitions replaced or added: 1 ' + target + ' (growth)', log)
        self.assertEqual(log.count('History partitions replaced or added:'), 1)
        rollback = os.path.join(root, 'history', 'SYN0001', '.nfit-rollback', 'last')
        self.assertEqual(sorted(os.listdir(rollback)), ['manifest.json', target])
        with open(os.path.join(rollback, target), 'rb') as fh:
            self.assertEqual(hashlib.md5(fh.read()).hexdigest(), old[target][2])
        self.assertIn('History partitions replaced or added: 0', update(root))
        self.assertEqual(new, state())
        self.assertFalse(os.path.isdir(os.path.join(root, 'backups')) and
                         glob.glob(os.path.join(root, 'backups', '*', '.nfit*')))

    def test_a_fresh_build_is_on_operating_days(self):
        for key, month in self.fresh_months.items():
            self.assertEqual(month['Metadata']['DateBasis'], 'operating:' + ZONE)
            self.assertNotIn('DateBasisMigration', month['Metadata'])
            cov = month['MonthlyWorkloadAnalysis']['SYNTH_B']['DailyCoverage']
            self.assertEqual(sorted(cov['G3-95W15']), sorted(month['MonthlyWorkloadAnalysis']['SYNTH_B']['DailyProfileSeries']['G3-95W15']))
        october = self.fresh_months['2026-10']['MonthlyWorkloadAnalysis']['SYNTH_B']['DailyCoverage']
        self.assertEqual({v[2] for p in october.values() for v in p.values()}, {'complete'})
        self.assertEqual(self.fresh_months['2026-11']['MonthlyWorkloadAnalysis']['SYNTH_B']['DailyCoverage']['G3-95W15']['2026-11-04'][2],
                         'provisional', 'the day the data ends in')

    def test_covered_months_are_rewritten_and_equal_a_fresh_build(self):
        rewritten = months(self.legacy)
        self.assertIn('2 month(s) to rewrite on operating days, 1 kept on recorded dates; migration rebuilds: 2', self.legacy_log)
        for key in ('2026-10', '2026-11'):
            month = rewritten[key]
            self.assertEqual(month['Metadata']['DateBasis'], 'operating:' + ZONE)
            self.assertEqual(month['Metadata']['DateBasisMigration'], 'operating-day-1')
            mine = {vm: v for vm, v in month['MonthlyWorkloadAnalysis'].items() if vm != 'GHOST'}
            self.assertEqual(mine, self.fresh_months[key]['MonthlyWorkloadAnalysis'], key + ' = a fresh build')
        self.assertNotIn('DateBasis', rewritten['2026-09']['Metadata'], 'September is not fully staged: kept')
        self.assertEqual(rewritten['2026-09']['MonthlyWorkloadAnalysis'], as_legacy(self.fresh_months['2026-09'])['MonthlyWorkloadAnalysis'])

    def test_the_rewrite_keeps_what_it_does_not_build(self):
        october = months(self.legacy)['2026-10']
        self.assertEqual(october['ZoneThreeProbe'], {'kept': True})
        self.assertEqual(october['Metadata']['ProbeKey'], 'kept')
        self.assertEqual(october['MonthlyWorkloadAnalysis']['GHOST']['DateBasis'], 'recorded', 'an LPAR without staged readings')
        self.assertNotIn('DailyCoverage', october['MonthlyWorkloadAnalysis']['GHOST'])

    def test_a_repeat_rebuilds_nothing(self):
        self.assertIn('migration rebuilds: 0', self.repeat_log)
        self.assertEqual(digests(self.legacy), self.legacy_digests, 'every partition byte-identical')

    def test_an_interrupted_migration_resumes(self):
        self.assertIn('1 month(s) to rewrite on operating days, 1 kept on recorded dates; migration rebuilds: 1', self.resume_log)
        self.assertNotIn('2026-10 is on recorded dates', self.resume_log)
        self.assertEqual(months(self.resume)['2026-11']['MonthlyWorkloadAnalysis'], self.fresh_months['2026-11']['MonthlyWorkloadAnalysis'])

    def test_an_interrupted_month_completed_equals_a_full_build(self):
        completed = months(self.cut)
        for key in ('2026-10', '2026-11'):
            self.assertEqual(daily(completed[key]), daily(self.fresh_months[key]), key)

    def test_every_series_names_its_definition(self):
        for key, month in self.fresh_months.items():
            registry = month['Metadata']['MeasurementDefinitions']
            for vm, block in month['MonthlyWorkloadAnalysis'].items():
                for series in ('DailyProfileSeries', 'DailyPeakSeries'):
                    ids = block[series + 'Definition']
                    self.assertEqual(sorted(ids), sorted(block[series]), '%s %s %s' % (key, vm, series))
                    for profile, mid in ids.items():
                        self.assertRegex(mid, r'^[0-9a-f]{16}$')
                        self.assertIn(mid, registry)
            definition = registry[month['MonthlyWorkloadAnalysis']['SYNTH_B']['DailyProfileSeriesDefinition']['B2-98W10']]
            self.assertEqual(definition['calendar']['timeZone'], ZONE)
            self.assertEqual(definition['calendar']['dateRule'], 'operating-day-1')
            self.assertEqual(definition['percentile'], 98)
            peak = registry[month['MonthlyWorkloadAnalysis']['SYNTH_B']['DailyPeakSeriesDefinition']['B2-98W10']]
            self.assertNotIn('smoothing', peak)
        # One definition for the same measurement in every month and LPAR.
        ids = {m['MonthlyWorkloadAnalysis']['SYNTH_A']['DailyPeakSeriesDefinition']['G1-99W5'] for m in self.fresh_months.values()}
        self.assertEqual(len(ids), 1)

    def test_a_month_measured_again_whole_takes_the_present_definition(self):
        # Every stored day measured again: readers take the new series, and the stored one is kept apart (26 December 2026).
        # (A new series that does not cover the stored days is itself kept apart: event_profile_changes.t.)
        self.assertRegex(self.changed_log, r'2026-10: measured again as defined now: .*G3-95W15 \([0-9a-f]{16} -> [0-9a-f]{16}\)')
        before = self.fresh_months['2026-10']['MonthlyWorkloadAnalysis']['SYNTH_B']
        after = months(self.changed)['2026-10']
        vm = after['MonthlyWorkloadAnalysis']['SYNTH_B']
        old_id = before['DailyProfileSeriesDefinition']['G3-95W15']
        new_id = vm['DailyProfileSeriesDefinition']['G3-95W15']
        self.assertNotEqual(new_id, old_id)
        self.assertEqual(sorted(vm['DailyProfileSeries']['G3-95W15']), sorted(before['DailyProfileSeries']['G3-95W15']))
        self.assertNotEqual(vm['DailyProfileSeries']['G3-95W15'], before['DailyProfileSeries']['G3-95W15'])
        side = {i: b for i, b in vm['DailyProfileSeriesByDefinition'].items() if 'G3-95W15' in b}
        self.assertEqual(list(side), [old_id])
        self.assertEqual(side[old_id]['G3-95W15']['DailyProfileSeries'], before['DailyProfileSeries']['G3-95W15'], 'the stored values, unchanged')
        self.assertEqual(side[old_id]['G3-95W15']['DailyCoverage'], before['DailyCoverage']['G3-95W15'])
        self.assertEqual(after['Metadata']['MeasurementDefinitions'][new_id]['percentile'], 94)
        self.assertIn(old_id, after['Metadata']['MeasurementDefinitions'])
        # The raw daily peak's definition did not change (only the percentile did): it stays one series.
        self.assertEqual(vm['DailyPeakSeriesDefinition']['G3-95W15'], before['DailyPeakSeriesDefinition']['G3-95W15'])
        self.assertNotIn('DailyPeakSeriesByDefinition', vm)
        # Another profile, unchanged, has no side block.
        self.assertFalse(any('G1-99W5' in b for b in vm['DailyProfileSeriesByDefinition'].values()))

    def test_a_profile_narrowed_to_weekdays_recovers_and_a_missing_weekday_does_not(self):
        stored = self.fresh_months['2026-10']['MonthlyWorkloadAnalysis']['SYNTH_B']
        old_id, weekend = stored['DailyProfileSeriesDefinition']['G3-95W15'], {'2026-10-10', '2026-10-11'}
        self.assertTrue(weekend < set(stored['DailyProfileSeries']['G3-95W15']))
        whole, short = (months(self.narrowed[n])['2026-10']['MonthlyWorkloadAnalysis']['SYNTH_B'] for n in ('whole', 'short'))
        self.assertNotEqual(whole['DailyProfileSeriesDefinition']['G3-95W15'], old_id)
        days = set(whole['DailyProfileSeries']['G3-95W15'])
        self.assertFalse(weekend & days)
        self.assertEqual(days, set(whole['DailyCoverage']['G3-95W15']))
        self.assertEqual(whole['DailyProfileSeriesByDefinition'][old_id]['G3-95W15']['DailyProfileSeries'], stored['DailyProfileSeries']['G3-95W15'])
        # The readings of a weekday are not staged any more: the stored series stays the one that is read.
        self.assertEqual(short['DailyProfileSeriesDefinition']['G3-95W15'], old_id)
        self.assertEqual(short['DailyProfileSeries']['G3-95W15'], stored['DailyProfileSeries']['G3-95W15'])

    def test_daily_credible_peaks_per_view(self):
        october = self.fresh_months['2026-10']
        registry = october['Metadata']['MeasurementDefinitions']
        for vm in ('SYNTH_A', 'SYNTH_B'):
            block = october['MonthlyWorkloadAnalysis'][vm]
            peaks = block['DailyCrediblePeak']
            self.assertEqual(len(peaks), 3, vm + ': all hours, online and batch')
            hours = sorted(tuple(map(tuple, registry[i]['calendar']['ranges'])) for i in peaks)
            self.assertEqual(hours, [((0, 1440),), ((480, 1020),), ((1080, 360),)])
            for i, days in peaks.items():
                self.assertEqual(registry[i]['percentile'], 99.75)
                self.assertEqual({d['state'] for d in days.values()}, {'complete'})
            all_hours = next(i for i in peaks if registry[i]['calendar']['ranges'] == [[0, 1440]])
            self.assertEqual({d: v['value'] for d, v in peaks[all_hours].items()},
                             {d: float(v) for d, v in block['DailyProfileSeries']['Peak_P-99W1'].items()},
                             'the all-hours view is the credible-peak profile\'s daily series')
            self.assertNotIn('Peak_P-99W1@online+no-weekends', block['DailyProfileSeries'], 'views are not profile series')

    def test_a_rebound_lpar_keeps_the_standard_views_beside_its_own(self):
        october = months(self.rebound)['2026-10']
        registry = october['Metadata']['MeasurementDefinitions']
        own = october['MonthlyWorkloadAnalysis']['SYNTH_B']['DailyCrediblePeak']
        other = october['MonthlyWorkloadAnalysis']['SYNTH_A']['DailyCrediblePeak']
        self.assertEqual(len(own), 4, 'all hours, standard online, standard batch and its own online hours')
        self.assertIn([[420, 1140]], [registry[i]['calendar']['ranges'] for i in own])
        self.assertEqual(len(other), 3, 'an LPAR on the standard hours stores each view once')
        self.assertEqual(set(other) & set(own), set(other), 'the standard views are the same measurement for both')


if __name__ == '__main__':
    unittest.main()
