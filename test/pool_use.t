#!/usr/bin/env perl
# ==============================================================================
# Unit tests for the pool-use findings (v10 stage 3.4; plan 8.2, "a pool that
# was full"): a pool repeatedly at its maximum while its LPARs had busy work
# above their entitlement gets a trial increase of one processing unit; a full
# pool without that pressure, or one seldom full, is left as it is; a pool
# whose members already require a larger maximum is not given a trial as well.
# The live subroutines are extracted from nfit-profile.
# ==============================================================================
use strict;
use warnings;
use Test::More;

my $SRC = $ENV{NFIT_PROFILE} or die "NFIT_PROFILE not set\n";
open my $fh, '<', $SRC or die "cannot read $SRC: $!\n";
my $src = do { local $/; <$fh> };
close $fh;
my $code = '';
for my $constant (qw($POOL_TRIAL_MIN_MINUTES $POOL_TRIAL_MIN_DAYS $POOL_MAXIMUM_STEP $STRUCTURAL_ENT_TOLERANCE %POOL_INCREASE_RULE))
{
    $src =~ /^((?:my|our) \Q$constant\E\s*=.*?;)/m or die "could not extract $constant\n";
    $code .= "$1\n";
}
for my $name (qw(_incident_add _incident_close _incident_days _incident_time_text _incident_text _plain_day _pool_incident_text _share_text _thousands _pool_use_findings _pool_use_resolve _pool_use_report _pool_quantile _pool_units_text _evidence_count_text _rationale_wrap
                 _pool_use_period _pool_day_text _evidence_hours_text _pool_coverage_text _pool_last_full_text _pool_earlier_text
                 _pool_member_reach _pool_increase_assessment _pool_increase_helps _pool_increase_text _pool_trial_note))
{
    $src =~ /^(sub \Q$name\E\s*\{.*?^\})/ms or die "could not extract $name\n";
    $code .= "$1\n\n";
}
eval "package UUT;\nour \$PROFILE_HOURS_CLOCK_NAME = 'UTC'; sub _profile_local_epoch { return \$_[0]; }\nuse Scalar::Util qw(looks_like_number);\nuse List::Util qw(max min);\nmy \$FLOAT_EPSILON = 1e-9;\nour \$PLAN_LAYOUT = 0;\nuse Time::Piece qw(gmtime);\nsub _pool_iso { return gmtime(\$_[0])->datetime . 'Z'; }\n$code\n1;"
    or die "harness eval failed: $@\n";

# A pool accumulator as _exposure_evaluate_window keeps it.
my $pool = sub
{
    my ($size, $full, $days, $longest, @values) = @_;
    return { observed => scalar(@values), full => $full, days => { map { $_ => 1 } 1 .. $days }, longest => $longest,
             values => pack('f<*', @values), sizes => { $size => 1 }, size => $size, window => [ 0, 10 * 86400 ],
             # One maximum throughout: one span of the ten days.
             spans => [ { maximum => $size, from => 0, to => 10 * 86400 - 60, observed => scalar(@values), full => $full, days => { map { $_ => 1 } 1 .. $days },
                          longest => $longest, frameScarce => 0, bands => {} } ] };
};
# A tracker with busy work above entitlement while its pool was full: minutes per day.
my $tracker = sub
{
    my ($vm, $pool_id, $population, @per_day) = @_;
    my $day = 0;
    return { vm => $vm, pool => $pool_id, population => $population,
             profiles => [ { none => 'G3-95W15', online => 'O3-95W15', batch => 'B3-95W15' }->{$population} ],
             daily => { map { (++$day => { expected => 1440, aboveFull => { 0 => $_ } }) } @per_day } };
};
# The structural pool of the check, its LPARs uncapped with VPs beyond the maximum: a higher one can help.
my $members = sub
{
    my ($pool_id, @lpars) = @_;
    return { PoolId => $pool_id, Members => [ map { { Vm => $_, Capped => 0, InstalledVP => 4, CycleVP => 4, TargetVP => 4, Current => 1, Cycle => 1, Proposed => 1 } } @lpars ] };
};
my @busy = ((2.0) x 900, (3.5) x 60, (4.0) x 40);

is($src =~ /^my \$POOL_TRIAL_MIN_MINUTES\s*=\s*15;/m ? 1 : 0, 1, 'recurrence: 15 minutes (provisional)');

# Pool 7: full on 40 minutes over 3 days; lpA above its entitlement then on 20 minutes over 2 days.
my $found = UUT::_pool_use_findings(
    { 7 => $pool->(4, 40, 3, 25, @busy), 9 => $pool->(2, 30, 3, 10, (1.0) x 500, (2.0) x 30),
      11 => $pool->(6, 5, 1, 5, (3.0) x 500), 12 => $pool->(8, 0, 0, 0, (2.0) x 500), 0 => $pool->(40, 100, 5, 50, (40) x 100) },
    [ $tracker->('lpA', 7, 'none', 12, 8, 0), $tracker->('lpA', 7, 'online', 12, 8, 0), $tracker->('lpB', 7, 'none', 14, 0, 0),
      $tracker->('lpC', 9, 'none', 3, 0, 0), $tracker->('lpD', 7, 'batch', 9, 9, 9) ]);
is($found->{7}{Verdict}, 'trial', 'recurring fullness with a member above its entitlement: trial');
is_deeply([ map { $_->{vm} } @{ $found->{7}{Pressured} } ], [qw(lpA lpD)],
    'each LPAR is counted once on its widest hours; 14 minutes on one day does not count');
is($found->{7}{Pressured}[0]{minutes}, 20, 'minutes above entitlement while the pool was full');
is($found->{7}{Peak}, 4, 'peak busy');
cmp_ok(abs($found->{7}{P50} - 2.0), '<', 1e-6, 'median busy');
is($found->{9}{Verdict}, 'fullNoPressure', 'recurring fullness without such a member: no change');
is($found->{11}{Verdict}, 'fullRarely', 'full on one day only: too seldom');
is($found->{12}{Verdict}, 'open', 'never full: open');
ok(!exists $found->{0}, 'the default pool is left to the frame check');

my $report = UUT::_pool_use_report(undef, $found, [ $members->(7, qw(lpA lpB lpD)) ]);
is(scalar(@{ $report->{Actions} }), 1, 'one action');
like($report->{Actions}[0], qr/^Pool 7: trial increase of the pool maximum from 4 to 5 processing units, then re-measure\. The pool was at its maximum of 4 in 40 minutes \(4% of the time observed\) on 3 days, last on 1970-01-04, with busy work above entitlement on 2 LPARs in their profile hours \(lpA, lpD\)\. A trial, not a measured requirement\. Check licensing\.$/,
    'the trial is one processing unit, labelled as a trial');
like($report->{Members}{lpA}, qr/^Pool 7 was at its maximum with this LPAR's busy work above its entitlement on 20 minutes over 2 days: a trial increase of the pool to 5 is recommended\.$/,
    'the pressured LPAR carries the sentence for its action');
ok(!exists $report->{Members}{lpB}, 'an LPAR that was not pressured carries nothing');
is(scalar(grep { /^Pool 9 was at its maximum of 2 in 30 minutes \(6% of the time observed\) on 3 days, last on 1970-01-04; no LPAR's busy work was above its entitlement then often enough to act on: no change\. Busy work was above entitlement in those minutes on 1 LPAR \(most: lpC, 3 minutes on 1 day\)\.$/ } @{ $report->{Observed} }), 1,
    'a full pool without recurring pressure is observed, not changed; the few minutes are still stated');
is_deeply([ map { $_->{vm} } @{ $found->{7}{Seldom} } ], ['lpB'], 'fewer minutes than a trial needs are kept as evidence');
is(scalar(grep { /^Pool 11 .* too seldom to act on \(3% of 10 days observed\)\.$/ } @{ $report->{Observed} }), 1, 'a pool seldom full is observed');
is(scalar(grep { /Pool 12/ } @{ $report->{Observed} }, @{ $report->{Actions} }), 0, 'an open pool is not mentioned');
is_deeply([ sort { $a <=> $b } keys %{ $report->{Covered} } ], [ 7, 9, 11, 12 ], 'every assessed pool is marked as covered');

# The members already require 6: the structural increase stands; no trial beside it.
$report = UUT::_pool_use_report(undef, $found, [ { PoolId => 7, RequiredMax => 6, RequiredMaxCycle => 5 } ]);
is(scalar(@{ $report->{Actions} }), 0, 'no trial where the members already require a larger maximum');
is(scalar(grep { /^Pool 7 was at its maximum.*The pool increase its members' entitlements require covers this; re-measure after it\.$/ } @{ $report->{Observed} }), 1,
    'the pressure is still stated, with the structural increase named as the answer');
ok(!%{ $report->{Members} }, 'and no LPAR carries the trial sentence');

# An LPAR is read in the hours of its planning profile: lpO is busy above its entitlement at
# night while the pool is full (all hours: 30 minutes on 3 days), but on an online profile its
# own hours show 4 minutes on one day. That is reported and does not count towards a trial.
{
    my $hours = UUT::_pool_use_findings({ 7 => $pool->(4, 40, 3, 25, @busy) },
        [ $tracker->('lpO', 7, 'none', 10, 10, 10), $tracker->('lpO', 7, 'online', 4, 0, 0) ]);
    is($hours->{7}{Verdict}, 'trial', 'profile unknown: the widest hours are used');
    my $r = UUT::_pool_use_report(undef, $hours, [ { PoolId => 7, RequiredMax => 3, RequiredMaxCycle => 3,
                                                    Members => [ { Vm => 'lpO', PlanningProfile => 'O3-95W15', Capped => 0, InstalledVP => 6 } ] } ]);
    is($hours->{7}{Verdict}, 'fullNoPressure', 'on its online profile the LPAR was not pressured often enough');
    is(scalar(@{ $r->{Actions} }), 0, 'no trial from busy work outside the profile hours');
    like($r->{Observed}[0], qr/Busy work was above entitlement in those minutes on 1 LPAR \(most: lpO, 4 minutes on 1 day\)\. Outside their profile hours, 1 LPAR had busy work above entitlement in those minutes; this is reported, not acted on\./,
         'the minutes inside and outside its hours are both stated');
    $r = UUT::_pool_use_report(undef, $hours, [ { PoolId => 7, RequiredMax => 3, RequiredMaxCycle => 3,
                                                 Members => [ { Vm => 'lpO', PlanningProfile => 'G3-95W15', Capped => 0, InstalledVP => 6 } ] } ]);
    is(scalar(@{ $r->{Actions} }), 1, 'on an all-hours profile the same LPAR supports the trial');
}

# Pool full and frame without spare cores in the same minutes: both are named.
{
    my $use = $pool->(4, 40, 3, 25, @busy);
    $use->{spans}[0]{frameScarce} = 12;
    my $both = UUT::_pool_use_findings({ 7 => $use }, [ $tracker->('lpA', 7, 'none', 12, 8, 0) ]);
    is($both->{7}{FullFrameScarce}, 12, 'frame-scarce minutes among the full minutes are carried');
    like(UUT::_pool_use_report(undef, $both, [ $members->(7, qw(lpA lpB)) ])->{Actions}[0],
         qr/Check licensing\. The frame had no spare cores in 12 of those minutes: check the frame's capacity as well\.$/,
         'the trial names the frame where it was also without spare cores');
}

# The section is written.
my $buffer = '';
open my $log, '>', \$buffer or die;
UUT::_pool_use_report($log, $found, [ $members->(7, qw(lpA lpB lpD)) ]);
close $log;
like($buffer, qr/^Pool Use$/m, 'section heading');
like($buffer, qr/^\s+7\s+4\s+2\.00\s+3\.50\s+4\.00\s+4\.00\s+40 minutes on 3 days \(longest 25\)$/m, 'pool row: maximum, median, P95, P99, peak, fullness');
like($buffer, qr/^\s+12\s+8\s+2\.00\s+2\.00\s+2\.00\s+2\.00\s+never \(3% of 10 days observed\)$/m, 'an open pool row, with how much of the period was observed');
my $flat = join(' ', split(' ', $buffer));
like($flat, qr/Reduction candidates are in the section that follows\./, 'reductions are left to their own section');
like($flat, qr/Median to Peak are of the whole analysis window, whatever the maximum was then\. The last column counts what was seen at the current maximum only\./, 'which figures are of which period');
like($flat, qr/recommended only where its LPARs could use more with their VPs and entitlements, and the frame had spare cores/, 'being full with busy LPARs is not enough for a trial');
# A maximum that was lowered: the window's peak lies above it, and is said to be of the earlier one.
{
    my %period = (from => 0, to => 10 * 86400, lastObserved => 10 * 86400 - 60, coverage => 1, observed => 14400, longest => 0, full => 0, days => 0);
    my %lowered = (Maximum => 8, Observed => 14400, Full => 0, FullDays => 0, Longest => 0, P50 => 3, P95 => 6, P99 => 9, Peak => 9.8, Cadence => 1, Members => {},
                   Current => { %period, maximum => 8 }, Earlier => [ { %period, maximum => 10, full => 30, days => 2 } ]);
    my $lines = sub { return join(' ', split(' ', join(' ', @{ UUT::_pool_use_report(undef, { 9 => { @_ } }, [])->{PoolLines}{9} }))); };
    like($lines->(%lowered), qr/^Measured use \(cores, whole period\): median 3\.00, P95 6\.00, P99 9\.00, peak 9\.80; never at its maximum of 8 since .*The peak of 9\.80 cores was reached under an earlier maximum, above the current one\./, 'a lowered maximum: the peak is no use of it');
    unlike($lines->(%lowered, Peak => 7.5), qr/was reached under an earlier maximum/, 'not where the peak fits under it');
}
like(join(' ', split(' ', $buffer)), qr/Pressure on capped LPARs is not evaluated by this check \(which is not a finding that there is none\)/, 'capped LPARs: not evaluated, not absent');

# A coarse cadence: counts are intervals, no longest run is given, and the resolution is stated.
{
    my $use = $pool->(4, 40, 3, 25, @busy);
    $use->{spacing} = { 900 => 950 };                              # observations 15 minutes apart
    my $coarse = UUT::_pool_use_findings({ 7 => $use }, [ $tracker->('lpA', 7, 'none', 12, 8, 0) ]);
    is($coarse->{7}{Cadence}, 15, 'the pool cadence is taken from the spacing of its observations');
    my $text = '';
    open my $fh2, '>', \$text or die;
    my $r = UUT::_pool_use_report($fh2, $coarse, [ $members->(7, qw(lpA lpB)) ]);
    close $fh2;
    like($r->{Actions}[0], qr/The pool was at its maximum of 4 in 40 of the 15-minute intervals \(4% of the time observed\) on 3 days,/, 'the trial counts intervals');
    like($r->{Members}{lpA}, qr/busy work above its entitlement in 20 of the 15-minute intervals over 2 days:/, 'so does the LPAR sentence');
    like($text, qr/40 of the 15-minute intervals on 3 days$/m, 'the table gives no longest run');
    my $flat = join(' ', split(' ', $text));
    like($flat, qr/Resolution: pool observations arrive every 15 minutes\. Counts are intervals, not minutes above a threshold;/, 'the resolution is stated');
    like($flat, qr/Pool reduction not assessed: 15-minute data can hide short peaks\. Collect one-minute data\./, 'and the pool reduction is not assessed');
    unlike($buffer, qr/Resolution:/, 'nothing of this at one minute');
}

is_deeply(UUT::_pool_use_findings(undef, []), {}, 'no evidence: nothing');
is_deeply(UUT::_pool_use_report(undef, {}, [])->{Actions}, [], 'nothing to report');

done_testing();
