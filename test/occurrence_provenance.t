#!/usr/bin/env perl
# ==============================================================================
# NAME     : test/occurrence_provenance.t
# PURPOSE  : What a stored event occurrence says about its own measurement (v10 D-041 to D-043; forecast contract,
#            30 November 2026), by sub-extraction of the history writer:
#            - an occurrence window across a configuration change is recorded as partial, with the segment actually
#              measured, the states in the window and their ceilings (equal ceilings do not make it complete); a
#              window inside one state is complete; the ceiling and its source; the source of the raw peak (the
#              daily peak series, or the profile percentile where there is none); schema v2;
#            - the sampling interval of each occurrence from the months' per-day groups: one interval, or none
#              where a day is unlabelled or the intervals differ (never assumed to be one minute);
#            - the readers' test for a window measured in part.
# USAGE    : perl occurrence_provenance.t      (from test/; or via dev/run-tests)
# ==============================================================================
use strict;
use warnings;
use Test::More;
use JSON::PP;

my $SRC = $ENV{NFIT_PROFILE} // '../nfit-profile';
open my $fh, '<', $SRC or die "cannot open $SRC: $!";
my $src = do { local $/; <$fh> };
close $fh;
my $code = "package UUT;\nuse JSON ();\nuse Scalar::Util qw(looks_like_number);\nuse List::Util qw(sum sum0 min max);\nuse Time::Piece; use Time::Seconds;\nuse JSON::PP;\n"
         . "our (\$FLOAT_EPSILON, \$DEFAULT_PERCENTILE, \$MANDATORY_PEAK_PROFILE_FOR_HINT) = (1e-9, 95, 'P-99W1');\n";
for my $name (qw(_assemble_seasonal_snapshot clean_perc_label _safe_dig _occurrence_sampling_interval _annotate_occurrence_cadence
                 _occurrence_window_partial _expand_date_range _profile_definitions_fingerprint _exclusion_definitions_fingerprint))
{
    $src =~ /^(sub \Q$name\E\s*\{.*?^\})/ms or die "could not extract $name from $SRC\n";
    $code .= "$1\n\n";
}
eval "$code\n1;" or die "harness eval failed: $@\n";

my $day = sub { return Time::Piece->strptime($_[0], '%Y-%m-%d'); };
my $state = sub
{
    my ($first, $last, $ceiling, $value, @daily) = @_;
    return { state => { startTimeISO => "${first}T00:00:00Z", endTimeISO => "${last}T23:59:00Z" },
             metadata => { max_capacity => $ceiling },
             metrics => { physc => { P => { P50 => $value,
                                            DailyPeakSeries => [ map { { date => $_->[0], raw_peak_value => $_->[1] } } @daily ] } } } };
};
my $peaks = {
    # A configuration change on 27 September, inside the window 24-30 September; the ceilings are equal.
    split  => [ $state->('2026-09-01', '2026-09-26', 4, 1.0, [ '2026-09-25', 1.6 ]),
                $state->('2026-09-27', '2026-10-31', 4, 2.0, [ '2026-09-29', 2.4 ]) ],
    # One state through the window, without a daily peak series.
    single => [ { state => { startTimeISO => '2026-08-01T00:00:00Z', endTimeISO => '2026-10-31T23:59:00Z' },
                  metadata => { max_capacity => 2 }, metrics => { physc => { P => { P50 => 0.8 } } } } ],
};
my $baselines = { map { ($_ => [ { metrics => { physc => { P => { P50 => 0.5 } } } } ]) } qw(split single) };
my $snapshot;
{
    local $SIG{__WARN__} = sub { };
    $snapshot = UUT::_assemble_seasonal_snapshot($peaks, $baselines, {}, {}, 'ev', $day->('2026-09-30'), [ { name => 'P', flags => '-p 50 -w 15' } ],
                                                 $day->('2026-08-24'), $day->('2026-09-23'), $day->('2026-09-24'), undef);
}
my %occurrence = map { ($_->{vm} => $_) } @{ $snapshot->{results}{OccurrencePeaks} };

# --- The window, the states and the ceiling (D-041, D-042) -------------------------------------------
is(($snapshot->{results}{PeakValue} // $snapshot->{results}{HistoricPeak})->{split}{P}, 2.0, 'the stored value is the newest state\'s (as before)');
# --- The definitions the observed values were measured on (CA-4) ------------------------------------
is_deeply($snapshot->{definitions}, { profile_definitions => UUT::_profile_definitions_fingerprint([ { name => 'P', flags => '-p 50 -w 15' } ]),
                                      exclusion_definitions => 'NONE' },
          'the snapshot states the profile and exclusion definitions, as the model records do');
like($snapshot->{definitions}{profile_definitions}, qr/^flags-1:[0-9a-f]{32}$/, 'in the current fingerprint scheme');
is_deeply([ @{ $occurrence{split} }{qw(window_coverage measured_start measured_end states_in_window)} ], [ 'partial', '2026-09-27', '2026-09-30', 2 ],
          'a window across a configuration change: partial, with the segment measured and the states in it');
is_deeply($occurrence{split}{ceilings_in_window}, [ 4 ], 'equal ceilings do not make it complete');
is_deeply([ @{ $occurrence{split} }{qw(ceiling ceiling_source raw_peak_source history_schema_version)} ],
          [ 4, 'configuration state of the measured segment', 'daily peak series (maximum of interval averages)', 'v2' ],
          'the ceiling with its source, and the source of the raw peak');
is_deeply([ @{ $occurrence{single} }{qw(window_coverage measured_start measured_end states_in_window)} ], [ 'complete', '2026-09-24', '2026-09-30', 1 ],
          'a window inside one state: complete');
is($occurrence{single}{raw_peak_source}, 'profile percentile (no daily peak series)', 'no daily peak series: the profile percentile, named as such');

# --- Cadence (D-043) ------------------------------------------------------------------------
my $groups = sub { return { '2026-09' => { Metadata => { Derivation => { DailyPeakSeries => { dayGroups => { %{ $_[0] } } } } } } }; };
my $sixty = $groups->({ split => [ { from => '2026-09-01', to => '2026-09-30', samplingIntervalS => 60 } ] });
is(UUT::_occurrence_sampling_interval($sixty, 'split', '2026-09-24', '2026-09-30'), 60, 'every day of the window at 60 seconds');
my $mixed = $groups->({ split => [ { from => '2026-09-01', to => '2026-09-26', samplingIntervalS => 60 },
                                   { from => '2026-09-27', to => '2026-09-30', samplingIntervalS => 900 } ] });
ok(!defined UUT::_occurrence_sampling_interval($mixed, 'split', '2026-09-24', '2026-09-30'), 'mixed intervals: none');
my $gap = $groups->({ split => [ { from => '2026-09-01', to => '2026-09-28', samplingIntervalS => 60 } ] });
ok(!defined UUT::_occurrence_sampling_interval($gap, 'split', '2026-09-24', '2026-09-30'), 'an unlabelled day: none (not assumed)');
UUT::_annotate_occurrence_cadence($snapshot, $sixty);
%occurrence = map { ($_->{vm} => $_) } @{ $snapshot->{results}{OccurrencePeaks} };
is($occurrence{split}{sampling_interval_s}, 60, 'annotated on the occurrence');
ok(!exists $occurrence{single}{sampling_interval_s}, 'and left absent where unknown');
is($snapshot->{Derivation}{smoothingTimeBasis}, 'elapsed-time', 'the smoothing basis of the stored values');

# --- The readers' test ----------------------------------------------------------------------
ok(UUT::_occurrence_window_partial($snapshot->{results}, 'split', 'P'), 'partial for the LPAR whose window crossed a change');
ok(!UUT::_occurrence_window_partial($snapshot->{results}, 'single', 'P'), 'not for the other');
ok(!UUT::_occurrence_window_partial({ OccurrencePeaks => [ { vm => 'split', profile => 'P' } ] }, 'split', 'P'), 'a record from before v10 says nothing: kept');

# --- The predictive model's reader: a window measured in part is left out for that LPAR-profile only -----------
{
    package UUT;
    our (%SEASONAL_LAST_TRAINED_END, %SEASONAL_UNVERIFIED_SNAPSHOTS, %SEASONAL_PARTIAL_WINDOWS, $HISTORY);
    no warnings 'redefine';
    eval q{
        sub read_unified_history { return $HISTORY; }
        sub _snapshot_observations_usable { return (1, ''); }
        sub _resolve_layer_a_peak_from_snapshot { my ($r, $vm, $p) = @_; return { value => $r->{PeakValue}{$vm}{$p}, layer_a_source => 'synthetic' }; }
        sub _capacity_observation { return (undef, undef); }
        1;
    } or die $@;
    $src =~ /^(sub _get_historical_peak_data\s*\{.*?^\})/ms or die 'could not extract _get_historical_peak_data';
    eval "$1\n1;" or die $@;
    $HISTORY = { map {
        my $month = $_;
        ($month => { SeasonalEventSnapshots => { ev => { periodEndDate => "$month-28", results => {
            PeakValue => { a => { P => 2 }, b => { P => 2 } },
            OccurrencePeaks => [ { vm => 'a', profile => 'P', window_coverage => ($month eq '2026-08' ? 'partial' : 'complete') },
                                 { vm => 'b', profile => 'P', window_coverage => 'complete' } ] } } } })
    } qw(2026-07 2026-08 2026-09) };
    my $data;
    { local *STDERR; open STDERR, '>', '/dev/null'; $data = _get_historical_peak_data('/unused', 'ev', {}, undef); }
    main::is(scalar(@{ $data->{peaks}{P}{a} }), 2, 'predictive peak: the partial window left out for LPAR a');
    main::is(scalar(@{ $data->{peaks}{P}{b} }), 3, 'and kept for LPAR b');
    main::is_deeply({ %SEASONAL_PARTIAL_WINDOWS }, { 'ev 2026-08' => 1 }, 'and counted for the run\'s note');
}

done_testing();
