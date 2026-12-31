#!/usr/bin/env perl
# ==============================================================================
# TEST FILE: test/p_peak_selection.t
# PURPOSE:   The peak P-99W1 is sized on (%P_PEAK_RULE, v10, 9 December 2026): the
#            all-hours credible peak, or a higher peak view of the LPAR's online or
#            batch hours whose hours are covered (28 days, 90% of the minutes) and
#            whose PhysC stayed at or above the all-hours peak for 5 minutes on 2
#            separate operating days. Operating days: a shift past midnight keeps
#            the day it started. The live subroutines are extracted from nfit-profile.
# USAGE:     perl test/p_peak_selection.t   (or through dev/run-tests)
# ==============================================================================
use strict;
use warnings;
no warnings qw(once);
use Test::More;

my $SRC = $ENV{NFIT_PROFILE} // '../nfit-profile';
open my $fh, '<', $SRC or die "cannot open $SRC: $!";
my $src = do { local $/; <$fh> };
close $fh;

my $code = '';
for my $name (qw(_peak_view_name _episode_population _episode_class_of_population _calendar_shift_tails _calendar_operating_day
                 _episode_new _episode_add _episode_result _episode_minutes_for _calendar_build _calendars_standard _profile_calendar
                 _p_peak_candidate_populations _p_peak_selection _p_peak_selection_lines _p_peak_selection_record _profile_peak_view
                 _calendar_population_of_flags _profile_options _episode_class))
{
    $src =~ /^(sub \Q$name\E\s*\{.*?^\})/ms or die "could not extract $name from $SRC\n";
    $code .= "$1\n\n";
}
my ($rule)  = $src =~ /^(our %EPISODE_RULE = \(.*?\);)/ms or die "EPISODE_RULE not found\n";
my ($width) = $src =~ /^(our %WIDTH_EVIDENCE_RULE = \(.*?\);)/ms or die "WIDTH_EVIDENCE_RULE not found\n";
my ($p_rule) = $src =~ /^(our %P_PEAK_RULE = \(.*?\);)/ms or die "P_PEAK_RULE not found\n";

my $harness = qq{
package UUT;
use List::Util qw(min max);
use Scalar::Util qw(looks_like_number);
use JSON::PP;
sub JSON::true { return JSON::PP::true; }
sub JSON::false { return JSON::PP::false; }
$rule
$width
$p_rule
our (\%PEAK_RECURRENCE, \%EPISODE_WIDTH, \%PROFILE_CALENDAR, \$CURRENT_MGSYS, \@VIEWS, \$apply_seasonality_event);
our \$MANDATORY_PEAK_PROFILE_FOR_HINT = 'Peak_P-99W1';
our \$MISSION_CRITICAL_PROFILE_NAME = 'P-99W1';
# Stubs: the views the run measured; vmR has its batch hours rebound to a night shift (cal-night, 22:00-02:00 Monday to
# Friday); hours are labelled by their calendar.
sub _history_peak_view_profiles { return map { { name => "Peak_P-99W1\\\@\$_" } } \@VIEWS; }
sub _calendar_of_vm { my (\$key, \$vm) = \@_; return ((\$vm // '') eq 'vmR' && (\$key // '') =~ /^batch/) ? 'cal-night' : (\$key // 'none'); }
sub _exposure_population_label { my (\$key, \$vm) = \@_; return 'hours of ' . _calendar_of_vm(\$key, \$vm); }
} . $code . "\n1;\n";
eval $harness or die "harness eval failed: $@\n";
UUT::_calendars_standard();
$UUT::PROFILE_CALENDAR{'cal-night'} = UUT::_calendar_build([ [ 1320, 120 ] ], [ 1 .. 5 ]);
$UUT::PROFILE_CALENDAR{'cal-nfit-batch'} = UUT::_calendar_build([ [ 1080, 360 ] ], [ 0 .. 6 ]);
$UUT::PROFILE_CALENDAR{'cal-nfit-online-no-weekends'} = UUT::_calendar_build([ [ 480, 1020 ] ], [ 1 .. 5 ]);

# --- Operating days ------------------------------------------------------------------------------
# Day numbers count from 1 January 1970 (a Thursday); weekday = (day + 4) % 7, 0 = Sunday. Take a Monday.
my $monday = 20000;
$monday++ while ((($monday + 4) % 7) != 1);
my $batch = UUT::_calendar_shift_tails('batch');
is(UUT::_calendar_operating_day($batch, ($monday + 1) * 1440 + 120), $monday, 'standard batch: 02:00 on Tuesday belongs to Monday night');
is(UUT::_calendar_operating_day($batch, ($monday + 1) * 1440 + 360), $monday + 1, 'and 06:00 to Tuesday');
is(UUT::_calendar_operating_day($batch, $monday * 1440 + 1200), $monday, '20:00 to its own day');
my $night = UUT::_calendar_shift_tails('cal-night');
is(UUT::_calendar_operating_day($night, ($monday + 5) * 1440 + 60), $monday + 4, 'a weekday shift: 01:00 on Saturday belongs to Friday');
is(UUT::_calendar_operating_day($night, $monday * 1440 + 60), $monday, 'Monday 01:00 stays Monday: no shift starts on Sunday');
is_deeply(UUT::_calendar_shift_tails('batch+no-weekends'), {}, 'weekday batch keeps two ranges on their own dates, as the engine reads it');
is_deeply(UUT::_calendar_shift_tails('online+no-weekends'), {}, 'online hours have no shift');
is_deeply([ map { UUT::_episode_class_of_population($_) } 'online+no-weekends', 'batch', 'cal-nfit-batch' ],
          [ 'online|1', 'batch|0', 'cal-nfit-batch|0' ], 'the episode class of a population');

# --- The recurrence evidence on operating days ---------------------------------------------------
# An accumulator for P's episode length, no core floor, fed on operating days.
sub follow
{
    my ($tails, @runs) = @_;                          # runs: [first minute, count, level]
    my $acc = { %{ UUT::_episode_new(UUT::_episode_minutes_for(1)) }, floor => 0 };
    foreach my $r (@runs)
    {
        my ($from, $count, $level, $spike) = @$r;            # $spike: one reading of that height in the run's middle
        foreach my $i (0 .. $count - 1)
        {
            my $minute = $from + $i;
            my $day = UUT::_calendar_operating_day($tails, $minute);
            my $value = (defined $spike && $i == int($count / 2)) ? $spike : $level;
            UUT::_episode_add($acc, $minute, $day, $value);
            $acc->{top}{$day} = $value if (!defined $acc->{top}{$day} || $value > $acc->{top}{$day});
        }
    }
    return $acc;
}
is(UUT::_episode_minutes_for(1), 5, 'P is followed for 5 minutes, as tier 1');
# One night from 23:57 to 00:03: on calendar days two episodes of three minutes and none of five; on operating days one
# unbroken episode of seven minutes on one day.
my $one_night = follow($batch, [ $monday * 1440 + 1437, 7, 7.0 ]);
is_deeply([ keys %{ $one_night->{best} } ], [ $monday ], 'a run across midnight in a shift is one episode on one operating day');

sub evidence
{
    my ($acc, %over) = @_;
    my $result = UUT::_episode_result($acc, $over{expected} // 1000, $over{days} // 40, $over{sampled} // 1000);
    return { result => $result, best => { %{ $acc->{best} } }, top => { %{ $acc->{top} // {} } } };
}

# --- Selection -------------------------------------------------------------------------------------
@UUT::VIEWS = ('batch', 'online+no-weekends');
sub map_of
{
    my ($vm, %values) = @_;
    return { Configuration => { vm_name => $vm }, CoreResults => { ProfileValues => { 'Peak_P-99W1' => 6.5228, %values } } };
}
# Two mornings held at $level for six minutes, each with one reading of $spike (default: none) in its middle.
my $two_days = sub { my ($level, $spike) = @_; return follow(UUT::_calendar_shift_tails('online+no-weekends'),
                                                      [ $monday * 1440 + 600, 6, $level, $spike ], [ ($monday + 1) * 1440 + 600, 6, $level, $spike ]); };

# The worked case's shape: online 6.8164 above the all-hours 6.5228, held above it on two days and reached on both,
# fully covered.
%UUT::PEAK_RECURRENCE = (vm1 => { 'online|1' => evidence($two_days->(6.68, 6.82)), 'batch|0' => evidence(follow($batch)) });
my $sel = UUT::_p_peak_selection(map_of('vm1', 'Peak_P-99W1@online+no-weekends' => 6.8164, 'Peak_P-99W1@batch' => 5.5660));
is($sel->{selected}{view}, 'Peak_P-99W1@online+no-weekends', 'online is higher and eligible: it is used');
is($sel->{selected}{value}, 6.8164, 'at its own value');
is_deeply([ map { [ $_->{view}, $_->{higher}, $_->{eligible} ] } @{ $sel->{candidates} } ],
          [ [ 'Peak_P-99W1@online+no-weekends', 1, 1 ], [ 'Peak_P-99W1@batch', 0, 0 ] ], 'every candidate is recorded, online first');
is_deeply([ UUT::_profile_peak_view(map_of('vm1', 'Peak_P-99W1@online+no-weekends' => 6.8164, 'Peak_P-99W1@batch' => 5.5660), { name => 'P-99W1', flags => '-p 99.75 -w 1' }) ],
          [ 6.8164, 'Peak_P-99W1@online+no-weekends', 'online+no-weekends' ], 'P-99W1 reads the selected peak');
my @lines = UUT::_p_peak_selection_lines($sel);
like($lines[0], qr/Peak used for sizing\s+: 6\.8164 cores, hours of online\+no-weekends/, 'the rationale names the peak used and its hours');
like($lines[1], qr/All-hours peak\s+: 6\.5228 cores/, 'and the all-hours peak beside it');
like($lines[2], qr/Eligibility\s+: 40 days, 100% of its minutes sampled; at or above the all-hours peak for 5 minutes on 2 operating days, and a reading at or above its peak on 2 \(2 needed for each\)/,
     'and the evidence');
my %record = UUT::_p_peak_selection_record($sel);
is_deeply([ @{ $record{peakSelection}{selected} }{qw(view value)}, $record{peakSelection}{allHours} ], [ 'Peak_P-99W1@online+no-weekends', 6.8164, 6.5228 ],
          'the saved plan records the view, its value and the all-hours peak');

# What recurred of the view's height: two mornings hold 6.68, one of them with a single reading of 9.0 (review of
# 9 December: an exceptional morning can set the view's peak while only the level above all hours recurs).
%UUT::PEAK_RECURRENCE = (vm1 => { 'online|1' => evidence(follow(UUT::_calendar_shift_tails('online+no-weekends'),
                                                                 [ $monday * 1440 + 600, 6, 6.68, 9.0 ], [ ($monday + 1) * 1440 + 600, 6, 6.70 ])) });
$sel = UUT::_p_peak_selection(map_of('vm1', 'Peak_P-99W1@online+no-weekends' => 9.0));
ok(!defined $sel->{selected}, 'the level above all hours recurred, but the peak itself was reached on one day: all hours stays (p-peak-2)');
is($sel->{candidates}[0]{recurringLevel}, 6.68, 'the level held for 5 minutes on two operating days is reported');
is($sel->{candidates}[0]{daysAtPeak}, 1, 'and the operating days the view\'s peak was reached');
like($sel->{candidates}[0]{reason}, qr/^peak reached: a reading at or above 9\.0000 on 1 operating day \(2 needed\)$/, 'the reason says so');
like((UUT::_p_peak_selection_lines($sel))[1], qr/Not eligible\s+: 9\.0000 cores, hours of online\+no-weekends: peak reached/, 'and the rationale');
%record = UUT::_p_peak_selection_record($sel);
is_deeply([ @{ $record{peakSelection}{candidates}[0] }{qw(recurringLevel daysAtPeak)} ], [ 6.68, 1 ], 'and the saved plan records them');
# One valid minute at the peak on the second morning as well: the height P protects was delivered twice.
%UUT::PEAK_RECURRENCE = (vm1 => { 'online|1' => evidence($two_days->(6.68, 9.0)) });
$sel = UUT::_p_peak_selection(map_of('vm1', 'Peak_P-99W1@online+no-weekends' => 9.0));
is($sel->{selected}{view}, 'Peak_P-99W1@online+no-weekends', 'a reading at the peak on a second operating day makes the view eligible');
is($sel->{selected}{daysAtPeak}, 2, 'on two operating days');
like((UUT::_p_peak_selection_lines($sel))[3], qr/Recurrence\s+: 6\.6800 cores held for 5 minutes on 2 or more operating days; a reading at or above 9\.0000 on 2 operating days$/m,
     'the rationale states both figures');
# A seasonal event run: the views' recurrence is not assessed; P stays on all hours and says why.
{
    local $UUT::apply_seasonality_event = 'black-friday';
    $sel = UUT::_p_peak_selection(map_of('vm1', 'Peak_P-99W1@online+no-weekends' => 9.0));
    ok(!defined $sel->{selected}, 'an event run keeps P on the all-hours peak');
    like((UUT::_p_peak_selection_lines($sel))[0], qr/Peak used for sizing\s+: 6\.5228 cores, all hours \(seasonal event run/, 'and states the basis');
    %record = UUT::_p_peak_selection_record($sel);
    ok($record{peakSelection}{seasonalEventRun}, 'the saved plan marks the event run');
}

# All hours wins: every view lower.
$sel = UUT::_p_peak_selection(map_of('vm1', 'Peak_P-99W1@online+no-weekends' => 6.40, 'Peak_P-99W1@batch' => 5.5660));
ok(!defined $sel->{selected}, 'all hours wins when no view is higher');
is_deeply([ UUT::_p_peak_selection_lines($sel) ], [], 'and the rationale adds nothing');
%record = UUT::_p_peak_selection_record($sel);
is($record{peakSelection}{selected}{view}, 'Peak_P-99W1', 'the saved plan records the all-hours peak as used');

# A tie at stored precision: all hours stays.
$sel = UUT::_p_peak_selection(map_of('vm1', 'Peak_P-99W1@online+no-weekends' => 6.52281, 'Peak_P-99W1@batch' => 5.5660));
ok(!defined $sel->{selected}, 'a view equal at four decimals does not displace all hours');

# Higher but not eligible: one day only (a single exceptional day).
%UUT::PEAK_RECURRENCE = (vm1 => { 'online|1' => evidence(follow(UUT::_calendar_shift_tails('online+no-weekends'), [ $monday * 1440 + 600, 6, 9.0 ])) });
$sel = UUT::_p_peak_selection(map_of('vm1', 'Peak_P-99W1@online+no-weekends' => 7.40));
ok(!defined $sel->{selected}, 'a higher view held above the all-hours peak on one day only is not used');
like($sel->{candidates}[0]{reason}, qr/^recurrence: at or above the all-hours peak for 5 minutes on 1 operating day \(2 needed\)/, 'the reason says why');
@lines = UUT::_p_peak_selection_lines($sel);
like($lines[0], qr/Peak used for sizing\s+: 6\.5228 cores, all hours/, 'the rationale states the all-hours peak as used');
like($lines[1], qr/Not eligible\s+: 7\.4000 cores, hours of online\+no-weekends: recurrence/, 'and the view set aside with its test');
# Held above the all-hours peak, but on levels just below it on the second day: one day.
%UUT::PEAK_RECURRENCE = (vm1 => { 'online|1' => evidence(follow(UUT::_calendar_shift_tails('online+no-weekends'),
                                                                 [ $monday * 1440 + 600, 6, 7.0 ], [ ($monday + 1) * 1440 + 600, 6, 6.52 ])) });
ok(!defined UUT::_p_peak_selection(map_of('vm1', 'Peak_P-99W1@online+no-weekends' => 7.40))->{selected}, 'the level must reach the all-hours peak');
# Higher but sparsely covered.
%UUT::PEAK_RECURRENCE = (vm1 => { 'online|1' => evidence($two_days->(7.0), sampled => 500) });
$sel = UUT::_p_peak_selection(map_of('vm1', 'Peak_P-99W1@online+no-weekends' => 7.40));
ok(!defined $sel->{selected}, 'a view whose hours are sampled at 50% is not used');
like($sel->{candidates}[0]{reason}, qr/^coverage: 40 days, 50% of its minutes sampled \(28 days and 90% needed\)/, 'the coverage reason');
%UUT::PEAK_RECURRENCE = (vm1 => { 'online|1' => evidence($two_days->(7.0), days => 20) });
ok(!defined UUT::_p_peak_selection(map_of('vm1', 'Peak_P-99W1@online+no-weekends' => 7.40))->{selected}, 'and one over 20 days only');
# No evidence (readings not at one-minute intervals): never used.
%UUT::PEAK_RECURRENCE = ();
%UUT::EPISODE_WIDTH = ('' => { status => 'cadence', cadence => 300 });
$sel = UUT::_p_peak_selection(map_of('vm1', 'Peak_P-99W1@online+no-weekends' => 7.40));
ok(!defined $sel->{selected}, 'without the one-minute evidence no view is used');
like($sel->{candidates}[0]{reason}, qr/one-minute intervals/, 'and the reason says so');
%UUT::EPISODE_WIDTH = ();

# A cross-midnight custom calendar wins: vmR's batch hours are its night shift (22:00-02:00, weekdays). Two nights, each
# held above the all-hours peak from 23:58 to 00:03, count as two operating days; a single night counts once.
my $shift = UUT::_calendar_shift_tails('cal-night');
%UUT::PEAK_RECURRENCE = (vmR => { 'batch|0' => evidence(follow($shift, [ $monday * 1440 + 1438, 6, 7.1, 7.2 ], [ ($monday + 1) * 1440 + 1438, 6, 7.1, 7.2 ])),
                                  'online|1' => evidence($two_days->(6.9)) });
$sel = UUT::_p_peak_selection(map_of('vmR', 'Peak_P-99W1@online+no-weekends' => 6.90, 'Peak_P-99W1@batch' => 7.20));
is($sel->{selected}{view}, 'Peak_P-99W1@batch', 'the highest eligible view wins: the rebound night shift');
is($sel->{selected}{calendar}, 'cal-night', 'on the LPAR\'s own calendar');
is($sel->{candidates}[1]{daysAtOrAbove}, 2, 'two nights are two operating days');
%UUT::PEAK_RECURRENCE = (vmR => { 'batch|0' => evidence(follow($shift, [ $monday * 1440 + 1438, 6, 7.1 ])), 'online|1' => evidence($two_days->(6.9)) });
$sel = UUT::_p_peak_selection(map_of('vmR', 'Peak_P-99W1@online+no-weekends' => 6.90, 'Peak_P-99W1@batch' => 7.20));
is($sel->{selected}{view}, 'Peak_P-99W1@online+no-weekends', 'one night across midnight is one operating day: the batch view is not eligible and online wins');

# The standard batch hours every day: a winner, and its standard-hours twin counts once.
@UUT::VIEWS = ('batch', 'cal-nfit-batch');
%UUT::PEAK_RECURRENCE = (vm1 => { 'batch|0' => evidence(follow($batch, [ $monday * 1440 + 1200, 6, 7.0 ], [ ($monday + 2) * 1440 + 1200, 6, 7.0 ])) });
$sel = UUT::_p_peak_selection(map_of('vm1', 'Peak_P-99W1@batch' => 6.95, 'Peak_P-99W1@cal-nfit-batch' => 6.95));
is($sel->{selected}{view}, 'Peak_P-99W1@batch', 'an eligible batch view wins');
is(scalar(@{ $sel->{candidates} }), 1, 'the same hours under two names count once');
is_deeply([ UUT::_p_peak_candidate_populations() ], [ 'batch', 'cal-nfit-batch' ], 'candidates: batch, then its twin');
@UUT::VIEWS = ('cal-day7', 'online+no-weekends', 'batch', 'cal-nfit-online-no-weekends');
is_deeply([ UUT::_p_peak_candidate_populations() ], [ 'online+no-weekends', 'batch', 'cal-nfit-online-no-weekends' ],
          'a profile\'s configured calendar is not a candidate; online first, then batch, then the twins');

# Other profiles are unchanged.
is_deeply([ UUT::_profile_peak_view(map_of('vm1', 'Peak_P-99W1@online+no-weekends' => 6.8164), { name => 'G1-99W5', flags => '-p 99 -w 5' }) ],
          [ 6.5228, 'Peak_P-99W1', 'none' ], 'an all-hours profile other than P still reads the all-hours peak');

done_testing();
