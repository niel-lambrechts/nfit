#!/usr/bin/env perl
# ==============================================================================
# TEST FILE: test/episode_width.t
# PURPOSE:   Recurring served work as a VP width witness (%EPISODE_RULE): the
#            level held for 15 consecutive one-minute readings on at least two
#            days, in a profile's hours and the LPAR's current configuration
#            state. The live subroutines are extracted from nfit-profile.
# USAGE:     perl test/episode_width.t   (or through dev/run-tests)
# ==============================================================================
use strict;
use warnings;
no warnings qw(once);
use Test::More;
use File::Temp qw(tempdir);
use File::Spec;

my $SRC = $ENV{NFIT_PROFILE} // '../nfit-profile';
open my $fh, '<', $SRC or die "cannot open $SRC: $!";
my $src = do { local $/; <$fh> };
close $fh;

my $code = '';
for my $name (qw(_incident_add _incident_close _incident_days _incident_time_text _incident_text _plain_day _episode_keep_day _episode_incident _profile_options _episode_class _episode_class_of_population _calendar_shift_tails _calendar_operating_day _episode_new _episode_add _episode_expected _episode_result _episode_above
                 _episode_minutes_for _episode_tier_of_profile _episode_needs _episode_evidence_before_sizing _episode_for _cpu_credible_limit
                 _capped_work_tracker _capped_work_add _capped_work_result _capped_readings_above _capped_evidence_gap _capped_reduction _capped_work_record _capped_exposure_count _count_text
                 _capped_level_text _capped_action_sentences _capped_action _ceil_to_granule _entitlement_granule _capped_work_for _capped_work_bound _capped_work_target _structural_shown_value
                 _binding_cap_tracker _binding_cap_limits _binding_cap_add _binding_cap_result _binding_cap_for _binding_cap_record _binding_cap_text
                 _capped_floor _capped_limit_mark _readings_text
                 _exposure_population_label
                 _profile_local_epoch _profile_utc_offset_at _episode_population _calendar_of_vm _profile_calendar_binding _profile_calendar _calendars_standard _calendar_build))
{
    $src =~ /^(sub \Q$name\E\s*\{.*?^\})/ms or die "could not extract $name from $SRC\n";
    $code .= "$1\n\n";
}
my ($rule)  = $src =~ /^(our %EPISODE_RULE = \(.*?\);)/ms or die "EPISODE_RULE not found\n";
my ($width) = $src =~ /^(our %WIDTH_EVIDENCE_RULE = \(.*?\);)/ms or die "WIDTH_EVIDENCE_RULE not found\n";
my ($capped_rule) = $src =~ /^(our %CAPPED_WORK_RULE = \(.*?\);)/ms or die "CAPPED_WORK_RULE not found\n";
my ($binding_rule) = $src =~ /^(our %BINDING_CAP_RULE = \(.*?\);)/ms or die "BINDING_CAP_RULE not found\n";
my ($cpu_rule) = $src =~ /^(my %CPU_LIMIT_RULE = \(.*?\);)/ms or die "CPU_LIMIT_RULE not found\n";

my $harness = qq{
package UUT;
use List::Util qw(min max sum0 uniq);
use Scalar::Util qw(looks_like_number);
use JSON::PP;
use JSON ();
$rule
$width
$capped_rule
$binding_rule
$cpu_rule
our (\%CAPPED_WORK, \@profiles, \$round_arg, \$roundup_arg);
our (\$DEFAULT_ROUND_INCREMENT, \$STRUCTURAL_ENT_TOLERANCE, \$FLOAT_EPSILON) = (0.05, 0.005, 1e-9);
our (\%ABOVE_ENTITLEMENT, \%EPISODE_WIDTH, \%PEAK_RECURRENCE, \$SYSTEM_CPU_CADENCE, \$DATA_CACHE_FILE, \$STATES);
our \%P_PEAK_RULE = (version => 'p-peak-1', tier => 1, precision => 4);
our (\$PROFILE_LOCAL_TZ, \%PROFILE_OFFSET_BY_HOUR);    # no site time zone: the staged clock (QA-1)
our (\$PROFILE_HOURS_CLOCK_NAME, \$CURRENT_MGSYS, \$vms_config, \%PROFILE_CALENDAR, \%PROFILE_CALENDAR_NAMED, \%PROFILE_CALENDAR_BINDING_OF);    # standard calendars, no rebinding (v10 step 1b)
\$DATA_CACHE_FILE = '.nfit.cache.data';
sub _exposure_load_states { return \$STATES; }
} . $code . "\n1;\n";
$harness =~ s/\bmy (%EPISODE_WIDTH|%PEAK_RECURRENCE)/$1/g;
eval $harness or die "harness eval failed: $@\n";

is(UUT::_episode_class('-p 95 -w 15 -online --filter-above-perc 20 -no-weekends --decay medium'), 'online|1', 'online weekdays');
is(UUT::_episode_class('-p 95 -w 15 -batch --decay medium'), 'batch|0', 'batch');
is(UUT::_episode_class('-p 95 -w 15 --filter-above-perc 20'), 'none|0', 'all hours');
is(UUT::_episode_class('-p 95 -w 15 --calendar cal-day7 --decay medium'), 'cal-day7|0', 'a configured calendar (v10 step 1b)');
is_deeply([ map { UUT::_episode_population($_) } 'online|1', 'batch|0', 'none|0', 'cal-day7|0' ],
          [ 'online+no-weekends', 'batch', 'none', 'cal-day7' ], 'the calendar key of a class');
# Admission is the calendar's (weekday 0 = Sunday): Monday is 1, Saturday 6.
my $admits = sub { my ($class, $minute, $weekday) = @_; vec(UUT::_profile_calendar(UUT::_episode_population($class))->{bits}, $weekday * 1440 + $minute, 1) };
is_deeply([ map { $admits->('online|1', $_, 1) } 479, 480, 1019, 1020 ], [ 0, 1, 1, 0 ], 'online is 08:00 up to 17:00');
is($admits->('online|1', 600, 6), 0, 'a weekend day is left out where the profile excludes weekends');
is_deeply([ map { $admits->('batch|0', $_, 6) } 0, 359, 360, 1079, 1080 ], [ 1, 1, 0, 0, 1 ], 'batch is from 18:00 and before 06:00');

# Readings of one LPAR: (day, first minute of the day, how many, level).
sub accumulate
{
    my (@episodes) = @_;
    my $acc = UUT::_episode_new();
    foreach my $e (@episodes)
    {
        my ($day, $from, $count, $level, $skip) = @$e;
        for my $i (0 .. $count - 1)
        {
            next if (defined $skip && $i == $skip);
            my $minute = $day * 1440 + $from + $i;
            UUT::_episode_add($acc, $minute, int($minute / 1440), $level);      # the day of the minute, as the pass gives it
        }
    }
    return $acc;
}

{
    # 9.6 cores for 20 minutes on two days, 12.0 for 20 minutes on one day only.
    my $acc = accumulate([ 10, 600, 20, 9.6 ], [ 20, 600, 20, 9.6 ], [ 30, 600, 20, 12.0 ]);
    my $r = UUT::_episode_result($acc, 60, 40);
    is($r->{status}, 'assessed', 'assessed');
    is_deeply([ $r->{level}, $r->{vps}, $r->{qualifyingDays} ], [ 9.6, 10, 3 ], 'the level reached on two days sets the width: one day at 12.0 does not');
    is_deeply([ UUT::_episode_above($r, 10) ], [ 20, 1 ], 'what is left above 10 VPs: the one-day episode');
    is_deeply([ UUT::_episode_above($r, 9) ], [ 60, 3 ], 'minutes and days above 9 VPs');
}
{
    my $acc = accumulate([ 10, 600, 20, 9.6 ], [ 20, 600, 14, 9.6 ]);
    my $r = UUT::_episode_result($acc, 34, 40);
    ok(!defined $r->{vps} && $r->{qualifyingDays} == 1, 'fourteen minutes on the second day do not qualify');
    is($r->{status}, 'assessed', 'an assessed window with no qualifying episode is not a lack of evidence');
}
{
    my $acc = accumulate([ 10, 600, 20, 9.6, 7 ], [ 20, 600, 20, 9.6 ], [ 21, 600, 20, 8.2 ]);
    my $r = UUT::_episode_result($acc, 59, 40);
    is_deeply([ $r->{level}, $r->{vps} ], [ 8.2, 9 ], 'a missing minute breaks the episode of that day; full precision is rounded up to whole VPs');
}
{
    # A level that varies inside the episode: the level held is the lowest reading of the fifteen minutes.
    my $acc = UUT::_episode_new();
    for my $day (10, 11)
    {
        UUT::_episode_add($acc, $day * 1440 + 600 + $_, $day, ($_ == 5 ? 6.1 : 9.0)) for 0 .. 14;
    }
    is(UUT::_episode_result($acc, 30, 40)->{level}, 6.1, 'the level held is the lowest reading of the episode');
}
{
    my $acc = accumulate([ 10, 1430, 20, 9.6 ], [ 20, 600, 20, 9.6 ]);
    is(UUT::_episode_result($acc, 40, 40)->{qualifyingDays}, 1, 'an episode belongs to one day: ten minutes before midnight do not qualify');
    my $low = accumulate([ 10, 600, 60, 0.8 ], [ 20, 600, 60, 0.9 ]);
    my $r = UUT::_episode_result($low, 120, 40);
    ok($r->{status} eq 'assessed' && !defined $r->{vps}, 'readings at or below one core are not followed');
    is(UUT::_episode_result(accumulate([ 10, 600, 20, 9.6 ], [ 11, 600, 20, 9.6 ]), 40, 12)->{status}, 'insufficientCoverage', 'twelve days in the state are too few');
    is(UUT::_episode_result(accumulate([ 10, 600, 20, 9.6 ], [ 11, 600, 20, 9.6 ]), 400, 40)->{status}, 'insufficientCoverage', 'a tenth of the minutes sampled is too little');
    is(UUT::_episode_result(UUT::_episode_new(), 100, 40)->{status}, 'noSamples', 'no samples');
}
{
    # Minute 0 is Thursday 1 January 1970.
    is(UUT::_episode_expected('none', 0, 2 * 1440 - 1), 2880, 'two whole days');
    is(UUT::_episode_expected('online+no-weekends', 0, 7 * 1440 - 1), 5 * 540, 'a week of online weekday hours');
    is(UUT::_episode_expected('online', 500, 599), 100, 'a part of a day is counted by the minute');
    is(UUT::_episode_expected('batch', 0, 1439), 720, 'batch hours of a day');
    is(UUT::_episode_expected('batch+no-weekends', 2 * 1440, 3 * 1440 - 1), 0, 'none on a Saturday where weekends are excluded');
}

# The pass, on a staged file: two LPARs, 40 days of one-minute readings; lpar-a has the episodes, in online hours.
{
    package Stamp;
    sub new { my ($class, $epoch) = @_; return bless { e => $epoch }, $class; }
    sub epoch { return $_[0]{e}; }
}
{
    my $dir = tempdir(CLEANUP => 1);
    my $day0 = 20003;                                  # a Monday: (20003 + 4) % 7 == 1
    open my $out, '>', File::Spec->catfile($dir, '.nfit.cache.data') or die $!;
    print {$out} "Timestamp,VMName,PhysC,RunQ\n";
    my %episode = (2 => 9.6, 9 => 9.6, 16 => 12.0);
    for my $d (0 .. 39)
    {
        my @t = gmtime(($day0 + $d) * 86400);
        my $date = sprintf('%04d-%02d-%02d', $t[5] + 1900, $t[4] + 1, $t[3]);
        for my $m (0 .. 1439)
        {
            my $a = (exists $episode{$d} && $m >= 600 && $m < 620) ? $episode{$d} : 0.4;
            printf {$out} "%s %02d:%02d:05,lpar-a,%.2f,1\n", $date, int($m / 60), $m % 60, 0.3 if ($m == 600);      # an earlier reading of the same minute
            printf {$out} "%s %02d:%02d:35,lpar-a,%.2f,1\n", $date, int($m / 60), $m % 60, $a;
            printf {$out} "%s %02d:%02d:20,lpar-b,%.2f,1\n", $date, int($m / 60), $m % 60, 0.2;
            # lpar-d: eight minutes at 6.5 from 11:00 on two days (online hours); twenty at 3.2 from 20:00 on two days (batch hours).
            my $dv = (($d == 3 || $d == 10) && $m >= 660 && $m < 668) ? 6.5 : (($d == 4 || $d == 11) && $m >= 1200 && $m < 1220) ? 3.2 : 0.3;
            printf {$out} "%s %02d:%02d:40,lpar-d,%.2f,1\n", $date, int($m / 60), $m % 60, $dv;
            # lpar-e: 9.6 from 10:00 for twenty minutes on two days, but for one reading of 0.5 at 10:10.
            my $ev = (($d == 2 || $d == 9) && $m >= 600 && $m < 620) ? ($m == 610 ? 0.5 : 9.6) : 0.4;
            printf {$out} "%s %02d:%02d:45,lpar-e,%.2f,1\n", $date, int($m / 60), $m % 60, $ev;
            # lpar-f (D-059): the same twenty minutes, but for one impossible reading at 10:10 (469 million cores on 20 VPs).
            my $fv = (($d == 2 || $d == 9) && $m >= 600 && $m < 620) ? ($m == 610 ? 469240320 : 9.6) : 0.4;
            printf {$out} "%s %02d:%02d:50,lpar-f,%.2f,1\n", $date, int($m / 60), $m % 60, $fv;
        }
    }
    close $out;
    $UUT::STATES = { map { $_ => [ { start_epoch => $day0 * 86400, end_epoch => ($day0 + 40) * 86400 - 1,
                                     metadata => { capped => ($_ eq 'lpar-c' ? 1 : 0), virtual_cpus => 20 } } ] } qw(lpar-a lpar-b lpar-c lpar-d lpar-e lpar-f) };
    $UUT::SYSTEM_CPU_CADENCE = 60;
    my ($from, $to) = (Stamp->new($day0 * 86400), Stamp->new(($day0 + 39) * 86400));
    my $seconds = UUT::_episode_evidence_before_sizing($dir, $from, $to, [qw(lpar-a lpar-b lpar-c lpar-d lpar-e lpar-f)], { 'none|0' => [ 5, 15 ], 'online|1' => [15], 'batch|0' => [15] });
    ok(defined $seconds, 'the pass ran');
    # An impossible CPU reading (D-059) is no reading: it does not become the level, nor zero, and it does not bridge an episode.
    my $f15 = UUT::_episode_for('lpar-f', '-p 95 -w 15', 3);
    ok($f15->{status} eq 'assessed' && !defined $f15->{vps}, 'an impossible reading in the middle: not fifteen consecutive minutes, and never the level');
    is_deeply([ @{ UUT::_episode_for('lpar-f', '-p 99 -w 5', 1) }{qw(level vps)} ], [ 9.6, 10 ], 'the minutes on either side of it are a five-minute episode at their own level');
    is($f15->{sampledMinutes}, 40 * 1440 - 2, 'its two minutes are not sampled: the coverage states them');
    is_deeply([ UUT::_cpu_credible_limit([ { metadata => { virtual_cpus => 2 } }, { metadata => { virtual_cpus => 4 } } ]),
                UUT::_cpu_credible_limit([ { metadata => { virtual_cpus => 1, proc_type => 'Unknown' } } ]), UUT::_cpu_credible_limit([]) ],
              [ 4 * 1.05 + 0.05, undef, undef ], 'the bound: the highest VP count of any state, with a margin; a made-up state or none sets no bound');
    my $a = UUT::_episode_for('lpar-a', '-p 95 -w 15 -online -no-weekends');
    is_deeply([ $a->{status}, $a->{level}, $a->{vps}, $a->{stateDays} ], [ 'assessed', 9.6, 10, 40 ], 'the witness of the online profile: the last reading of each minute');
    cmp_ok($a->{coverage}, '>=', 0.99, 'every online weekday minute was sampled');
    is(UUT::_episode_for('lpar-a', '-p 95 -w 15')->{vps}, 10, 'the same in all hours');
    ok(!defined UUT::_episode_for('lpar-a', '-p 95 -batch')->{vps}, 'no episode in the batch hours');
    is_deeply([ map { UUT::_episode_minutes_for($_) } 1, 2, 3, 4, undef ], [ 5, 10, 15, 30, 15 ], 'P and tier 1: 5 minutes; tier 2: 10; tier 3: 15; tier 4: 30');
    is_deeply([ map { UUT::_episode_tier_of_profile($_) } qw(P-99W1 G1-99W5 O2-98W10 B3-95W15 G4-90W15 Custom) ], [ 1, 1, 2, 3, 4, 3 ], 'the tier of a profile, from its name');
    is_deeply(UUT::_episode_needs([ { name => 'P-99W1', flags => '-p 99.75 -w 1' }, { name => 'G3-95W15', flags => '-p 95 -w 15' },
                                    { name => 'O3-95W15', flags => '-p 95 -online -no-weekends' }, { name => 'O2-98W10', flags => '-p 98 -online -no-weekends' },
                                    { name => 'B4-90W15', flags => '-p 90 -batch' } ]),
              { 'none|0' => [ 5, 15 ], 'online|1' => [ 10, 15 ], 'batch|0' => [30] }, 'only the calendars and lengths in use are followed');
    ok(!defined UUT::_episode_for('lpar-a', '-p 90 -w 15', 4), 'a length the pass was not asked for gives no witness');
    # A reading at or below one core does not reach the accumulators: it must still end the episode and count as sampled.
    my $e15 = UUT::_episode_for('lpar-e', '-p 95 -w 15', 3);
    ok($e15->{status} eq 'assessed' && !defined $e15->{vps}, 'twenty minutes with one low reading in the middle are not fifteen consecutive minutes');
    is(UUT::_episode_for('lpar-e', '-p 99 -w 5', 1)->{vps}, 10, 'the nine minutes on either side of it are a five-minute episode');
    cmp_ok($e15->{coverage}, '>=', 0.99, 'the low readings count towards the coverage');
    is($e15->{sampledMinutes}, 40 * 1440, 'every minute of the forty days was sampled');
    is(UUT::_episode_for('lpar-b', '-p 95 -w 15', 3)->{sampledMinutes}, 40 * 1440, 'as for an LPAR that never rose above one core');
    is_deeply([ @{ UUT::_episode_for('lpar-a', '-p 99 -w 5', 1) }{qw(minutes level vps)} ], [ 5, 9.6, 10 ], 'tier 1: the 5-minute level of the same readings');
    is_deeply([ @{ UUT::_episode_for('lpar-d', '-p 99 -w 5', 1) }{qw(minutes vps)} ], [ 5, 7 ], 'eight minutes on two days set the width of a tier 1 profile');
    is(UUT::_episode_for('lpar-d', '-p 95 -w 15', 3)->{vps}, 4, 'a tier 3 profile over all hours is set by the twenty-minute episode, not the eight-minute one');
    is(UUT::_episode_for('lpar-d', '-p 95 -w 15 -batch', 3)->{vps}, 4, 'a batch profile is judged on its own hours: twenty minutes from 20:00 on two days');
    ok(!defined UUT::_episode_for('lpar-d', '-p 95 -w 15 -online -no-weekends', 3)->{vps}, 'which an online profile does not see');
    cmp_ok(UUT::_episode_for('lpar-d', '-p 95 -w 15 -batch', 3)->{coverage}, '>=', 0.99, 'the coverage of a calendar is counted from every reading, low ones included');
    ok(!defined UUT::_episode_for('lpar-b', '-p 95 -w 15')->{vps}, 'a quiet LPAR has no witness');
    ok(!defined UUT::_episode_for('lpar-c', '-p 95 -w 15'), 'a capped LPAR is not followed');
    $UUT::SYSTEM_CPU_CADENCE = 300;
    ok(!defined UUT::_episode_evidence_before_sizing($dir, $from, $to, [qw(lpar-a)], { 'none|0' => [15] }), 'five-minute samples are not assessed');
    is($UUT::EPISODE_WIDTH{''}{status}, 'cadence', 'and the reason is kept');
}

done_testing();
