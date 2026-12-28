#!/usr/bin/env perl
# ==============================================================================
# NAME     : test/participant_fingerprint.t
# PURPOSE  : The events combined with a multiplicative event, in the fingerprint of its stored forecast (v10 D-035,
#            D-023 group 2), by sub-extraction, on the calendar of the end-to-end case (financial year-end and Easter
#            shopping):
#            - the fingerprint follows the events that meet the target occurrence: Easter moved out of the target and
#              back gives 'NONE' and then the first fingerprint again; an Easter exclusion changes it; a change to an
#              event that does not meet the target, or to an event that is not combined, leaves it alone;
#            - nothing is combined (exclusive, or no overlap): 'NONE', and the bucket fingerprint is the one the
#              code before this change computed, so no stored record is reprocessed for it;
#            - the reprocessing gate: reconsidered when the participants change, with the reason; not when they are
#              the same; never set aside for a richer stored result.
# USAGE    : perl participant_fingerprint.t      (from test/; or via dev/run-tests)
#            NFIT_PROFILE_BEFORE=<earlier nfit-profile> adds the comparison with the code before the change.
# ==============================================================================
use strict;
use warnings;
use Test::More;
use JSON;

my $SRC = $ENV{NFIT_PROFILE} // '../nfit-profile';
my @SUBS = qw(_participant_definitions_fingerprint _seasonal_target_overlaps _seasonal_forecast_target determine_event_period _explicit_event_windows
              _detect_concurrent_events_strict _event_windows_between _events_linked_as_alternatives _get_recurring_monthly_period
              add_months days_in_month _parse_day_of_week _compute_event_definition_fingerprint
              _compute_execution_context_fingerprint _combined_fingerprint _compute_bucket_fingerprint _should_reprocess_bucket);
my $load = sub
{
    my ($file, $package, @names) = @_;
    open my $fh, '<', $file or die "cannot open $file: $!";
    my $src = do { local $/; <$fh> };
    close $fh;
    my $code = "package $package;\nuse Scalar::Util qw(looks_like_number);\nuse Time::Piece; use Time::Seconds; use JSON;\n"
             . "our (\$FLOAT_EPSILON, \$SEASONAL_ENGINE_VERSION, \$debug, \$verbose, \$seasonality_config) = (1e-9, 'test', 0, 0, undef);\n"
             . "our \$STORED; sub _load_stored_bucket_fingerprint { return \$STORED; }\n"
             . "our \@profiles; sub _profile_definitions_fingerprint { return 'flags-1:now'; }\n";
    foreach my $name (@names)
    {
        $src =~ /^(sub \Q$name\E\s*\{.*?^\})/ms or die "could not extract $name from $file\n";
        $code .= "$1\n\n";
    }
    eval "$code\n1;" or die "harness eval failed: $@\n";
};
$load->($SRC, 'UUT', @SUBS);

my $day = sub { return Time::Piece->strptime($_[0], '%Y-%m-%d'); };
my $year_end = join(', ', map { "$_-03-25:$_-03-31" } 2022 .. 2027);
my %easter_week = (2022 => '04-12:2022-04-18', 2023 => '04-04:2023-04-10', 2024 => '03-26:2024-04-01',
                   2025 => '04-15:2025-04-21', 2026 => '03-31:2026-04-06', 2027 => '03-23:2027-03-29');
my $easter = sub { my %moved = @_; return join(', ', map { "$_-" . ($moved{$_} // $easter_week{$_}) } sort keys %easter_week); };
my $calendar = sub
{
    my (%override) = @_;
    return {
        Global            => {},
        'fy-year-end'     => { model => 'multiplicative_seasonal', dates => $year_end, interaction_policy => 'combined',
                               interaction_dampening_factor => 0.9, min_historical_years => 3 },
        'easter-shopping' => { model => 'multiplicative_seasonal', dates => $easter->(), interaction_policy => 'combined',
                               interaction_dampening_factor => 0.85, min_historical_years => 3 },
        'school-holiday'  => { model => 'multiplicative_seasonal', dates => '2027-07-01:2027-07-10', interaction_policy => 'combined' },
        'quarter-close'   => { model => 'predictive_peak', dates => '2027-03-29:2027-04-02' },
        %override,
    };
};
my $data_end = $day->('2027-03-15');
my $fp = sub { my ($config) = @_; return UUT::_participant_definitions_fingerprint('fy-year-end', $config->{'fy-year-end'}, $config, $data_end); };

# --- The fingerprint follows the events that meet the target ------------------------------------
my $base = $calendar->();
my $first = $fp->($base);
like($first, qr/^[0-9a-f]{32}$/, 'Easter meets the 2027 year-end: a participant fingerprint');
is($fp->($calendar->()), $first, 'the same calendar: the same fingerprint');

my $out = $calendar->('easter-shopping' => { %{ $base->{'easter-shopping'} }, dates => $easter->(2027 => '04-12:2027-04-19') });
is($fp->($out), 'NONE', 'Easter\'s 2027 dates moved out of the target: no participant');
my $back = $calendar->('easter-shopping' => { %{ $base->{'easter-shopping'} }, dates => $easter->() });
is($fp->($back), $first, 'moved back: the first fingerprint again');

my $excluded = $calendar->('easter-shopping' => { %{ $base->{'easter-shopping'} }, exclude_dates => 'lpar1:2023-04-05' });
isnt($fp->($excluded), $first, 'an Easter exclusion for one LPAR changes it');
for my $change ([baseline_canonical_days => 60], [baseline_coverage_threshold => 0.95])
{
    my ($key, $value) = @$change;
    my $edited = $calendar->('easter-shopping' => { %{ $base->{'easter-shopping'} }, $key => $value });
    isnt($fp->($edited), $first, "a change to the secondary denominator setting $key invalidates the combination");
}

my $dampened = $calendar->('easter-shopping' => { %{ $base->{'easter-shopping'} }, interaction_dampening_factor => 0.8 });
isnt($fp->($dampened), $first, 'and so does a participant\'s dampening factor');
is($fp->($calendar->('school-holiday' => { %{ $base->{'school-holiday'} }, dates => '2027-07-01:2027-07-12' })), $first,
   'a change to an event that does not meet the target leaves it alone');
is($fp->($calendar->('quarter-close' => { %{ $base->{'quarter-close'} }, dates => '2027-03-28:2027-04-02' })), $first,
   'and to an event that meets it but is not combined');
my $now_combined = $calendar->('quarter-close' => { %{ $base->{'quarter-close'} }, interaction_policy => 'combined' });
isnt($fp->($now_combined), $first, 'an event that meets the target and becomes combined is a participant');

# --- Nothing combined: 'NONE', and the bucket fingerprint as before --------------------------------
my $exclusive = $calendar->('fy-year-end' => { %{ $base->{'fy-year-end'} }, interaction_policy => 'exclusive' });
is($fp->($exclusive), 'NONE', 'an exclusive event has no participants');
my $predictive = $calendar->('fy-year-end' => { %{ $base->{'fy-year-end'} }, model => 'predictive_peak' });
is($fp->($predictive), 'NONE', 'neither has a model that does not combine');

my $exec = { effective_start_date => $day->('2026-03-15'), effective_end_date => $data_end };
my $none = UUT::_compute_bucket_fingerprint($base->{'fy-year-end'}, $exec, 'multiplicative_seasonal', 'NONE', 'NONE', 'bl', 'NONE');
my $with = UUT::_compute_bucket_fingerprint($base->{'fy-year-end'}, $exec, 'multiplicative_seasonal', 'NONE', 'NONE', 'bl', $first);
is($none->{participants}, 'NONE', 'the bucket fingerprint states no participants');
isnt($with->{combined}, $none->{combined}, 'participants enter the combined fingerprint');
is($with->{event_def}, $none->{event_def}, 'and leave the event\'s own definition fingerprint alone');
SKIP:
{
    skip('NFIT_PROFILE_BEFORE not set: no comparison with the code before the change', 1) unless ($ENV{NFIT_PROFILE_BEFORE});
    $load->($ENV{NFIT_PROFILE_BEFORE}, 'BEFORE', qw(_compute_event_definition_fingerprint _compute_execution_context_fingerprint _compute_bucket_fingerprint));
    my $before = BEFORE::_compute_bucket_fingerprint($base->{'fy-year-end'}, $exec, 'multiplicative_seasonal', 'NONE', 'NONE', 'bl');
    is($none->{combined}, $before->{combined}, 'nothing combined: the combined fingerprint the earlier code computed');
}

# --- The reprocessing gate ------------------------------------------------------------
my $gate = sub
{
    my ($stored, $participants, $window_days) = @_;
    no warnings 'once';
    local $UUT::STORED = { %$stored, (defined $window_days ? (analysis_window_days => $window_days) : ()) };
    return UUT::_should_reprocess_bucket('/unused', 'fy-year-end', $base->{'fy-year-end'}, 'multiplicative_seasonal', '2027-03',
                                         $exec, 'NONE', 'NONE', 0, undef, $participants);
};
my $stored_with = { %$with };
delete $stored_with->{dependencies};    # the store does not keep it (see the worklog of 30 November)
my $same = $gate->($stored_with, $first);
is($same->{reprocess}, 0, 'the same participants: not reprocessed');
my $moved = $gate->($stored_with, 'NONE');
is($moved->{reprocess}, 1, 'Easter left the target: reconsidered');
like($moved->{reason}, qr/events combined with this one changed/, 'with the reason');
my $stored_none = { %$none };
delete @$stored_none{qw(dependencies participants)};    # a record stored before this change
is($gate->($stored_none, 'NONE')->{reprocess}, 0, 'a record stored before the change, nothing combined: not reprocessed');
is($gate->($stored_none, $first)->{reprocess}, 1, 'Easter entered the target: reconsidered');
is($gate->($stored_with, 'NONE', 400)->{reprocess}, 1, 'a richer stored result does not hold back a change of participants');

done_testing();
