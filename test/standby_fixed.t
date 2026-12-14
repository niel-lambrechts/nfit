#!/usr/bin/env perl
# ==============================================================================
# NAME     : test/standby_fixed.t
# PURPOSE  : Fixed standby entitlement (v10 B13), by sub-extraction: the policy
#            of the node resolved as standby, which nodes it acts on, the pair
#            of the current cycle (the entitlement in one step, the VPs by the
#            existing VP rules, the installed pair kept on a conflict) and the
#            planning action.
# USAGE    : perl standby_fixed.t      (from test/; or via dev/run-tests)
# ==============================================================================
use strict;
use warnings;
use Test::More;

my $SRC = $ENV{NFIT_PROFILE} // '../nfit-profile';
open my $fh, '<', $SRC or die "cannot open $SRC: $!";
my $src = do { local $/; <$fh> };
close $fh;
my $code = '';
for my $name (qw(_resolve_current_cycle_pair _ceil_ratio _current_cycle_action_text _policy_source_text
                 _ha_standby_policy _ha_sizing_plan _ha_fixed_standby_resolve _ha_fixed_standby_action _ha_fixed_not_applied_text _ha_fixed_raised_text _ha_width_text _ha_width_review _ha_takeover_width _ha_cycle_step _ha_widen_target _ha_width_record _ha_width_tags _ha_standby_target _ha_standby_action _fixed_standby_primary _safe_dig
    _ha_role_rules _ha_sustained_workload _ha_day_text _ha_workload_text _ha_workload_veto_text))
{
    $src =~ /^(sub \Q$name\E\s*\{.*?^\})/ms or die "could not extract $name from $SRC\n";
    $code .= "$1\n\n";
}
my ($min_ent_per_vp) = $src =~ /^my \$MIN_ENT_PER_VP\s*=\s*([0-9.]+);/m or die "MIN_ENT_PER_VP not found\n";
my ($ratio_max)      = $src =~ /^my \$VCPU_RATIO_MAX\s*=\s*([0-9.]+);/m or die "VCPU_RATIO_MAX not found\n";
eval qq{
package UUT;
use Scalar::Util qw(looks_like_number);
use List::Util qw(max);
use JSON;
our \$FLOAT_EPSILON = 1e-9;
our \$MIN_ENT_PER_VP = $min_ent_per_vp;
our \$VCPU_RATIO_MAX = $ratio_max;
} . $code . "\n1;\n" or die "harness eval failed: $@\n";

# --- Policy: that of the standby; only this mode's parameter is read ----------------
my %lpar  = (sb => {}, own => { standby_entitlement => 0.20 }, act => { ha_sizing => 'standby_fixed', standby_entitlement => 0.50 });
my %mgsys = (FRAME_B => { ha_sizing => 'standby_fixed', standby_entitlement => 0.10 }, FRAME_C => { ha_sizing => 'standby_fixed' });
my %global = (ha_sizing => 'standby_share', standby_share => 0.25);
my $of = sub
{
    my ($vm, $frame, $key) = @_;
    return ($lpar{$vm}{$key}, 'lpar') if (defined(($lpar{$vm} // {})->{$key}));
    return ($mgsys{$frame}{$key}, 'mgsys') if (defined $frame && defined(($mgsys{$frame} // {})->{$key}));
    return ($global{$key}, 'global') if (defined $global{$key});
    return (undef, 'built-in');
};
my $pair_of = sub
{
    my ($roles, $frames) = @_;
    return { Members => [ sort keys %$roles ], FrameOf => $frames // {}, Roles => { map { $_ => { Effective => $roles->{$_} } } keys %$roles } };
};
my $pol = UUT::_ha_standby_policy($pair_of->({ act => 'active', sb => 'standby' }, { sb => 'FRAME_B', act => 'FRAME_A' }), $of);
is_deeply([ @$pol{qw(Sizing Fixed Node Frame)} ], ['standby_fixed', 0.10, 'sb', 'FRAME_B'], 'the standby inherits its managed system\'s fixed policy');
is($pol->{Source}{standby_entitlement}, 'mgsys', 'and the source of the entitlement is recorded');
is($pol->{Error}, undef, 'no error');
$pol = UUT::_ha_standby_policy($pair_of->({ act => 'active', own => 'standby' }, { own => 'FRAME_B' }), $of);
is_deeply([ $pol->{Fixed}, $pol->{Source}{standby_entitlement}, $pol->{Source}{ha_sizing} ], [0.20, 'lpar', 'mgsys'],
          'an LPAR\'s own entitlement under the inherited mode');
$pol = UUT::_ha_standby_policy($pair_of->({ act => 'active', sb => 'standby' }, { sb => 'FRAME_A', act => 'FRAME_B' }), $of);
is_deeply([ $pol->{Sizing}, $pol->{Fixed} ], ['standby_share', undef], 'the active node\'s fixed policy (its own and its frame\'s) does not reach the standby');
$pol = UUT::_ha_standby_policy($pair_of->({ sb => 'active', act => 'standby' }, { act => 'FRAME_A' }), $of);
is_deeply([ $pol->{Sizing}, $pol->{Fixed}, $pol->{Node} ], ['standby_fixed', 0.50, 'act'], 'roles reversed: the other node\'s policy applies');
$pol = UUT::_ha_standby_policy($pair_of->({ act => 'active', sb => 'standby' }, { sb => 'FRAME_C' }), $of);
like($pol->{Error}, qr/^ha_sizing = standby_fixed applies to the standby sb on managed system FRAME_C and no standby_entitlement is set for it/,
     'a fixed policy without an entitlement for this node is an error, not a default');
is($pol->{Fixed}, undef, 'and no figure is invented');
$pol = UUT::_ha_standby_policy($pair_of->({ act => 'active', sb => 'standby' }, { sb => 'FRAME_B' }), $of);
is(exists $pol->{Share} ? 1 : 0, 1, 'the share is still resolved for the record; it has no effect under standby_fixed');

# --- Which node it acts on: the resolved standby only; role safeguards as without it ----
my $fixed_policy = { Sizing => 'standby_fixed', Fixed => 0.10 };
my $cluster = sub
{
    my ($roles, $transitions) = @_;
    return { Members => [ sort keys %$roles ], Roles => { map { $_ => { Effective => $roles->{$_} } } keys %$roles },
             Detection => { Transitions => $transitions // [] } };
};
my $plan = UUT::_ha_sizing_plan($cluster->({ a => 'active', b => 'standby' }), $fixed_policy);
is_deeply($plan, { b => { Treatment => 'standby_fixed', Primary => 'a' } }, 'one active, one standby: the standby takes the fixed entitlement');
$plan = UUT::_ha_sizing_plan($cluster->({ a => 'active', b => 'standby' }, [ { Sustained => 1, From => 1000, Rises => 'a', Falls => 'b' } ]), $fixed_policy);
is_deeply([ $plan->{a}{Treatment}, $plan->{a}{Reason}, $plan->{b}{Treatment} ], ['hold_reductions', 'took_over', 'standby_fixed'],
          'after a handover the new active node\'s reductions are still held');
is_deeply(UUT::_ha_sizing_plan($cluster->({ a => 'active', b => 'active' }), $fixed_policy), {}, 'two active nodes: not applied');
is_deeply(UUT::_ha_sizing_plan($cluster->({ a => 'unknown', b => 'unknown' }), $fixed_policy), {}, 'unresolved roles: not applied');
$plan = UUT::_ha_sizing_plan($cluster->({ a => 'unknown', b => 'unknown' }, [ { Sustained => 1, From => 1000, Rises => 'a', Falls => 'b' } ]), $fixed_policy);
is_deeply([ map { $plan->{$_}{Treatment} } qw(a b) ], ['hold_reductions', 'hold_reductions'], 'unresolved after a handover: both held, as without the setting');
is_deeply(UUT::_ha_sizing_plan($cluster->({ a => 'active', b => 'standby', c => 'standby' }), $fixed_policy), {}, 'three nodes: not applied');

# --- Entitlement and VPs resolved together ------------------------------------------
# The VP count is the width the node's own workload needs (its strategic VP target). The floor that
# preserves the installed entitlement and the per-cycle step cap are not needs for VPs.
my $fx = sub { return UUT::_ha_fixed_standby_resolve({ fixed => 0.10, safety_state => 'CLEAR', @_ }); };
my $r = $fx->(own_vp => 1, step_vp => 6, current_ent => 6.00, current_vp => 7);
is_deeply([ $r->{Applied}, $r->{Pair}{Ent}, $r->{Pair}{VP}, $r->{Transition} ], [1, 0.10, 1, 1],
          'high installed entitlement (6.00 on 7 VPs), quiet standby, workload width 1 VP, safety CLEAR: 0.10 on 1 VP at once');
$r = $fx->(own_vp => 1, step_vp => 3, current_ent => 1.50, current_vp => 4);
is_deeply([ $r->{Applied}, $r->{Pair}{Ent}, $r->{Pair}{VP}, $r->{Transition} ], [1, 0.10, 1, 1], 'a pure tier-step limit (4 to 3) does not hold the pair: 0.10 on 1 VP');
$r = $fx->(own_vp => 2, step_vp => 2, current_ent => 3.00, current_vp => 4);
is_deeply([ $r->{Applied}, $r->{Pair}{VP}, $r->{Transition} ], [1, 2, 0], 'where the step already reaches the workload\'s width there is no transition to explain');
# A genuine safety concern is not bypassed: the VPs take only the step the VP rules give.
$r = $fx->(own_vp => 1, step_vp => 7, current_ent => 6.00, current_vp => 7, safety_state => 'BLOCK', safety_reasons => 'material RunQ/workload pressure is present');
is_deeply([ $r->{Applied}, $r->{Kind}, $r->{CycleVP} ], [0, 'safety', 7], 'a pressure-based block: the VPs stay, 0.10 cannot be carried on 7, the fixed figure is not applied');
like($r->{Cause}, qr/^the VP reduction is limited this cycle \(BLOCK: material RunQ\/workload pressure is present\), which leaves 7 VPs, and 0\.10 carries at most 2$/,
     'and the cause names the verdict and its evidence, not a step limit');
$r = $fx->(own_vp => 1, step_vp => 2, current_ent => 1.50, current_vp => 3, safety_state => 'CAUTION', safety_reasons => 'positive growth adjustment 0.20 cores');
is_deeply([ $r->{Applied}, $r->{Pair}{Ent}, $r->{Pair}{VP}, $r->{Limited} ], [1, 0.10, 2, 'CAUTION: positive growth adjustment 0.20 cores'],
          'a caution: the VPs take the permitted step; the fixed figure is set where that step can carry it');
$r = $fx->(own_vp => 1, step_vp => 3, current_ent => 1.50, current_vp => 4, safety_state => undef);
is_deeply([ $r->{Applied}, $r->{Kind} ], [0, 'safety'], 'no safety verdict is not a clear one');
# The workload's own width is never undercut. Where it needs more VPs than the fixed figure carries, the
# figure is raised to the minimum entitlement for that width (v10 R5), never lowered.
$r = $fx->(own_vp => 3, step_vp => 5, current_ent => 3.00, current_vp => 6);
is_deeply([ $r->{Applied}, $r->{Pair}{Ent}, $r->{Pair}{VP}, $r->{TargetEnt}, $r->{Width} ], [1, 0.15, 3, 0.15, 3],
          'credible peaks or run queue needing 3 VPs: 0.10 carries 2, so 0.15 on 3 VPs, the minimum for that width');
is_deeply($r->{Raised}, { From => 0.10, To => 0.15, VPs => 3 }, 'the raise is recorded with the width that asked for it');
$r = $fx->(own_vp => 4, step_vp => 4, current_ent => 2.00, current_vp => 4);
is_deeply([ $r->{Applied}, $r->{Pair}{Ent}, $r->{Pair}{VP}, $r->{Raised}{To} ], [1, 0.20, 4, 0.20], 'a node whose workload needs 4 VPs: 0.20 on 4');
$r = $fx->(own_vp => 3, step_vp => 2, current_ent => 0.50, current_vp => 2);
is_deeply([ $r->{Applied}, $r->{Pair}{Ent}, $r->{Pair}{VP}, $r->{Pair}{ReviewVP}, $r->{TargetEnt} ], [1, 0.10, 2, 3, 0.15],
          'more VPs than installed stay a review: 0.10 on the 2 installed this cycle, 0.15 at the target width of 3');
$r = UUT::_ha_fixed_standby_resolve({ fixed => 0.15, safety_state => 'CLEAR', own_vp => 3, step_vp => 3, current_ent => 1.50, current_vp => 4 });
is_deeply([ $r->{Applied}, $r->{Pair}{Ent}, $r->{Pair}{VP} ], [1, 0.15, 3], 'a fixed figure that carries the workload\'s width is set on it');
ok(!defined $r->{Raised}, 'and is not marked raised');
$r = UUT::_ha_fixed_standby_resolve({ fixed => 0.10, safety_state => 'BLOCK', safety_reasons => 'material RunQ/workload pressure is present',
                                      own_vp => 3, step_vp => 6, current_ent => 3.00, current_vp => 6 });
is_deeply([ $r->{Applied}, $r->{Kind} ], [0, 'safety'], 'a VP reduction held back for safety is not overridden by a raise: not applied');
$r = $fx->(own_vp => 1, step_vp => 1, current_ent => 0.05, current_vp => 1);
is_deeply([ $r->{Applied}, $r->{Pair}{Ent}, $r->{Pair}{VP} ], [1, 0.10, 1], 'an override, not a ceiling: below the fixed figure the entitlement is raised to it');
$r = $fx->(own_vp => 2, step_vp => 1, current_ent => 0.50, current_vp => 1);
is_deeply([ $r->{Applied}, $r->{Pair}{VP}, $r->{Pair}{ReviewVP} ], [1, 1, 2], 'more VPs than installed on evidence alone stay a review, as for any LPAR');
$r = UUT::_ha_fixed_standby_resolve({ fixed => 2.50, safety_state => 'CLEAR', own_vp => 1, step_vp => 1, current_ent => 0.50, current_vp => 1 });
is_deeply([ $r->{Applied}, $r->{Pair}{Ent}, $r->{Pair}{VP} ], [1, 2.50, 3], 'a fixed figure wider than the VPs: VPs added to carry it');
$r = UUT::_ha_fixed_standby_resolve({ fixed => 2.50, safety_state => 'CLEAR', own_vp => 1, step_vp => 1, current_ent => 0.50, current_vp => 1, pool_size => 2 });
is_deeply([ $r->{Applied}, $r->{Kind} ], [0, 'pool'], 'a fixed figure above the pool\'s size is not applied');
$r = $fx->(own_vp => undef, step_vp => 3, current_ent => 1.50, current_vp => 4);
is_deeply([ $r->{Applied}, $r->{Kind} ], [0, 'evidence'], 'no VP requirement from the workload: insufficient evidence, not applied');
$r = $fx->(own_vp => 1, step_vp => 1, current_ent => undef, current_vp => undef);
is_deeply([ $r->{Applied}, $r->{Kind} ], [0, 'evidence'], 'no installed pair: not applied');

# --- The staging guard of ordinary sizing is kept; the exception is the fixed figure only ----
# Ordinary sizing is coordinated: entitlement and VPs may both come down in one cycle. The staging
# guard is one of its safeguards and is not entitlement preservation. (The coordinated change itself
# is traced end to end in stage1_reduction_test.py.)
my $ordinary = UUT::_resolve_current_cycle_pair({ target_ent => 0.10, target_vp => 1, step_vp => 3, current_ent => 3.00, current_vp => 4 });
is_deeply([ $ordinary->{Ent}, $ordinary->{VP}, $ordinary->{Status} ], [1.01, 3, 'STAGED'],
          'ordinary staged reduction 4 -> 3 VPs towards 1: unchanged (the entitlement cut stops at 1.01)');
ok((grep { $_ eq 'RATIO_GUARD' } @{ $ordinary->{Binding} }), 'and the staging guard is named as what shaped it');
$ordinary = UUT::_resolve_current_cycle_pair({ target_ent => 0.10, target_vp => 2, step_vp => 14, current_ent => 4.00, current_vp => 15 });
is_deeply([ $ordinary->{Ent}, $ordinary->{VP} ], [3.47, 14], 'an over-wide ordinary LPAR (15 VPs on 4.00): today\'s ratio 3.75 is kept, as before');
$ordinary = UUT::_resolve_current_cycle_pair({ target_ent => 0.10, target_vp => 1, step_vp => 1, current_ent => 0.50, current_vp => 1 });
is_deeply([ $ordinary->{Ent}, $ordinary->{VP} ], [0.10, 1], 'a one-VP LPAR has no narrower step: a small entitlement is not raised for a ratio');

# --- The planning action ------------------------------------------------------------
$r = $fx->(own_vp => 1, step_vp => 6, current_ent => 6.00, current_vp => 7);
my $text = join(' ', grep { $_ ne '' } UUT::_ha_fixed_standby_action({ primary => 'dbnode1', roleSource => 'inferred', fixed => 0.10, fixedSource => 'mgsys',
    ownEnt => 0.30, resolved => $r, currentEnt => 6.00, currentVP => 7, poolId => 0, primaryEnt => 12 }));
like($text, qr/^PowerHA standby for dbnode1 \(inferred\): fixed standby entitlement 0\.10 \(its managed system's default\)\. Its own workload needs 0\.30, above the standby allocation\./,
     'the row names the policy, its source, and the own-workload requirement above it');
like($text, qr/The workload supports fewer VPs; the previous limit came from preserving installed entitlement\. Entitlement and VPs are assessed together\./,
     'a pure transition constraint is explained as such');
like($text, qr/entitlement 6\.00 to 0\.10/, 'the entitlement change');
like($text, qr/VPs 7 to 1/, 'the VP change');
like($text, qr/At failover it needs up to 12\.00 entitlement; capacity at takeover is arranged outside nFit and is not verified\.$/, 'the failover figure is unchanged');
unlike($text, qr/can carry|sufficient for takeover/i, 'nothing says the standby can take the load at the fixed figure');
$r = $fx->(own_vp => 1, step_vp => 1, current_ent => 0.10, current_vp => 1);
$text = join(' ', grep { $_ ne '' } UUT::_ha_fixed_standby_action({ primary => 'dbnode1', roleSource => 'configured', fixed => 0.10, fixedSource => 'lpar',
    ownEnt => 0.05, resolved => $r, currentEnt => 0.10, currentVP => 1, poolId => 0 }));
like($text, qr/\(its own setting in nfit\.vms\.cfg\)\. Its own workload needs 0\.05\. /, 'own workload below the fixed figure: stated without "above"');
unlike($text, qr/previous limit/, 'no transition sentence where nothing was held back');
like($text, qr/Capacity at takeover is arranged outside nFit and is not verified\.$/, 'without the primary\'s target in this run, the standing sentence only');
$r = $fx->(own_vp => 1, step_vp => 2, current_ent => 1.50, current_vp => 3, safety_state => 'CAUTION', safety_reasons => 'positive growth adjustment 0.20 cores');
$text = join(' ', grep { $_ ne '' } UUT::_ha_fixed_standby_action({ primary => 'dbnode1', roleSource => 'inferred', fixed => 0.10, fixedSource => 'global',
    ownEnt => 0.30, resolved => $r, currentEnt => 1.50, currentVP => 3, poolId => 0 }));
like($text, qr/The VP reduction is limited this cycle \(CAUTION: positive growth adjustment 0\.20 cores\)\./, 'a limited VP reduction names the verdict and its evidence');
$r = $fx->(own_vp => 3, step_vp => 5, current_ent => 3.00, current_vp => 6);
$text = join(' ', grep { $_ ne '' } UUT::_ha_fixed_standby_action({ primary => 'dbnode1', roleSource => 'inferred', fixed => 0.10, fixedSource => 'mgsys',
    ownEnt => 0.12, resolved => $r, currentEnt => 3.00, currentVP => 6, poolId => 0 }));
like($text, qr/^PowerHA standby for dbnode1 \(inferred\): fixed standby entitlement 0\.10 \(its managed system's default\), raised to 0\.15, the minimum entitlement for a width of 3 VPs\. Its own workload needs 0\.12\. /,
     'a raise is stated as the minimum entitlement for the VP width, and the own requirement is compared with the raised figure');
unlike($text, qr/0\.05/, 'the per-VP constant is not quoted in the action');
is(UUT::_ha_fixed_raised_text(undef), '', 'no raise, no clause');
is(UUT::_ha_fixed_raised_text({ From => 0.05, To => 0.05, VPs => 1 }), ', raised to 0.05, the minimum entitlement for a width of 1 VP', 'one VP: singular');
is(UUT::_ha_fixed_not_applied_text(0.10, 'mgsys', 'its own workload needs 3 VPs and 0.10 carries at most 2 (0.05 processors per VP)'),
   'Fixed standby entitlement 0.10 (its managed system\'s default) not applied: its own workload needs 3 VPs and 0.10 carries at most 2 (0.05 processors per VP). '
   . 'The recommendation follows this node\'s workload.', 'not applied: said on the node\'s ordinary row, with the actual cause');

# --- Sustained workload observed: each node on its own ---------------------------------
# PhysC, 15-minute blocks (median of the minute values, 80% coverage), in the node's profile hours and
# its current role period: 0.20 cores or more for two hours without a break, on two distinct days.
my $day = 96;                                   # blocks in a day
my $series = sub
{
    my ($n, $base, %busy) = @_;                 # block index => PhysC level; everything else at the base level
    return [ map { my $c = $busy{$_} // $base; { c_med => $c, c_cov => 1, b_med => $c * 0.5, b_cov => 1 } } (0 .. $n - 1) ];
};
my $run = sub { my ($start, $blocks, $lvl) = @_; return map { ($start + $_ => $lvl) } (0 .. $blocks - 1); };
my $w = UUT::_ha_sustained_workload($series->(5 * $day, 0.05, $run->(40, 8, 0.20), $run->(2 * $day + 40, 8, 0.45)), 0, 0, undef, undef);
is_deeply([ @$w{qw(Metric Cores Seconds DaysNeeded Days Assessed Observed)} ], ['PhysC', 0.20, 7200, 2, 2, 1, 1],
          '0.20 cores for two hours on two days: sustained workload observed');
is($w->{LongestSeconds}, 7200, 'the duration is elapsed time: eight 15-minute blocks are two hours');
# Each node on its own: a small node beside a large one is judged by what it does, not by its share.
my $small = UUT::_ha_sustained_workload($series->(5 * $day, 0.30), 0, 0, undef, undef);
my $large = UUT::_ha_sustained_workload($series->(5 * $day, 3.00), 0, 0, undef, undef);
is_deeply([ $small->{Observed}, $large->{Observed}, $small->{Days} ], [1, 1, 5], 'unequal nodes that both work: observed on each (0.30 beside 3.00)');
# A quiet standby: housekeeping at 0.05, a monitoring spike every hour, and a daily job of an hour and three quarters.
my %spikes = map { ($_ * 4 => 0.30) } (0 .. 5 * 24 - 1);
my %jobs = map { $run->($_ * $day + 20, 7, 0.40) } (0 .. 4);
$w = UUT::_ha_sustained_workload($series->(5 * $day, 0.05, %spikes, %jobs), 0, 0, undef, undef);
is_deeply([ @$w{qw(Days Observed Assessed)} ], [0, 0, 1], 'a quiet standby with hourly monitoring spikes and a daily job under two hours: not observed');
is($w->{LongestSeconds}, 6300, 'its longest run is reported (an hour and three quarters)');
$w = UUT::_ha_sustained_workload($series->(5 * $day, 0.05, $run->(40, 8, 0.25)), 0, 0, undef, undef);
is_deeply([ @$w{qw(Days Observed)} ], [1, 0], 'one day only: not observed');
$w = UUT::_ha_sustained_workload($series->(5 * $day, 0.05, $run->(10, 8, 0.25), $run->(30, 8, 0.25), $run->(60, 8, 0.25)), 0, 0, undef, undef);
is_deeply([ @$w{qw(Days Observed)} ], [1, 0], 'several runs on the same day are one day');
$w = UUT::_ha_sustained_workload($series->(5 * $day, 0.05, $run->(40, 8, 0.19), $run->($day + 40, 8, 0.19)), 0, 0, undef, undef);
is($w->{Observed}, 0, 'just below the level: not observed');
# Nothing is bridged: a thinly sampled block ends the run.
my $gappy = $series->(5 * $day, 0.05, $run->(40, 8, 0.30), $run->($day + 40, 8, 0.30));
$gappy->[$day + 43]{c_cov} = 0.5;
$w = UUT::_ha_sustained_workload($gappy, 0, 0, undef, undef);
is_deeply([ @$w{qw(Days Observed)} ], [1, 0], 'a block with too few samples ends a run: missing data is not made into activity');
# Profile hours. The same two hours count in general (all hours) and in online hours (08:00 to 17:00);
# hours outside the profile are not read, and a run is not carried across them.
my $online = sub { my ($t) = @_; my $m = int(($t % 86400) / 60); return ($m >= 480 && $m < 1020) ? 1 : 0; };
my $midday = $series->(5 * $day, 0.05, $run->(40, 8, 0.30), $run->($day + 40, 8, 0.30));            # 10:00 to 12:00
is_deeply([ UUT::_ha_sustained_workload($midday, 0, 0, undef, undef)->{Observed}, UUT::_ha_sustained_workload($midday, 0, 0, $online, undef)->{Observed} ],
          [1, 1], 'two hours at midday count under general and under online hours alike');
my $night = $series->(5 * $day, 0.05, $run->(8, 8, 0.30), $run->($day + 8, 8, 0.30));                # 02:00 to 04:00
is_deeply([ UUT::_ha_sustained_workload($night, 0, 0, undef, undef)->{Observed}, UUT::_ha_sustained_workload($night, 0, 0, $online, undef)->{Observed} ],
          [1, 0], 'two hours at night count in general hours and are outside online hours');
my $evening = $series->(5 * $day, 0.05, $run->(64, 8, 0.30), $run->($day + 64, 8, 0.30));            # 16:00 to 18:00
$w = UUT::_ha_sustained_workload($evening, 0, 0, $online, undef);
is_deeply([ $w->{Observed}, $w->{LongestSeconds} ], [0, 3600], 'a run that leaves the online hours counts only as far as they go (one hour of two)');
my $quiet_g = UUT::_ha_sustained_workload($midday, 0, 0, undef, undef);
my $quiet_o = UUT::_ha_sustained_workload($midday, 0, 0, $online, undef);
cmp_ok($quiet_g->{Blocks}, '>', $quiet_o->{Blocks}, 'general hours read more blocks than online hours');
is($quiet_g->{Days}, $quiet_o->{Days}, 'and the extra quiet hours do not dilute the finding: the same two days');
# The current role period only: a node that was active and has been quiet since the handover.
$w = UUT::_ha_sustained_workload($series->(5 * $day, 0.05, $run->(0, 2 * $day, 4.0)), 0, 2 * $day, undef, undef);
is_deeply([ @$w{qw(Days Observed Since)} ], [0, 0, 2 * $day * 900], 'a failover followed by a quiet standby: its time as the active node does not count');
$w = UUT::_ha_sustained_workload($series->(5 * $day, 0.05, $run->(0, 2 * $day, 4.0), $run->(3 * $day, 8, 0.6), $run->(4 * $day, 8, 0.6)), 0, 2 * $day, undef, undef);
is($w->{Observed}, 1, 'and one that kept working after the handover: observed');
# Missing or coarse evidence: not assessed, which is not a finding either way.
my $coarse = [ map { { c_med => 2.0, c_cov => 0.2, b_med => 1.0, b_cov => 0.2 } } 1 .. 3 * $day ];    # a sample every five minutes
$w = UUT::_ha_sustained_workload($coarse, 0, 0, undef, undef);
is_deeply([ @$w{qw(Assessed Observed Blocks)} ], [0, 0, 0], 'coarse sampling: no block reaches the coverage, the node is not assessed');
like(UUT::_ha_workload_text({ %$w, Hours => 'none' }), qr/^not assessed: no 15-minute block of all hours since 01 Jan 1970 holds enough samples/, 'and the text says so');
$w = UUT::_ha_sustained_workload([], 0, 0, undef, undef);
is_deeply([ @$w{qw(Assessed Observed)} ], [0, 0], 'no samples: not assessed');
# PhysB is put through the same test and reported beside it; PhysC decides.
$w = UUT::_ha_sustained_workload($series->(5 * $day, 0.05, $run->(40, 8, 0.30), $run->($day + 40, 8, 0.30)), 0, 0, undef, undef);
is_deeply([ $w->{Observed}, $w->{PhysB}{Days}, $w->{PhysB}{Observed} ], [1, 0, 0], 'PhysC 0.30 with PhysB 0.15: observed on PhysC; the PhysB result is shown apart');
my $no_b = [ map { { c_med => 0.30, c_cov => 1, b_med => undef, b_cov => 0 } } 1 .. 3 * $day ];
$w = UUT::_ha_sustained_workload($no_b, 0, 0, undef, undef);
is_deeply([ $w->{Observed}, $w->{PhysB} ], [1, undef], 'without PhysB the finding stands on PhysC, and PhysB is stated as not collected');
# The settings are policy values and can be set.
$w = UUT::_ha_sustained_workload($series->(6 * $day, 0.05, map { $run->($_ * $day + 40, 4, 0.60) } (0 .. 3)), 0, 0, undef, { Cores => 0.50, Seconds => 3600, Days => 4 });
is_deeply([ @$w{qw(Cores Seconds DaysNeeded Days Observed)} ], [0.50, 3600, 4, 4, 1], 'other settings: 0.50 cores for one hour on four days');
$w = UUT::_ha_sustained_workload($series->(6 * $day, 0.05, map { $run->($_ * $day + 40, 4, 0.60) } (0 .. 2)), 0, 0, undef, { Cores => 0.50, Seconds => 3600, Days => 4 });
is($w->{Observed}, 0, 'and three days are then not enough');
# Wording.
$w = UUT::_ha_sustained_workload($series->(5 * $day, 0.05, $run->(40, 8, 0.20), $run->(2 * $day + 40, 12, 0.45)), 0, 0, undef, undef);
@$w{qw(Hours Period)} = ('online', 'role');
my $said = UUT::_ha_workload_text($w);
is($said, 'PhysC at 0.20 cores or more (15-minute medians) for 2 hours or longer without a break on 2 days; 2 needed; longest run 3 hours; '
   . 'its profile hours (online), its current role period from 01 Jan 1970; PhysB by the same test: 1 day', 'the evidence names metric, level, duration, days, hours and period');
is(UUT::_ha_workload_veto_text('fixed standby entitlement 0.10 (its managed system\'s default)', $w, 1),
   'Workload-bearing node; idle-standby sizing not applied. Recommendation follows this node\'s workload. '
   . 'Not applied: fixed standby entitlement 0.10 (its managed system\'s default). '
   . 'The comparison of the two nodes reads this node as the standby: kept as a diagnostic, not used for its sizing. Evidence: ' . $said . '. '
   . 'Sustained workload is observed on both nodes of this cluster in this period. Which node owns the resource groups is '
   . 'not verified, and no takeover requirement is stated.',
   'the row of an inferred standby with sustained workload: the sizing decision, the role reading as a diagnostic, no claim about resource groups');
my $one = UUT::_ha_workload_veto_text('standby share (25% of the target of dbnode1, the [GLOBAL] default)', $w, 0);
unlike($one, qr/both nodes/, 'one node only: no statement about the pair');
like($one, qr/Not applied: standby share \(25% of the target of dbnode1, the \[GLOBAL\] default\)\./, 'the same sentence names a share that is not laid under the node');
unlike($one, qr/failover|takeover/i, 'and states no takeover requirement');

# --- Standby VP width (standby_vps; 14 December 2026) -----------------------------------
# A standby with fewer VPs than its primary cannot run the primary's workload at takeover until VPs are added.
# match_primary (the default) keeps the primary's VPs at the same stage; own keeps the B13 behaviour above.
{
    my $pol = UUT::_ha_standby_policy($pair_of->({ act => 'active', sb => 'standby' }, { sb => 'FRAME_B', act => 'FRAME_A' }), $of);
    is_deeply([ $pol->{Width}, $pol->{Source}{standby_vps} ], [ 'match_primary', 'built-in' ], 'standby_vps: match_primary by the built-in default');
    local $mgsys{FRAME_B}{standby_vps} = 'own';
    $pol = UUT::_ha_standby_policy($pair_of->({ act => 'active', sb => 'standby' }, { sb => 'FRAME_B', act => 'FRAME_A' }), $of);
    is_deeply([ $pol->{Width}, $pol->{Source}{standby_vps} ], [ 'own', 'mgsys' ], 'standby_vps = own from the standby\'s managed system, with its source');
    local $lpar{sb}{standby_vps} = 'match_primary';
    $pol = UUT::_ha_standby_policy($pair_of->({ act => 'active', sb => 'standby' }, { sb => 'FRAME_B', act => 'FRAME_A' }), $of);
    is_deeply([ $pol->{Width}, $pol->{Source}{standby_vps} ], [ 'match_primary', 'lpar' ], 'the LPAR\'s own setting comes first');

    # The width: the primary's VPs of this cycle and at target, from its plan.
    my $w = UUT::_ha_takeover_width({ policy => 'match_primary', primary => { Source => 'run', VP => 5, CycleVP => 6, InstalledVP => 6 }, current_vp => 7 });
    is_deeply([ @$w{qw(Policy Basis Cycle Target PrimaryCycle PrimaryTarget PrimaryInstalled)} ], [ 'match_primary', 'plan', 6, 5, 6, 5, 6 ],
              'match_primary: this cycle against the primary\'s VPs of this cycle, the target against its target VPs');
    my $own_w = UUT::_ha_takeover_width({ policy => 'own', primary => { Source => 'run', VP => 5, CycleVP => 6 }, current_vp => 7 });
    is_deeply([ @$own_w{qw(Policy Basis Cycle Target PrimaryCycle PrimaryTarget)} ], [ 'own', 'own', undef, undef, 6, 5 ],
              'own: no width is laid under the standby; the primary\'s VPs are kept for the report');
    is(UUT::_ha_takeover_width({ policy => 'match_primary', primary => { Source => 'cycle', VP => 5, InstalledVP => 8 }, current_vp => 7 })->{Cycle}, 8,
       'a primary without a pair for this cycle stays on its installed VPs');
    # No plan of the primary: the width is not guessed.
    my $inst = UUT::_ha_takeover_width({ policy => 'match_primary', primary => { Source => 'installed', VP => 8, Reason => 'not analysed' }, current_vp => 4 });
    is_deeply([ @$inst{qw(Basis Cycle Target PrimaryInstalled Reason)} ], [ 'installed', 4, 4, 8, 'not analysed' ],
              'no plan of the primary: the standby\'s VPs are not reduced, and not increased to the primary\'s installed VPs');
    is_deeply([ @{ UUT::_ha_takeover_width({ policy => 'match_primary', primary => { Source => 'installed', VP => 2 }, current_vp => 4 }) }{qw(Basis Cycle Target)} ],
              [ 'installed', 2, 2 ], 'nor reduced below the primary\'s installed VPs where it has fewer');
    is_deeply([ @{ UUT::_ha_takeover_width({ policy => 'match_primary', primary => undef, current_vp => 4 }) }{qw(Basis Cycle Target)} ], [ 'none', 4, 4 ],
              'nothing known of the primary: the VPs are not reduced');
    is(UUT::_ha_takeover_width({ policy => 'sometimes', primary => { Source => 'run', VP => 3 } })->{Policy}, 'match_primary', 'anything but own is the protective default');

    # The case that prompted the rule: an idle standby on 0.40 and 7 VPs, own width 1 VP, its VP reduction limited to one VP
    # (CAUTION); its primary keeps 6 VPs this cycle and 5 at target.
    my %idle = (fixed => 0.10, own_vp => 1, step_vp => 6, safety_state => 'CAUTION', safety_reasons => 'pool availability UNKNOWN', current_ent => 0.40, current_vp => 7);
    my $before = UUT::_ha_fixed_standby_resolve({ %idle });
    is_deeply([ $before->{Applied}, $before->{Kind} ], [ 0, 'safety' ], 'without a width: 6 VPs are more than 0.10 carries, so the figure is not applied (B13)');
    is_deeply([ @{ UUT::_ha_fixed_standby_resolve({ %idle, match => $own_w }) }{qw(Applied Kind)} ], [ 0, 'safety' ], 'standby_vps = own: the same');
    my $m = UUT::_ha_fixed_standby_resolve({ %idle, match => $w });
    is_deeply([ $m->{Applied}, $m->{Pair}{Ent}, $m->{Pair}{VP}, $m->{TargetEnt}, $m->{Width}, $m->{OwnWidth}, $m->{Matched} ], [ 1, 0.30, 6, 0.25, 5, 1, 1 ],
              'match_primary: 6 VPs this cycle on 0.30, 5 VPs at target on 0.25: the minimum entitlement for the VPs kept');
    is_deeply($m->{Raised}, { From => 0.10, To => 0.25, VPs => 5 }, 'the fixed 0.10 is raised to the minimum for the target width');
    is_deeply($m->{CycleMinimum}, { Ent => 0.30, VPs => 6 }, 'and this cycle\'s extra VP needs 0.30, said apart');
    is($m->{Pair}{ReviewVP}, undef, 'no VP increase is left for review');
    # Clear evidence: the VPs stop at the primary's, not at the workload's 1 VP.
    my $c = UUT::_ha_fixed_standby_resolve({ fixed => 0.10, own_vp => 1, step_vp => 3, safety_state => 'CLEAR', current_ent => 1.50, current_vp => 4,
        match => UUT::_ha_takeover_width({ policy => 'match_primary', primary => { Source => 'cycle', VP => 4, CycleVP => 4 }, current_vp => 4 }) });
    is_deeply([ $c->{Applied}, $c->{Pair}{Ent}, $c->{Pair}{VP}, $c->{TargetEnt}, $c->{Width}, $c->{Matched}, $c->{Transition} ], [ 1, 0.20, 4, 0.20, 4, 1, 0 ],
              'a primary on 4 VPs: the standby keeps 4 on 0.20, no VP is removed');
    # A primary wider than the standby is installed: the increase is what a takeover needs, and is applied.
    my $up = UUT::_ha_fixed_standby_resolve({ fixed => 0.10, own_vp => 1, step_vp => 1, safety_state => 'CLEAR', current_ent => 0.10, current_vp => 1,
        match => UUT::_ha_takeover_width({ policy => 'match_primary', primary => { Source => 'run', VP => 3, CycleVP => 3 }, current_vp => 1 }) });
    is_deeply([ $up->{Applied}, $up->{Pair}{Ent}, $up->{Pair}{VP}, $up->{TargetEnt}, $up->{Width}, $up->{Matched} ], [ 1, 0.15, 3, 0.15, 3, 1 ],
              'fewer VPs installed than the primary has: raised to 3 VPs on 0.15 in this cycle');
    # The primary's own VP increase is under review: the standby follows it stage by stage.
    my $rev = UUT::_ha_fixed_standby_resolve({ fixed => 0.10, own_vp => 1, step_vp => 2, safety_state => 'CLEAR', current_ent => 0.20, current_vp => 2,
        match => UUT::_ha_takeover_width({ policy => 'match_primary', primary => { Source => 'run', VP => 4, CycleVP => 2 }, current_vp => 2 }) });
    is_deeply([ $rev->{Pair}{Ent}, $rev->{Pair}{VP}, $rev->{Pair}{ReviewVP}, $rev->{TargetEnt}, $rev->{Width} ], [ 0.10, 2, 4, 0.20, 4 ],
              'a primary on 2 VPs this cycle with 4 at target: the standby keeps 2 now, and its 4 are a review as the primary\'s are');
    like(UUT::_current_cycle_action_text($rev->{Pair}, 0.20, 2, 0), qr/Review a VP increase to 4 \(the VP target of its primary, which is under review\)\./,
         'and the review names its reason: not this node\'s run-queue or peak evidence');
    # No plan of the primary: nothing is reduced below what stands in, nothing is increased.
    my $unk = UUT::_ha_fixed_standby_resolve({ fixed => 0.10, own_vp => 1, step_vp => 3, safety_state => 'CLEAR', current_ent => 1.50, current_vp => 4, match => $inst });
    is_deeply([ $unk->{Applied}, $unk->{Pair}{Ent}, $unk->{Pair}{VP}, $unk->{Width} ], [ 1, 0.20, 4, 4 ], 'width not known: the installed VPs are kept, on the minimum they need');
    # A standby as wide as its primary by its own workload: the width changes nothing.
    my $wide = UUT::_ha_fixed_standby_resolve({ fixed => 0.10, own_vp => 2, step_vp => 2, safety_state => 'CLEAR', current_ent => 1.00, current_vp => 2,
        match => UUT::_ha_takeover_width({ policy => 'match_primary', primary => { Source => 'run', VP => 2, CycleVP => 2 }, current_vp => 2 }) });
    is_deeply([ $wide->{Pair}{Ent}, $wide->{Pair}{VP}, $wide->{Matched}, $wide->{Raised} ], [ 0.10, 2, 0, undef ], 'already as wide as its primary: the fixed figure as it is');

    # A standby on a share of its primary: the width under its target and under this cycle's VP step.
    my $st = UUT::_ha_widen_target(UUT::_ha_standby_target(0.12, 1, 2.40, 0.25), $w);
    is_deeply([ @$st{qw(TargetEnt TargetVP OwnVP WidthBinds)}, $st->{MinimumBinds} ], [ 0.60, 5, 1, 1, undef ], 'share standby: 5 VPs at target; the floor of 0.60 already carries them');
    $st = UUT::_ha_widen_target(UUT::_ha_standby_target(0.05, 1, 0.60, 0.25), $w);
    is_deeply([ @$st{qw(Floor TargetEnt TargetVP MinimumBinds)} ], [ 0.15, 0.25, 5, 1 ], 'a floor below the minimum for the width: the entitlement is the minimum (0.05 a VP)');
    $st = UUT::_ha_widen_target(UUT::_ha_standby_target(0.12, 6, 2.40, 0.25), $w);
    is_deeply([ @$st{qw(TargetVP OwnVP WidthBinds)} ], [ 6, 6, 0 ], 'own workload already wider: unchanged');
    is_deeply(UUT::_ha_widen_target(UUT::_ha_standby_target(0.12, 1, 2.40, 0.25), $own_w)->{TargetVP}, 1, 'standby_vps = own: unchanged');
    is_deeply([ UUT::_ha_cycle_step(3, 4, $w) ], [ 6, 3 ], 'this cycle\'s VP step: the primary\'s 6, above the installed 4');
    is_deeply([ UUT::_ha_cycle_step(undef, 4, $inst) ], [ 4, 4 ], 'without a step the installed VPs stand, and a floor below them changes nothing');
    is_deeply([ UUT::_ha_cycle_step(3, 4, $own_w) ], [ 3, 3 ], 'own: the step as it was');
    is_deeply([ UUT::_ha_cycle_step(3, 4, undef) ], [ 3, 3 ], 'no width: the step as it was');

    # What the row says.
    is(UUT::_ha_width_text({ width => $w, primary => 'dbnode1', cycleVP => 6, targetVP => 5, ownVP => 1, currentVP => 7, matched => 1 }),
       'Standby VPs (standby_vps = match_primary): keeps 6 VPs this cycle and 5 VPs at target to match its primary dbnode1 (6 and 5); its own sizing gives 1 VP.',
       'the width, its source and what the node itself needs');
    like(UUT::_ha_width_text({ width => $w, primary => 'dbnode1', cycleVP => 6, targetVP => 5, ownVP => 1, currentVP => 2, matched => 1 }),
         qr/gives 1 VP\. The VP increase is for takeover: check that the profile's maximum VPs allow it\.$/, 'an increase above the installed VPs names its reason and the profile maximum');
    is(UUT::_ha_width_text({ width => $w, primary => 'dbnode1', cycleVP => 8, targetVP => 8, ownVP => 8, currentVP => 8, matched => 0 }), '', 'nothing where the width changed nothing');
    is(UUT::_ha_width_text({ width => $own_w, primary => 'dbnode1', cycleVP => 1, targetVP => 1, ownVP => 1, currentVP => 4 }),
       'Standby VPs (standby_vps = own): it keeps 1 VP this cycle and 1 VP at target; its primary dbnode1 has 6 and 5. The VPs it lacks must be added at takeover.',
       'own: a standby narrower than its primary says what a takeover needs');
    is(UUT::_ha_width_text({ width => $own_w, primary => 'dbnode1', cycleVP => 6, targetVP => 6, ownVP => 6, currentVP => 6 }), '', 'own, and not narrower: nothing');
    is(UUT::_ha_width_text({ width => $inst, primary => 'dbnode1', cycleVP => 4, targetVP => 4, currentVP => 4 }),
       'Standby VPs (standby_vps = match_primary): the VPs of dbnode1 are not known from a plan (not analysed); its VPs are not reduced, and not increased to the primary\'s installed 8. Takeover width not verified.',
       'no plan of the primary: said, with what is kept');
    like(UUT::_ha_width_text({ width => $inst, primary => 'dbnode1', cycleVP => 4, targetVP => 4, currentVP => 4, pending => 1 }),
         qr/^Provisional: its VPs are matched to those of dbnode1 when the planning cycle is finalised \(standby_vps = match_primary\); until then its VPs are not reduced/,
         'in a planning cycle: provisional until the finalisation');
    is(UUT::_ha_width_text({ width => undef }), '', 'no width, no text');

    # The action of a fixed standby with the width.
    my $act = join(' ', grep { defined $_ && $_ ne '' } UUT::_ha_fixed_standby_action({ primary => 'dbnode1', roleSource => 'inferred', fixed => 0.10, fixedSource => 'mgsys',
        ownEnt => 0.09, resolved => $m, currentEnt => 0.40, currentVP => 7, poolId => 0, primaryEnt => 1.80, primaryVP => 5, width => $w }));
    like($act, qr/fixed standby entitlement 0\.10 \(its managed system's default\), raised to 0\.25, the minimum entitlement for a width of 5 VPs\./, 'the action: the figure and its raise');
    like($act, qr/Standby VPs \(standby_vps = match_primary\): keeps 6 VPs this cycle and 5 VPs at target to match its primary dbnode1 \(6 and 5\); its own sizing gives 1 VP\./, 'the width');
    like($act, qr/Reduce VPs 7 to 6, then reduce entitlement 0\.40 to 0\.30\..* The 6 VPs of this cycle need at least 0\.30 entitlement \(0\.05 a VP\)\./, 'this cycle\'s pair and why it is above the target');
    like($act, qr/At failover it needs up to 1\.80 entitlement and 5 VPs; capacity at takeover is arranged outside nFit and is not verified\.$/, 'the failover figure with the VPs');
    unlike(join(' ', grep { defined $_ && $_ ne '' } UUT::_ha_fixed_standby_action({ primary => 'dbnode1', roleSource => 'inferred', fixed => 0.10, fixedSource => 'mgsys',
        ownEnt => 0.09, resolved => $wide, currentEnt => 1.00, currentVP => 2, poolId => 0, primaryEnt => 1.80 })), qr/Standby VPs| and \d+ VPs;/,
        'without a width the action is as it was');

    # The row's tags, from the role result or from the saved plan.
    is_deeply([ UUT::_ha_width_tags({ Width => $w, Matched => 1 }) ], ['[STANDBY_VPS_MATCHED]'], 'tag: the width set the VPs');
    is_deeply([ UUT::_ha_width_tags({ Width => $inst, Matched => 0 }) ], ['[STANDBY_VPS_UNKNOWN]'], 'tag: the primary\'s plan is not known');
    is_deeply([ UUT::_ha_width_tags({ Width => $own_w }) ], [], 'own: no tag');
    is_deeply([ UUT::_ha_width_tags({ standbyVPs => { policy => 'match_primary', basis => 'plan', matched => 1 } }) ], ['[STANDBY_VPS_MATCHED]'], 'the same from the plan record');
    is_deeply([ UUT::_ha_width_tags({ standbyVPs => { policy => 'match_primary', basis => 'plan', matched => 0 } }) ], [], 'matched false in the plan: none');
    is_deeply([ UUT::_ha_width_tags({ Source => 'HA_HOLD' }) ], [], 'a node without a width: none');
    my %rec = UUT::_ha_width_record($w, 'mgsys', 1, 1);
    is_deeply([ @{ $rec{standbyVPs} }{qw(policy source basis primaryCycleVPs primaryTargetVPs ownTargetVPs)}, ($rec{standbyVPs}{matched} ? 1 : 0) ],
              [ 'match_primary', 'mgsys', 'plan', 6, 5, 1, 1 ], 'the plan record of the width');
    is_deeply([ UUT::_ha_width_record(undef) ], [], 'none without a width');

    # Whose standby a node is under a fixed entitlement, applied or not (D-062b).
    is_deeply([ UUT::_fixed_standby_primary({ role => { type => 'haStandbyFixed', primary => 'p' } }) ], [ 'p', 1 ], 'applied: from its role');
    is_deeply([ UUT::_fixed_standby_primary({ standbyPolicy => { type => 'fixed', applied => 0, primary => 'p', notApplied => { kind => 'safety' } } }) ], [ 'p', 0 ],
              'not applied for a limited VP reduction: still the standby of its primary');
    is_deeply([ UUT::_fixed_standby_primary({ standbyPolicy => { type => 'fixed', applied => 0, primary => 'p', notApplied => { kind => 'workload' } } }) ], [],
              'a workload-bearing node has no stated takeover requirement');
    is_deeply([ UUT::_fixed_standby_primary({ standbyPolicy => { type => 'share', applied => 0, primary => 'p', notApplied => { kind => 'workload' } } }) ], [], 'nor a share that is not applied');
    is_deeply([ UUT::_fixed_standby_primary({ role => { type => 'haStandby', primary => 'p' } }) ], [], 'a standby on a share is read from its own role');
    is_deeply([ UUT::_fixed_standby_primary({}) ], [], 'an ordinary LPAR: none');
}

# --- v10-p3 review (14 December 2026) -------------------------------------------------------
{
    # A standby on 2 VPs whose primary is on 1 VP this cycle and 2 at target: not reduced to 1 and raised again later.
    my $w = UUT::_ha_takeover_width({ policy => 'match_primary', primary => { Source => 'cycle', VP => 2, CycleVP => 1 }, current_vp => 2 });
    is_deeply([ UUT::_ha_cycle_step(1, 2, $w, 2) ], [ 2, 1 ], 'no VP is removed below the standby\'s target width: 2 kept, not 2 to 1 to 2');
    is_deeply([ UUT::_ha_cycle_step(1, 4, $w, 2) ], [ 2, 1 ], 'a reduction stops at the target width');
    is_deeply([ UUT::_ha_cycle_step(1, 1, $w, 2) ], [ 1, 1 ], 'nor does the target width raise this cycle above the primary\'s VPs and the installed ones');
    is_deeply([ UUT::_ha_cycle_step(1, 2, UUT::_ha_takeover_width({ policy => 'own', primary => { Source => 'cycle', VP => 2, CycleVP => 1 } }), 2) ], [ 1, 1 ],
              'own: the step of its own sizing, as before');
    # Without the primary's plan the VPs are held, not matched: one tag, unknown.
    my $inst = UUT::_ha_takeover_width({ policy => 'match_primary', primary => { Source => 'installed', VP => 8 }, current_vp => 20 });
    is_deeply([ UUT::_ha_width_tags({ Width => $inst, Matched => 1 }) ], ['[STANDBY_VPS_UNKNOWN]'], 'held at the installed VPs: unknown only, never also matched');
    is_deeply([ UUT::_ha_width_tags({ standbyVPs => { policy => 'match_primary', basis => 'installed', matched => 1 } }) ], ['[STANDBY_VPS_UNKNOWN]'], 'the same from the plan record');
}

done_testing();
