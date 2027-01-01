#!/usr/bin/env perl
# ==============================================================================
# NAME     : test/history_remeasure_plan.t
# PURPOSE  : What --remeasure-history decides (_remeasure_plan, 29 December 2026),
#            on small histories made here:
#            - an LPAR is replaced, left or refused; what differs, and what does not
#              count as a difference (growth figures, later fields, state times);
#            - records the staged data cannot measure again (pool competition,
#              PhysB) refuse the LPAR that has them, and no other;
#            - which forecasts rest on a corrected month: by the days analysed, by
#              the baseline (history, or all staged days), by a changed occurrence of
#              the event or of one combined with it; which do not;
#            - earlier records stay, being what says their results may not be read;
#            - scores against a changed occurrence are to be made again;
#            - the stored history itself is not touched;
#            - the scope of a repair: the managed system and the LPARs it is given, and
#              the pool competition records of the LPARs it leaves.
# USAGE    : cd test && perl history_remeasure_plan.t
# ==============================================================================
use strict;
use warnings;
use Test::More;
use JSON;
use Storable qw(dclone);
use Time::Piece;
use Time::Seconds;
use List::Util qw(max min);
use Scalar::Util qw(looks_like_number);

my $source = $ENV{NFIT_PROFILE} // '../nfit-profile';
open my $in, '<:encoding(utf8)', $source or die "$source: $!";
my $program = do { local $/; <$in> };
my $code = "my %DAILY_COVERAGE_RANK = (complete => 3, 'complete-seeded' => 2, provisional => 1);\n";
$code .= "our %SEASONAL_CLIPPING_RESTATED;\n" . ($program =~ /^(our %CLIPPING_RULE = .*?\);)\n/ms ? "$1\n" : die "no clipping rule\n");
for my $name (qw(_clipping_as_read _occurrence_entry _event_clipping_as_read _clipping_change _snapshot_clipping_state _remeasure_clipping_view _remeasure_clipping_entry _remeasure_differ _remeasure_definition _remeasure_days _remeasure_differences _remeasure_unsupported_days _remeasure_days_text
    _remeasure_event_span _remeasure_event_lpars _remeasure_event_part _remeasure_event_replace _remeasure_plan _remeasure_report
    _repair_system_refusal _remeasure_unknown_lpars _remeasure_pool_records
    _snapshot_observations_usable _stored_occurrence_start _month_measurement_definitions _safe_dig))
{
    $program =~ /^(sub \Q$name\E\s*\{.*?^\})/ms or die "Missing $name";
    $code .= "$1\n";
}
eval "$code\n1" or die $@;

my %definition = (metric => 'PhysC', percentile => 95, calendar => { days => [ 0 .. 6 ], timeZone => 'recorded' }, clock => 'local', cadenceS => [ 60 ]);
sub vm
{
    my ($value, %more) = @_;
    return { ProfileValues => { G => $value }, Hint => 'G3', Pattern => 'Steady', Pressure => 0,
             DailyProfileSeries => { G => { map { (sprintf('%s-%02d', $more{month} // '2026-02', $_) => $value) } 1 .. 28 } }, DailyProfileSeriesDefinition => { G => 'aa' },
             DailyPeakSeries => { G => [ map { { date => sprintf('%s-%02d', $more{month} // '2026-02', $_), raw_peak_value => $value } } 1 .. 28 ] },
             DailyCoverage => { G => { map { (sprintf('%s-%02d', $more{month} // '2026-02', $_) => [ 1440, 1440, 'complete' ]) } 1 .. 28 } }, %{ $more{add} // {} } };
}
sub month
{
    my ($key, $value, %more) = @_;
    return { MonthlyWorkloadAnalysis => { a => vm($value, month => $key), b => vm(1, month => $key) },
             Metadata => { ProcessedDays => 28, DateBasis => 'operating:recorded', MeasurementDefinitions => { aa => { %definition } } }, %more };
}
sub event
{
    my ($value, $start, $end, %more) = @_;
    return { eventName => 'e', periodStartDate => $start, periodEndDate => $end, generatedOn => 'then', baselinePeriod => { startDate => $more{base} // $start },
             definitions => { profile_definitions => 'p', exclusion_definitions => 'NONE' },
             results => { HistoricPeak => { a => { G => $value }, b => { G => 1 } }, OccurrencePeaks => [ map { { vm => $_, profile => 'G', occurrence_start => $start, occurrence_end => $end, raw_peak_value => ($_ eq 'a' ? $value : 1) } } qw(a b) ] },
             %{ $more{add} // {} } };
}
sub record
{
    my ($from, $to, %more) = @_;
    return { _meta => { semantics => { version => $more{version} // 2 }, analysis_window => { start => $from, end => $to }, (map { ($_ => $more{$_}) } grep { exists $more{$_} } qw(baseline_span baseline_source AnalysisContext)) },
             ($more{lpar} // 'a') => { forecast => { G => 2 } } };
}
sub planned
{
    my ($history, $fresh, %more) = @_;
    my $before = JSON->new->canonical->encode($history);
    my $plan = _remeasure_plan({ history => $history, fresh => $fresh, months => [ '2026-02' ], refused => {}, profiles => { G => 1 }, events => { e => {}, f => {} },
                                 first => '2026-01-01', last => '2026-04-30', exposure => 0, stamp => 'now', id => 'ID', %more });
    is(JSON->new->canonical->encode($history), $before, 'the stored history is not touched');
    return $plan;
}
my $state = sub { my ($plan, $vm) = @_; return $plan->{lpars}{'2026-02'}{$vm}{state} };

# --- hidden demand of the earlier clipping test (1 January 2027) ---
{
    my $clip = sub { my ($marker, %more) = @_; return { G => { isClipped => 1, clippingConfidence => 0.85, capacityLimit => 12, unmetDemandEstimate => 0.5, unclippedPeakEstimate => 2, platformSpecificMarkers => { aix_runq_saturation => $marker }, %more } }; };
    my %now = (isClipped => 0, clippingConfidence => 0.65, unmetDemandEstimate => 0, unclippedPeakEstimate => 1.5, rule => 'clipping-2',
               runQueue => { status => 'assessed', p95 => 24, virtualProcessors => 12, smt => 8 });            # 3.00 against the SMT mode alone
    my $states = { Configuration_States => [ { Start => '2026-01-01T00:00:00Z', End => '2026-02-28T23:59:59Z', Generic => { MaxUsableCPU => 12 }, Platform => { AIX => { VirtualCPUs => 12 } } } ] };
    my $pair = sub
    {
        my ($marker, %of) = @_;
        my ($stored, $new) = map { my $m = month('2026-02', 1.5); $m->{MonthlyWorkloadAnalysis}{a}{Configuration} = dclone($states); $m } 1, 2;
        $_->{SeasonalEventSnapshots}{e} = event(1.5, '2026-02-26', '2026-02-27') foreach ($stored, $new);
        $stored->{SeasonalEventSnapshots}{e}{results}{ClippingInfo}{a} = $clip->($marker) if (!$of{month} || $of{both});
        $new->{SeasonalEventSnapshots}{e}{results}{ClippingInfo}{a} = $clip->('0.25', %now) if (!$of{month} || $of{both});
        ($stored->{MonthlyWorkloadAnalysis}{a}{ClippingInfo}, $new->{MonthlyWorkloadAnalysis}{a}{ClippingInfo}) = ($clip->($marker), $clip->('0.25', %now)) if ($of{month});
        return ({ '2026-02' => $stored }, { '2026-02' => $new });
    };
    my $plan = planned($pair->('3.00'));
    is_deeply([ $state->($plan, 'a'), $plan->{dirty} ], [ 'unchanged', {} ], 'a record that reads as the new measurement is left as it is');
    is_deeply([ $state->(planned($pair->('3.00', month => 1)), 'a') ], [ 'unchanged' ], '... in the month itself too');
    is_deeply([ map { "$_->{event} $_->{state}" } @{ planned($pair->('4.00', month => 1, both => 1))->{events} } ], [ 'e measured again' ], 'another run queue is another measurement, though both read as not clipped');
    is($state->(planned($pair->('4.00', month => 1)), 'a'), 'corrected', '... in the month itself too');
    $plan = planned($pair->('18.00'));
    is($state->($plan, 'a'), 'unchanged', 'the daily series are unchanged');
    is_deeply([ map { "$_->{event} $_->{state} @{ $_->{lpars} }" } @{ $plan->{events} } ], [ 'e measured again a' ], 'an occurrence whose record does not tell is measured again all the same');
    is($plan->{history}{'2026-02'}{SeasonalEventSnapshots}{e}{results}{ClippingInfo}{a}{G}{rule}, 'clipping-2', 'under the current rule');
    is($state->(planned($pair->('18.00', month => 1)), 'a'), 'corrected', 'a month whose own record does not tell is measured again');
    $plan = planned($pair->('18.00'), first => '2026-02-27');
    is_deeply([ map { "$_->{state}: $_->{text}" } @{ $plan->{events} } ], [ 'hidden demand still not known: it was measured from 2026-02-26 to 2026-02-27, and the staged data hold 2026-02-27 to 2026-04-30' ], 'where it cannot be, that is said');
    is_deeply($plan->{dirty}, {}, '... and the record stays');
}

# --- replaced, left, refused ---
{
    my $plan = planned({ '2026-02' => month('2026-02', 2) }, { '2026-02' => month('2026-02', 1.5) });
    is_deeply([ map { $state->($plan, $_) } qw(a b) ], [ 'corrected', 'unchanged' ], 'only what differs is replaced');
    is($plan->{lpars}{'2026-02'}{a}{text}, 'DailyProfileSeries on 28 days, DailyPeakSeries on 28 days, ProfileValues', 'and what differs is said');
    is($plan->{history}{'2026-02'}{MonthlyWorkloadAnalysis}{a}{ProfileValues}{G}, 1.5, 'the new value');
    is_deeply($plan->{dirty}, { '2026-02' => 'remeasured' }, 'one month to write');
    is($plan->{history}{'2026-02'}{_meta}{content_version}, 1, 'baselines read from it are told apart');
}
{
    my $stored = month('2026-02', 1.5);
    my $vm = $stored->{MonthlyWorkloadAnalysis}{a};
    $vm->{growthRationale} = { G => 'x' };
    $vm->{PhysBMetrics} = { x => 1 };
    $vm->{Configuration} = { Configuration_States => [ { Start => 'a', End => 'b', DurationDays => 3, Platform => { Entitlement => 2 } } ] };
    $vm->{DailyProfileSeries}{Old} = { '2026-02-01' => 9 };                       # of a profile that is no longer defined
    my $new = month('2026-02', 1.5 + 1e-12);
    $new->{MonthlyWorkloadAnalysis}{a}{Configuration} = { Configuration_States => [ { Start => 'a', End => 'c', DurationDays => 9, Platform => { Entitlement => 2 } } ] };
    $new->{MonthlyWorkloadAnalysis}{a}{Later} = 1;
    my $plan = planned({ '2026-02' => $stored }, { '2026-02' => $new });
    is($state->($plan, 'a'), 'unchanged', 'growth figures, rounding, state times, later fields and retired profiles are no difference');
    $new->{MonthlyWorkloadAnalysis}{a}{Configuration}{Configuration_States}[0]{Platform}{Entitlement} = 3;
    is($state->(planned({ '2026-02' => $stored }, { '2026-02' => $new }), 'a'), 'refused', 'a corrected entitlement is one (and the PhysB record cannot be measured again)');
    delete $vm->{PhysBMetrics};
    is($state->(planned({ '2026-02' => $stored }, { '2026-02' => $new }), 'a'), 'corrected', 'and is replaced without such a record');
}
for my $block (qw(MemberExposure ContestedBusy))
{
    my $history = { '2026-02' => month('2026-02', 2, $block => { a => [ { x => 1 } ] }) };
    my $plan = planned($history, { '2026-02' => month('2026-02', 1.5) });
    is($state->($plan, 'a'), 'refused', "$block that cannot be measured again");
    like($plan->{lpars}{'2026-02'}{a}{text}, qr/pool competition records, and the staged data cannot measure them again/, 'is the reason given');
    is_deeply($plan->{dirty}, {}, 'and nothing is written');
    is($state->(planned($history, { '2026-02' => month('2026-02', 1.5) }, exposure => 1), 'a'), 'corrected', 'where it can, the LPAR is corrected');
}
{
    my $new = month('2026-02', 1.5);
    my $c = $new->{MonthlyWorkloadAnalysis}{a}{DailyCoverage}{G};
    $c->{'2026-02-05'} = [ 1400, 1440, 'complete' ];
    is($state->(planned({ '2026-02' => month('2026-02', 2) }, { '2026-02' => $new }), 'a'), 'corrected', 'fewer readings of a day that is still complete');
    my $stored = month('2026-02', 2);
    $stored->{MonthlyWorkloadAnalysis}{a}{DailyCoverage}{G}{'2026-02-05'} = [ 2160, 1440, 'complete' ];
    is($state->(planned({ '2026-02' => $stored }, { '2026-02' => $new }), 'a'), 'corrected', 'also where readings counted twice had made it more than whole');
    $c->{'2026-02-05'} = [ 1300, 1440, 'provisional' ];
    my $plan = planned({ '2026-02' => $stored }, { '2026-02' => $new });
    is_deeply([ @{ $plan->{lpars}{'2026-02'}{a} }{qw(state text)} ], [ 'refused', '2026-02-05 has 1300 of 1440 readings now (stored: complete)' ], 'a day that is not');
    $stored->{MonthlyWorkloadAnalysis}{a}{DailyCoverage}{G}{'2026-02-05'} = [ 1200, 1440, 'provisional' ];
    is($state->(planned({ '2026-02' => $stored }, { '2026-02' => $new }), 'a'), 'corrected', 'a day that was not complete then either, with more readings now');
    delete $stored->{MonthlyWorkloadAnalysis}{a}{DailyCoverage};
    is($state->(planned({ '2026-02' => $stored }, { '2026-02' => $new }), 'a'), 'refused', 'a day stored without its coverage needs a complete one');
}
{
    my $new = month('2026-02', 1.5);
    $new->{Metadata}{MeasurementDefinitions}{aa}{cadenceS} = [ 30, 60 ];
    $new->{Metadata}{MeasurementDefinitions}{aa}{clock} = 'UTC';
    is($state->(planned({ '2026-02' => month('2026-02', 2) }, { '2026-02' => $new }), 'a'), 'corrected', 'another interval or clock is what a correction changes');
    $new->{Metadata}{MeasurementDefinitions}{aa}{percentile} = 90;
    is($state->(planned({ '2026-02' => month('2026-02', 2) }, { '2026-02' => $new }), 'a'), 'refused', 'another percentile is not');
}

# --- which forecasts rest on it ---
my @cases = (
    [ 'the days it analysed',              '2026-02', record('2026-02-10', '2026-02-20'), 1 ],
    [ 'days after the month',              '2026-04', record('2026-04-01', '2026-04-20'), 0 ],
    [ 'days before the month',             '2026-01', record('2026-01-10', '2026-01-31'), 0 ],
    [ 'a baseline from history',           '2026-04', record('2026-04-01', '2026-04-20', baseline_span => '2026-01-21:2026-04-20'), 1 ],
    [ 'a baseline after the month',        '2026-04', record('2026-04-01', '2026-04-20', baseline_span => '2026-03-01:2026-04-20'), 0 ],
    [ 'a baseline from all staged days',   '2026-01', record('2026-01-10', '2026-01-30', baseline_source => 'l1_cache', AnalysisContext => { cache_start => '2026-01-01T00:00:00', cache_end => '2026-04-30T23:00:00' }), 1 ],
    [ 'staged days without the month',     '2026-04', record('2026-04-01', '2026-04-20', baseline_source => 'l1_cache', AnalysisContext => { cache_start => '2026-03-01T00:00:00', cache_end => '2026-04-30T23:00:00' }), 0 ],
    [ 'the LPAR is not in it',             '2026-02', record('2026-02-10', '2026-02-20', lpar => 'b'), 0 ],
    [ 'a record of before the correction', '2026-02', record('2026-02-10', '2026-02-20', version => 1), 0 ],
);
for my $case (@cases)
{
    my ($name, $key, $record, $rests) = @$case;
    my $history = { map { ($_ => month($_, ($_ eq '2026-02' ? 2 : 1))) } qw(2026-01 2026-02 2026-04) };
    $history->{$key}{SeasonalEventSnapshots}{e} = event(1, "$key-27", "$key-28", add => { ModelForecasts => { recency_decay => $record } });
    $history->{$key}{SeasonalEventSnapshots}{e}{results} = { HistoricPeak => {} };       # no occurrence of its own here
    my $plan = planned($history, { '2026-02' => month('2026-02', 1.5) });
    is_deeply([ map { "$_->{month} $_->{event} $_->{record}" } @{ $plan->{forecasts} } ], [ $rests ? "$key e recency_decay" : () ], "a forecast that rests on: $name");
    next unless ($rests);
    my $snapshot = $plan->{history}{$key}{SeasonalEventSnapshots}{e};
    ok(!exists $snapshot->{ModelForecasts}, 'it is out of the place it is read from');
    is_deeply($snapshot->{Superseded}[0]{ModelForecasts}, { recency_decay => $record }, 'and kept as it was');
}
{
    # An occurrence of February has changed: later forecasts of the event trained on it, one of an event combined with
    # it, and none of another event.
    my $history = { map { ($_ => month($_, ($_ eq '2026-02' ? 2 : 1))) } qw(2026-02 2026-04) };
    $history->{'2026-02'}{SeasonalEventSnapshots}{e} = event(3, '2026-02-25', '2026-02-26');
    $history->{'2026-04'}{SeasonalEventSnapshots}{$_} = event(1, '2026-04-25', '2026-04-26', add => { ModelForecasts => { multiplicative_seasonal => record('2026-04-10', '2026-04-26'), recency_decay => record('2026-04-10', '2026-04-26') } }) foreach (qw(e f));
    my $fresh = { '2026-02' => month('2026-02', 1.5) };
    $fresh->{'2026-02'}{SeasonalEventSnapshots}{e} = event(2.5, '2026-02-25', '2026-02-26');
    my $list = sub { return [ map { "$_->{event} $_->{record}" } @{ $_[0]{forecasts} } ] };
    my $plan = planned($history, $fresh);
    is_deeply($plan->{events}, [ { month => '2026-02', event => 'e', state => 'measured again', lpars => [ 'a' ] } ], 'the occurrence is measured again');
    is($plan->{history}{'2026-02'}{SeasonalEventSnapshots}{e}{results}{OccurrencePeaks}[0]{raw_peak_value}, 2.5, 'its peaks too');
    is_deeply($list->($plan), [ 'e multiplicative_seasonal' ], 'the later forecast trained on it');
    is_deeply($list->(planned($history, $fresh, events => { e => {}, f => { interaction_policy => 'combined' } })), [ 'e multiplicative_seasonal', 'f multiplicative_seasonal' ], 'and that of an event combined with others');
    delete $fresh->{'2026-02'}{SeasonalEventSnapshots};
    $plan = planned($history, $fresh);
    is_deeply([ map { "$_->{event} $_->{state}: $_->{text}" } @{ $plan->{events} } ], [ 'e withheld: the event is measured over other days now' ], 'an occurrence that cannot be measured again is withheld');
    is($plan->{history}{'2026-02'}{SeasonalEventSnapshots}{e}{results}{HistoricPeak}{a}{G}, 3, 'and kept as it was measured');
    is_deeply($list->($plan), [ 'e multiplicative_seasonal' ], 'its later forecast is set aside all the same');
}
{
    # What nfit-forecast made from then on is one for all LPARs; an earlier score against a changed occurrence.
    my $history = { map { ($_ => month($_, ($_ eq '2026-02' ? 2 : 1))) } qw(2026-01 2026-02 2026-04) };
    $history->{$_}{SeasonalEventSnapshots}{c} = { eventName => 'c', AdaptiveForecast => { candidates => {}, scoring => { _meta => { scored_against_month => '2026-02' } } } } foreach (qw(2026-01 2026-04));
    $history->{'2026-02'}{SeasonalEventSnapshots}{e} = event(3, '2026-02-25', '2026-02-26');
    my $fresh = { '2026-02' => month('2026-02', 1.5) };
    $fresh->{'2026-02'}{SeasonalEventSnapshots}{e} = event(2.5, '2026-02-25', '2026-02-26');
    my $plan = planned($history, $fresh);
    is_deeply([ map { "$_->{month} $_->{event} $_->{record}" } @{ $plan->{forecasts} } ], [ '2026-04 c AdaptiveForecast' ], 'the later candidates are set aside');
    is_deeply($plan->{scores}, [ { month => '2026-01', event => 'c' } ], 'the earlier are scored again');
    is($plan->{history}{'2026-01'}{SeasonalEventSnapshots}{c}{scores_valid}, 0, 'as nfit-forecast reads it');
    my $said = join("\n", _remeasure_report($plan, [ '2026-02' ], {}, { '2026-02' => [ '2026-02-01', '2026-02-28' ] }, 'SYN', 1));
    like($said, qr/Scores to be made again: c 2026-01/, 'and the report says so');
}
{
    # An occurrence whose results may not be read stays out of it.
    my $history = { '2026-02' => month('2026-02', 2) };
    $history->{'2026-02'}{SeasonalEventSnapshots}{e} = event(3, '2026-02-25', '2026-02-26', add => { ModelForecasts => { multiplicative_seasonal => record('2026-02-10', '2026-02-26', version => 1) } });
    my $plan = planned($history, { '2026-02' => month('2026-02', 1.5) });
    is_deeply([ $plan->{events}, $plan->{forecasts} ], [ [], [] ], 'results beside an earlier record: left as they are, with the record');
}
# --- the scope of a repair ---
is(_repair_system_refusal('S1', 'S1'), undef, 'the managed system of the staging directory');
is(_repair_system_refusal('S1', undef), undef, 'one named under the directory of all');
is(_repair_system_refusal(undef, 'S1'), undef, 'the staging directory alone');
is(_repair_system_refusal('S1,S1', 'S1'), undef, 'named twice is one');
like(_repair_system_refusal('S2', 'S1'), qr/^--mgsys names S2, and --nmondir is the staging directory of S1$/, 'another one is refused');
like(_repair_system_refusal('s1', 'S1'), qr/names s1/, 'in another case too');
like(_repair_system_refusal($_, 'S1'), qr/takes one managed system, and --mgsys names 2: S1, S2/, "'$_' is two") foreach ('S1,S2', 'S2 , S1');
like(_repair_system_refusal('S1,S2', undef), qr/names 2: S1, S2/, 'also under the directory of all');
like(_repair_system_refusal(undef, undef), qr/name it with --mgsys/, 'none named');
{
    my $history = { '2026-01' => { MonthlyWorkloadAnalysis => { a => {}, old => {} } }, '2026-02' => { MonthlyWorkloadAnalysis => { a => {}, b => {} } }, '2026-03' => { SeasonalEventSnapshots => {} } };
    is_deeply([ _remeasure_unknown_lpars($history, [ '2026-02' ], { a => 1, x => 1, old => 1 }) ], [ 'old', 'x' ], 'names the month does not hold');
    is_deeply([ _remeasure_unknown_lpars($history, [ '2026-01', '2026-02' ], { b => 1, old => 1 }) ], [], 'one of the months is enough');
    is_deeply([ _remeasure_unknown_lpars($history, [ '2026-03', '2025-01' ], { x => 1 }) ], [], 'months without an analysis are refused as months');
    is_deeply([ _remeasure_unknown_lpars($history, [ '2026-02' ], undef) ], [], 'no filter');
}
{
    my $fresh = month('2026-02', 1.5);
    delete $fresh->{MonthlyWorkloadAnalysis}{b};
    is($state->(planned({ '2026-02' => month('2026-02', 2) }, { '2026-02' => $fresh }), 'b'), 'not staged', 'an LPAR that is not staged is no refusal of a whole month');
    my $plan = planned({ '2026-02' => month('2026-02', 2) }, { '2026-02' => $fresh }, only => { b => 1 });
    is_deeply([ $state->($plan, 'b'), $state->($plan, 'a'), $plan->{dirty} ], [ 'refused', 'not named', {} ], 'and is one where it was asked for');
}
{
    my $stored = month('2026-02', 2, MemberExposure => { a => [ 'a then' ], b => [ 'b then' ], c => [ 'c then' ] }, ContestedBusy => { a => [ 'a then' ], b => [ 'b then' ] });
    $stored->{Metadata}{$_} = { rulesHash => 'r1', dataRevision => 1 } foreach (qw(MemberExposureEvidence ContestedBusyEvidence));
    $stored->{Metadata}{Features} = [ 'then' ];
    my $fresh = { '2026-02' => month('2026-02', 1.5) };
    is($state->(planned({ '2026-02' => $stored }, $fresh, exposure => 1, pool_rules => 'r1'), 'a'), 'corrected', 'pool records of the same rules');
    my $plan = planned({ '2026-02' => $stored }, $fresh, exposure => 1, pool_rules => 'r2');
    is($state->($plan, 'a'), 'refused', 'of earlier ones they cannot stand beside new ones');
    like($plan->{lpars}{'2026-02'}{a}{text}, qr/earlier version. Run --update-history first/, 'and what to do is said');
    my $built = sub
    {
        my $now = dclone($stored);
        $now->{$_} = { a => [ 'a now' ], b => [ 'b now' ] } foreach (qw(MemberExposure ContestedBusy));
        $now->{Metadata}{$_} = { rulesHash => 'r1', dataRevision => 2 } foreach (qw(MemberExposureEvidence ContestedBusyEvidence));
        $now->{Metadata}{Features} = [ 'now' ];
        return $now;
    };
    my $now = $built->();
    _remeasure_pool_records($stored, $now, [ 'a' ]);
    is_deeply($now->{MemberExposure}, { a => [ 'a now' ], b => [ 'b then' ], c => [ 'c then' ] }, 'the new records of the corrected LPAR beside the stored ones of the others');
    is_deeply($now->{ContestedBusy}, { a => [ 'a now' ], b => [ 'b then' ] }, 'of the contested record too');
    is_deeply([ map { $now->{Metadata}{$_}{dataRevision} } qw(MemberExposureEvidence ContestedBusyEvidence) ], [ 1, 1 ], 'under the revision that asks for an update');
    is_deeply($now->{Metadata}{Features}, [ 'then' ], 'and the features they had');
    my $all = $built->();
    _remeasure_pool_records($stored, $all, [ qw(a b c) ]);
    is_deeply($all, $built->(), 'where all LPARs were corrected, all is new');
    my $earlier = dclone($stored);
    delete $earlier->{ContestedBusy};
    delete $earlier->{Metadata}{ContestedBusyEvidence};
    $now = $built->();
    _remeasure_pool_records($earlier, $now, [ 'a' ]);
    ok(!exists $now->{ContestedBusy} && !exists $now->{Metadata}{ContestedBusyEvidence}, 'a record the month did not hold is not begun for one LPAR');
}

done_testing();
