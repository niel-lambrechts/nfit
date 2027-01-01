#!/usr/bin/env python3
# ==============================================================================
# NAME     : test/clipping_rule_test.py
# PURPOSE  : The corrected clipping test (1 January 2027) between the programs.
#              1. the engine on staged synthetic LPARs of 4, 12 and 24 VPs with
#                 the same load on each thread: one answer, and the same on both
#                 reading paths (sample store and text); a real queue is found;
#                 a cap and a pool as the ceiling; a window across a DLPAR change;
#              2. a stored result of the earlier rule is not served;
#              3. nfit-profile and nfit-forecast read 4,000 random stored records
#                 of the earlier rule alike;
#              4. nfit-forecast: results as read, the stored ones unchanged; an
#                 undecided pair not read and named; a month whose own hidden demand
#                 is not known left out; stored forecasts of before the correction
#                 left out only for the pairs concerned; the gates.
# USAGE    : python3 test/clipping_rule_test.py   (NFIT_FORECAST=<path> for 3 and 4)
# ==============================================================================
import ast
import copy
import json
import os
import random
import re
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta

from event_date_changes_test import ROOT, perl_ready
from forecast_clipping import clipping_parts

HERE = os.path.dirname(os.path.abspath(__file__))
ENGINE = os.environ.get('NFIT_ENGINE', os.path.join(ROOT, 'nfit'))
PROFILE = os.environ.get('NFIT_PROFILE', os.path.join(ROOT, 'nfit-profile'))
FORECAST = os.environ.get('NFIT_FORECAST') or os.path.abspath(os.path.join(HERE, '..', '..', 'nfit-forecast', 'nfit-forecast'))
SYSTEM = 'SYNC001'
# LPAR: [(from day, VPs)], the share of its ceiling it uses, run queue for each logical CPU, capped entitlement, pool size
LPARS = {'vp4': ([(0, 4)], .93, .25, None, 0), 'vp12': ([(0, 12)], .93, .25, None, 0), 'vp24': ([(0, 24)], .93, .25, None, 0),
         'queue24': ([(0, 24)], .93, 2.0, None, 0), 'capped': ([(0, 8)], .93, .25, 2, 0), 'pooled': ([(0, 12)], .93, .25, None, 6)}
MANIFEST = json.dumps({'P': {'metric': 'PhysC', 'method': 'ema', 'window': 15, 'decay': 'medium', 'time_filter': 'none', 'no_weekends': 0, 'filter_perc': 0,
                             'profiles': {'P': {'percentiles': ['95']}}}})


@unittest.skipUnless(perl_ready(), 'perl with JSON and List::MoreUtils needed')
class EngineTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp(prefix='clipping-rule-')
        cls.addClassCleanup(shutil.rmtree, cls.dir, ignore_errors=True)
        for program in (ENGINE, os.path.join(ROOT, 'nfit-stage-nmon')):
            shutil.copy2(program, os.path.join(cls.dir, os.path.basename(program)))
        os.makedirs(os.path.join(cls.dir, 'input'))
        for vm, (widths, share, queue, entitlement, pool) in LPARS.items():
            vps = widths[0][1]
            ceiling = entitlement or pool or vps
            with open(os.path.join(cls.dir, 'input', vm + '.nmon'), 'w') as fh:
                fh.write(f'AAA,host,{vm}\nAAA,SerialNumber,{SYSTEM}\nBBBL,04,VP,{vps}\nBBBL,06,SMT,8\nBBBL,07,Capped,{1 if entitlement else 0}\nBBBL,18,Pool,{pool}\n')
                for n in range(4 * 96):
                    when = datetime(2026, 1, 1) + timedelta(minutes=15 * n)
                    busy = 8 <= when.hour < 20
                    fh.write(f'ZZZZ,T{n:04d},{when:%H:%M:%S,%d-%b-%Y}\nLPAR,T{n:04d},{ceiling * (share if busy else .3):.3f},0,0,0,{entitlement or vps / 4}\n'
                             f'PROC,T{n:04d},{(queue if busy else .05) * vps * 8:.1f}\n')
        cls.env = dict({k: v for k, v in os.environ.items() if not k.startswith('NFIT_')}, TZ='UTC', LC_ALL='C')
        with open(os.path.join(cls.dir, 'manifest.json'), 'w') as fh:
            fh.write(MANIFEST)
        cls.command('./nfit-stage-nmon', '--srcdir', 'input')

    @classmethod
    def command(cls, *cmd, **env):
        r = subprocess.run(cmd, cwd=cls.dir, env=dict(cls.env, **env), capture_output=True, text=True, timeout=300)
        if r.returncode:
            raise AssertionError(' '.join(cmd) + '\n' + r.stdout[-500:] + r.stderr[-2000:])
        return r.stdout

    def clipping(self, *flags, engine='./nfit', **env):
        out = {}
        for line in self.command('perl', engine, '--nmondir', 'stage/' + SYSTEM, '--manifest', 'manifest.json', '--enable-clipping-detection', '-q', *flags, **env).splitlines():
            if line.startswith('{'):
                row = json.loads(line)
                out.setdefault(row['vmName'], []).append(row['metrics']['physc']['P']['ClippingInfo'])
        return {vm: rows[-1] for vm, rows in out.items()}

    def test_both_reading_paths(self):
        store, text = self.clipping(), self.clipping(NFIT_SAMPLE_STORE='0')
        self.assertEqual(sorted(store), sorted(LPARS))
        self.assertEqual(store, text)
        for vm in ('vp4', 'vp12', 'vp24', 'capped', 'pooled'):
            self.assertEqual((store[vm]['isClipped'], store[vm]['platformMarkers']['aix_runq_saturation'], store[vm]['rule']), (0, '0.25', 'clipping-2'), vm)
        self.assertEqual((store['queue24']['isClipped'], store['queue24']['runQueue']['logicalCpus']), (1, 192))
        self.assertEqual(store['capped']['runQueue']['virtualProcessors'], 8)

    def test_an_earlier_result_is_not_served(self):
        with open(os.path.join(self.dir, 'nfit'), encoding='utf-8') as fh:
            text = fh.read()
        earlier = re.sub(r'^(my \$L2_CACHE_FORMAT_VERSION = )\d+;', r'\g<1>12;', text, flags=re.M).replace('/ ($vps * $mode)', '/ $mode')
        self.assertNotEqual(earlier, text)
        with open(os.path.join(self.dir, 'nfit-earlier'), 'w', encoding='utf-8') as fh:
            fh.write(earlier)
        flags = ('-s', '2026-01-02')
        self.assertEqual(self.clipping(*flags, engine='./nfit-earlier')['vp24']['isClipped'], 1)
        self.assertEqual(self.clipping(*flags)['vp24']['isClipped'], 0)


def load():
    if not os.path.exists(FORECAST):
        return None
    with open(FORECAST, encoding='utf-8') as fh:
        tree = ast.parse(fh.read())
    ns = {'ZONE1_EVENT_CALENDAR': {}, 'ZONE1_NOT_READ': {}, 'ZONE2_MIN_SEMANTICS_VERSION': 2}
    names = {'zone1_observed_results', 'zone1_dates_agree'}
    nodes = clipping_parts(tree, ns) + [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in names]
    exec(compile(ast.Module(body=nodes, type_ignores=[]), FORECAST, 'exec'), ns)
    return ns if 'clipping_as_read' in ns else None


NS = load()


def configuration(*states):
    return {'Configuration_States': [{'Start': f'{first}T00:00:00Z', 'End': f'{last}T23:59:59Z', 'Generic': {'MaxUsableCPU': usable},
                                      'Platform': {'AIX': {'VirtualCPUs': vps}}} for first, last, vps, usable in states]}


def clip(marker, confidence=.85, capacity=12, **more):
    return dict({'isClipped': 1, 'clippingConfidence': confidence, 'capacityLimit': capacity, 'unmetDemandEstimate': .85, 'unclippedPeakEstimate': 12.05,
                 'platformSpecificMarkers': {'aix_runq_saturation': marker}}, **more)


def history(marker='3.00', configured=True, records=None):
    """Two LPARs on 12 VPs; app1's occurrence is of the earlier rule, app2's states the current one."""
    def occurrence(vm):
        return {'vm': vm, 'profile': 'P', 'occurrence_start': '2026-03-30', 'occurrence_end': '2026-03-31', 'raw_peak_value': 11.5, 'latent_peak_value': 12.35, 'clipped': True}
    states = configuration(('2026-01-01', '2026-03-31', 12, 12))
    return {'2026-03': {
        'MonthlyWorkloadAnalysis': {vm: {'Configuration': states if configured else {}, 'ClippingInfo': {'P': clip(marker)}} for vm in ('app1', 'app2')},
        'SeasonalEventSnapshots': {'sale': {
            'eventName': 'sale', 'generatedOn': 'then', 'periodStartDate': '2026-03-30', 'periodEndDate': '2026-03-31', 'ModelForecasts': records or {},
            'results': {'PeakValue': {'app1': {'P': 11.2, 'Q': 3}, 'app2': {'P': 11.2}}, 'ClippingInfo': {'app1': {'P': clip(marker)}, 'app2': {'P': clip('0.25', rule='clipping-2')}},
                        'OccurrencePeaks': [occurrence('app1'), occurrence('app2')]}}}}}


@unittest.skipUnless(NS, 'nfit-forecast with this change unavailable')
class ForecastTests(unittest.TestCase):

    def setUp(self):
        for name in ('CLIPPING_READ', 'ZONE1_NOT_READ', 'CLIPPING_FORECASTS_LEFT_OUT'):
            NS[name].clear()

    def read(self, data):
        NS['clipping_history_loaded'](data)
        return NS['zone1_observed_results'](data['2026-03']['SeasonalEventSnapshots']['sale'], 'sale')

    @unittest.skipUnless(perl_ready(), 'perl with JSON needed')
    def test_both_programs_read_alike(self):
        draw = random.Random(20270101)
        cases = []
        for _ in range(4000):
            vps = draw.choice((1, 2, 3, 4, 8, 12, 24))
            usable = draw.choice((vps, vps, round(vps * draw.uniform(.2, .9), 2)))
            marker = draw.choice((f'{draw.uniform(0, 2.2) * vps:.2f}', f'{1.5 * vps + draw.choice((-.01, 0, .01)):.2f}', '1.50', 0, None, 'N/A'))
            states = [('2026-01-01', '2026-03-31', vps, usable)] + ([('2026-03-31', '2026-05-31', draw.choice((2, 4, 12)), usable)] if draw.random() < .3 else [])
            entry = draw.choice((None, {'clipped': True}, {'ceiling': usable, 'ceiling_kind': 'virtual processors' if usable == vps else 'entitlement'}))
            record = draw.choice((clip(marker, draw.choice((.5, .75, .8, .85, .95, 1, 'unknown')), usable, isClipped=draw.choice((0, 1, 1, 1)), unmetDemandEstimate=draw.uniform(0, 3)),) * 9 + (None,))
            if record and draw.random() < .1:
                record['rule'] = 'clipping-2'
            cases.append([record, entry, draw.choice((configuration(*states),) * 4 + (None,)), '2026-03-30', draw.choice(('2026-03-30', '2026-03-31'))])
        with open(PROFILE, encoding='utf-8') as fh:
            source = fh.read()
        code = 'use strict; use warnings; use JSON; use Time::Piece; use Scalar::Util qw(looks_like_number);\n' + re.search(r'^our %CLIPPING_RULE = .*?\);\n', source, re.M | re.S).group(0)
        code += ''.join(re.search(r'^sub %s\s*\{.*?^\}\n' % name, source, re.M | re.S).group(0) for name in ('_safe_dig', '_clipping_as_read'))
        code += 'local $/; my $in = decode_json(<STDIN>); my @out = map { scalar(_clipping_as_read(@$_)) } @$in; print JSON->new->utf8->encode([ @out ]);'
        answers = json.loads(subprocess.run(['perl', '-e', code], input=json.dumps(cases), capture_output=True, text=True, check=True).stdout)
        seen = {}
        for case, other in zip(cases, answers):
            own = NS['clipping_as_read'](*case)
            self.assertEqual(own and (own['status'], own.get('reason')), other and (other['status'], other.get('reason')), case)
            seen[own and own['status']] = seen.get(own and own['status'], 0) + 1
            if own and own['status'] == 'restated':
                for key in ('isClipped', 'clippingConfidence', 'unmetDemandEstimate', 'unclippedPeakEstimate'):
                    self.assertAlmostEqual(own[key], other[key], 9, case)
        self.assertGreater(min(seen[s] for s in ('as stored', 'restated', 'undecided')), 200, seen)

    def test_results_as_read(self):
        data = history()
        before = copy.deepcopy(data)
        results = self.read(data)
        self.assertEqual((results['ClippingInfo']['app1']['P']['isClipped'], results['ClippingInfo']['app1']['P']['unmetDemandEstimate']), (0, 0))
        self.assertAlmostEqual(results['ClippingInfo']['app1']['P']['unclippedPeakEstimate'], 11.2)
        self.assertNotIn('latent_peak_value', results['OccurrencePeaks'][0])
        self.assertEqual(results['OccurrencePeaks'][1]['latent_peak_value'], 12.35, 'one that states the current rule')
        self.assertEqual(results['PeakValue'], data['2026-03']['SeasonalEventSnapshots']['sale']['results']['PeakValue'])
        self.assertEqual(data, before, 'the stored history is unchanged')
        self.assertEqual([len(r['restated']) for r in NS['CLIPPING_READ'].values()], [1])

    def test_an_undecided_pair_is_not_read(self):
        data = history('18.00')
        results = self.read(data)
        self.assertEqual(results['PeakValue'], {'app1': {'Q': 3}, 'app2': {'P': 11.2}}, 'its other profile and the other LPAR stay')
        self.assertEqual([e['vm'] for e in results['OccurrencePeaks']], ['app2'])
        self.assertEqual(list(NS['CLIPPING_READ'][('sale', '2026-03-31')]['undecided']), [('app1', 'P')])
        out = []
        NS['_clipping_report'](type('Out', (), {'write': lambda self, text: out.append(text)})())
        self.assertIn('--remeasure-history 2026-03', ''.join(out))

    def test_nothing_to_read_otherwise(self):
        data = history('0.25')
        self.assertIs(self.read(data), data['2026-03']['SeasonalEventSnapshots']['sale']['results'])
        self.assertEqual(NS['clipping_fingerprint'](data, ['sale'], '2026-03-31'), 'clipping-2:none')

    def test_a_month_of_its_own(self):
        read = NS['monthly_clipping_as_read']
        entry, known = read(history()['2026-03'], 'app1', 'P')
        self.assertEqual((entry['isClipped'], known), (0, True))
        self.assertEqual(read(history('18.00')['2026-03'], 'app1', 'P')[1], False)
        self.assertEqual(read(history()['2026-03'], 'app9', 'P'), ({}, True))

    def test_stored_forecasts_of_before(self):
        meta = {'semantics': {'version': 2}, 'AnalysisContext': {'analysis_end': '2026-03-31'}}
        data = history(records={'predictive_peak': {'_meta': meta, 'app1': {'forecast': {'P': 12}}}})
        NS['clipping_history_loaded'](data)
        record = data['2026-03']['SeasonalEventSnapshots']['sale']['ModelForecasts']['predictive_peak']
        outdated = lambda rec, vm='app1', model='predictive_peak': NS['clipping_forecast_outdated'](data, rec, model, 'sale', vm, 'P')
        self.assertTrue(outdated(record))
        self.assertFalse(outdated(record, vm='app2'), 'its evidence reads as stored')
        self.assertFalse(outdated(record, model='recency_decay'), 'not made from stored occurrences')
        self.assertFalse(outdated(dict(record, _meta=dict(meta, clippingRule='clipping-2'))), 'made since')
        earlier = dict(record, _meta=dict(meta, AnalysisContext={'analysis_end': '2026-02-28'}))
        self.assertFalse(outdated(earlier), 'made before that occurrence')
        entry = {'zone': 'Zone 2 (nfit-profile)', 'sourceEvent': 'sale', 'reason': None, 'leftOut': {}, 'forecasts': {'app1': {'P': 12, 'Q': 3}, 'app2': {'P': 12}}}
        NS['clipping_leave_out'](entry, 'predictive_peak', {('app1', 'P'): ['x']})
        self.assertEqual((entry['forecasts'], list(entry['leftOut'])), ({'app1': {'Q': 3}, 'app2': {'P': 12}}, [('app1', 'P')]))

    def test_the_fingerprint(self):
        data = history()
        NS['clipping_history_loaded'](data)
        fingerprint = NS['clipping_fingerprint']
        self.assertEqual(fingerprint(data, ['sale'], '2026-02-28'), 'clipping-2:none', 'before the occurrence')
        self.assertEqual(fingerprint(data, ['other'], '2026-03-31'), 'clipping-2:none', 'another event')
        now = fingerprint(data, ['sale'], '2026-03-31')
        self.assertNotEqual(now, 'clipping-2:none')
        earlier, since = ({'m': {'_meta': meta}} for meta in ({}, {'clippingRule': 'clipping-2'}))
        self.assertNotEqual(fingerprint(data, ['sale'], '2026-03-31', earlier), fingerprint(data, ['sale'], '2026-03-31', since), 'a record made again is scored again')


if __name__ == '__main__':
    unittest.main()
