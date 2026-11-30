#!/usr/bin/env perl
# ==============================================================================
# NAME     : test/combination_assessment.t
# PURPOSE  : The combination of events, D-023 group 2 (proposal revision 3), by sub-extraction of the pure parts:
#            - the window of a stored occurrence and whether it is established (stored start, listed dates, an
#              unchanged recurrence; not a recurrence that may have changed, nor a weekly aggregate);
#            - the days an event excludes for one LPAR (all, pattern, name);
#            - the minimum of an event in occurrences or years;
#            - the outcome for one LPAR and profile on the calendar of the end-to-end case (financial year-end and
#              Easter shopping): A on separate occurrences only (decision 6); C when an exclusion leaves Easter
#              short of its minimum (decision 5), when a history is mixed, or a participant cannot be combined;
#              B on a history that always overlapped, resolved only where the target's overlap lies within it.
# USAGE    : perl combination_assessment.t      (from test/; or via dev/run-tests)
# ==============================================================================
use strict;
use warnings;
use Test::More;

my $SRC = $ENV{NFIT_PROFILE} // '../nfit-profile';
open my $fh, '<', $SRC or die "cannot open $SRC: $!";
my $src = do { local $/; <$fh> };
close $fh;
my $code = "package UUT;\nuse Scalar::Util qw(looks_like_number);\nuse Time::Piece; use Time::Seconds;\nour \$FLOAT_EPSILON = 1e-9;\n";
for my $name (qw(_exclusion_days_for_vm _occurrence_window _participant_snapshots _participant_minimum _combination_assessment
                 _event_windows_between _get_recurring_monthly_period add_months days_in_month _parse_day_of_week _safe_dig
                 _expand_date_range))
{
    $src =~ /^(sub \Q$name\E\s*\{.*?^\})/ms or die "could not extract $name from $SRC\n";
    $code .= "$1\n\n";
}
eval "$code\n1;" or die "harness eval failed: $@\n";

my %easter_week = (2022 => '2022-04-12:2022-04-18', 2023 => '2023-04-04:2023-04-10', 2024 => '2024-03-26:2024-04-01',
                   2025 => '2025-04-15:2025-04-21', 2026 => '2026-03-31:2026-04-06', 2027 => '2027-03-23:2027-03-29');
my %configs = (
    'fy-year-end'     => { model => 'multiplicative_seasonal', dates => join(', ', map { "$_-03-25:$_-03-31" } 2022 .. 2027),
                           interaction_policy => 'combined', min_historical_years => 3 },
    'easter-shopping' => { model => 'multiplicative_seasonal', dates => join(', ', map { $easter_week{$_} } sort keys %easter_week),
                           interaction_policy => 'combined', min_historical_years => 3 },
);
my $occurrences = sub
{
    my ($event, @ends) = @_;
    return [ map { UUT::_occurrence_window({ periodEndDate => $_ }, $configs{$event}, 'fp') } @ends ];
};
my @year_end = map { "$_-03-31" } 2022 .. 2026;
my @easter   = map { (split /:/, $easter_week{$_})[1] } 2022 .. 2026;
my $assess = sub
{
    my (%override) = @_;
    return UUT::_combination_assessment({
        primary      => 'fy-year-end',
        participants => [ 'fy-year-end', 'easter-shopping' ],
        configs      => \%configs,
        occurrences  => { 'fy-year-end' => $occurrences->('fy-year-end', @year_end), 'easter-shopping' => $occurrences->('easter-shopping', @easter) },
        excluded     => {},
        target       => { start => '2027-03-25', end => '2027-03-31' },
        %override,
    });
};
my $row = sub { my ($result, $event) = @_; my ($r) = grep { $_->{event} eq $event } @{ $result->{participants} }; return $r; };

# --- Occurrence windows --------------------------------------------------------------
{
    my $monthly = { model => 'multiplicative_seasonal', period => 'monthly', day_of_period => -1, duration_days => 7 };
    is_deeply(UUT::_occurrence_window({ periodEndDate => '2026-10-31', periodStartDate => '2026-10-25' }, $monthly, 'now'),
              { start => '2026-10-25', end => '2026-10-31', established => 1, basis => 'stored with the occurrence' }, 'a stored start establishes the window');
    is_deeply(UUT::_occurrence_window({ periodEndDate => '2024-03-31' }, $configs{'fy-year-end'}, 'now'),
              { start => '2024-03-25', end => '2024-03-31', established => 1, basis => "listed in the event's dates" }, 'a range the dates still list');
    my $made_on = sub { return { periodEndDate => '2026-10-31', ModelForecasts => { multiplicative_seasonal => { _meta => { fingerprints => { event_def => $_[0] } } } } }; };
    is(UUT::_occurrence_window($made_on->('now'), $monthly, 'now')->{established}, 1, 'a recurrence unchanged since the occurrence');
    my $changed = UUT::_occurrence_window($made_on->('then'), $monthly, 'now');
    is_deeply([ @$changed{qw(start established)} ], [ '2026-10-25', 0 ], 'a recurrence that may have changed: derived, not established');
    is(UUT::_occurrence_window({ periodEndDate => '2024-04-30' }, $configs{'fy-year-end'}, 'now')->{basis}, "not derivable from the event's current definition",
       'an end the definition does not give');
    is(UUT::_occurrence_window({ periodEndDate => '2026-10-31' }, { %$monthly, period => 'weekly', day_of_week => 'mon' }, 'now')->{established}, 0,
       'a weekly event: a monthly aggregate, no single window');
    # The observation's own occurrence peaks give its window, before today's calendar (ChatGPT's review: an explicit
    # range whose start was edited later keeps the end; today's dates cannot recover the original start).
    my $recorded = sub { return { periodEndDate => '2024-03-31', results => { OccurrencePeaks => [ map { { occurrence_start => $_, occurrence_end => '2024-03-31' } } @_ ] } }; };
    my $edited = { model => 'multiplicative_seasonal', dates => '2024-03-27:2024-03-31' };
    is_deeply(UUT::_occurrence_window($recorded->('2024-03-25', '2024-03-25'), $edited, 'now'),
              { start => '2024-03-25', end => '2024-03-31', established => 1, basis => 'stored with the occurrence peaks' },
              'the start the occurrence peaks recorded, not the edited range');
    is(UUT::_occurrence_window($recorded->('2024-03-25', '2024-03-26'), $edited, 'now')->{start}, '2024-03-27',
       'occurrence peaks that disagree prove nothing: today\'s listed range is used');
    is_deeply([ @{ UUT::_occurrence_window({ periodEndDate => '2026-10-31', results => { OccurrencePeaks => [ { occurrence_start => '2026-10-24', occurrence_end => '2026-10-31' } ] } },
                                           $monthly, 'then') }{qw(start established)} ], [ '2026-10-24', 1 ], 'and establish a recurrence that may have changed since');
}

# --- Exclusions and minimums -------------------------------------------------------------
{
    my $cfg = { exclude_dates => "*:2024-01-01, DB-*:2024-02-01:2024-02-02\nlpar7:2024-03-01, bad entry" };
    is_deeply([ sort keys %{ UUT::_exclusion_days_for_vm($cfg, 'lpar7') } ], [ '2024-01-01', '2024-03-01' ], 'all LPARs and the LPAR by name');
    is_deeply([ sort keys %{ UUT::_exclusion_days_for_vm($cfg, 'db-prod') } ], [ '2024-01-01', '2024-02-01', '2024-02-02' ], 'a pattern, case ignored');
    is_deeply([ sort keys %{ UUT::_exclusion_days_for_vm({}, 'lpar7') } ], [], 'no exclusions');
    is_deeply(UUT::_participant_minimum({ min_historical_years => 3 }), { kind => 'years', value => 3 }, 'a minimum in years');
    is_deeply(UUT::_participant_minimum({ min_historical_periods => 4, min_historical_years => 2 }), { kind => 'occurrences', value => 4 },
              'occurrences first');
    is_deeply(UUT::_participant_minimum({}), { kind => 'occurrences', value => 1 }, 'one occurrence where neither is set');
}

# --- Outcome A: separate occurrences only (decision 6) ------------------------------------------
{
    my $result = $assess->();
    is($result->{outcome}, 'A', 'three separate occurrences each, a minimum of three years: a combination scenario');
    is_deeply([ map { $_->{end} } @{ $result->{separate}{'easter-shopping'} } ], [ '2022-04-18', '2023-04-10', '2025-04-21' ],
              'Easter\'s ratio over its separate occurrences only');
    is_deeply([ map { $_->{end} } @{ $result->{separate}{'fy-year-end'} } ], [ '2022-03-31', '2023-03-31', '2025-03-31' ],
              'and the year-end\'s');
    is_deeply([ @{ $row->($result, 'fy-year-end') }{qw(separate joint partial unknown excluded)} ], [ 3, 2, 0, 0, 0 ], 'the counts are kept');
    is_deeply($result->{historyOverlap}{'easter-shopping'}, [ 6, 1 ], 'the overlap days of the joint years (2024, 2026)');
    is($result->{targetOverlap}{'easter-shopping'}, 5, 'and of the target: five days');
}

# --- Outcome C: an exclusion for one LPAR (decision 5), a mixed history, a participant that cannot be combined -------
{
    my $excluded = $assess->(occurrences => { 'fy-year-end' => $occurrences->('fy-year-end', @year_end),
                                              'easter-shopping' => $occurrences->('easter-shopping', grep { $_ ne '2023-04-10' } @easter) },
                             excluded => { 'easter-shopping' => 1 });
    is($excluded->{outcome}, 'C', 'an excluded Easter occurrence leaves two separate years: not assessed');
    is($excluded->{reason}, 'easter-shopping has separate occurrences in 2 years against a minimum of 3 years (2 joint, 0 partly joint, 0 without an established window, 1 excluded)',
       'with the reason');
    my $mixed = $assess->(configs => { %configs, 'easter-shopping' => { %{ $configs{'easter-shopping'} }, min_historical_years => 4 } });
    is($mixed->{outcome}, 'C', 'a minimum the separate history does not meet, the rest joint: not assessed (mixed history)');
    my $predictive = $assess->(configs => { %configs, 'easter-shopping' => { %{ $configs{'easter-shopping'} }, model => 'predictive_peak' } });
    like($predictive->{reason}, qr/^easter-shopping is a predictive_peak event/, 'a participant of another model: not assessed');
}

# --- Outcome B: a history that always overlapped ----------------------------------------------------
{
    my %pair = (
        'black-friday' => { model => 'multiplicative_seasonal', dates => '2023-11-17:2023-11-24, 2024-11-22:2024-11-29, 2025-11-21:2025-11-28',
                            interaction_policy => 'combined', min_historical_years => 1 },
        'month-end'    => { model => 'multiplicative_seasonal', period => 'monthly', day_of_period => -1, duration_days => 7, interaction_policy => 'combined' },
    );
    my $month_ends = [ map { { start => "$_-25", end => "$_-31", established => 1 } } qw(2025-01 2025-03 2025-05) ];
    my $pair = sub
    {
        my ($target, @extra) = @_;
        return UUT::_combination_assessment({
            primary => 'black-friday', participants => [ 'black-friday', 'month-end' ], configs => \%pair, excluded => {},
            occurrences => { 'black-friday' => [ @extra, map { UUT::_occurrence_window({ periodEndDate => $_ }, $pair{'black-friday'}, 'fp') } qw(2023-11-24 2024-11-29 2025-11-28) ],
                             'month-end' => $month_ends },
            target => $target });
    };
    my $within = $pair->({ start => '2026-11-20', end => '2026-11-27' });
    is($within->{outcome}, 'B', 'every occurrence overlapped month-end: the primary\'s own ratio, once');
    is($within->{label}, 'Primary history includes overlapping events (month-end: overlap days 1, 6, 5); no additional factor applied', 'stated so');
    is($within->{assessment}, 'The target overlap lies within the overlap of the history', 'a target overlap of 4 days lies within 1 to 6');
    my $uncertain = $pair->({ start => '2026-11-20', end => '2026-11-27' }, { end => '2022-11-25', established => 0 });
    is($uncertain->{outcome}, 'C', 'an unclassified window in the primary ratio prevents a joint-history conclusion');
    my $outside = $pair->({ start => '2026-11-24', end => '2026-11-30' });
    is($outside->{assessment}, 'Combined requirement unresolved: the target overlaps month-end on 7 days, outside the overlap of the history',
       'a target overlap of 7 days: unresolved (decision 1)');
}

# --- The window is stored with every new occurrence (no suite writes real snapshots: checked on the source) -----------
{
    my ($builder) = $src =~ /^(sub _assemble_seasonal_snapshot\s*\{.*?^\})/ms;
    like($builder // '', qr/\(defined \$peak_start \? \(periodStartDate => \$peak_start->ymd\) : \(\)\)/,
         'the snapshot builder stores the first day of the measured window as periodStartDate');
}

done_testing();
