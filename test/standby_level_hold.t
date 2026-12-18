#!/usr/bin/env perl
# ==============================================================================
# NAME     : test/standby_level_hold.t
# PURPOSE  : The protected-level hold (v10 B7) on a PowerHA standby on a share
#            of its primary, with its takeover width (standby_vps), by
#            sub-extraction (release review of 18 December 2026). The hold is
#            the same in the analysis (primary on the same frame) and at the
#            finalisation of a planning cycle (primary on another frame). A held
#            reduction keeps the installed entitlement and, where the width had
#            raised the VPs, keeps those VPs beside it when PowerVM accepts the
#            pair. The width is reported from the pair as published: matched
#            only where the published VPs meet the primary's; otherwise the
#            shortfall is stated and the row is not marked matched. Under
#            standby_vps = own and for a fixed standby nothing changes.
# USAGE    : perl standby_level_hold.t      (from test/; or via dev/run-tests)
# ==============================================================================
use strict;
use warnings;
use Test::More;

my $SRC = $ENV{NFIT_PROFILE} // '../nfit-profile';
open my $fh, '<', $SRC or die "cannot open $SRC: $!";
my $src = do { local $/; <$fh> };
close $fh;
my $code = '';
for my $name (qw(_resolve_current_cycle_pair _ceil_ratio _current_cycle_action_text
                 _ha_takeover_width _ha_cycle_step _ha_widen_target _ha_standby_target _ha_standby_action _ha_width_text _ha_width_review
                 _ha_width_record _ha_width_tags _ha_standby_level_hold _ha_width_after_hold
                 _protected_level_hold _protected_level_outcome _protected_level_held_pair))
{
    $src =~ /^(sub \Q$name\E\s*\{.*?^\})/ms or die "could not extract $name from $SRC\n";
    $code .= "$1\n\n";
}
my ($min_ent_per_vp) = $src =~ /^my \$MIN_ENT_PER_VP\s*=\s*([0-9.]+);/m or die "MIN_ENT_PER_VP not found\n";
my ($ratio_max)      = $src =~ /^my \$VCPU_RATIO_MAX\s*=\s*([0-9.]+);/m or die "VCPU_RATIO_MAX not found\n";
my ($tolerance)      = $src =~ /^my \$STRUCTURAL_ENT_TOLERANCE\s*=\s*([0-9.]+);/m or die "STRUCTURAL_ENT_TOLERANCE not found\n";
eval qq{
package UUT;
use Scalar::Util qw(looks_like_number);
use List::Util qw(max);
use JSON;
our \$FLOAT_EPSILON = 1e-9;
our \$MIN_ENT_PER_VP = $min_ent_per_vp;
our \$VCPU_RATIO_MAX = $ratio_max;
our \$STRUCTURAL_ENT_TOLERANCE = $tolerance;
} . $code . "\n1;\n" or die "harness eval failed: $@\n";

# The standby's sizing as _apply_ha_sizing and _cycle_finalise_frame make it: share target, width, pair, hold, width after the hold.
sub size_standby
{
    my (%a) = @_;
    my $width = UUT::_ha_takeover_width({ policy => $a{policy}, primary => { Source => 'cycle', VP => $a{primary_vp}, CycleVP => $a{primary_cycle_vp},
                                                                              InstalledVP => $a{primary_installed_vp} }, current_vp => $a{current_vp} });
    my $st = UUT::_ha_widen_target(UUT::_ha_standby_target($a{own_ent}, $a{own_vp}, $a{primary_ent}, $a{share}), $width);
    my ($cycle_step, $own_step) = UUT::_ha_cycle_step($a{step}, $a{current_vp}, $width, $st->{TargetVP});
    my $pair = UUT::_resolve_current_cycle_pair({ target_ent => $st->{TargetEnt}, target_vp => $st->{TargetVP}, step_vp => $cycle_step,
        current_ent => $a{current_ent}, current_vp => $a{current_vp} });
    my $matched = ($st->{WidthBinds} || (defined $cycle_step && defined $own_step && $cycle_step > $own_step
                                         && ($pair->{NeedVP} // 0) < $cycle_step)) ? 1 : 0;
    my $before = { Ent => $pair->{Ent}, VP => $pair->{VP} };
    my $short = 0;
    my $held = UUT::_ha_standby_level_hold($pair, $a{protected}, $a{current_ent}, $a{current_vp}, 7, $width);
    ($matched, $short) = UUT::_ha_width_after_hold($width, $pair, $matched) if ($held);
    my $action = join(' ', grep { defined $_ && $_ ne '' } UUT::_ha_standby_action({ mode => 'resolved', primary => 'synA', roleSource => 'configured',
        share => $a{share}, primaryEnt => $a{primary_ent}, primaryVP => $a{primary_vp}, source => 'analysed in this run', st => $st, pair => $pair,
        ownEnt => $a{own_ent}, currentEnt => $a{current_ent}, currentVP => $a{current_vp}, poolId => 7, width => $width, matched => $matched, short => $short }));
    my %record = UUT::_ha_width_record($width, 'global', $matched, $st->{OwnVP}, $short);
    return { pair => $pair, before => $before, held => $held, matched => $matched, short => $short, action => $action, st => $st,
             tags => [ UUT::_ha_width_tags({ standbyVPs => $record{standbyVPs} }) ], record => $record{standbyVPs} };
}
my %example = (policy => 'match_primary', primary_ent => 3.20, primary_vp => 8, primary_cycle_vp => 8, primary_installed_vp => 8,
               share => 0.25, own_ent => 0.20, own_vp => 1, step => 2, current_ent => 1.00, current_vp => 2);

# --- The review's example: installed 1.00 on 2 VPs, matched pair 0.80 on 8, protected level 0.90 ----------------
my $r = size_standby(%example, protected => 0.90);
is_deeply([ @{ $r->{before} }{qw(Ent VP)} ], [0.80, 8], 'before the hold: the matched pair 0.80 on 8 VPs');
ok($r->{held}, 'the reduction to 0.80 is held: below the protected level of 0.90');
is_deeply([ @{ $r->{pair} }{qw(Ent VP Status)} ], [1.00, 8, 'APPLY'], 'this cycle: the installed entitlement 1.00 on the 8 VPs of the takeover width');
is($r->{held}{widthKept}, 8, 'the hold records the width it kept');
is_deeply([ $r->{st}{TargetEnt}, $r->{st}{TargetVP} ], [0.80, 8], 'the target is unchanged: 0.80 on 8 VPs');
is_deeply([ $r->{matched}, $r->{short} ], [1, 0], 'the width is met by the pair as published');
is_deeply($r->{tags}, ['[STANDBY_VPS_MATCHED]'], 'and the row is marked matched, truthfully');
like($r->{action}, qr/keeps 8 VPs this cycle and 8 VPs at target to match its primary synA \(8 and 8\)/, 'the width sentence states the published VPs');
like($r->{action}, qr/Raise VPs 2 to 8\./, 'the cycle sentence raises the VPs only');
unlike($r->{action}, qr/entitlement 1\.00 to/, 'and does not change the entitlement this cycle');
like($r->{action}, qr/Entitlement kept at 1\.00: a reduction to 0\.80 would leave the entitlement below its protected level of 0\.90/,
     'the entitlement reduction is said to be withheld, with its reason');
unlike($r->{action}, qr/No change:/, 'no "No change" beside a VP increase');
like($r->{action}, qr/check that the profile's maximum VPs allow it/, 'the VP increase still asks for the profile maximum to be checked');

# --- A repeat (repeat finalisation): the held pair is not held again and does not move -------------------------------
my %again = %{ $r->{pair} };
is(UUT::_ha_standby_level_hold(\%again, 0.90, 1.00, 2, 7, UUT::_ha_takeover_width({ policy => 'match_primary', primary => { Source => 'cycle', VP => 8, CycleVP => 8 }, current_vp => 2 })),
   undef, 'the held pair is not a reduction: no second hold');
is_deeply([ @again{qw(Ent VP Status)} ], [1.00, 8, 'APPLY'], 'and it is unchanged');

# --- No hold: the protected level is met, or not known ---------------------------------------------------------------
$r = size_standby(%example, protected => 0.70);
is_deeply([ $r->{held}, @{ $r->{pair} }{qw(Ent VP)}, $r->{matched} ], [undef, 0.80, 8, 1], 'protected level 0.70 met: the matched pair stands');
unlike($r->{action}, qr/Entitlement kept at/, 'and nothing is said of a hold');
$r = size_standby(%example, protected => undef);
is_deeply([ $r->{held}, @{ $r->{pair} }{qw(Ent VP)} ], [undef, 0.80, 8], 'protected level not known: no hold');

# --- standby_vps = own: the hold is the installed pair, as for any LPAR ---------------------------------------------
$r = size_standby(%example, policy => 'own', protected => 0.90);
ok($r->{held}, 'own: the reduction is held');
is_deeply([ @{ $r->{pair} }{qw(Ent VP Status)} ], [1.00, 2, 'HOLD'], 'own: the installed pair 1.00 on 2 VPs, no width kept');
is_deeply($r->{tags}, [], 'own: no width tag');
like($r->{action}, qr/No change: a reduction to 0\.80 would leave the entitlement below its protected level of 0\.90/, 'own: the hold as it was');

# --- The installed pair is not one PowerVM accepts: no pair, the width not met and stated -----------------------------
$r = size_standby(%example, current_ent => 2.50, current_vp => 2, protected => 2.40);
ok($r->{held}, 'held with an installed pair PowerVM does not accept');
is_deeply([ @{ $r->{pair} }{qw(Ent VP)} ], [undef, undef], 'no pair is claimed');
is_deeply([ $r->{matched}, $r->{short} ], [0, 1], 'the width is not met this cycle');
is_deeply($r->{tags}, [], 'and the row is not marked matched');
like($r->{action}, qr/Takeover width not met this cycle: add the VPs it lacks before a takeover\./, 'the shortfall is stated in the row');
like($r->{action}, qr/its primary synA has 8 VPs this cycle; this cycle the standby has no valid pair/, 'with the primary\'s VPs');
ok($r->{record}{shortThisCycle} && !$r->{record}{matched}, 'the plan records the width as short this cycle, not matched');

# --- The pair with the width is checked against PowerVM before the VPs are kept ---------------------------------------
my $w8 = UUT::_ha_takeover_width({ policy => 'match_primary', primary => { Source => 'cycle', VP => 8, CycleVP => 8 }, current_vp => 1 });
my %thin = (Ent => 0.20, VP => 8, Status => 'APPLY', Order => 'EITHER', Binding => []);
my $o = UUT::_ha_standby_level_hold(\%thin, 0.25, 0.30, 1, 7, $w8);
ok($o && !defined $o->{widthKept}, '0.30 cannot carry 8 VPs (0.05 a VP): the width is not kept');
is_deeply([ @thin{qw(Ent VP Status)} ], [0.30, 1, 'HOLD'], 'the installed pair is kept');
is_deeply([ UUT::_ha_width_after_hold($w8, \%thin, 1) ], [0, 1], 'and the width is reported short, not matched');
is_deeply([ UUT::_ha_width_after_hold($w8, { Ent => 1.00, VP => 8 }, 1) ], [1, 0], 'a published pair with the primary\'s VPs: matched');
is_deeply([ UUT::_ha_width_after_hold({ %$w8, Basis => 'installed' }, \%thin, 1) ], [1, 0], 'without a plan of the primary: left to the unknown tag');

# --- An LPAR's own hold keeps its wording (no second sentence) -----------------------------------------------------------
my %own_pair = (Ent => 0.50, VP => 2, Status => 'APPLY', Order => 'EITHER', Binding => []);
UUT::_protected_level_hold(\%own_pair, 0.80, 1.00, 2, 7);
is(UUT::_current_cycle_action_text(\%own_pair, 1.00, 2, 7),
   'No change: a reduction to 0.50 would leave the entitlement below its protected level of 0.80 (busy work observed while its pool was contested); held until the cause is found.',
   'an LPAR\'s own hold: one sentence, as before');

# --- One hold for both paths; the fixed standby has its own stated policy --------------------------------------------------
my ($analysis) = $src =~ /^(sub _apply_ha_sizing\s*\{.*?^\})/ms;
my ($final)    = $src =~ /^(sub _cycle_finalise_frame\s*\{.*?^\})/ms;
like($analysis, qr/_ha_standby_level_hold\(\$pair, _protected_level_of\(/, 'the analysis holds a share standby (primary on its frame)');
like($final, qr/_ha_standby_level_hold\(\$pair, \(\$joint_before->\{\$vm\} \/\/ \{\}\)->\{protected\}/, 'the finalisation holds it with the same rule');
unlike($final, qr/_protected_level_hold\(/, 'the finalisation has no other hold of its own');
like($analysis, qr/protectedLevelHold => \$pair->\{ProtectedLevelHold\}/, 'the analysis records the hold in the plan\'s role, as the finalisation does');
my ($fixed_branch) = $analysis =~ /(elsif \(\$entry->\{Treatment\} eq 'standby_fixed'\).*?)\n            else\n/s;
ok(defined $fixed_branch && length($fixed_branch) > 1000, 'the fixed-standby branch of the analysis is found');
unlike($fixed_branch // '', qr/_ha_standby_level_hold|_protected_level_hold/, 'a fixed standby is not held (its stated policy is reported instead)');

done_testing();
