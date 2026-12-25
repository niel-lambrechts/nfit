#!/usr/bin/env perl
# ==============================================================================
# TEST FILE: test/growth_persistence.t
# PURPOSE:   The growth persistence advisory (25 December 2026), extracted from
#            the programs:
#            - the engine's _growth_persistence: the halves of the daily series,
#              their slopes on the actual dates, their missing days, the days a
#              slope and a description need, and each description;
#            - nfit-profile's _growth_persistence_rows: what the rationale says,
#              as historical behaviour, and that every description of the
#              engine has a text;
#            - nfit-profile's _growth_check_lines (26 December 2026): the check
#              on every positive allowance, whatever the persistence.
#            End to end: test/growth_persistence_test.py.
# USAGE:     perl test/growth_persistence.t   (or through dev/run-tests)
# ==============================================================================
use strict;
use warnings;
use Test::More;

sub source { my ($path) = @_; open my $fh, '<', $path or die "cannot read $path: $!\n"; local $/; return <$fh>; }
my $engine  = source($ENV{NFIT_ENGINE}  // '../nfit');
my $profile = source($ENV{NFIT_PROFILE} // '../nfit-profile');
my $code = "use POSIX ();\nour \$FLOAT_EPSILON = 1e-9;\n";
$engine =~ /^my (%GROWTH_PERSISTENCE_RULE = \(.*?\);)/ms or die "rule not found\n";
$code .= "our $1\n";
$profile =~ /^my (%GROWTH_PERSISTENCE_TEXT = \(.*?^\);)/ms or die "texts not found\n";
$code .= "our $1\n";
foreach my $wanted ([ \$engine, qw(_growth_persistence calculate_sens_slope _calculate_median) ], [ \$profile, qw(_growth_persistence_rows _growth_check_lines) ])
{
    my ($src, @names) = @$wanted;
    foreach my $name (@names)
    {
        $$src =~ /^(sub \Q$name\E\s*\{.*?^\})/ms or die "could not extract $name\n";
        $code .= "$1\n";
    }
}
eval "package UUT; use Scalar::Util qw(looks_like_number); $code 1;" or die "harness eval failed: $@\n";

my $ALL  = { map { $_ => 1 } 0 .. 6 };
my $WEEK = { map { $_ => 1 } 1 .. 5 };
my $FIRST = 20454;                                            # Thursday 1 January 2026
sub assess { my ($slope, @y) = @_; return UUT::_growth_persistence([ map { [ $_, $y[$_] ] } 0 .. $#y ], $slope, $FIRST, $ALL); }
sub described { return assess(@_)->{description}; }

# --- Each description, 36 days (18 a half) ---------------------------------------------------------------------------
is(described(0.02, map { 2 + 0.02 * $_ } 0 .. 35), 'both_halves', 'a steady rise');
is(described(0.03, (2) x 18, (3) x 18), 'level_change', 'a step at the middle, then a plateau');
is(described(0.02, (map { 2 + 0.04 * $_ } 0 .. 17), (2.7) x 18), 'weaker_recent', 'a rise that stopped');
is(described(0.02, (2) x 18, (map { 2 + 0.04 * $_ } 1 .. 18)), 'recent_half', 'a rise that began in the recent half');
is(described(0.02, (map { 2 + 0.06 * $_ } 0 .. 17), (map { 3 - 0.01 * $_ } 0 .. 17)), 'negative_recent', 'a fall after a rise');
is(described(0.02, (map { 2 + 0.008 * $_ } 0 .. 17), (map { 2.5 + 0.02 * $_ } 0 .. 17)), 'inconclusive', 'an earlier slope between flat and growing');
is(described(0.04, (map { 2 + 0.02 * $_ } 0 .. 17), (map { 3 + 0.02 * $_ } 0 .. 17)), 'both_halves', 'half the slope counts as growth');
is(described(0.04, (map { 2 + 0.02 * $_ } 0 .. 17), (map { 3 - 0.01 * $_ } 0 .. 17)), 'negative_recent', 'a quarter of the slope, falling, counts as negative');

# --- The days a slope and a description need -------------------------------------------------------------------------
my $six = assess(0.02, map { 2 + 0.02 * $_ } 0 .. 12);
is($six->{description}, 'not_assessed', '13 days: six in the earlier half, not assessed');
ok(!exists $six->{earlier}{slope} && !exists $six->{recent}{slope}, '... and no slope');
my $seven = assess(0.02, map { 2 + 0.02 * $_ } 0 .. 13);
is($seven->{description}, 'slopes_only', '14 days: the slopes only');
is_deeply([ map { $seven->{$_}{slope} } qw(earlier recent) ], [ 0.02, 0.02 ], '... of both halves');
is(described(0.02, map { 2 + 0.02 * $_ } 0 .. 34), 'slopes_only', '35 days: 17 in the earlier half, not described');
is(described(0.02, map { 2 + 0.02 * $_ } 0 .. 4), 'not_assessed', 'five days, the fewest a trend is taken on');

# --- Dates, missing days, elapsed time -------------------------------------------------------------------------------
# Weekdays from Thursday 1 January; Tuesday 6 (offset 5) and Friday 16 January (offset 15) have no value.
my @offsets = grep { $WEEK->{ ($FIRST + $_ + 4) % 7 } && $_ != 5 && $_ != 15 } 0 .. 27;
my $gaps = UUT::_growth_persistence([ map { [ $_, 1 + 0.05 * $_ ] } @offsets ], 0.05, $FIRST, $WEEK);
is_deeply($gaps->{earlier}, { days => 9, missingDays => 1, from => '2026-01-01', to => '2026-01-14', slope => 0.05 },
          'the earlier half: weekends are not missing, 6 January is; the slope is per calendar day');
is_deeply($gaps->{recent}, { days => 9, missingDays => 1, from => '2026-01-15', to => '2026-01-28', slope => 0.05 },
          'the recent half: 16 January is missing');
my $odd = assess(0.02, map { 2 + 0.02 * $_ } 0 .. 36);
is_deeply([ $odd->{earlier}{days}, $odd->{recent}{days} ], [ 18, 19 ], 'the recent half takes the odd day');
is($odd->{version}, 1, 'the version of the rule');

# --- The rationale ---------------------------------------------------------------------------------------------------
my $rows = sub { return [ UUT::_growth_persistence_rows({ persistence => $_[0] }, 'O3-95W15') ]; };
my $step = $rows->(assess(0.03, (2) x 18, (3) x 18));
is_deeply([ map { $_->[0] } @$step ], [ '- Growth Persistence', '  - Whole period', '  - Earlier half', '  - Recent half' ], 'a level change: the rows');
is($step->[0][1], 'Possible change in operating level: neither half grows on its own (O3-95W15; historical behaviour, not a forecast)',
   '... names the profile assessed, as historical behaviour');
is($step->[2][1], '+0.0000 cores/day (18 operating days, 2026-01-01 to 2026-01-18)', '... and its earlier half');
is(scalar(@{ $rows->(assess(0.02, map { 2 + 0.02 * $_ } 0 .. 35)) }), 4, 'growth in both halves: the same rows');
like($rows->($gaps)->[2][1], qr/\(9 operating days, 2026-01-01 to 2026-01-14; 1 missing\)$/, 'missing days are stated');
is_deeply($rows->($six), [ [ '- Growth Persistence', 'Not assessed: too few operating days in each half (O3-95W15; historical behaviour, not a forecast)' ] ], 'too few days: one row');
is_deeply([ UUT::_growth_persistence_rows({}, 'O3-95W15') ], [], 'no assessment: no rows');

# --- The check on every positive allowance ---------------------------------------------------------------------------
is_deeply([ UUT::_growth_check_lines(0.4543) ],
          [ 'Is demand expected to keep rising?', 'The growth allowance of +0.4543 cores assumes', 'that the observed increase will continue.',
            'Confirm this assumption against known changes', 'in workload and business activity.' ], 'a positive allowance: the check, line by line');
is((UUT::_growth_check_lines(0.00005))[1], 'The growth allowance of +0.0001 cores assumes', 'the smallest allowance that prints');
is(scalar(() = UUT::_growth_check_lines($_->[0])), 0, $_->[1])
    foreach ([ 0, 'no allowance: no check' ], [ 0.00004, 'an allowance that prints as +0.0000: none' ], [ -0.2, 'a negative figure: none' ],
             [ undef, 'no figure: none' ], [ 'N/A', 'not a number: none' ]);
my %codes = map { $_ => 1 } ($engine =~ /^(sub _growth_persistence\s*\{.*?^\})/ms)[0] =~ /'(negative_recent|level_change|weaker_recent|both_halves|recent_half|inconclusive|slopes_only|not_assessed)'/g;
{ no warnings 'once'; is_deeply([ sort keys %codes ], [ sort keys %UUT::GROWTH_PERSISTENCE_TEXT ], 'every description of the engine has its text'); }

done_testing();
