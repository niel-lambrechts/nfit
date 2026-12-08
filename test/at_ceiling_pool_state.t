#!/usr/bin/env perl
# ==============================================================================
# NAME     : test/at_ceiling_pool_state.t
# PURPOSE  : The pool state of the minutes an LPAR spent at its own width (v10 D-049), by sub-extraction of the
#            member-exposure pass of nfit-profile: _exposure_process_day counts each such minute as open (the pool had
#            spare capacity), contested (other LPARs were using it), alone (full with this LPAR's own work) or
#            unknown (no pool verdict, or no PhysB in the minute); _contested_block keeps the counts per day as
#            atCeiling, on evaluated days, per profile-hours population. Minutes below the width count nowhere.
# USAGE    : perl at_ceiling_pool_state.t      (from test/; or via dev/run-tests)
# ==============================================================================
use strict;
use warnings;
use Test::More;

my $SRC = $ENV{NFIT_PROFILE} // '../nfit-profile';
open my $fh, '<', $SRC or die "cannot open $SRC: $!";
my $src = do { local $/; <$fh> };
close $fh;
my $code = "package UUT;\nuse Scalar::Util qw(looks_like_number);\nuse List::Util qw(sum sum0 min max);\nuse Time::Piece; use Time::Seconds;\n"
         . "our \$STRUCTURAL_ENT_TOLERANCE = 0.005;\n"      # read only by the joint check, which these trackers do not carry
         . "our (\$PROFILE_LOCAL_TZ, \%PROFILE_OFFSET_BY_HOUR);\n"      # no site time zone: the staged clock (QA-1)
         . "our (\$PROFILE_HOURS_CLOCK_NAME, \$CURRENT_MGSYS, \$vms_config, \%PROFILE_CALENDAR, \%PROFILE_CALENDAR_NAMED, \%PROFILE_CALENDAR_BINDING_OF);\n";   # standard calendars, no rebinding (v10 step 1b)
foreach my $decl ('%MEMBER_EXPOSURE_RULES', '@AT_CEILING_STATES', '@MEMBER_EXPOSURE_COLUMNS', '%EVIDENCE_INTERVAL')
{
    my $sigil_name = quotemeta($decl);
    $src =~ /^(my $sigil_name = .*?;)\n/ms or die "could not extract $decl\n";
    (my $line = $1) =~ s/^my /our /;
    $code .= "$line\n";
}
for my $name (qw(_exposure_at_own_width _exposure_process_day _exposure_population_admits _exposure_tolerance _evidence_cadence
                 _evidence_nearest _contested_block _pool_iso
                 _population_admits_at _clock_window_at _profile_local_epoch _profile_utc_offset_at
                 _calendar_of_vm _profile_calendar_binding _profile_calendar _calendars_standard _calendar_build))
{
    $src =~ /^(sub \Q$name\E\s*\{.*?^\})/ms or die "could not extract $name from $SRC\n";
    $code .= "$1\n\n";
}
eval "$code\n1;" or die "harness eval failed: $@\n";

# One LPAR, uncapped, 4 VPs (its own width: PhysC >= 3.8), alone in a pool of 4 processors; a roomy shared pool.
my $day = int(1_788_220_800 / 86400);            # 2026-09-01, 00:00 UTC
my $t0 = $day * 86400;
my (%cpu, %pool, %physical);
my $minute = sub
{
    my ($m, $c, $b, $pool_busy) = @_;
    my $at = $t0 + 60 * $m;
    $cpu{$at} = [ 1, $c, (defined $b ? (1, $b) : (0, 0)), 0, 0 ];
    $pool{$at} = { value => $pool_busy, size => 4 } if defined $pool_busy;
    $physical{$at} = { idle => 40, size => 64 };
};
$minute->($_, 3.85, 3.0, 3.85) foreach (0 .. 9);      # open: the pool had spare capacity (headroom 0.15)
$minute->($_, 3.85, 3.0, 4.00) foreach (10 .. 19);    # contested: full, 0.15 of it other LPARs' work
$minute->($_, 3.90, 3.0, 3.95) foreach (20 .. 24);    # alone: full with its own work (others 0.05)
$minute->($_, 3.90, 3.0, undef) foreach (25 .. 29);   # unknown: no pool observation
$minute->(30, 3.90, undef, 3.90);                      # unknown: no PhysB in the minute
$minute->($_, 3.85, 3.0, 3.85) foreach (31 .. 34);    # spare in the pool, the frame short of spare cores (below)
$physical{ $t0 + 60 * $_ } = { idle => 0, size => 64 } foreach (31 .. 34);
$minute->($_, 2.00, 1.5, 2.00) foreach (35 .. 59);    # below its width: counted nowhere

my @trackers = map { {
    vm => 'vmW', pool => 11, population => $_, profiles => [ 'P' ], from => $t0, to => $t0 + 3600, stateStart => $t0,
    thresholds => [], entitlement => 2.0, vp => 4, capped => 0, ceiling => 4, daily => {},
} } ('none', 'online');
UUT::_exposure_process_day(\@trackers, $day, { vmW => \%cpu }, { 11 => \%pool }, \%physical);

my $counts = $trackers[0]{daily}{$day}{atCeiling};
is_deeply($counts, [ 10, 14, 5, 6 ], 'open, contested, alone, unknown: the minutes at its own width by pool state; a short frame '
          . 'with spare in the pool is contested, never alone (never read as the pool maximum)');
ok(!defined $trackers[1]{daily}{$day}{atCeiling}, 'a population that does not admit the hour counts nothing');

my ($block) = UUT::_contested_block(\@trackers);
my $at = $block->{vmW}[0]{populations}{none}{atCeiling};
is_deeply($at, { '2026-09-01' => { open => 10, contested => 14, alone => 5, unknown => 6 } },
          'kept per evaluated day, by name, with no empty state');
ok(!exists $block->{vmW}[0]{populations}{online}, 'nothing for a population without an eligible minute');

# A capped LPAR's own width is 98% of its entitlement.
no warnings 'once';
my %rule = %UUT::MEMBER_EXPOSURE_RULES;
ok(UUT::_exposure_at_own_width(1.96, 2.0, 4, 1, \%rule) && !UUT::_exposure_at_own_width(1.95, 2.0, 4, 1, \%rule),
   'capped: 98% of the entitlement');
ok(UUT::_exposure_at_own_width(3.80, 2.0, 4, 0, \%rule) && !UUT::_exposure_at_own_width(3.79, 2.0, 4, 0, \%rule),
   'uncapped: 95% of the VPs');

done_testing();
