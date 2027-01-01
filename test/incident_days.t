#!/usr/bin/env perl
# ==============================================================================
# TEST FILE: test/incident_days.t
# PURPOSE:   One incident over midnight is no recurrence (1 January 2027),
#            extracted from nfit-profile.
#              1. independent days: a load over midnight is one, one inside a day
#                 is one, two loads on two days are two wherever they lie, a load
#                 of 24 hours or more is each day it touches; a break (a lull, or
#                 missing readings) leaves both days and is told; coarse samples;
#                 nights of batch work; never more than the dates counted;
#              2. the pool trial and the contested level ask for independent days,
#                 and the days reported stay the dates;
#              3. recurring served work: the note of one load on its two best days,
#                 with the level of the next day where it asks for another width;
#              4. the daily share above the entitlement with a load on one date;
#              5. what the planner reads, in local time with its zone.
# USAGE:     perl test/incident_days.t   (or through dev/run-tests)
# ==============================================================================
use strict;
use warnings;
use Test::More;

my $SRC = $ENV{NFIT_PROFILE} // '../nfit-profile';
open my $fh, '<', $SRC or die "cannot read $SRC: $!\n";
my $src = do { local $/; <$fh> };
close $fh;
my $code = '';
foreach my $name (qw(_incident_add _incident_close _incident_days _incident_time_text _incident_text _plain_day _contested_level _contested_incident _contested_incident_level
                     _contested_floor_for _pool_use_resolve _pool_incident_text _evidence_count_text _episode_add _episode_new _episode_keep_day _episode_incident
                     _physc_daily_diagnostics _calculate_percentile_from_sorted _daily_diagnostics_by_load _caution_by_date_alone _caution_by_date_text _incident_width_text _incident_reduction_text))
{
    $src =~ /^(sub \Q$name\E\s*\{.*?^\})/ms or die "could not extract $name\n";
    $code .= "$1\n";
}
my ($episode) = $src =~ /^(our %EPISODE_RULE = .*?\);)\n/ms or die "no episode rule\n";
eval "package UUT; use Time::Piece; use List::Util qw(min max sum0); use Scalar::Util qw(looks_like_number); $episode
our (\$PROFILE_HOURS_CLOCK_NAME, \$FLOAT_EPSILON, \$POOL_TRIAL_MIN_MINUTES, \$POOL_TRIAL_MIN_DAYS, \$CONTESTED_LEVEL_MIN_MINUTES, \$CONTESTED_LEVEL_MIN_DAYS, \$CONTESTED_LEVEL_RULE, \$DEFAULT_PERCENTILE,
     \$POOL_MAXIMUM_STEP, \$VCPU_REDUCTION_CAUTION_PEAK_PAE, \$VCPU_REDUCTION_CAUTION_PEAK_AAE, %ABOVE_ENTITLEMENT) = ('Africa/Johannesburg', 1e-9, 15, 2, 15, 2, 'r', 95, 0.5, 0.30, 0.10);
sub _profile_local_epoch { return \$_[0] + 7200; }
sub _protection_share_of { return (0.5, 3); }
sub _evidence_cadence_of { return 1; }
sub _pool_iso { return gmtime(\$_[0])->datetime; }
$code 1;" or die "harness eval failed: $@\n";

my $DAY = 20721;                                       # 25 September 2026
my $at = sub { my ($d, $h, $m) = @_; return ($DAY + $d) * 86400 + $h * 3600 + $m * 60; };
# Loads as [from, minutes], readings every $step minutes, without those in @$gap ([from, minutes]).
sub incident
{
    my ($loads, $step, $gap) = @_;
    $step //= 1;
    my $acc = {};
    foreach my $load (@$loads)
    {
        for (my $i = 0; $i < $load->[1]; $i += $step)
        {
            my $t = $load->[0] + 60 * $i;
            next if ($gap && $t >= $gap->[0] && $t < $gap->[0] + 60 * $gap->[1]);
            UUT::_incident_add($acc, $t, int($t / 86400), 60 * $step);
        }
    }
    return $acc;
}
sub days_of { my ($dates, $independent, $note) = UUT::_incident_days(incident(@_)); return [ $dates, $independent, $note ? $note->{kind} : undef ]; }

# --- 1. Independent days ---
is_deeply(days_of([ [ $at->(0, 12, 0), 64 ] ]), [ 1, 1, undef ], 'an hour inside a day');
is_deeply(days_of([ [ $at->(0, 23, 28), 64 ] ]), [ 2, 1, 'uninterrupted' ], 'the same over midnight: two dates, one day');
is_deeply(days_of([ [ $at->(0, 12, 0), 32 ], [ $at->(7, 12, 0), 32 ] ]), [ 2, 2, undef ], 'two loads a week apart');
is_deeply(days_of([ [ $at->(0, 8, 0), 32 ], [ $at->(0, 14, 0), 32 ] ]), [ 1, 1, undef ], 'two on one day');
is_deeply(days_of([ [ $at->(0, 23, 0), 32 ], [ $at->(1, 0, 40), 32 ] ]), [ 2, 2, undef ], 'two either side of midnight, 68 minutes apart: two, and nothing to say');
is_deeply(days_of([ [ $at->(0, 23, 23), 32 ], [ $at->(1, 0, 5), 32 ] ]), [ 2, 2, 'interrupted' ], 'a lull of 10 minutes: both days count, and it is told');
is_deeply(days_of([ [ $at->(0, 23, 28), 64 ] ], 1, [ $at->(0, 23, 55), 10 ]), [ 2, 2, 'interrupted' ], 'missing readings: not shown to be one');
is_deeply(days_of([ [ $at->(0, 10, 0), 26 * 60 ] ]), [ 2, 2, undef ], '26 hours: both days');
is_deeply(days_of([ [ $at->(0, 6, 0), 72 * 60 ] ]), [ 4, 4, undef ], '72 hours: every day it touches');
is_deeply(days_of([ [ $at->(0, 10, 0), 20 * 60 ] ]), [ 2, 1, 'uninterrupted' ], '20 hours over midnight: as 20 hours inside a day');
is_deeply(days_of([ [ $at->(0, 23, 28), 64 ], [ $at->(5, 12, 0), 20 ] ]), [ 3, 2, undef ], 'a load over midnight and another: two');
is_deeply(days_of([ [ $at->(0, 9, 0), 20 ], [ $at->(0, 23, 28), 64 ] ]), [ 2, 2, undef ], 'another on its first day: the two are two');
is_deeply(days_of([ [ $at->(0, 23, 28), 64 ], [ $at->(1, 9, 0), 20 ] ]), [ 2, 2, undef ], 'another on its second day');
is_deeply(days_of([ map { [ $at->($_, 20, 0), 8 * 60 ] } 0 .. 4 ]), [ 6, 5, undef ], 'five nights of batch work are five');
is_deeply(days_of([ [ $at->(0, 23, 30), 60 ] ], 5), [ 2, 1, 'uninterrupted' ], 'readings every 5 minutes');
is_deeply(days_of([ [ $at->(0, 23, 30), 60 ] ], 5, [ $at->(0, 23, 55), 5 ]), [ 2, 2, 'interrupted' ], '... with one missing');
is_deeply([ UUT::_incident_days({}) ], [ 0, 0, undef, [] ], 'no readings');
is_deeply((UUT::_incident_days(incident([ [ $at->(0, 23, 28), 64 ] ])))[3], [ $DAY + 1 ], 'the date that does not stand');
srand(5);
my $more = 0;
foreach (1 .. 300)
{
    my $t = $at->(0, 0, 0);
    my @loads = map { $t += 60 * int(rand(3000)); my $n = 1 + int(rand(2500)); my $l = [ $t, $n ]; $t += 60 * ($n + 2); $l } 1 .. 1 + int(rand(5));
    my ($dates, $independent) = UUT::_incident_days(incident(\@loads, 1));
    $more++ if ($independent > $dates || $independent < 1);
}
is($more, 0, '300 random histories: at least one day, never more than the dates');

# --- 2. Pool trial and contested level ---
sub pool
{
    my ($loads, %u) = @_;
    my ($dates, $independent, $note) = UUT::_incident_days(incident($loads));
    my $n = 0; $n += $_->[1] foreach (@$loads);
    return UUT::_pool_use_resolve({ Maximum => 8, Full => $n, FullDays => $dates, FullIndependent => $independent, FullIncident => $note, Cadence => 1,
                                    Members => { app1 => { '*' => [ $n, $dates, $independent, $note ] } }, %u }, {});
}
my $over = pool([ [ $at->(0, 23, 28), 64 ] ]);
is_deeply([ @{$over}{qw(Verdict FullDays)} ], [ 'fullRarely', 2 ], 'one load over midnight is no trial; its dates are reported');
like(UUT::_pool_incident_text($over), qr/^ The 2 dates are one uninterrupted load, 01:28 to 02:32 on 26 Sep 2026 \(Africa\/Johannesburg\), and not a recurrence\.\z/, 'and says why');
is(pool([ [ $at->(0, 12, 0), 64 ] ])->{Verdict}, 'fullRarely', 'as inside a day');
is(UUT::_pool_incident_text(pool([ [ $at->(0, 12, 0), 64 ] ])), '', '... where there is nothing to say');
my $two = pool([ [ $at->(0, 12, 0), 32 ], [ $at->(7, 12, 0), 32 ] ]);
is_deeply([ $two->{Verdict}, UUT::_pool_incident_text($two) ], [ 'trial', '' ], 'two loads: a trial, and no warning');
my $lull = pool([ [ $at->(0, 23, 23), 32 ], [ $at->(1, 0, 5), 32 ] ]);
is($lull->{Verdict}, 'trial', 'with a lull: the trial stays');
like(UUT::_pool_incident_text($lull), qr/may be one incident: two parts of 01:23 to 02:37 on 26 Sep 2026 \(Africa\/Johannesburg\), met in 64 of its 74 minutes\. Confirm/, '... with what to confirm');
is(UUT::_pool_use_resolve({ Maximum => 8, Full => 64, FullDays => 2, Members => { app1 => { '*' => [ 64, 2 ] } } }, {})->{Verdict}, 'trial', 'a record without its times counts its days');

sub tracker
{
    my ($loads, %p) = @_;
    my $acc = incident($loads);
    my @all = map { my $l = $_; map { [ 3, 4, int(($l->[0] + 60 * $_) / 86400) ] } 0 .. $l->[1] - 1 } @$loads;
    return { pool => 5, protection => { all => \@all, days => { map { ($_->[2] => 1) } @all }, incident => $acc, %p } };
}
my $night = tracker([ [ $at->(0, 23, 28), 64 ] ]);
is_deeply([ UUT::_contested_level($night->{protection}, 0.5, 95) ], [ 3.5, 64, 2, 0 ], 'contested level: one load over midnight is not enough, its dates are stated');
is(UUT::_contested_floor_for($night, 'G3-95W15', '-p 95'), undef, '... and gives no level');
is(UUT::_contested_incident_level($night, 'G3-95W15', '-p 95')->{level}, 3.5, 'the width it was served on is kept for review');
is(UUT::_contested_incident_level(tracker([ [ $at->(0, 12, 0), 64 ] ]), 'G3-95W15', '-p 95'), undef, 'not for a load inside a day, as before');
is(UUT::_contested_floor_for(tracker([ [ $at->(0, 6, 0), 72 * 60 ] ]), 'G3-95W15', '-p 95')->{level}, 3.5, '72 hours keep their level');
is(UUT::_contested_floor_for({ pool => 5, protection => { all => $night->{protection}{all}, days => { 1 => 1, 2 => 1 } } }, 'G3-95W15', '-p 95')->{level}, 3.5, 'stored days count as they are');
my $past = { pool => 5, eventEvidence => { windowsWithEvidence => 1 }, protection => { all => $night->{protection}{all}, days => { $DAY => 1, $DAY + 1 => 1 } } };
my $stored = UUT::_contested_floor_for($past, 'G3-95W15', '-p 95');
is_deeply([ $stored->{level}, UUT::_incident_text($stored->{incident}) ], [ 3.5, '25 Sep 2026 and 26 Sep 2026 (UTC dates), whose times history does not hold' ],
          'two successive dates of past event windows: the level stays, and what is not known is said');
$past->{protection}{days} = { $DAY => 1, $DAY + 30 => 1 };
ok(!exists UUT::_contested_floor_for($past, 'G3-95W15', '-p 95')->{incident}, 'not for dates a month apart');

# --- 3. Recurring served work ---
my $bits = '';
vec($bits, $_, 1) = 1 foreach (0 .. 7 * 1440 - 1);
my $whole = sub { my $v = int($_[0]); return ($_[0] - $v > 1e-6) ? $v + 1 : $v; };
sub served
{
    my ($loads, $above) = @_;                          # loads as [ minute from the first midnight, minutes, cores ]; 1.5 cores else, undef: no reading
    my $acc = UUT::_episode_new(15);
    my $t = { acc => { all => { 15 => $acc } } };
    my @value = (1.5) x (9 * 1440);
    foreach my $l (@$loads) { $value[$_] = $l->[2] foreach ($l->[0] .. $l->[0] + $l->[1] - 1); }
    foreach my $i (0 .. $#value)
    {
        my $day = $DAY + int($i / 1440);
        if (!defined $t->{held} || $t->{held} != $day) { UUT::_episode_keep_day($t); @{$t}{qw(held buffer)} = ($day, [ (-1) x 1440 ]); }
        next unless (defined $value[$i]);
        $t->{buffer}[ $i % 1440 ] = $value[$i];
        UUT::_episode_add($acc, $DAY * 1440 + $i, $day, $value[$i]);
    }
    UUT::_episode_keep_day($t);
    cmp_ok(scalar(keys %{ $t->{kept} }), '<=', 2, 'the readings of two days are kept');
    return UUT::_episode_incident($acc, $t->{kept}, $bits, $above // 3, $whole);
}
my $kept = served([ [ 1440 + 23 * 60 + 28, 64, 4 ] ]);
is_deeply([ @{$kept}{qw(kind otherLevel)} ], [ 'uninterrupted', 1.5 ], 'served work of one load over midnight: told, with the level of the other days');
is(served([ [ 1440 + 23 * 60 + 28, 64, 4 ], [ 6 * 1440 + 600, 20, 3.5 ] ]), undef, 'not where another day asks for the same VPs');
is(served([ [ 1440 + 600, 32, 4 ], [ 5 * 1440 + 600, 32, 4 ] ]), undef, 'nor for two loads');
is(served([ [ 1440 + 23 * 60, 32, 4 ], [ 2 * 1440 + 40, 32, 4 ] ]), undef, 'nor for two either side of midnight, 68 minutes apart');
is(served([ [ 1440 + 23 * 60 + 23, 32, 4 ], [ 2 * 1440 + 5, 32, 4 ] ])->{kind}, 'interrupted', 'a lull of 10 minutes: may be one');
is(served([ [ 1440 + 23 * 60 + 28, 64, 4 ], [ 1440 + 23 * 60 + 55, 10, undef ] ])->{kind}, 'interrupted', 'missing readings: may be one');
is(served([ [ 1440 + 23 * 60 + 28, 64, 4 ], [ 1440 + 23 * 60 + 40, 1, 3.4 ] ])->{kind}, 'uninterrupted', 'a lower reading that still needs the VPs does not end it');
is(served([ [ 1440 + 600, 26 * 60, 4 ] ]), undef, '26 hours stand for themselves');
is(served([ [ 1440 + 600, 20, 4 ], [ 1440 + 23 * 60 + 28, 64, 4 ] ]), undef, 'another episode on one of the days: they are two');
my $dbg = { EpisodeWitnessBinding => 1, EpisodeReference => { TargetVP => 2 } };
like(UUT::_incident_width_text($dbg, { level => 4, incident => $kept }, 4),
     qr/^Confirm before reducing further: the target of 4 VPs \(2 without it\) rests on one uninterrupted load, 23:28 on 26 Sep 2026 to 00:32 on 27 Sep 2026 \(Africa\/Johannesburg\), that used 4\.00 cores, on two dates only/, 'the Action');
is(UUT::_incident_width_text($dbg, { level => 4, incident => $kept }, 2), '', 'not where the target is the same without it');
is(UUT::_incident_width_text({ %$dbg, EpisodeWitnessBinding => 0 }, { level => 4, incident => $kept }, 4), '', 'nor where something else sets it');
is(UUT::_incident_reduction_text(undef), '', 'no incident behind a withheld reduction: nothing');
like(UUT::_incident_reduction_text($kept), qr/ on two dates only because it ran over midnight: confirm whether it returns before reducing\.\z/, 'else what to confirm');

# --- 4. The daily share above the entitlement ---
my %series = map { (sprintf('2026-09-%02d', $_) => 1) } 1 .. 30;
@series{qw(2026-09-25 2026-09-26)} = (4, 4);
my $daily = UUT::_physc_daily_diagnostics(\%series, 2);
my $caution = { state => 'CAUTION', reasons => 'material served-burst evidence (peak PAE 0.07, AAE 0.11)' };
my %figures = (PhysC_Peak_PAE => $daily->{PAE}, PhysC_Peak_AAE => $daily->{AAE});
cmp_ok($daily->{AAE}, '>', 0.10, 'two dates of 4 cores over an entitlement of 2 reach the threshold');
%UUT::ABOVE_ENTITLEMENT = (app1 => { days => { '2026-09-26' => 1 }, over => { ($DAY + 1) => [ $at->(0, 23, 28), $at->(1, 0, 32) ] } });
my $dated = UUT::_caution_by_date_alone('app1', \%series, 2, $caution, \%figures);
cmp_ok($dated->{aaeOnce}, '<', 0.10, 'on one date the same load does not');
is(UUT::_caution_by_date_alone('app2', \%series, 2, $caution, \%figures), undef, 'an LPAR without such a load');
is(UUT::_caution_by_date_alone('app1', \%series, 2, { %$caution, reasons => "$caution->{reasons}; positive growth adjustment 0.20 cores" }, \%figures), undef, 'another reason for caution');
is(UUT::_caution_by_date_alone('app1', { %series, map { (sprintf('2026-09-%02d', $_) => 4) } 1 .. 12 }, 2, $caution, \%figures), undef, 'many days above it');
like(UUT::_caution_by_date_text({ %$dated, step => 3 }, 5, 'UTC'), qr/^This cycle stops at 5 VPs, not 3: the CPU consumption above the entitlement is 1\d%, and would be \d% if one uninterrupted load, .* The smaller step is kept\.\z/, 'the Action');
is(UUT::_caution_by_date_text({ %$dated, step => 5 }, 5, 'UTC'), '', 'not where the step is the same');

done_testing();
