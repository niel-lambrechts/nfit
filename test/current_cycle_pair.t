#!/usr/bin/env perl
# ==============================================================================
# TEST FILE: test/current_cycle_pair.t
# PURPOSE:   Regression cover for _resolve_current_cycle_pair (v10 stage 3.1):
#            the entitlement and VP pair to configure in the current cycle.
#            The live subroutines are extracted from nfit-profile and evaluated
#            in an isolated package, so the assertions run against production
#            source, not a copy.
# USAGE:     perl test/current_cycle_pair.t   (or through dev/run-tests)
# ==============================================================================
use strict;
use warnings;
use Test::More;
use Scalar::Util qw(looks_like_number);

my $SRC = $ENV{NFIT_PROFILE} // '../nfit-profile';
open my $fh, '<', $SRC or die "cannot open $SRC: $!";
my $src = do { local $/; <$fh> };
close $fh;

my $code = '';
for my $name (qw(_resolve_current_cycle_pair _ceil_ratio _current_cycle_action_text _cycle_entitlement_parts_text _coarse_note_text _coarse_review_text
                 _coarse_review_advisories _coarse_review_action _current_cycle_pair_from_results _profile_tier_floor _profile_floor_own _profile_episode_terms _tier_guarantee_floor))
{
    $src =~ /^(sub \Q$name\E\s*\{.*?^\})/ms or die "could not extract $name from $SRC\n";
    $code .= "$1\n\n";
}
my ($min_ent_per_vp) = $src =~ /^my \$MIN_ENT_PER_VP\s*=\s*([0-9.]+);/m or die "MIN_ENT_PER_VP not found\n";
my ($ratio_max)      = $src =~ /^my \$VCPU_RATIO_MAX\s*=\s*([0-9.]+);/m or die "VCPU_RATIO_MAX not found\n";

my $harness = qq{
package UUT;
use Scalar::Util qw(looks_like_number);
our \$FLOAT_EPSILON = 1e-9;
our \$MIN_ENT_PER_VP = $min_ent_per_vp;
our \$VCPU_RATIO_MAX = $ratio_max;
our \$STRUCTURAL_ENT_TOLERANCE = 0.005;
our \%EVIDENCE_INTERVAL = (reviewShare => 0.50);
our \%WIDTH_TRACKERS;
# Stand-ins for what the pair of a derivation reads besides the sizing: no coarse evidence, no width phrase.
sub _coarse_cycle_terms { return (); }
sub _width_review_phrase { return undef; }
# One VP of burst capacity (vp_burst.t covers the rule); a standard run with no evidence tracker here.
our \$apply_seasonality_event;
sub _burst_apply { return; }
sub _review_reason_from_governor { return; }
sub _safe_dig { my (\$h, \@k) = \@_; for my \$k (\@k) { return undef unless (ref(\$h) eq 'HASH'); \$h = \$h->{\$k}; } return \$h; }
} . $code . "\n1;\n";
eval $harness or die "harness eval failed: $@\n";

sub pair
{
    my (%terms) = @_;
    return UUT::_resolve_current_cycle_pair(\%terms);
}

sub check
{
    my ($label, $got, %want) = @_;
    for my $key (sort keys %want)
    {
        my $value = $got->{$key};
        if (ref $want{$key} eq 'ARRAY')
        {
            is_deeply([ sort @{ $value // [] } ], [ sort @{ $want{$key} } ], "$label: $key");
        }
        elsif (defined $want{$key} && looks_like_number($want{$key}) && defined $value && looks_like_number($value))
        {
            ok(abs($value - $want{$key}) < 1e-9, "$label: $key = $want{$key}") or diag("got $value");
        }
        else
        {
            is($value, $want{$key}, "$label: $key");
        }
    }
}

# Every non-held result must be a valid PowerVM pair.
sub valid_pair
{
    my ($label, $got) = @_;
    ok($got->{Ent} <= $got->{VP} + 1e-9 && $got->{Ent} >= $min_ent_per_vp * $got->{VP} - 1e-9,
       "$label: 0.05 x VPs <= ENT <= VPs") or diag("ENT $got->{Ent}, VPs $got->{VP}");
}

my $r;

# Over-wide LPAR, deep cut: the VP step is rate-limited (15 -> 14), and the
# entitlement follows only as far as today's VP:ENT ratio (3.75) allows.
$r = pair(target_ent => 0.10, target_vp => 2, step_vp => 14, current_ent => 4.00, current_vp => 15);
check('deep cut', $r, Ent => 3.47, VP => 14, Status => 'STAGED', Order => 'EITHER',
      Binding => [qw(PLATFORM_MINIMUM RATIO_GUARD)], ReviewVP => undef);
valid_pair('deep cut', $r);

# Entitlement rising beyond the VPs: VPs rise to carry it, VPs first.
$r = pair(target_ent => 3.53, target_vp => 4, step_vp => 3, current_ent => 1.50, current_vp => 3);
check('rise beyond VPs', $r, Ent => 3.53, VP => 4, Status => 'APPLY', Order => 'VP_FIRST',
      Binding => ['VP_WIDTH'], NeedVP => 4);
valid_pair('rise beyond VPs', $r);

# The same rise in a 3-core user pool: the pair cannot hold more than the pool,
# and a fourth VP would add no reach while the pool binds.
$r = pair(target_ent => 3.53, target_vp => 4, step_vp => 3, current_ent => 1.50, current_vp => 3, pool_size => 3);
check('rise beyond pool', $r, Ent => 3.00, VP => 3, Status => 'BLOCKED', Binding => [qw(POOL_SIZE)], NeedVP => 3,
      ReviewVP => undef, TargetEnt => 3.53);
valid_pair('rise beyond pool', $r);

# Reproduction (peer review, 18 November): the minimum for the VPs must not be
# lost when the pool clips the entitlement. Formerly 1.00 on 30 VPs (invalid).
$r = pair(target_ent => 30, target_vp => 30, step_vp => 10, current_ent => 0.50, current_vp => 10, pool_size => 1);
check('pool clips a large rise', $r, Ent => 1.00, VP => 10, Status => 'BLOCKED', Binding => [qw(POOL_SIZE)],
      ReviewVP => undef, TargetEnt => 30, TargetVP => 30);
valid_pair('pool clips a large rise', $r);

# More VPs than the pool maximum can carry at 0.05 each: no valid pair, so the
# installed pair is kept, blocked, with the target visible.
$r = pair(target_ent => 2.00, target_vp => 30, step_vp => 30, current_ent => 1.00, current_vp => 30, pool_size => 1);
check('no valid pair in the pool', $r, Ent => 1.00, VP => 30, Status => 'BLOCKED', Order => 'NONE',
      Reason => 'no valid pair within the pool maximum', TargetEnt => 2.00);
is(UUT::_current_cycle_action_text($r, 1.00, 30, 7),
   'No change: no valid pair within the pool maximum. Pool 7 must allow at least 2 cores to reach the 2.00 target.',
   'no valid pair: the action states why and the pool prerequisite');

# A verified VP limit (HMC profile maximum) stops the VP rise.
$r = pair(target_ent => 3.53, target_vp => 4, step_vp => 3, current_ent => 1.50, current_vp => 3, vp_limit => 3);
check('verified VP limit', $r, Ent => 3.00, VP => 3, Status => 'BLOCKED', Binding => [qw(VP_WIDTH VP_LIMIT)]);
valid_pair('verified VP limit', $r);

# The current-cycle pair meets the tier floor at its own VPs (v10 step 3b
# correction): a cut whose target relies on a second VP that is only a review
# item stops where one VP needs it.
my $floor = sub { my ($v) = @_; return ($v >= 2) ? 0.10 : 0.30; };
$r = pair(target_ent => 0.23, target_vp => 2, step_vp => 1, current_ent => 0.50, current_vp => 1, tier_floor => $floor);
check('cut stops at the floor of its own VPs', $r, Ent => 0.30, VP => 1, Status => 'STAGED', Binding => [qw(TIER_FLOOR)],
      ReviewVP => 2, TargetEnt => 0.23);
valid_pair('cut stops at the floor of its own VPs', $r);
like(UUT::_current_cycle_action_text($r, 0.50, 1, 0), qr/^Reduce entitlement 0\.50 to 0\.30\. Reduction limited to 0\.30 by the tier's pool-borrowing limit on 1 VP\./,
     'the action states where the cut stops and why');
$r = pair(target_ent => 0.23, target_vp => 2, step_vp => 1, current_ent => 0.25, current_vp => 1, tier_floor => sub { 1.00 });
check('a floor above installed holds the cut', $r, Ent => 0.25, VP => 1, Binding => [qw(TIER_FLOOR)]);
$r = pair(target_ent => 0.60, target_vp => 1, step_vp => 1, current_ent => 0.80, current_vp => 1, tier_floor => sub { 0.30 });
check('a floor below the target changes nothing', $r, Ent => 0.60, Status => 'APPLY', Binding => []);
$r = pair(target_ent => 1.20, target_vp => 2, step_vp => 2, current_ent => 0.80, current_vp => 2, tier_floor => sub { 2.00 });
check('a raise is not touched by the floor', $r, Ent => 1.20, Binding => []);

# A staged target below the platform minimum of its VPs is stated as the pair
# PowerVM accepts, with the workload figure beside it.
$r = pair(target_ent => 0.01, target_vp => 2, step_vp => 1, current_ent => 0.50, current_vp => 1);
like(UUT::_current_cycle_action_text($r, 0.50, 1, 0),
     qr/Target 0\.10 entitlement on 2 VPs over later cycles \(the platform minimum for 2 VPs; the workload figure is 0\.01\)\./,
     'staged target stated as a configurable pair');
unlike(UUT::_current_cycle_action_text($r, 0.50, 1, 0), qr/Target 0\.01 entitlement on/, 'no invalid pair in the action');

# A simple cut that reaches its target in one cycle.
$r = pair(target_ent => 1.20, target_vp => 3, step_vp => 3, current_ent => 2.00, current_vp => 4);
check('simple cut', $r, Ent => 1.20, VP => 3, Status => 'APPLY', Order => 'EITHER', Binding => []);

# The same cut while VPs are still being staged: the 2:1 guard allows 1.01 or
# more on 3 VPs, so the target 1.20 stands.
$r = pair(target_ent => 1.20, target_vp => 2, step_vp => 3, current_ent => 2.00, current_vp => 4);
check('cut while staging', $r, Ent => 1.20, VP => 3, Status => 'STAGED', Binding => []);

# Micro-partition: the PowerVM minimum binds before the (looser) ratio guard.
$r = pair(target_ent => 0.10, target_vp => 2, step_vp => 4, current_ent => 0.25, current_vp => 5);
check('platform minimum', $r, Ent => 0.20, VP => 4, Status => 'STAGED', Binding => ['PLATFORM_MINIMUM']);
valid_pair('platform minimum', $r);

# Evidence asks for more VPs than the entitlement needs: a review, not a change.
$r = pair(target_ent => 1.00, target_vp => 4, step_vp => 2, current_ent => 2.00, current_vp => 2);
check('evidence-only VP increase', $r, Ent => 1.00, VP => 2, ReviewVP => 4, Binding => []);
valid_pair('evidence-only VP increase', $r);

# Target equal to the installed pair.
$r = pair(target_ent => 2.00, target_vp => 4, step_vp => 4, current_ent => 2.00, current_vp => 4);
check('no change', $r, Status => 'NO_CHANGE', Order => 'NONE', Ent => 2.00, VP => 4);

# Entitlements are compared at the CSV's two decimals.
$r = pair(target_ent => 1.204, target_vp => 2, step_vp => 2, current_ent => 1.2, current_vp => 2);
check('two decimals', $r, Status => 'NO_CHANGE', Ent => 1.20);

# Neither single-step order is valid: one combined DLPAR operation.
$r = pair(target_ent => 0.06, target_vp => 2, step_vp => 2, current_ent => 3.00, current_vp => 40);
check('combined order', $r, Order => 'COMBINED', VP => 2, Ent => 0.10);
valid_pair('combined order', $r);

# Held and unknown cases keep the installed pair.
$r = pair(target_ent => 0.50, target_vp => 1, step_vp => 1, current_ent => 1.00, current_vp => 2,
          hold_reason => 'excluded from automatic change: VIOS');
check('held role', $r, Status => 'HOLD', Ent => 1.00, VP => 2, Reason => 'excluded from automatic change: VIOS');
$r = pair(target_ent => 0.50, target_vp => 1, step_vp => 1, current_vp => 2);
check('unknown installed entitlement', $r, Status => 'HOLD', Reason => 'installed entitlement or VP count unknown',
      Ent => undef, VP => undef);
$r = pair(target_ent => undef, step_vp => 1, current_ent => 1.00, current_vp => 2);
check('no target', $r, Status => 'HOLD', Reason => 'no result for this profile', Ent => undef, VP => undef);

# The guard never raises the entitlement above today's while VPs fall, and the
# result is always a valid pair: a sweep over small configurations.
my ($sweeps, $bad) = (0, 0);
for my $cv (1 .. 16)
{
    for my $ce (map { $_ / 20 } 1 .. 20 * $cv)
    {
        next if ($ce < $min_ent_per_vp * $cv);
        for my $step (1 .. $cv)
        {
            for my $te (0.05, 0.3, 0.75, 1.5, 3.2, 7.9)
            {
                my $g = pair(target_ent => $te, target_vp => 1, step_vp => $step, current_ent => $ce, current_vp => $cv);
                $sweeps++;
                my $ok = $g->{Ent} <= $g->{VP} + 1e-9 && $g->{Ent} >= $min_ent_per_vp * $g->{VP} - 1e-9;
                $ok &&= ($g->{Ent} <= $ce + 1e-9) if ($te <= $ce && $g->{VP} <= $cv);
                $bad++ unless $ok;
            }
        }
    }
}
is($bad, 0, "sweep: $sweeps pairs valid, no entitlement raised during a reduction");

# With every limit and their combinations: the returned pair is always valid
# where it changes, never above a user pool's size, and VPs never rise past
# what the entitlement within the pool needs (peer review, 18 November).
my ($lsweeps, $lbad, @lfirst) = (0, 0);
for my $cv (1 .. 12)
{
    for my $ce (map { $_ / 4 } 1 .. 4 * $cv)
    {
        for my $step (grep { $_ <= $cv } (1, 2, 3, 5, 8, 12))
        {
            for my $te (0.05, 0.3, 1.5, 3.2, 7.9, 30)
            {
                for my $pool (undef, 1, 2, 4)
                {
                    next if (defined $pool && $ce > $pool);     # installed already within the pool
                    for my $limit (undef, $cv + 1)
                    {
                        for my $tvp (1, 30)
                        {
                            my $g = pair(target_ent => $te, target_vp => $tvp, step_vp => $step, current_ent => $ce,
                                         current_vp => $cv, pool_size => $pool, vp_limit => $limit);
                            $lsweeps++;
                            my $changed = (abs($g->{Ent} - $ce) >= 0.005 || $g->{VP} != $cv);
                            my $ok = !$changed || ($g->{Ent} <= $g->{VP} + 1e-9 && $g->{Ent} >= $min_ent_per_vp * $g->{VP} - 1e-9);
                            $ok &&= ($g->{Ent} <= $pool + 1e-9 || !$changed) if (defined $pool);
                            if ($g->{VP} > $cv)
                            {
                                my $reach = (defined $pool && $te > $pool) ? $pool : $te;
                                my $need = int($reach); $need++ if ($reach - $need > 1e-9);
                                $ok &&= ($g->{VP} <= $need);
                                $ok &&= ($g->{VP} <= $limit) if (defined $limit);
                            }
                            if (!$ok) { $lbad++; push @lfirst, "$te/$tvp/$step/$ce/$cv/" . ($pool // '-') . '/' . ($limit // '-')
                                . " -> $g->{Ent}/$g->{VP}" if (@lfirst < 5); }
                        }
                    }
                }
            }
        }
    }
}
is($lbad, 0, "limit sweep: $lsweeps pairs valid within every limit") or diag(join("\n", @lfirst));

# --- Coarse pool evidence: the entitlement cut is held, the target is kept (v10 stage 3.4) ---
{
    my $held = UUT::_resolve_current_cycle_pair({ target_ent => 0.12, target_vp => 1, step_vp => 1, current_ent => 0.50, current_vp => 1,
                                                  pool_size => 4, hold_cut => 15 });
    is($held->{Ent}, 0.50, 'held: the installed entitlement stays this cycle');
    is($held->{TargetEnt}, 0.12, '  and the target is as calculated');
    ok((grep { $_ eq 'COARSE_EVIDENCE' } @{ $held->{Binding} }), '  bound by the coarse evidence');
    is(UUT::_current_cycle_action_text($held, 0.50, 1, 7),
       'No change. Hold back the reduction to 0.12: 15-minute data cannot show brief periods when the pool was full. Obtain finer evidence or authorise a monitored trial.',
       '  the action names the target and what would release the cut');

    # With a VP reduction staged: the VPs follow the entitlement that is kept.
    $held = UUT::_resolve_current_cycle_pair({ target_ent => 0.60, target_vp => 1, step_vp => 3, current_ent => 2.00, current_vp => 4, hold_cut => 15 });
    is_deeply([ $held->{Ent}, $held->{VP}, $held->{Status} ], [ 2.00, 3, 'STAGED' ], 'held with a VP step: 2.00 on 3 VPs');
    like(UUT::_current_cycle_action_text($held, 2.00, 4, 0),
         qr/^Reduce VPs 4 to 3\. Hold back the reduction: 15-minute data cannot show brief periods when the pool was full\. Obtain finer evidence or authorise a monitored trial\. Target 0\.60 entitlement on 1 VP over later cycles\./,
         '  the staged target follows the hold');
    $held = UUT::_resolve_current_cycle_pair({ target_ent => 0.60, target_vp => 1, step_vp => 1, current_ent => 2.00, current_vp => 4, hold_cut => 15 });
    is($held->{VP}, 2, 'the VPs are not cut below what the kept entitlement needs');

    # An increase is not held, and without the term a cut goes ahead as before.
    my $up = UUT::_resolve_current_cycle_pair({ target_ent => 1.00, target_vp => 2, step_vp => 2, current_ent => 0.50, current_vp => 2, hold_cut => 15 });
    is($up->{Ent}, 1.00, 'an increase goes ahead');
    ok(!(grep { $_ eq 'COARSE_EVIDENCE' } @{ $up->{Binding} }), '  and is not marked');
    my $cut = UUT::_resolve_current_cycle_pair({ target_ent => 0.12, target_vp => 1, step_vp => 1, current_ent => 0.50, current_vp => 1 });
    is($cut->{Ent}, 0.12, 'without coarse evidence the cut is applied');
}

# Normal planning: coarse data alone does not stop a cut; the action says what it could not show.
{
    my %case = (target_ent => 0.60, target_vp => 1, step_vp => 1, current_ent => 2.00, current_vp => 2, pool_size => 4);
    my $plain  = UUT::_resolve_current_cycle_pair({ %case });
    my $normal = UUT::_resolve_current_cycle_pair({ %case, coarse_note => 15 });
    my $strict = UUT::_resolve_current_cycle_pair({ %case, coarse_note => 15, hold_cut => 15 });
    is($normal->{Ent}, $plain->{Ent}, 'normal planning: the coarse cadence does not change this cycle\'s entitlement');
    is($normal->{VP},  $plain->{VP},  '  nor the VPs');
    ok(!(grep { $_ eq 'COARSE_EVIDENCE' } @{ $normal->{Binding} }), '  and nothing is held');
    is($normal->{TargetEnt}, $strict->{TargetEnt}, '  the target is the same under both policies');
    is($strict->{Ent}, 2.00, 'strict: the cut is held');
    my $text = UUT::_current_cycle_action_text($normal, 2.00, 2, 7);
    like($text, qr/15-minute data cannot show brief periods when the pool was full\./, 'normal planning: the action states what the data could not show');
    unlike($text, qr/Hold back the reduction/, '  without holding the cut');
    unlike(UUT::_current_cycle_action_text($plain, 2.00, 2, 7), qr/cannot assess/, 'fine evidence: no such sentence');
    my $held = UUT::_current_cycle_action_text($strict, 2.00, 2, 7);
    is(scalar(() = $held =~ /cannot show brief periods when the pool was full/g), 1, 'strict: the sentence appears once');
    # A rise carries no note.
    my $up = UUT::_resolve_current_cycle_pair({ target_ent => 1.00, target_vp => 2, step_vp => 2, current_ent => 0.50, current_vp => 2, coarse_note => 15 });
    unlike(UUT::_current_cycle_action_text($up, 0.50, 2, 7), qr/cannot assess/, 'a rise carries no resolution note');
    # The pool-borrowing rule raised the target only for lack of resolution.
    my $raised = UUT::_resolve_current_cycle_pair({ %case, coarse_note => 15, borrowing_by_resolution => 15 });
    like(UUT::_current_cycle_action_text($raised, 2.00, 2, 7),
        qr/The target includes the tier's pool-borrowing allowance only because 15-minute data cannot rule out pool competition\./,
        'a target raised for lack of resolution says so');
}

# --- The coarse-data review advisory (normal planning) ---
{
    my $note = '15-minute data cannot show brief periods when the pool was full.';
    my $cut  = "Reduce entitlement from 1.00 to 0.40. $note";
    my $pool = sub
    {
        my (%over) = @_;
        return { Valid => 1, Pools => [ { PoolId => 7, Ceiling => 4, InstalledSum => 2.48, InstalledComplete => 1,
            Members => [ { Vm => 'a', Current => 1.00, Cycle => 0.40 }, { Vm => 'b', Current => 1.48, Cycle => 1.48 } ], %over } ] };
    };
    my %actions = (a => $cut, b => 'No change.');
    my $got = UUT::_coarse_review_advisories($pool->(), \%actions, 0);
    is_deeply([ sort keys %$got ], ['a'], 'advisory: the LPAR whose entitlement is cut on coarse evidence, not its unchanged neighbour');
    is($got->{a}{Pool}, 7, '  names the pool');
    is(UUT::_coarse_review_action($cut, $got->{a}),
       'Reduce entitlement from 1.00 to 0.40. Review the reduction: 15-minute data may hide brief periods when the pool was full; the members\' entitlements total 62% of the pool maximum.',
       '  the review sentence replaces the general one');
    is(UUT::_coarse_review_action('No change.', $got->{a}), 'No change.', '  an action without the general sentence is left alone');

    is(scalar(keys %{ UUT::_coarse_review_advisories($pool->(InstalledSum => 2.00), \%actions, 0) }), 1, 'boundary: exactly half the maximum is marked');
    is(scalar(keys %{ UUT::_coarse_review_advisories($pool->(InstalledSum => 1.99), \%actions, 0) }), 0, 'boundary: just under half is not');
    is(scalar(keys %{ UUT::_coarse_review_advisories($pool->(InstalledComplete => 0), \%actions, 0) }), 0, 'a member without a known entitlement: no advisory');
    is(scalar(keys %{ UUT::_coarse_review_advisories($pool->(Ceiling => undef), \%actions, 0) }), 0, 'no single known pool maximum: no advisory');
    is(scalar(keys %{ UUT::_coarse_review_advisories($pool->(), \%actions, 1) }), 0, 'a run limited to named LPARs: no advisory (membership incomplete)');
    is(scalar(keys %{ UUT::_coarse_review_advisories({ Valid => 0, Pools => $pool->()->{Pools} }, \%actions, 0) }), 0, 'no valid pool check: no advisory');

    my %other = (a => 'No change. Hold back the reduction to 0.40: 15-minute data cannot show brief periods when the pool was full. Obtain finer evidence or authorise a monitored trial.');
    is(scalar(keys %{ UUT::_coarse_review_advisories($pool->(), \%other, 0) }), 0, 'strict: a held cut carries no review advisory');
    %other = (a => "Reduce entitlement from 1.00 to 0.80. Reduction limited to 0.80 (the profile alone gives 0.40): busy demand and a full pool 7 were observed in 3 of the 15-minute intervals over 2 days; whether they overlapped within the interval is not known. $note");
    is(scalar(keys %{ UUT::_coarse_review_advisories($pool->(), \%other, 0) }), 0, 'measured competition already reported: not duplicated');
    %other = (a => 'Reduce entitlement from 1.00 to 0.40.');
    is(scalar(keys %{ UUT::_coarse_review_advisories($pool->(), \%other, 0) }), 0, 'fine evidence: no advisory');
    my $rise = $pool->();
    $rise->{Pools}[0]{Members}[0]{Cycle} = 1.20;
    is(scalar(keys %{ UUT::_coarse_review_advisories($rise, \%actions, 0) }), 0, 'no entitlement cut this cycle: no advisory');
}

# -- The entitlement of this cycle in its three parts (v10 B10): never merged, never raised for a ratio --
{
    # A deep cut on a very wide LPAR: the workload needs 0.10; PowerVM needs 0.70 for the 14 VPs of this cycle;
    # the staging guard keeps 3.47 for this cycle only. The guard is below what is installed: it limits a cut.
    my $deep = pair(target_ent => 0.10, target_vp => 2, step_vp => 14, current_ent => 4.00, current_vp => 15);
    is_deeply($deep->{EntParts}, { Workload => 0.10, PlatformMinimum => 0.70, StagingGuard => 3.47 }, 'deep cut: workload 0.10, PowerVM minimum 0.70, staging guard 3.47, kept apart');
    ok($deep->{EntParts}{StagingGuard} < 4.00, 'the guard retains part of the installed entitlement; it does not raise it');
    is($deep->{TargetEnt}, 0.10, 'and the target stays the workload requirement');
    is(UUT::_cycle_entitlement_parts_text($deep),
       '3.47: the workload needs 0.10; PowerVM needs 0.70 for 14 VPs (0.05 a VP); the staging guard keeps 3.47 for this cycle only, while VPs are still being reduced. '
       . 'The workload requirement is not raised to fit a VP:entitlement ratio.', 'the rationale names each part');
    # The VPs reach their destination in this cycle: no guard, the workload figure stands.
    my $done = pair(target_ent => 0.10, target_vp => 1, step_vp => 1, current_ent => 3.00, current_vp => 4);
    is_deeply([ $done->{Ent}, $done->{VP}, $done->{EntParts}{StagingGuard}, scalar(@{ $done->{Binding} }) ], [ 0.10, 1, undef, 0 ], 'destination reached this cycle: no guard, 0.10 on 1 VP');
    # A credible width requirement with a small entitlement, VPs not reduced: the entitlement is the workload's.
    # 0.61 on 8 VPs is 13 VPs per core; nothing raises it towards 2:1.
    my $wide = pair(target_ent => 0.61, target_vp => 5, step_vp => 8, current_ent => 4.00, current_vp => 8);
    is_deeply([ $wide->{Ent}, $wide->{VP}, $wide->{EntParts}{StagingGuard}, scalar(@{ $wide->{Binding} }) ], [ 0.61, 8, undef, 0 ],
              'width kept for the peak, entitlement 0.61: not inflated to fit a ratio');
    # A width increase asked for by evidence on a small entitlement: a review, and the entitlement stays the workload's.
    my $review = pair(target_ent => 0.61, target_vp => 5, step_vp => 2, current_ent => 0.61, current_vp => 2);
    is_deeply([ $review->{Ent}, $review->{VP}, $review->{ReviewVP}, scalar(@{ $review->{Binding} }) ], [ 0.61, 2, 5, 0 ], 'a width requirement above 2:1 is a review of the VPs; the entitlement is untouched');
    # Only the platform can raise it for the VPs kept: 0.05 a VP, named as such.
    my $thin = pair(target_ent => 0.20, target_vp => 6, step_vp => 8, current_ent => 2.00, current_vp => 8);
    is_deeply([ $thin->{Ent}, $thin->{Binding}, $thin->{EntParts} ], [ 0.40, ['PLATFORM_MINIMUM'], { Workload => 0.20, PlatformMinimum => 0.40, StagingGuard => undef } ],
              'the PowerVM minimum for 8 VPs is the only raise, and it is not the ratio guard');
    # Over a grid of pairs: the entitlement is never above the largest of its three parts; the guard exists only
    # while a VP reduction is staged, and always below the installed entitlement.
    my ($cases, $above, $guard_out, $guard_high) = (0, 0, 0, 0);
    foreach my $cur_vp (1, 2, 4, 8, 15)
    {
        foreach my $cur_ent (0.10, 0.50, 1.00, 2.00, 4.00)
        {
            next if ($cur_ent > $cur_vp || $cur_ent < 0.05 * $cur_vp);
            foreach my $t_ent (0.05, 0.10, 0.61, 1.20, 3.00)
            {
                foreach my $t_vp (1, 2, 5, 9)
                {
                    foreach my $step (grep { $_ >= 1 } ($cur_vp, $cur_vp - 1, int($cur_vp / 2), $t_vp))
                    {
                        my $p = pair(target_ent => $t_ent, target_vp => $t_vp, step_vp => $step, current_ent => $cur_ent, current_vp => $cur_vp);
                        next unless (defined $p->{Ent} && ref($p->{EntParts}) eq 'HASH' && $p->{Status} ne 'BLOCKED');
                        $cases++;
                        my $parts = $p->{EntParts};
                        my $largest = (sort { $b <=> $a } grep { defined } @{$parts}{qw(Workload PlatformMinimum StagingGuard)})[0];
                        $above++ if ($p->{Ent} > $largest + 0.011);
                        next unless (defined $parts->{StagingGuard});
                        $guard_out++  unless ($p->{VP} < $cur_vp && $p->{VP} > $t_vp);
                        $guard_high++ unless ($parts->{StagingGuard} < $cur_ent + 1e-9);
                    }
                }
            }
        }
    }
    ok($cases > 500, "grid: $cases pairs resolved");
    is($above, 0, 'grid: the entitlement is never above the largest of workload, PowerVM minimum and staging guard');
    is($guard_out, 0, 'grid: the staging guard appears only while a VP reduction is still staged');
    is($guard_high, 0, 'grid: the staging guard never exceeds the installed entitlement');
}
# The review sentence carries the width evidence where there is any, and is unchanged where there is none.
{
    my $review = pair(target_ent => 1.00, target_vp => 4, step_vp => 2, current_ent => 2.00, current_vp => 2);
    my $plain = UUT::_current_cycle_action_text($review, 2.00, 2, 0);
    like($plain, qr/Review a VP increase to 4 \(run-queue or peak evidence\)\.$/, 'no width evidence: the review sentence as before');
    $review->{ReviewEvidence} = 'The width evidence is insufficient to assess the review.';
    is(UUT::_current_cycle_action_text($review, 2.00, 2, 0), "$plain The width evidence is insufficient to assess the review.", 'with width evidence: one sentence after it');
}

# --- The pair of a derivation ("At a glance") is resolved as the CSV resolves it (v10 B9c) ---------
{
    # Demand 1.50 at 60%: a target of 0.50 on 4 VPs is within the rule, but the 4 VPs are an increase left for
    # review, and on the installed 2 VPs the floor is (1.50 - 0.6 x 2) / 0.4 = 0.75. The cut stops there.
    my $results = { Configuration => { vm_name => 'lp', entitlement => 2.00, virtual_cpus => 2, pool_id => 0, is_capped => 0 },
                    CoreResults => { ProfileValues => { G3 => 0.50 }, Profile_rVCPU => { G3 => 4 }, Profile_rVCPU_Tactical => { G3 => 2 },
                                     ProfileDebugInfo => { G3 => { GuaranteeDemand => 1.50, DispatchBudgetFraction => 0.60 } } } };
    my $shown = UUT::_current_cycle_pair_from_results($results, 'G3');
    my $csv = pair(target_ent => 0.50, target_vp => 4, step_vp => 2, current_ent => 2.00, current_vp => 2,
                   tier_floor => UUT::_profile_tier_floor($results->{CoreResults}{ProfileDebugInfo}{G3}, $results->{Configuration}));
    is_deeply([ $shown->{Ent}, $shown->{VP}, [ sort @{ $shown->{Binding} } ] ], [ $csv->{Ent}, $csv->{VP}, [ sort @{ $csv->{Binding} } ] ],
              'the pair of a derivation is the pair of the CSV where the tier floor binds');
    check('the pair of a derivation, tier floor binding', $shown, Ent => 0.75, VP => 2, Binding => ['TIER_FLOOR']);
    delete $results->{CoreResults}{ProfileDebugInfo};
    check('without a recorded demand the target stands, as in the CSV', UUT::_current_cycle_pair_from_results($results, 'G3'), Ent => 0.50, VP => 2);
}

# A rise that only the tier floor at the target VPs asks for (review of 3 December): the worked case is 6.00 on 20
# VPs, own workload 0.754, protected peak 8.8228 at a 60% budget, target 8.60 on 9 VPs.
{
    my $floor = UUT::_profile_tier_floor({ GuaranteeDemand => 8.8228, DispatchBudgetFraction => 0.60 }, { pool_cpu => 70 });
    my %case = (target_ent => 8.60, target_vp => 9, current_ent => 6.00, current_vp => 20, tier_floor => $floor, floor_own => 0.7540);
    $r = pair(%case, step_vp => 19);
    check('at 19 VPs the floor needs nothing: the installed entitlement is kept', $r, Ent => 6.00, VP => 19, Status => 'STAGED', Binding => ['CYCLE_WIDTH']);
    is($r->{TargetEnt}, 8.60, 'the target stays 8.60');
    is_deeply($r->{CycleWidth}, { Own => 0.75, Floor => 0, VPs => 19 }, 'what the cycle width needed is recorded');
    like(UUT::_current_cycle_action_text($r, 6.00, 20, 9),
         qr/^Reduce VPs 20 to 19\..*Target 8\.60 entitlement on 9 VPs over later cycles\./, 'the action keeps the target visible');
    like(UUT::_current_cycle_action_text($r, 6.00, 20, 9),
         qr/On 19 VPs the tier's pool-borrowing limit needs no more than 6\.00 entitlement; the target entitlement applies at the target VPs\./,
         'and says why the entitlement is not raised this cycle');
    $r = pair(%case, step_vp => 10);
    check('at 10 VPs this cycle does need a rise, to the floor of 10 VPs', $r, Ent => 7.06, VP => 10, Binding => ['CYCLE_WIDTH']);
    like(UUT::_current_cycle_action_text($r, 6.00, 20, 9), qr/On 10 VPs the tier's pool-borrowing limit needs 7\.06 entitlement/, 'the rise is stated at its width');
    $r = pair(%case, step_vp => 9);
    check('at the target VPs the target entitlement applies', $r, Ent => 8.60, VP => 9, Status => 'APPLY', Binding => []);
    $r = pair(%case, step_vp => 19, floor_own => 7.20);
    check('a workload that itself needs more is raised to its own figure', $r, Ent => 7.20, VP => 19, Binding => ['CYCLE_WIDTH']);
    $r = pair(%case, step_vp => 19, floor_own => undef);
    check('without the record the target is set, as before', $r, Ent => 8.60, VP => 19, Binding => []);
    $r = pair(%case, step_vp => 19, tier_floor => undef);
    check('without the floor of the width the target is set, as before', $r, Ent => 8.60, VP => 19, Binding => []);
    # A cut is not this rule's: the existing floor of the pair's own VPs limits it.
    $r = pair(target_ent => 4.40, target_vp => 5, step_vp => 10, current_ent => 6.00, current_vp => 20,
              tier_floor => UUT::_profile_tier_floor({ GuaranteeDemand => 4.7439, DispatchBudgetFraction => 0.60 }, { pool_cpu => 70 }), floor_own => 0.92);
    check('a cut to the target is unchanged', $r, Ent => 4.40, VP => 10, Binding => []);
    # A user pool that cannot hold the target keeps its own limit.
    $r = pair(%case, step_vp => 19, pool_size => 7);
    ok((grep { $_ eq 'POOL_SIZE' } @{ $r->{Binding} }) && !(grep { $_ eq 'CYCLE_WIDTH' } @{ $r->{Binding} }), 'the pool maximum keeps its own limit');
    is(UUT::_profile_floor_own({ TargetWidthFloorOwn => '0.7540' }), 0.754, 'the record of the sizing is read');
    is(UUT::_profile_floor_own({}), undef, 'no record where the floor at the target width did not raise the target');
}

# Recurring served work raised the VP target (review of 3 December): the further entitlement cut it brings is checked
# against the sustained level at the pair of this cycle, not at the target.
{
    my $floor = sub { my ($demand) = @_; return UUT::_profile_tier_floor({ GuaranteeDemand => $demand, DispatchBudgetFraction => 0.60 }, { pool_cpu => 70 }); };
    # 6.00 on 20 VPs; without the witness 4.40 on 5 VPs, this cycle 4.40 on 10. The witness: 9.53 cores, target 10 VPs,
    # and the floor at 10 VPs gives 0.93.
    my %ep = (level => 9.53, budget => 0.60, pool => 70, reference => { TargetEnt => 4.40, TargetVP => 5, StepVP => 10, FloorOwn => 0.92 });
    $r = pair(target_ent => 0.93, target_vp => 10, step_vp => 10, current_ent => 6.00, current_vp => 20, tier_floor => $floor->(4.7439), floor_own => 0.92, episode => \%ep);
    check('the 20 -> 10 VP reduction stands and the cut the witness brought is kept back', $r, Ent => 4.40, VP => 10, Status => 'STAGED', Binding => ['EPISODE_BORROWING']);
    isnt($r->{Ent}, 6.00, 'the installed entitlement is not restored: the cut to 4.40 was supported without the witness');
    is_deeply([ @{ $r->{Episode} }{qw(Without WithoutBorrowed Retained)} ], [ 0.93, 8.60, 4.40 ], 'what was kept back and why');
    cmp_ok(abs($r->{Episode}{WithoutShare} - 0.948), '<', 0.001, '8.60 processors are 95% of the room above 0.93 on 10 VPs');
    my $text = UUT::_current_cycle_action_text($r, 6.00, 20, 9);
    like($text, qr/Reduce entitlement 6\.00 to 4\.40 and VPs 20 to 10\./, 'the action sets the pair');
    like($text, qr/Entitlement kept at 4\.40 this cycle: this LPAR held 9\.53 cores \(recurring served work\); 0\.93 on 10 VPs would borrow 8\.60 processors there, 95% of the room above the entitlement \(tier limit 60%\), and that borrowing is not established\./,
         'and says in one sentence what was kept back');
    like($text, qr/The 0\.93 target is conditional: at 9\.53 cores it borrows 8\.60 processors, 95% of the room above it/, 'the lower target is shown as conditional');
    # 6.00 on 20 VPs; without the witness 8.60 on 9 VPs, this cycle 6.00 on 19 (the rise is not due at 19 VPs). The
    # witness: 12.06 cores, target 13 VPs, floor 2.60. This cycle keeps 19 VPs: the staging guard gives 5.41, and at
    # 19 VPs the sustained level borrows 49% of the room, so nothing is kept back though the target pair is at 91%.
    %ep = (level => 12.06, budget => 0.60, pool => 70, reference => { TargetEnt => 8.60, TargetVP => 9, StepVP => 19, FloorOwn => 0.754 });
    $r = pair(target_ent => 2.60, target_vp => 13, step_vp => 19, current_ent => 6.00, current_vp => 20, tier_floor => $floor->(8.8228), floor_own => 0.754, episode => \%ep);
    check('the cycle pair is judged at its own 19 VPs', $r, Ent => 5.41, VP => 19, Binding => ['RATIO_GUARD']);
    cmp_ok(abs($r->{Episode}{Share} - 0.489), '<', 0.001, 'at 5.41 on 19 VPs the level borrows 49% of the room');
    is_deeply([ $r->{Episode}{Borrowed}, $r->{Episode}{TargetBorrowed} ], [ 6.65, 9.46 ], 'the borrowing at the cycle pair and at the target pair, apart');
    cmp_ok(abs($r->{Episode}{TargetShare} - 0.910), '<', 0.001, 'at the 2.60 / 13 target it is 91%');
    like(UUT::_current_cycle_action_text($r, 6.00, 20, 9), qr/The 2\.60 target is conditional: at 12\.06 cores it borrows 9\.46 processors, 91% of the room above it/,
         'the target is shown as conditional although this cycle is not held');
    # 1.00 on 2 VPs; without the witness 0.90 on 1 VP. The witness keeps 2 VPs (1.02 cores); the floor at 2 VPs gives
    # 0.40, and the level borrows 39% of the room: inside the tier limit, so the cut stands without pool observations.
    %ep = (level => 1.02, budget => 0.60, pool => 25, reference => { TargetEnt => 0.90, TargetVP => 1, StepVP => 1, FloorOwn => 0.39 });
    $r = pair(target_ent => 0.40, target_vp => 2, step_vp => 2, current_ent => 1.00, current_vp => 2, tier_floor => $floor->(0.94), floor_own => 0.39, episode => \%ep);
    check('borrowing inside the tier limit holds nothing', $r, Ent => 0.40, VP => 2, Status => 'APPLY', Binding => []);
    cmp_ok(abs($r->{Episode}{Share} - 0.3875), '<', 0.001, '0.62 processors are 39% of the room');
    unlike(UUT::_current_cycle_action_text($r, 1.00, 2, 0), qr/conditional|kept at/, 'and the action adds nothing');
    # 8.00 on 19 VPs whose VP reduction is held for workload pressure; without the witness 5.80 on 7 VPs, this cycle
    # 5.80 on 19. The witness: 10.14 cores, target 11 VPs, floor 1.73. At 19 VPs the level borrows 49% of the room,
    # inside the tier limit, but the further cut is not taken on unsupported borrowing while the pressure block stands.
    %ep = (level => 10.14, budget => 0.60, pool => 43, pressure_block => 1, reference => { TargetEnt => 5.80, TargetVP => 7, StepVP => 19, FloorOwn => 1.73 });
    my %pressured = (target_ent => 1.73, target_vp => 11, step_vp => 19, current_ent => 8.00, current_vp => 19, tier_floor => $floor->(6.51), floor_own => 1.73);
    $r = pair(%pressured, episode => \%ep);
    check('under a workload-pressure block the cut the witness brings is kept back', $r, Ent => 5.80, VP => 19, Binding => ['EPISODE_BORROWING']);
    ok($r->{Episode}{PressureBlock} && $r->{Episode}{Without} == 1.73, 'the record says why');
    like(UUT::_current_cycle_action_text($r, 8.00, 19, 5),
         qr/Entitlement kept at 5\.80 this cycle: the VP reduction is held for workload pressure, and this LPAR held 10\.14 cores \(recurring served work\); 1\.73 on 19 VPs would borrow 8\.41 processors there, and that borrowing is not established\./,
         'and the action states it once');
    # The same LPAR without the pressure block: the pair meets its tier limit and the cut goes ahead.
    $r = pair(%pressured, episode => { %ep, pressure_block => 0 });
    check('without the block the cut within the tier limit proceeds', $r, Ent => 1.73, VP => 19, Binding => []);
    cmp_ok(abs($r->{Episode}{Share} - 0.487), '<', 0.001, '8.41 processors are 49% of the room at 19 VPs');
    # The ordinary cut is preserved under the block: only what the witness added is kept back.
    isnt(pair(%pressured, episode => \%ep)->{Ent}, 8.00, 'the cut to 5.80 that stood without the witness is not undone');
    is_deeply(UUT::_profile_episode_terms({ EpisodeWitnessBinding => 1, DispatchBudgetFraction => 0.60, EpisodeReference => { TargetEnt => 5.80 } }, { pool_cpu => 43 },
                  { EpisodeWitness => { level => 10.14 }, ReductionSafetyState => 'BLOCK', ReductionSafetyReasons => 'material RunQ/workload pressure is present' })->{pressure_block},
              1, 'the block is read from the reduction-safety state of the sizing');
    is(UUT::_profile_episode_terms({ EpisodeWitnessBinding => 1, DispatchBudgetFraction => 0.60, EpisodeReference => { TargetEnt => 5.80 } }, { pool_cpu => 43 },
           { EpisodeWitness => { level => 10.14 }, ReductionSafetyState => 'BLOCK', ReductionSafetyReasons => 'credible peak is 79% of current reachable capacity' })->{pressure_block},
       0, 'a block for another reason is not a pressure block');
    # 0.80 on 4 VPs, VPs kept this cycle; the witness (1.565 cores) keeps a 2-VP target and the entitlement goes to
    # 0.31. At 4 VPs the level borrows 34% of the room; at the 2-VP target the same borrowing is 74%. The entitlement
    # is not held (this cycle is inside the tier limit), and the action says what a later VP reduction must reassess.
    %ep = (level => 1.565, budget => 0.60, pool => 25, reference => { TargetEnt => 0.80, TargetVP => 1, StepVP => 4, FloorOwn => 0.31 });
    $r = pair(target_ent => 0.31, target_vp => 2, step_vp => 4, current_ent => 0.80, current_vp => 4, tier_floor => $floor->(0.60), floor_own => 0.31, episode => \%ep);
    check('the cycle inside the tier limit is not held', $r, Ent => 0.31, VP => 4, Binding => []);
    cmp_ok(abs($r->{Episode}{Share} - 0.340), '<', 0.001, '34% of the room at 4 VPs');
    cmp_ok(abs($r->{Episode}{TargetShare} - 0.743), '<', 0.001, '74% at the 2-VP target');
    like(UUT::_current_cycle_action_text($r, 0.80, 4, 0),
         qr/On the target of 2 VPs the 1\.5[67] cores this LPAR held would borrow 74% of the room above the entitlement \(34% on 4 VPs now; tier limit 60%\): reassess the borrowing before reducing VPs further\./,
         'a later VP-only reduction is flagged for reassessment at the narrower width');
    # A quiet wide LPAR: no witness, no terms, the reduction as before.
    $r = pair(target_ent => 0.17, target_vp => 1, step_vp => 4, current_ent => 4.00, current_vp => 8, tier_floor => $floor->(0.20), episode => undef);
    ok(!exists $r->{Episode} && $r->{VP} == 4, 'a quiet wide LPAR is reduced as before');
    # The terms are given only where the witness raised the target and the sizing without it was recorded.
    my %dbg = (EpisodeWitnessBinding => 1, DispatchBudgetFraction => 0.60, EpisodeReference => { TargetEnt => 4.40, TargetVP => 5, StepVP => 10 });
    my %explain = (EpisodeWitness => { level => 9.53, vps => 10 });
    is_deeply(UUT::_profile_episode_terms(\%dbg, { pool_cpu => 70 }, \%explain),
              { level => 9.53, budget => 0.60, pool => 70, pressure_block => 0, reference => $dbg{EpisodeReference} }, 'the terms of the check');
    is(UUT::_profile_episode_terms({ %dbg, EpisodeWitnessBinding => 0 }, { pool_cpu => 70 }, \%explain), undef, 'none where the witness did not raise the target');
}

done_testing();
