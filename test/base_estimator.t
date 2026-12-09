#!/usr/bin/perl
# Regression cover for the pooled Base PhysC estimator (v10 step 4): the weighted low-load cut and percentile (inverse
# of the weighted empirical CDF) in nfit, the ceiling of a configuration state, and nfit-profile's record and line.
# Extracts the live subroutines.
use strict;
use warnings;
use Test::More;
use Scalar::Util qw(looks_like_number);

sub extract
{
    my ($file, @names) = @_;
    open my $fh, '<', $file or die "cannot open $file: $!";
    my $src = do { local $/; <$fh> };
    close $fh;
    my $code = '';
    for my $name (@names)
    {
        $src =~ /^(sub \Q$name\E\s*\{.*?^\})/ms or die "could not extract $name from $file\n";
        $code .= "$1\n\n";
    }
    return $code;
}
my $code = "package UUT;\nuse Scalar::Util qw(looks_like_number);\nuse JSON::PP;\nsub JSON::true { JSON::PP::true } sub JSON::false { JSON::PP::false }\n"
         . extract($ENV{NFIT_ENGINE} // '../nfit', qw(_pooled_weighted_percentile _state_ceiling))
         . extract($ENV{NFIT_PROFILE} // '../nfit-profile', qw(_base_estimator_record _base_estimator_line));
eval "$code\n1;" or die "harness eval failed: $@\n";

my $one = sub { 1 };
my $bins = sub { my ($day, @v) = @_; return [ [ \@v, [ [ $day, scalar @v ] ] ] ]; };
my @ten = map { $_ / 4 } (1 .. 10);       # 0.25 .. 2.50, exact in single precision

# Equal weights: the order statistic at the inverse of the empirical CDF.
is((UUT::_pooled_weighted_percentile($bins->(100, reverse @ten), 50, 0, $one))[0], 1.25, 'P50 of ten: the 5th value');
is((UUT::_pooled_weighted_percentile($bins->(100, @ten), 51, 0, $one))[0], 1.50, 'P51: the 6th');
is((UUT::_pooled_weighted_percentile($bins->(100, @ten), 100, 0, $one))[0], 2.50, 'P100: the highest');
is((UUT::_pooled_weighted_percentile($bins->(100, @ten), 0, 0, $one))[0], 0.25, 'P0: the lowest');
is((UUT::_pooled_weighted_percentile($bins->(100, @ten), 90, 0, $one))[1], 10, 'and the number of readings');

# Weights by operating day: a recent day dominates.
my $two_days = [ [ [ 1, 1, 1, 1, 4, 4 ], [ [ 1, 4 ], [ 2, 2 ] ] ] ];
is((UUT::_pooled_weighted_percentile($two_days, 50, 0, $one))[0], 1, 'equal weights: four of six readings are 1');
is((UUT::_pooled_weighted_percentile($two_days, 50, 0, sub { $_[0] == 2 ? 4 : 1 }))[0], 4, 'day 2 four times as heavy: 4 at P50');

# The low-load cut: the lowest share of the weight, values equal to the cut kept.
my $ties = $bins->(7, 1, 1, 2, 2, 2, 2, 3, 4, 5, 6);
is((UUT::_pooled_weighted_percentile($ties, 0, 30, $one))[0], 2, 'a 30% cut lands inside the 2s: every 2 is kept');
is((UUT::_pooled_weighted_percentile($ties, 50, 30, $one))[0], 2, 'P50 of the eight kept (2,2,2,2,3,4,5,6) is the 4th');
is((UUT::_pooled_weighted_percentile($ties, 60, 30, $one))[0], 3, 'P60 of the eight kept is the 5th');
is((UUT::_pooled_weighted_percentile($ties, 50, 30, sub { 2 }))[0], 2, 'a common weight changes nothing');

# Bins and runs: values across bins, runs cut at the samples, negatives read as zero, no readings no value.
my $split = [ [ [ 3, 1 ], [ [ 5, 2 ] ] ], [ [ 2, -0.5 ], [ [ 6, 5 ] ] ] ];
is((UUT::_pooled_weighted_percentile($split, 0, 0, $one))[0], 0, 'a negative smoothed value counts as 0');
is((UUT::_pooled_weighted_percentile($split, 100, 0, $one))[1], 4, 'a run longer than its samples stops at their end');
is_deeply([ UUT::_pooled_weighted_percentile([], 50, 0, $one) ], [], 'no readings');
is_deeply([ UUT::_pooled_weighted_percentile([ [ [ 1, 2 ], undef ] ], 50, 0, $one) ], [], 'values without day runs are not read');

# A state's ceiling.
is(UUT::_state_ceiling({ metadata => { capped => 1, entitlement => 2.5, virtual_cpus => 4 } }), 2.5, 'capped: the entitlement');
is(UUT::_state_ceiling({ metadata => { capped => 0, virtual_cpus => 16, pool_cpu => 12 } }), 12, 'uncapped: VPs within the pool');
is(UUT::_state_ceiling({ metadata => { capped => 0, virtual_cpus => 8, pool_cpu => 0 } }), 8, 'no pool size: the VPs');

# nfit-profile: the saved plan's record and the rationale line.
my $shadow = { name => 'pooled-weighted', value => '9.9415', legacy => '9.9724', applied => 0, halfLifeDays => 30, lowerCeilingStates => 0 };
my %rec = UUT::_base_estimator_record($shadow);
is_deeply([ @{ $rec{baseEstimator} }{qw(name value legacy halfLifeDays lowerCeilingStates)} ], [ 'pooled-weighted', 9.9415, 9.9724, 30, 0 ],
          'the plan record holds the estimator as numbers');
ok(!$rec{baseEstimator}{applied}, 'not applied');
is_deeply([ UUT::_base_estimator_record(undef) ], [], 'no estimator, no record');
like(UUT::_base_estimator_line($shadow), qr/^Base Estimator \(shadow, not applied\) +: 9\.9415 cores \(pooled, age-weighted, half-life 30 days; the value used is the legacy 9\.9724\)\n$/,
     'shadow line');
like(UUT::_base_estimator_line({ %$shadow, applied => 1, lowerCeilingStates => 2 }),
     qr/^Base Estimator +: 9\.9415 cores \(pooled, age-weighted, half-life 30 days; the legacy estimator gives 9\.9724\); 2 states with a lower ceiling than today's pooled in\n$/,
     'applied line, with states of a lower ceiling');
is(UUT::_base_estimator_line(undef), '', 'no line without an estimator');
done_testing();
