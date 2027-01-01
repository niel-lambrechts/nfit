#!/usr/bin/env perl
# ==============================================================================
# NAME     : test/combination_forecast.t
# PURPOSE  : D-023 group 2 through calculate_multiplicative_forecast, on synthetic history for the calendar of the
#            end-to-end case (proposal revision 3, section 10): financial year-end and Easter shopping, both
#            combined, 2022 to 2026, joint in 2024 and 2026. The joint occurrences carry a visibly different ratio
#            (2.0) from the separate ones (year-end 1.2, Easter 1.5), so the test shows which occurrences enter.
#            - outcome A: 10 x (1 + 0.85 x (1.2 x 1.5 - 1)) = 16.8, on separate occurrences only; Easter recorded as
#              combined; the record carries the outcome, ratios, dampening and counts;
#            - Easter's 2027 dates moved out of the target: the year-end's own forecast, as with the policy
#              exclusive; moved back: 16.8 again;
#            - an Easter exclusion for one LPAR: that LPAR not assessed (outcome C) with its own forecast; the other
#              LPAR unchanged at 16.8;
#            - a current exclusion of the year-end's own past occurrence leaves it out of its own ratio (decision 5).
# USAGE    : perl combination_forecast.t      (from test/; or via dev/run-tests)
# ==============================================================================
use strict;
use warnings;
use Test::More;
use Time::Piece; use Time::Seconds; use File::Spec; use Scalar::Util qw(looks_like_number); use List::Util qw(sum0 min max); use JSON::PP;
our $FLOAT_EPSILON = 1e-9;
our (@profiles, %seasonal_debug_info, %outlier_warnings, $HISTORY, %SEASONAL_UNVERIFIED_SNAPSHOTS, %SEASONAL_DATES_CHANGED, %EVENT_DATES_WITHHELD, %SEASONAL_PARTIAL_WINDOWS, %SEASONAL_CLIPPING_RESTATED, %SEASONAL_MULTIPLIER_BASIS,
     $MANDATORY_PEAK_PROFILE_FOR_HINT, $DEFAULT_PERCENTILE, $verbose, $debug);
@profiles = ({ name => 'P' });
($MANDATORY_PEAK_PROFILE_FOR_HINT, $DEFAULT_PERCENTILE, $verbose, $debug) = ('P-99W1', 95, 0, 0);
sub _get_cache_date_range { return (Time::Piece->strptime('2021-01-01', '%Y-%m-%d'), Time::Piece->strptime('2027-03-15', '%Y-%m-%d')); }
sub read_unified_history { return $HISTORY; }
sub _resolve_layer_a_peak_from_snapshot { my ($r, $vm, $p) = @_; return { value => $r->{HistoricPeak}{$vm}{$p}, layer_a_source => 'synthetic' }; }
sub _format_layer_a_source_summary { return 'synthetic'; }
sub _get_warning_for_vm_forecast { return ''; }
sub _clipping_change { return undef; }            # the hidden demand is known (clipping_as_read.t has the others)
sub _profile_change { return undef; }             # the profiles are those measured (event_profile_changes.t has the others)
sub _history_series_change { return undef; }

my $SRC = $ENV{NFIT_PROFILE} // '../nfit-profile';
open my $fh, '<', $SRC or die "cannot open $SRC: $!";
my $source = do { local $/; <$fh> };
close $fh;
my $code = '';
for my $name (qw(calculate_multiplicative_forecast _detect_concurrent_events_strict calculate_recency_weighted_average _snapshot_observations_usable _event_window_changes _analysed_month _analysed_months_without_event _event_change_concerns _exclusion_change _occurrence_evidence_change _occurrence_wholly_measured _exclusion_definitions_fingerprint _stored_occurrence_start _event_date_changes _event_date_change_text _note_event_date_change
                 _capacity_observation _capacity_series_basis _seasonal_forecast_target _event_windows_between _event_applies_to_vm
                 _events_linked_as_alternatives _compute_event_definition_fingerprint _participant_snapshots _occurrence_window
                 _exclusion_days_for_vm _expand_date_range _participant_minimum _combination_assessment _combination_record _occurrence_window_partial
                 determine_event_period _explicit_event_windows _get_recurring_monthly_period add_months days_in_month _parse_day_of_week _safe_dig))
{
    $source =~ /^(sub \Q$name\E\s*\{.*?^\})/ms or die "missing $name";
    $code .= "$1\n";
}
eval $code;
die $@ if $@;

my %easter_week = (2022 => '2022-04-12:2022-04-18', 2023 => '2023-04-04:2023-04-10', 2024 => '2024-03-26:2024-04-01',
                   2025 => '2025-04-15:2025-04-21', 2026 => '2026-03-31:2026-04-06', 2027 => '2027-03-23:2027-03-29');
my $easter_dates = sub { my ($y2027) = @_; return join(', ', (map { $easter_week{$_} } 2022 .. 2026), $y2027 // $easter_week{2027}); };
my $config = sub
{
    my (%option) = @_;
    my $year_end = { model => 'multiplicative_seasonal', dates => join(', ', map { "$_-03-25:$_-03-31" } @{ $option{year_end_years} // [ 2022 .. 2027 ] }),
                     interaction_policy => ($option{policy} // 'combined'), interaction_dampening_factor => 0.9, min_historical_years => 3,
                     (defined $option{year_end_exclusion} ? (exclude_dates => $option{year_end_exclusion}) : ()) };
    my $easter = { model => 'multiplicative_seasonal', dates => $easter_dates->($option{easter_2027}), interaction_policy => 'combined',
                   interaction_dampening_factor => 0.85, min_historical_years => 3,
                   (defined $option{easter_exclusion} ? (exclude_dates => $option{easter_exclusion}) : ()) };
    return { Global => {}, 'fy-year-end' => $year_end, 'easter-shopping' => $easter };
};
# Synthetic history: baseline 10 at every occurrence; separate ratios 1.2 (year-end) and 1.5 (Easter); joint 2.0.
my %joint = map { ($_ => 1) } (2024, 2026);
my $snapshot = sub
{
    my ($name, $end, $peak) = @_;
    return { eventName => $name, generatedOn => '2027-01-01', periodEndDate => $end,
             results => { HistoricPeak => { map { ($_ => { P => $peak }) } qw(lpar1 lpar2) },
                          HistoricBaseline => { map { ($_ => { P => 10 }) } qw(lpar1 lpar2) },
                          PeakResidual => { map { ($_ => { P => 0 }) } qw(lpar1 lpar2) } } };
};
our %PARTIAL;    # "event year" -> LPAR whose occurrence record says the window was measured in part
my $history = sub
{
    my %h;
    foreach my $year (2022 .. 2026)
    {
        $h{"$year-03"}{SeasonalEventSnapshots}{'fy-year-end'} = $snapshot->('fy-year-end', "$year-03-31", $joint{$year} ? 20 : 12);
        if (my $vm = $PARTIAL{"fy-year-end $year"})
        {
            $h{"$year-03"}{SeasonalEventSnapshots}{'fy-year-end'}{results}{OccurrencePeaks} =
                [ { vm => $vm, profile => 'P', occurrence_start => "$year-03-25", occurrence_end => "$year-03-31", window_coverage => 'partial' } ];
        }
        my $end = (split /:/, $easter_week{$year})[1];
        $h{ substr($end, 0, 7) }{SeasonalEventSnapshots}{'easter-shopping'} = $snapshot->('easter-shopping', $end, $joint{$year} ? 20 : 15);
    }
    return \%h;
};
my $run = sub
{
    my ($cfg) = @_;
    %seasonal_debug_info = ();
    $HISTORY = $history->();
    local $SIG{__WARN__} = sub { };
    my ($forecast) = calculate_multiplicative_forecast('/unused', 'SYN', 'fy-year-end', $cfg->{'fy-year-end'}, $cfg, {}, undef, undef,
                                                       Time::Piece->strptime('2027-03-15', '%Y-%m-%d'), { lpar1 => { P => 10 }, lpar2 => { P => 10 } }, undef);
    return ($forecast, { %seasonal_debug_info });
};
my $close = sub { my ($got, $want, $label) = @_; ok(defined $got && abs($got - $want) < 1e-6, $label) or diag("got " . ($got // 'undef') . ", expected $want"); };

{
    local *STDERR;
    open STDERR, '>', File::Spec->devnull();

    # Step 1: outcome A on separate occurrences only.
    my ($forecast, $debug) = $run->($config->());
    $close->($forecast->{lpar1}{P}, 16.8, 'outcome A: 10 x (1 + 0.85 x (1.2 x 1.5 - 1)) = 16.8, the joint years left out');
    $close->($forecast->{lpar2}{P}, 16.8, 'on every LPAR');
    my $record = $debug->{lpar1}{P}{combination};
    is($record->{outcome}, 'A', 'the record states the outcome');
    is_deeply($debug->{lpar1}{P}{combined_events}, [ 'easter-shopping' ], 'Easter is a contributor');
    $close->($record->{ratios}{'easter-shopping'}, 1.5, 'Easter\'s ratio over its separate occurrences');
    $close->($record->{ratios}{'fy-year-end'}, 1.2, 'and the year-end\'s');
    is($record->{dampening}, 0.85, 'the smaller dampening factor');
    is_deeply([ map { [ @$_{qw(event separate joint excluded minimum)} ] } @{ $record->{participants} } ],
              [ [ 'fy-year-end', 3, 2, 0, '3 years' ], [ 'easter-shopping', 3, 2, 0, '3 years' ] ], 'with the counts and minimums');
    is($record->{targetOverlapDays}{'easter-shopping'}, 5, 'and the target overlap of five days');

    # Its own forecast, for comparison: the year-end exclusive.
    my ($own) = $run->($config->(policy => 'exclusive'));
    my $own_figure = $own->{lpar1}{P};
    ok($own_figure > 12 && $own_figure < 20, 'the year-end\'s own forecast mixes separate and joint years') or diag($own_figure);

    # Step 3: Easter's 2027 dates moved out of the target.
    ($forecast, $debug) = $run->($config->(easter_2027 => '2027-04-12:2027-04-19'));
    $close->($forecast->{lpar1}{P}, $own_figure, 'Easter moved out of the target: the year-end\'s own forecast');
    ok(!defined $debug->{lpar1}{P}{combination}, 'and nothing assessed');
    is_deeply($debug->{lpar1}{P}{combined_events}, [], 'nor combined');

    # Step 4: moved back.
    ($forecast) = $run->($config->());
    $close->($forecast->{lpar1}{P}, 16.8, 'moved back: 16.8 again');

    # Step 5: an Easter exclusion for one LPAR on a day of a separate past occurrence.
    ($forecast, $debug) = $run->($config->(easter_exclusion => 'lpar1:2023-04-05'));
    is($debug->{lpar1}{P}{combination}{outcome}, 'C', 'lpar1: Easter short of its minimum, not assessed');
    like($debug->{lpar1}{P}{combination}{reason}, qr/^easter-shopping has separate occurrences in 2 years against a minimum of 3 years \(2 joint, 0 partly joint, 0 without an established window, 1 excluded\)$/,
         'with the reason');
    $close->($forecast->{lpar1}{P}, $own_figure, 'lpar1: the year-end\'s own forecast, undampened');
    $close->($forecast->{lpar2}{P}, 16.8, 'lpar2: unchanged at outcome A');

    # An exclusion before the end of a window that cannot be established (its year no longer in the dates, no start
    # stored): lpar1 has an exclusion, so the occurrence is withheld for it and counted; lpar2 has none and keeps it.
    my @without_2023 = (2022, 2024 .. 2027);
    my ($reference) = $run->($config->(policy => 'exclusive', year_end_years => \@without_2023));
    my ($unknown) = $run->($config->(policy => 'exclusive', year_end_years => \@without_2023, year_end_exclusion => 'lpar1:2023-03-28'));
    ok(abs($unknown->{lpar1}{P} - $reference->{lpar1}{P}) > 1e-6, 'an exclusion before the end of an unknown window: the occurrence is withheld for lpar1');
    $close->($unknown->{lpar2}{P}, $reference->{lpar2}{P}, 'lpar2, without exclusions, keeps it');
    (undef, $debug) = $run->($config->(year_end_years => \@without_2023, year_end_exclusion => 'lpar1:2023-03-28'));
    is_deeply([ map { $_->{exclusionUnverified} } grep { $_->{event} eq 'fy-year-end' } @{ $debug->{lpar1}{P}{combination}{participants} } ], [ 1 ],
              'and counted for lpar1: window unknown for the exclusion check');
    is_deeply([ map { $_->{exclusionUnverified} } grep { $_->{event} eq 'fy-year-end' } @{ $debug->{lpar2}{P}{combination}{participants} } ], [ 0 ],
              'not for lpar2');

    # D-041: an occurrence whose record says its window was measured in part (a configuration change inside it) is
    # not the event's value: left out for that LPAR only.
    {
        local %PARTIAL = ('fy-year-end 2024' => 'lpar1');
        my ($partial) = $run->($config->(policy => 'exclusive'));
        ok(abs($partial->{lpar1}{P} - $own_figure) > 1e-6, 'a window measured in part is left out of lpar1\'s ratio');
        $close->($partial->{lpar2}{P}, $own_figure, 'and kept for lpar2');
    }

    # Decision 5: the year-end's own past occurrence excluded now leaves it out of its own ratio.
    my ($excluded_own) = $run->($config->(policy => 'exclusive', year_end_exclusion => 'lpar1:2024-03-28'));
    ok(abs($excluded_own->{lpar1}{P} - $own_figure) > 1e-6, 'a current exclusion of a past year-end day changes lpar1\'s own forecast');
    $close->($excluded_own->{lpar2}{P}, $own_figure, 'and not lpar2\'s');
}

done_testing();
