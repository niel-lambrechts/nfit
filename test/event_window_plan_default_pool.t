#!/usr/bin/env perl
# ==============================================================================
# NAME     : test/event_window_plan_default_pool.t
# PURPOSE  : The event-window plan of a seasonal run counts the default pool (v10 D-053), by sub-extraction of
#            nfit-profile with the structural findings stubbed: the default pool's members and the borrowing they
#            rely on enter the plan and the frame, and the frame is assessed against the default pool's size; an
#            LPAR of the default pool whose pool-borrowing allowance was withheld gets its borrowing record.
# USAGE    : perl event_window_plan_default_pool.t      (from test/; or via dev/run-tests)
# ==============================================================================
use strict;
use warnings;
use Test::More;

my $SRC = $ENV{NFIT_PROFILE} // '../nfit-profile';
open my $fh, '<', $SRC or die "cannot open $SRC: $!";
my $src = do { local $/; <$fh> };
close $fh;
my $code = "package UUT;\nuse JSON::PP; BEGIN { *JSON:: = \\%JSON::PP:: unless defined &JSON::true; }\n"
         . "use Scalar::Util qw(looks_like_number);\nuse List::Util qw(sum sum0 min max);\n"
         . "our (\@vm_order, \@profiles, \%vm_tier_overrides);\nour \$STRUCTURAL_ENT_TOLERANCE = 0.005;\nour \$FINDINGS;\n"
         . "sub _collect_structural_findings { return \$FINDINGS }\nsub _profile_tier_floor { return undef }\n";
for my $name (qw(_event_window_plan _seasonal_frame_count_lines _event_window_plan_lines _rationale_wrap _plain_day _safe_dig _structural_shown_value))
{
    $src =~ /^(sub \Q$name\E\s*\{.*?^\})/ms or die "could not extract $name from $SRC\n";
    $code .= "$1\n\n";
}
eval "$code\n1;" or die "harness eval failed: $@\n";
no warnings 'once';

my $user = { PoolId => 7, Ceiling => 4, Members => [ { Vm => 'vmU', Current => 2.0, Proposed => 2.5, PlanningProfile => 'G3' } ] };
my $default = { PoolId => 0, Ceiling => 10, Members => [ { Vm => 'vmD', Current => 3.0, Proposed => 2.2, PlanningProfile => 'O1' },
                                                         { Vm => 'vmE', Current => 1.0, Proposed => 1.0, PlanningProfile => 'G3' } ] };
my $map = { vmD => { CoreResults => { ProfileDebugInfo => { O1 => { PeakUpliftGate => 'withheld (no contested minute)', TierFloorValue => '3.1' } } } },
            vmU => { CoreResults => { ProfileDebugInfo => { G3 => {} } } }, vmE => { CoreResults => { ProfileDebugInfo => { G3 => {} } } } };

$UUT::FINDINGS = { Pools => [ $user ], PoolsWithDefault => [ $default, $user ] };
my $plan = UUT::_event_window_plan($map);
is(join(',', map { $_->{PoolId} } @{ $plan->{Pools} }), '0,7', 'the default pool is in the plan');
my ($d) = grep { $_->{PoolId} == 0 } @{ $plan->{Pools} };
ok(abs($d->{Guarantees} - 3.2) < 1e-9 && abs($d->{Relied} - 0.9) < 1e-9 && $d->{Withheld} == 1,
   'its guarantees and the borrowing its withheld member relies on (3.10 - 2.20)');
is($plan->{Members}{vmD}{borrowingReliedOn}, 0.9, 'the member of the default pool carries its borrowing record');
is($plan->{Frame}{Ceiling}, 10, "the frame is assessed against the default pool's size");
ok(abs($plan->{Frame}{Requirement} - 6.6) < 1e-9 && $plan->{Frame}{Verdict} eq 'withinMaximum',
   'the frame: all guarantees (5.70) plus the borrowing relied on (0.90) fit');

my @lines = UUT::_event_window_plan_lines('ev', $plan);
is(scalar(grep { /^  0 \(def\).*fit in the shared processors$/ } @lines), 1, 'the default pool is read against the shared processors');
is(scalar(grep { /^  Frame .*fit in the shared processors$/ } @lines), 1, '... and so is the frame row');
is(scalar(grep { /Frame: the guarantees and the relied-on borrowing of these LPARs fit the shared processors/ } @lines), 1,
   'the frame verdict is stated');
$default->{Ceiling} = 3;                                   # the default pool's members alone exceed its size
@lines = UUT::_event_window_plan_lines('ev', UUT::_event_window_plan($map));
is(scalar(grep { /^  0 \(def\).*the guarantees alone exceed the shared processors$/ } @lines), 1, 'a default pool short of guarantees: named as such');
is(scalar(grep { /raise the pool maximum/ } @lines), 0, 'and never told to raise a pool maximum');
$default->{Ceiling} = 10;

$UUT::FINDINGS = { Pools => [ $user ] };
$plan = UUT::_event_window_plan($map);
is($plan->{Frame}{Verdict}, 'unknown', 'without the default pool the frame is not assessed (as before)');


# --- LPARs without a known pool are in the frame and in no pool (27 December 2026) ---
my $lost = { Vm => 'vmX', Current => 1.0, Proposed => 4.0, PlanningProfile => 'G3', ModeKnown => 1 };
$UUT::FINDINGS = { Pools => [ $user ], PoolsWithDefault => [ $default, $user ], Unplaced => [ $lost ] };
$plan = UUT::_event_window_plan($map);
ok(abs($plan->{Frame}{Guarantees} - 9.7) < 1e-9 && $plan->{Frame}{Members} == 4 && $plan->{Frame}{Verdict} eq 'borrowingUnresolved',
   'the frame counts it: 9.70 with 0.90 relied on no longer fit in 10');
is(join(',', map { $_->{PoolId} } @{ $plan->{Pools} }), '0,7', 'it is in no pool');
is($plan->{Members}{vmX}{entitlement}, 4, 'and it has its record');
@lines = UUT::_event_window_plan_lines('ev', $plan);
is(scalar(grep { /^  - .*pool not known: counted in the frame, checked against no pool$/ } @lines), 1, 'it has a row of its own');

$UUT::FINDINGS = { Pools => [], PoolsWithDefault => [], Unplaced => [ $lost ] };
$plan = UUT::_event_window_plan($map);
is($plan->{Frame}{Verdict}, 'unknown', 'no pool known at all: the frame has no size and is not assessed');
@lines = UUT::_event_window_plan_lines('ev', $plan);
is(scalar(grep { /No shared-processor LPAR/ } @lines), 0, '... but the LPAR is not said to be absent');
is(scalar(grep { /^  Frame +1 +unknown +4\.00/ } @lines), 1, '... and its guarantee is in the total');
is(scalar(grep { /No pool was checked/ } @lines) . scalar(grep { /No pool is short/ } @lines), '10', '... and no pool is said to be sufficient');

# --- An entitlement that is not known ---
$UUT::FINDINGS = { Pools => [], PoolsWithDefault => [ { %$default, Ceiling => 10 } ], Unplaced => [ { Vm => 'vmY', ModeKnown => 0 } ] };
is(UUT::_event_window_plan($map)->{Frame}{Verdict}, 'unknown', 'an unknown entitlement: no fit is claimed');
$UUT::FINDINGS->{PoolsWithDefault}[0]{Ceiling} = 3;
is(UUT::_event_window_plan($map)->{Frame}{Verdict}, 'guaranteesExceedMaximum', 'the known guarantees alone too large: a shortfall whatever is missing');

done_testing();
