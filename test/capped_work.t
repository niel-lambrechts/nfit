#!/usr/bin/env perl
# ==============================================================================
# TEST FILE: test/capped_work.t
# PURPOSE:   Recurring served work of a capped LPAR (%CAPPED_WORK_RULE): the
#            level at full precision, with no one-core floor; the entitlement it
#            supports; the count of readings above a fractional entitlement; and
#            what a reduction is called. The live subroutines are extracted from
#            nfit-profile.
# USAGE:     perl test/capped_work.t   (or through dev/run-tests)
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
for my $name (qw(_incident_add _incident_close _incident_days _incident_time_text _incident_text _plain_day _episode_keep_day _episode_incident _incident_reduction_text _profile_options _episode_class _episode_new _episode_add _episode_result _episode_minutes_for _episode_tier_of_profile
                 _capped_work_tracker _capped_work_add _capped_work_result _capped_readings_above _capped_evidence_gap _capped_work_for
                 _entitlement_granule _capped_work_bound _capped_work_record _capped_work_target _capped_work_text _capped_level_text _capped_reduction
                 _capped_exposure_count _count_text _capped_action_sentences _capped_action _stored_plan_unchecked_caps
                 _binding_cap_tracker _binding_cap_limits _binding_cap_add _binding_cap_result _binding_cap_for _binding_cap_record _binding_cap_text
                 _capped_floor _capped_limit_mark _readings_text _ceil_to_granule _structural_shown_value _safe_dig))
{
    $src =~ /^(sub \Q$name\E\s*\{.*?^\})/ms or die "could not extract $name from $SRC\n";
    $code .= "$1\n\n";
}
my $rules = join("\n", map { $src =~ /^(our %\Q$_\E = \(.*?\);)/ms or die "$_ not found\n"; $1 } qw(EPISODE_RULE WIDTH_EVIDENCE_RULE CAPPED_WORK_RULE BINDING_CAP_RULE));

eval qq{
package UUT;
use strict; use warnings;
use List::Util qw(min max uniq);
use Scalar::Util qw(looks_like_number);
use JSON ();
$rules
our \$PROFILE_HOURS_CLOCK_NAME;
our (\%CAPPED_WORK, \@profiles, \$round_arg, \$roundup_arg);
our (\$DEFAULT_ROUND_INCREMENT, \$STRUCTURAL_ENT_TOLERANCE, \$FLOAT_EPSILON, \$SYSTEM_CPU_CADENCE) = (0.05, 0.005, 1e-9, 1);
# Two calendars: every minute, and the hours from eight to five.
sub _episode_population { return \$_[0]; }
sub _calendar_of_vm { return \$_[0]; }
sub _profile_local_epoch { return \$_[0]; }
sub _exposure_population_label { return 'online hours'; }
sub _profile_calendar
{
    my (\$key) = \@_;
    my \$bits = '';
    vec(\$bits, \$_, 1) = ((\$key =~ /online/) ? (\$_ % 1440 >= 480 && \$_ % 1440 < 1020) : 1) ? 1 : 0 for (0 .. 7 * 1440 - 1);
    return { bits => \$bits };
}
sub _episode_expected { my (\$key, \$from, \$to) = \@_; return (\$to - \$from + 1) * ((\$key =~ /online/) ? 540 / 1440 : 1); }
$code
1;
} or die "harness eval failed: $@\n";

my $DAY0 = 20000;

# The evidence of an LPAR: a base level, and episodes of (day, first minute, minutes, level).
sub evidence
{
    my ($base, $days, @episodes) = @_;
    my %at;
    foreach my $e (@episodes)
    {
        $at{ $e->[0] * 1440 + $e->[1] + $_ } = $e->[3] for (0 .. $e->[2] - 1);
    }
    my $t = UUT::_capped_work_tracker('a', { 'none|0' => [ 5, 10, 15, 30 ], 'online|1' => [15] }, 0);
    @{$t}{qw(from to firstDay)} = ($DAY0 * 1440, ($DAY0 + $days) * 1440 - 1, $DAY0 - 1);
    foreach my $m (0 .. $days * 1440 - 1)
    {
        my $v = $at{$m} // (ref($base) ? $base->($m) : $base);
        UUT::_capped_work_add($t, $DAY0 * 1440 + $m, $v) if (defined $v);
    }
    return UUT::_capped_work_result($t, $days);
}

@UUT::profiles = ({ name => 'G3-95W15', flags => '-p 95 -w 15' }, { name => 'O3-95W15', flags => '-p 95 -w 15 -online -no-weekends' });
my $set = sub { $UUT::CAPPED_WORK{a} = evidence(@_); };
my $bound = sub { my ($profile, $installed) = @_; return (UUT::_capped_work_bound('a', $profile, $installed))[0]; };

# --- The level ---------------------------------------------------------------------------
# The VP width rule ignores readings at or below one core. That would leave every one of these without protection.
$set->(0.30, 30, map { [ $_, 540, 30, 0.95 ] } (2, 9, 16, 23));
is(UUT::_capped_work_for('a', 'G3-95W15')->{level}, 0.95, 'a level below one core is recurring work');
is(sprintf('%.2f', $bound->('G3-95W15', 1.00)), '0.95', 'it bounds the entitlement');
$set->(0.30, 30, map { [ $_, 540, 30, 1.00 ] } (2, 9));
is(sprintf('%.2f', $bound->('G3-95W15', 1.00)), '1.00', 'exactly one core too');
$set->(0.10, 30, map { [ $_, 540, 30, 0.12 ] } (2, 9));
is(sprintf('%.2f', $bound->('G3-95W15', 1.00)), '0.15', 'and a tenth of a core');
$set->(0.30, 30, [ 2, 540, 30, 0.95 ]);
is(sprintf('%.2f', $bound->('G3-95W15', 1.00)), '0.30', 'on one day only it does not recur: the ordinary level is what recurs');
$set->(0.30, 30, map { [ $_, 540, 14, 0.95 ] } (2, 9));
is(sprintf('%.2f', $bound->('G3-95W15', 1.00)), '0.30', 'fourteen minutes are not an episode of tier 3');
is(sprintf('%.2f', $bound->('G1-99W5', 1.00)), '0.95', 'but one of tier 1 (five minutes)');
is(sprintf('%.2f', $bound->('G2-98W10', 1.00)), '0.95', 'and of tier 2 (ten minutes)');
is(sprintf('%.2f', $bound->('G4-90W15', 1.00)), '0.30', 'and none of tier 4 (thirty minutes)');

# --- Bounded, rounded up -----------------------------------------------------------------
$set->(0.60, 30, map { [ $_, 540, 30, 1.2345 ] } (2, 9));
is(sprintf('%.2f', $bound->('G3-95W15', 2.00)), '1.25', 'rounded up to the entitlement increment');
{
    local $UUT::roundup_arg = 0.10;
    is(sprintf('%.2f', $bound->('G3-95W15', 2.00)), '1.30', 'of the run');
    local $UUT::round_arg = 0.25;
    is(sprintf('%.2f', $bound->('G3-95W15', 2.00)), '1.25', 'to nearest is upwards here too');
}
is(sprintf('%.2f', $bound->('G3-95W15', 1.23)), '1.23', 'never above the installed entitlement');
is(UUT::_capped_work_target('a', 'G3-95W15', 0.80, 2.00), 1.25, 'a target below it is raised to it');
is(UUT::_capped_work_target('a', 'G3-95W15', 1.60, 2.00), 1.60, 'one above it stays');
is(UUT::_capped_work_target('a', 'G3-95W15', 2.40, 2.00), 2.40, 'and so does an increase');
is(UUT::_capped_work_target('b', 'G3-95W15', 0.80, 2.00), 0.80, 'an LPAR that is not capped is not touched');

# --- Outside the hours of the planning profile ---------------------------------------------
$set->(0.60, 30, map { [ $_, 120, 30, 1.95 ] } (2, 9));
is(UUT::_capped_work_for('a', 'O3-95W15')->{level}, 1.95, 'work at night binds an online profile: the cap applies at any hour');
is(UUT::_capped_work_for('a', 'O3-95W15')->{hours}, 'all hours', 'and the hours say so');

# --- Leaving out readings that cannot raise the level changes nothing ----------------------
srand(20261228);
my $wrong = 0;
foreach my $case (1 .. 6)
{
    my (@v, $x);
    $x = 0.5;
    foreach my $m (0 .. 30 * 1440 - 1)
    {
        $x = 0.97 * $x + 0.03 * 0.5 + (rand() - 0.5) * 0.15;
        $v[$m] = (rand() < 0.0005) ? undef : ($x < 0.01) ? 0.01 : 0 + sprintf('%.4f', $x);
    }
    my $result = evidence(sub { return $v[ $_[0] ]; }, 30);
    foreach my $n (5, 10, 15, 30)
    {
        my %best;
        foreach my $d (0 .. 29)
        {
            foreach my $s (0 .. 1440 - $n)
            {
                my ($low, $whole) = (99, 1);
                foreach my $m ($d * 1440 + $s .. $d * 1440 + $s + $n - 1)
                {
                    ($whole = 0, last) unless (defined $v[$m]);
                    $low = $v[$m] if ($v[$m] < $low);
                    last if ($low <= ($best{$d} // 0));
                }
                $best{$d} = $low if ($whole && $low > ($best{$d} // 0));
            }
        }
        my $want = (sort { $b <=> $a } values %best)[1];
        $wrong++ if (abs($want - $result->{classes}{'none|0'}{$n}{level}) > 1e-12);
    }
}
is($wrong, 0, 'the level is the second-best day of a plain search, for every episode length');

# --- Too little evidence -------------------------------------------------------------------
$set->(0.30, 27, map { [ $_, 540, 30, 0.95 ] } (2, 9));
ok(!defined $bound->('G3-95W15', 1.00), 'twenty-seven days: no protection');
is(UUT::_capped_evidence_gap($UUT::CAPPED_WORK{a}), '27 days in its current configuration, 28 needed', 'and the reason');
$set->(sub { return ($_[0] % 1440 < 180) ? undef : 0.30; }, 30, map { [ $_, 540, 30, 0.95 ] } (2, 9));
ok(!defined $bound->('G3-95W15', 1.00), 'an eighth of the minutes missing: no protection');
is(UUT::_capped_evidence_gap($UUT::CAPPED_WORK{a}), '88% of its minutes sampled, 90% needed', 'and the reason');
is(UUT::_capped_evidence_gap(undef), 'no CPU readings of its current configuration', 'nothing at all');

# --- The readings above an entitlement -------------------------------------------------------
$set->(0.30, 30, [ 2, 540, 8, 0.95 ], [ 5, 600, 3, 0.52 ], [ 5, 700, 1, 0.501 ]);
my $above = sub { return [ UUT::_capped_readings_above($UUT::CAPPED_WORK{a}{above}, $_[0]) ]; };
is_deeply($above->(0.30), [ 12, 2 ], 'above 0.30');
is_deeply($above->(0.50), [ 12, 2 ], '0.501 is above 0.50');
is_deeply($above->(0.51), [ 11, 2 ], 'and not above 0.51');
is_deeply($above->(0.52), [ 8, 1 ], '0.52 is not above 0.52');
is_deeply($above->(0.95), [ 0, 0 ], 'nothing above the highest');
is_deeply($above->(0.29), [ 43200, 30 ], 'every reading above 0.29');

# --- A cap that appears to bind (%BINDING_CAP_RULE) -------------------------------------------
# Readings of an LPAR: [day, minute, PhysC, run queue or undef], in time order.
my $paired = sub
{
    my ($entitlement, $smt, @readings) = @_;
    my $b = UUT::_binding_cap_tracker();
    UUT::_binding_cap_limits($b, { entitlement => $entitlement, smt => $smt });
    UUT::_binding_cap_add($b, @{$_}[0, 2, 3]) foreach (@readings);
    $UUT::CAPPED_WORK{c} = { cadence => 1, classes => {}, binding => UUT::_binding_cap_result($b) };
    return sub { my ($profile, $installed) = @_; return UUT::_binding_cap_for('c', $profile // 'G3-95W15', $installed // $entitlement); };
};
# Minutes 0 to $length - 1 of each day, at the cap where $at says so.
my $pattern = sub { my ($length, $at, @days) = @_; return map { my $d = $_; map { [ $d, $_, ($at->($_) ? (2.0, 24) : (1.0, 2)) ] } (0 .. $length - 1) } (@days ? @days : (1, 2)); };
my %binds = (
    '11 of 12 minutes'    => [ sub { $_[0] % 12 < 11 }, 1, 1, 1, 1 ],
    '10 of 20 minutes'    => [ sub { $_[0] % 20 < 10 }, 1, 1, 1, 1 ],
    '10 of 30 minutes'    => [ sub { $_[0] % 30 < 10 }, 1, 1, 0, 0 ],
    'one minute an hour'  => [ sub { $_[0] % 60 == 0 }, 0, 0, 0, 0 ],
    'one minute in ten'   => [ sub { $_[0] % 10 == 0 }, 0, 0, 0, 0 ],
    'five minutes once'   => [ sub { $_[0] >= 100 && $_[0] < 105 }, 1, 0, 0, 0 ],
);
foreach my $name (sort keys %binds)
{
    my ($at, @want) = @{ $binds{$name} };
    my $for = $paired->(2.00, 8, $pattern->(480, $at));
    is_deeply([ map { ($for->($_)->{status} eq 'binding') ? 1 : 0 } qw(G1-99W5 G2-98W10 G3-95W15 G4-90W15) ], \@want, "$name, in the four tiers");
}
is($paired->(2.00, 8, $pattern->(480, sub { 1 }, 1))->()->{status}, 'notShown', 'one day is not enough');
is($paired->(2.00, 8, $pattern->(8, sub { 1 }, 1 .. 20))->()->{status}, 'notShown', 'nor are eight minutes on each of twenty days: a stretch belongs to one day');
is($paired->(2.00, 8, $pattern->(15, sub { 1 }))->()->{bound}, 2.00, 'fifteen on two days are, and the bound is the installed entitlement');
is($paired->(2.00, 8, $pattern->(15, sub { 1 }))->('G3-95W15', 1.50)->{status}, 'otherEntitlement', 'which has to be the one that was measured');

# Not in the same reading.
my $apart = $paired->(2.00, 8, map { my $d = $_; ((map { [ $d, $_, 2.0, 2 ] } (0 .. 119)), (map { [ $d, $_, 1.0, 24 ] } (240 .. 359))) } (1 .. 7));
is_deeply([ @{ $apart->() }{qw(status near both)} ], [ 'notShown', 840, 0 ], 'the consumption in the morning and the queue in the afternoon');
my $minute_apart = $paired->(2.00, 8, map { my $d = $_; map { [ $d, $_, ($_ % 2 ? (2.0, 2) : (1.0, 24)) ] } (0 .. 119) } (1 .. 7));
is($minute_apart->()->{both}, 0, 'and one minute after the other');

# Gaps. A missing reading, or one without a run queue, counts neither way.
my $gaps = $paired->(2.00, 8, grep { $_->[1] % 5 < 2 } $pattern->(120, sub { 1 }));
is($gaps->()->{status}, 'binding', 'three of five readings missing, every other at the cap');
my $no_queue = $paired->(2.00, 8, map { [ @{$_}[0 .. 2], ($_->[1] % 5 < 2 ? $_->[3] : undef) ] } $pattern->(120, sub { 1 }));
is_deeply([ @{ $no_queue->() }{qw(status both nearUnpaired)} ], [ 'binding', 96, 144 ], 'the same without a run queue in them');
is($paired->(2.00, 8, map { [ @{$_}[0 .. 2], undef ] } $pattern->(120, sub { 1 }))->()->{status}, 'noRunQueue', 'without any there is nothing to say');
is($paired->(2.00, undef, $pattern->(120, sub { 1 }))->()->{status}, 'smtUnknown', 'nor without the SMT setting');

# The thresholds.
my $level = sub { my ($entitlement, $smt, $physc, $runq) = @_; return $paired->($entitlement, $smt, map { my $d = $_; map { [ $d, $_, $physc, $runq ] } (0 .. 59) } (1, 2))->()->{status}; };
is_deeply([ map { $level->(@$_) } ([ 2, 8, 1.92, 16 ], [ 2, 8, 1.919, 16 ], [ 2, 8, 1.92, 15.9 ]) ], [ qw(binding notShown notShown) ], '96% of the entitlement and entitlement x SMT, both reached');
is_deeply([ map { $level->(@$_) } ([ 0.5, 8, 0.48, 4 ], [ 0.5, 8, 0.48, 3.9 ], [ 0.5, 4, 0.48, 2 ], [ 2, 4, 2, 8 ], [ 2, 2, 2, 4 ], [ 2, 1, 2, 2 ]) ],
          [ qw(binding notShown binding binding binding binding) ], 'fractional entitlements and SMT8, 4, 2 and 1');
is_deeply([ map { $level->(@$_) } ([ 0.05, 8, 0.05, 0.5 ], [ 0.05, 8, 0.05, 1 ]) ], [ qw(notShown binding) ], 'below one runnable thread the LPAR was idle for part of the reading');

# Which protection set the figure.
$UUT::CAPPED_WORK{c} = { %{ evidence(0.60, 30, map { [ $_, 540, 30, 1.50 ] } (2, 9)) }, binding => $UUT::CAPPED_WORK{c}{binding} };
$paired = undef;
{
    my $b = UUT::_binding_cap_tracker();
    UUT::_binding_cap_limits($b, { entitlement => 2, smt => 8 });
    UUT::_binding_cap_add($b, @{$_}[0, 2, 3]) foreach ($pattern->(15, sub { 1 }));
    $UUT::CAPPED_WORK{c}{binding} = UUT::_binding_cap_result($b);
}
my ($floor, $work, $cap) = UUT::_capped_floor('c', 'G3-95W15', 2.00);
is_deeply([ $floor, sprintf('%.2f', $work->{bound}), $cap->{bound} ], [ 2, '1.50', 2 ], 'recurring work supports 1.50; the cap binds at 2.00');
UUT::_capped_limit_mark($work, $cap, 2.00, 1.20, 3);
is_deeply([ map { $_->{limited} ? 1 : 0 } $work, $cap ], [ 0, 1 ], 'the cap kept it');
$cap->{bound} = undef;
UUT::_capped_limit_mark($work, $cap, 1.50, 1.20, 3);
is(($work->{limited} ? 1 : 0), 1, 'and where it does not bind, the recurring work');
is(UUT::_capped_work_target('c', 'G3-95W15', 1.20, 2.00), 2.00, 'a target is not below it');
is(UUT::_capped_work_target('c', 'G3-95W15', 2.60, 2.00), 2.60, 'and an increase stays');

# --- What a reduction is called ---------------------------------------------------------------
my $call = sub
{
    my ($installed, $cycle, $target, %more) = @_;
    return UUT::_capped_reduction({ installed => $installed, cycle => $cycle, target => $target, evidence => $UUT::CAPPED_WORK{a}, %more });
};
is($call->(1.00, 0.95, 0.95)->{status}, 'noExposure', 'assessed with no exposure');
is($call->(1.00, 0.30, 0.30)->{status}, 'exposure', 'assessed with exposure');
is($call->(1.00, 1.00, 0.30)->{status}, 'exposure', 'a target of later cycles is a reduction too');
is($call->(1.00, 1.00, 1.00)->{status}, 'notReduced', 'no reduction');
is($call->(1.00, 1.20, 1.20)->{status}, 'notReduced', 'an increase');
is(UUT::_capped_action('Reduce entitlement 1.00 to 0.30.', $call->(1.00, 0.30, 0.30)),
    'Reduce entitlement 1.00 to 0.30. This LPAR is capped: it used more than the proposed 0.30 in 12 minutes on 2 days. Confirm that work before lowering the cap.',
    'the Action asks for a review');
is(UUT::_capped_action('Reduce entitlement 1.00 to 0.95.', $call->(1.00, 0.95, 0.95)), 'Reduce entitlement 1.00 to 0.95.', 'and is left alone where there is nothing to say');
$set->(0.30, 10);
is($call->(1.00, 0.50, 0.50)->{status}, 'insufficientEvidence', 'ten quiet days are not enough to clear it');
is($call->(1.00, 0.20, 0.20)->{status}, 'exposure', 'and what was seen above it in them is exposure');
is(UUT::_capped_reduction({ installed => 1, cycle => 0.5, target => 0.5 })->{status}, 'insufficientEvidence', 'no evidence is not a clearance');
is(UUT::_capped_action('Event window: Reduce entitlement 1.00 to 0.50.', $call->(1.00, 0.50, 0.50)),
    'Event window: Reduce entitlement 1.00 to 0.50. This LPAR is capped, and the reduction is not checked against recurring work: 10 days in its current '
    . 'configuration, 28 needed. Confirm its busiest periods before lowering the cap.', 'the words of an event stay in front');

# --- A saved plan from before the rule ---------------------------------------------------------
my $plan = sub { my (%p) = @_; return { members => { a => { capped => 1, planningProfile => 'G3', installedEntitlement => 2, profiles => { G3 => {%p} } } } }; };
ok(defined UUT::_stored_plan_unchecked_caps($plan->(entitlement => 1.40)), 'a reduction that was not checked: the plan is not used');
ok(!defined UUT::_stored_plan_unchecked_caps($plan->(entitlement => 1.95, cappedWork => {}, bindingCap => {})), 'one that was: used');
ok(defined UUT::_stored_plan_unchecked_caps($plan->(entitlement => 1.95, cappedWork => {})), 'one that did not look at the cap: not used');
ok(!defined UUT::_stored_plan_unchecked_caps($plan->(entitlement => 2.00)), 'no reduction: used');

done_testing();
