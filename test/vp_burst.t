#!/usr/bin/env perl
# ==============================================================================
# TEST FILE: test/vp_burst.t
# PURPOSE:   One VP of burst capacity (v10, %VP_BURST_RULE): the per-minute
#            tracker (_burst_add_minute) and the rule on a resolved pair
#            (_burst_vp_step), extracted from nfit-profile. Positive case,
#            contrary evidence, unavailable reference, no evidence, pool not
#            reported, binding pool, explicit VP limit, one-VP economy, an
#            existing VP reduction (retain), EC-driven widening, repeated runs,
#            roles, capped and dedicated LPARs, and a run across midnight.
# USAGE:     perl test/vp_burst.t   (or through dev/run-tests)
# ==============================================================================
use strict;
use warnings;
use Test::More;

my $SRC = $ENV{NFIT_PROFILE} or die "NFIT_PROFILE not set\n";
open my $fh, '<', $SRC or die "cannot read $SRC: $!\n";
my $src = do { local $/; <$fh> };
close $fh;
my ($rule) = $src =~ /^(our %VP_BURST_RULE = \(.*?\);)/ms or die "could not extract %VP_BURST_RULE\n";
my @subs;
foreach my $name (qw(_burst_add_minute _burst_vp_step _thousands))
{
    $src =~ /^(sub $name\s*\{.*?^\})/ms or die "could not extract $name\n";
    push @subs, $1;
}
eval "package UUT; use Scalar::Util qw(looks_like_number); our (\$MIN_ENT_PER_VP, \$FLOAT_EPSILON) = (0.05, 1e-9); $rule "
   . join("\n", @subs) . ' 1;'
    or die "harness eval failed: $@\n";

# ---- the tracker ---------------------------------------------------------------
sub feed
{
    my ($w, @minutes) = @_;          # [epoch, PhysB, pool state], one VP installed unless given
    UUT::_burst_add_minute($w, $_->[0], int($_->[0] / 86400), $_->[1], $_->[2], $_->[3] // 1, 0) for @minutes;
    return $w->{burst} // {};
}
my $t0 = 10 * 86400 + 9 * 3600;      # day 10, 09:00 UTC
my @run = map { [ $t0 + 60 * $_, 0.95, 2 ] } 0 .. 4;
{
    my $e = feed({}, @run);
    is_deeply([ @{$e}{qw(runs minutes longest)}, scalar(keys %{ $e->{days} }) ], [ 1, 5, 5, 1 ], 'five saturated minutes with room: one run on one day');
    $e = feed({}, @run[0 .. 3]);
    is($e->{runs}, 0, 'four minutes are not a run');
    $e = feed({}, @run[0 .. 2], map { [ $_->[0] + 120, $_->[1], $_->[2] ] } @run[2 .. 4]);
    is($e->{runs}, 0, 'a gap of more than one minute ends the run');
    $e = feed({}, @run[0 .. 2], [ $t0 + 180, 0.95, 3 ], @run[4 .. 4]);
    is($e->{runs}, 0, 'a minute without room in the pool ends the run');
    $e = feed({}, @run[0 .. 2], [ $t0 + 180, 0.85, 2 ], @run[4 .. 4]);
    is($e->{runs}, 0, 'a minute below 90% of the VPs ends the run');
    $e = feed({}, map { [ $t0 + 60 * $_, 1.85, 2, 2 ] } 0 .. 5);
    is($e->{runs}, 1, 'two VPs: PhysB at 90% of both');
    $e = feed({}, map { [ $t0 + 60 * $_, 1.75, 2, 2 ] } 0 .. 5);
    is($e->{runs}, 0, 'two VPs: 1.75 cores is below 90% of them');
    my $midnight = 11 * 86400 - 120;
    $e = feed({}, map { [ $midnight + 60 * $_, 0.95, 2 ] } 0 .. 5);
    is_deeply([ $e->{runs}, [ keys %{ $e->{days} } ] ], [ 1, [10] ], 'a run across midnight counts once, on the day it started');
    $e = feed({}, @run, map { [ $_->[0] + 86400, $_->[1], $_->[2] ] } @run);
    is(scalar(keys %{ $e->{days} }), 2, 'runs on two days');
    my $w = {};
    UUT::_burst_add_minute($w, $_->[0], 10, $_->[1], $_->[2], 1, 1) for @run;
    ok(!exists $w->{burst}, 'a capped LPAR is not tracked');
    UUT::_burst_add_minute($w, $_->[0], 10, $_->[1], $_->[2], 1.5, 0) for @run;
    ok(!exists $w->{burst}, 'nor a fractional VP count');
}

# ---- the rule on a pair --------------------------------------------------------
sub pair { return { Ent => 1.00, VP => 1, Status => 'STAGED', Order => 'EITHER', Binding => [], ReviewVP => 2, TargetEnt => 1.00, TargetVP => 2,
                    EntParts => { Workload => 1.00, PlatformMinimum => 0.05 }, @_ }; }
sub ctx  { return { current_ent => 0.10, current_vp => 1, capped => 0, mode => 'shared', role => '', pool_id => 0, pool_size => 120, @_ }; }
sub ev   { return { assessable => 1, installedVPs => 1, verdict => 'corroborates', days => 2, runs => 2, minutes => 14, longest => 7,
                    nearMinutes => 77550, nearBusy => 0.706, referenceBusy => 0.356, @_ }; }
sub step { my ($p, $e, $c) = @_; UUT::_burst_vp_step($p, $e, $c); return $p; }

{
    my $p = step(pair(), ev(), ctx());
    is($p->{VP}, 2, 'positive: one VP added');
    is($p->{Ent}, 1.00, 'the entitlement is unchanged');
    is($p->{Burst}{outcome}, 'added', 'outcome added');
    ok(!defined $p->{ReviewVP}, 'the review is met');
    is($p->{Status}, 'APPLY', 'the target pair is reached');
    is($p->{Order}, 'EITHER', 'either order keeps a valid pair (0.10 on 2 VPs; 1.00 on 1 VP)');
    is($p->{EntParts}{PlatformMinimum}, 0.10, 'the platform minimum follows the VPs');
    like($p->{BurstText}, qr/^One VP added for burst capacity: .* on 2 days \(14 minutes, longest 7\), with room in the pool/, 'the action states the evidence');
    like($p->{BurstText}, qr/maximum VPs must allow 2\./, 'and the partition profile prerequisite');

    $p = step(pair(ReviewVP => 3, TargetVP => 3), ev(), ctx());
    is_deeply([ $p->{VP}, $p->{ReviewVP}, $p->{Status} ], [ 2, 3, 'STAGED' ], 'one VP only; the rest of the review stays');

    $p = step(pair(), ev(days => 0, runs => 0, minutes => 0, longest => 0, nearBusy => 0.31, referenceBusy => 0.46, verdict => 'doesNotCorroborate'), ctx());
    is_deeply([ $p->{VP}, $p->{Burst}{outcome} ], [ 1, 'lightlyBusy' ], 'contrary evidence: VP held, lightly busy');
    like($p->{BurstText}, qr/31% of the CPU it consumed was busy \(46% in its quieter minutes\).*unlikely to add useful work/, 'and says so');

    $p = step(pair(), ev(days => 0, nearBusy => 0.5, referenceBusy => undef, verdict => 'insufficient'), ctx());
    unlike($p->{BurstText}, qr/quieter minutes/, 'no reference: no comparison stated');

    $p = step(pair(), ev(days => 1, nearBusy => 0.664, referenceBusy => 0.374), ctx());
    is_deeply([ $p->{VP}, $p->{Burst}{outcome} ], [ 1, 'review' ], 'corroborated, saturated on one day only: the increase stays for review');
    like($p->{BurstText}, qr/rose near its VP limit \(66% busy against 37% in its quieter minutes\).*on 1 day \(2 needed\): the VP increase stays for review/,
         'and says why, without calling the VP lightly busy');
    unlike($p->{BurstText}, qr/unlikely to add useful work/, 'no contradiction of the corroborated review');
    $p = step(pair(), ev(days => 0, nearBusy => 0.58, referenceBusy => 0.33), ctx());
    like($p->{BurstText}, qr/on no day \(2 needed\)/, 'never saturated, corroborated: review, no day');

    $p = step(pair(), ev(poolFullMinutes => 45600, poolObservedMinutes => 117770), ctx(pool_id => 24, pool_size => 2));
    is_deeply([ $p->{VP}, $p->{Burst}{outcome} ], [ 1, 'poolFull' ], 'pool full near the VP limit (39%): no VP');
    like($p->{BurstText}, qr/pool 24 was full in 39% of the minutes it ran near its VP limit \(45,600 of 117,770\).*Raise the pool maximum first\./,
         'the contention is stated');
    $p = step(pair(), ev(poolFullMinutes => 5, poolObservedMinutes => 100), ctx());
    is($p->{Burst}{outcome}, 'added', 'full in 5% of the minutes: within the rule');
    $p = step(pair(), ev(poolFullMinutes => 6, poolObservedMinutes => 100), ctx());
    is($p->{Burst}{outcome}, 'poolFull', 'full in 6%: beyond it');

    $p = step(pair(), ev(days => 0, nearMinutes => 0), ctx());
    is($p->{Burst}{outcome}, 'notSaturated', 'never near the VP limit');

    $p = step(pair(), ev(), ctx(pool_id => undef));
    is_deeply([ $p->{VP}, $p->{Burst}{outcome} ], [ 1, 'poolUnknown' ], 'saturated, pool not reported: prerequisite');
    $p = step(pair(), undef, ctx(pool_id => undef));
    is($p->{Burst}{outcome}, 'poolUnknown', 'no evidence and pool not reported');
    $p = step(pair(), { assessable => 0, reason => '20 days in the current configuration, 28 needed' }, ctx());
    is($p->{Burst}{outcome}, 'notAssessed', 'evidence not assessable');
    like($p->{BurstText}, qr/cannot be assessed: 20 days/, 'with its reason');

    $p = step(pair(), ev(), ctx(pool_id => 23, pool_size => 1.5));
    is_deeply([ $p->{VP}, $p->{Burst}{outcome} ], [ 1, 'poolLimit' ], 'binding pool: no VP');
    like($p->{BurstText}, qr/pool 23's maximum of 1.50 cores leaves no room for another VP/, 'the pool is named');

    $p = step(pair(Binding => ['VP_LIMIT']), ev(), ctx());
    is_deeply([ $p->{VP}, $p->{Burst}{outcome} ], [ 1, 'review' ], 'explicit VP limit: review');
    $p = step(pair(), ev(verdict => 'insufficient'), ctx());
    is($p->{Burst}{outcome}, 'review', 'the width comparison does not corroborate: review');
    $p = step(pair(ReviewVP => undef), ev(), ctx());
    like($p->{BurstText}, qr/VP target is not above/, 'no VP target above the cycle: review');

    $p = step(pair(Ent => 0.10, Status => 'NO_CHANGE'), ev(), ctx());
    ok(!exists $p->{Burst}, 'one-VP economy (0.10 on 1 VP): burst room exists, nothing to do');

    $p = step(pair(), ev(installedVPs => 2), ctx(current_ent => 1.00, current_vp => 2));
    is_deeply([ $p->{VP}, $p->{Burst}{outcome}, $p->{Status} ], [ 2, 'retained', 'NO_CHANGE' ], 'an existing VP reduction: the VP is kept');
    like($p->{BurstText}, qr/^2 VPs kept for burst capacity/, 'and stated as kept');

    $p = step(pair(Ent => 1.95, VP => 2, ReviewVP => 3, TargetVP => 3), ev(), ctx());
    is($p->{Burst}{outcome}, 'widening', 'EC-driven widening: no further VP from installed-width evidence');
    like($p->{BurstText}, qr/already raises the VPs from 1 to 2, so whether a further VP would help can be assessed only after re-measuring/,
         'and says so');
    is($p->{VP}, 2, 'the VPs stay');

    $p = step(pair(Status => 'NO_CHANGE', VP => 2, ReviewVP => undef), ev(installedVPs => 2), ctx(current_ent => 1.00, current_vp => 2));
    ok(!exists $p->{Burst}, 'repeated run after the change: 1.00 on 2 VPs leaves room, the rule does not fire again');

    foreach my $c ([ 'VIOS', ctx(role => 'VIOS') ], [ 'PowerHA', ctx(role => 'PowerHA') ], [ 'capped', ctx(capped => 1) ],
                   [ 'capping unknown', ctx(capped => undef) ], [ 'dedicated', ctx(mode => 'dedicated') ])
    {
        $p = step(pair(), ev(), $c->[1]);
        ok(!exists $p->{Burst} && $p->{VP} == 1, "$c->[0]: not considered");
    }
    $p = step(pair(Status => 'HOLD'), ev(), ctx());
    ok(!exists $p->{Burst}, 'a held pair is not considered');
}

done_testing();
