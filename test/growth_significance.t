#!/usr/bin/env perl
# ==============================================================================
# TEST FILE: test/growth_significance.t
# PURPOSE:   The significance test behind the growth allowance (25 December
#            2026), extracted from the engine: mann_kendall_test_hamed_rao
#            corrects the Mann-Kendall test for autocorrelated days.
#            - The correction widens the variance: positive autocorrelation makes
#              a trend harder to find, never easier.
#            - It is measured on the ranks of the detrended series, so a trend
#              does not read as autocorrelation.
#            - Negative autocorrelation leaves the standard test unchanged.
#            The p-values are those of pyMannKendall 1.4.3: original_test, and
#            hamed_rao_modification_test(lag=3) where its factor is above 1.
# USAGE:     perl test/growth_significance.t   (or through dev/run-tests)
# ==============================================================================
use strict;
use warnings;
use List::Util qw(sum0 min max);
use Test::More;

my $SRC = $ENV{NFIT_ENGINE} // '../nfit';
open my $fh, '<', $SRC or die "cannot read $SRC: $!\n";
my $src = do { local $/; <$fh> };
close $fh;
my ($max_lag) = $src =~ /^my \$HAMED_RAO_MAX_LAG\s*=\s*(\d+);/m or die "could not find HAMED_RAO_MAX_LAG\n";
my $code = "our (\$HAMED_RAO_MAX_LAG, \$FLOAT_EPSILON) = ($max_lag, 1e-9);\n";
foreach my $name (qw(_mann_kendall_variance _tied_ranks calculate_lag_autocorrelation _standard_normal_cdf _calculate_median
                     calculate_sens_slope mann_kendall_test_standard mann_kendall_test_hamed_rao))
{
    $src =~ /^(sub \Q$name\E\s*\{.*?^\})/ms or die "could not extract $name\n";
    $code .= "$1\n";
}
eval "package UUT; use List::Util qw(sum0 min max);\n$code 1;" or die "harness eval failed: $@\n";

sub corrected { my @y = @_; return UUT::mann_kendall_test_hamed_rao('vm', 'O3-95W15', [ map { [ $_, $y[$_] ] } 0 .. $#y ], 0.05); }
sub standard  { my @y = @_; return UUT::mann_kendall_test_standard([ map { [ $_, $y[$_] ] } 0 .. $#y ], 0.05); }
sub near      { my ($got, $want, $name) = @_; return ok(abs($got - $want) < 1e-5, $name) || diag("got $got, want $want"); }

# --- A mild trend whose own slope read as autocorrelation: p fell from 0.0798 to 0.0085 and an allowance was given ---
my @mild = (2.20, 2.05, 2.00, 2.06, 1.91, 1.98, 2.24, 2.02, 1.99, 2.10, 2.35, 2.25, 2.19, 2.37);
near(standard(@mild)->{p_value}, 0.079802, '14 days: the standard test');
near(corrected(@mild)->{p_value}, 0.079802, '14 days: no autocorrelation once detrended, the same p-value');
is(corrected(@mild)->{passed}, 0, '14 days: no significant trend');

# --- Positive autocorrelation, no trend: the standard test passes, the corrected one does not ------------------------
my @drift = (2.103, 2.162, 1.995, 1.876, 1.965, 1.973, 1.877, 1.889, 1.913, 1.927, 2.02, 2.047, 2.184, 2.247, 2.231,
             2.254, 2.291, 2.264, 2.08, 2.13, 2.097, 2.207, 2.153, 2.152, 2.135, 2.238, 2.182, 2.104, 2.099, 2.032);
my $drift = corrected(@drift);
near(standard(@drift)->{p_value}, 0.026947, 'drifting days: the standard test finds a trend');
near($drift->{p_value}, 0.189296, 'drifting days: the corrected test does not');
is_deeply([ @$drift{qw(passed trend adjustment_factor n_eff variant)} ], [ 0, 'none', '2.8404', '10.56', 'hamed-rao' ],
          'the factor, and 30 days worth about 11');

# --- Positive autocorrelation about a real trend: it stays significant, with a larger p-value ------------------------
my @rise = (2.14, 2.079, 2.103, 2.18, 2.07, 2.183, 2.245, 2.242, 2.299, 2.234, 2.069, 2.166, 2.176, 2.365, 2.432,
            2.408, 2.461, 2.63, 2.723, 2.717, 2.731, 2.684, 2.681, 2.761, 2.753, 2.8, 2.705, 2.606, 2.556, 2.659);
near(corrected(@rise)->{p_value}, 0.003050, 'autocorrelated growth: a strong trend is corrected as well');
is(corrected(@rise)->{trend}, 'increasing', 'autocorrelated growth: still found');

# --- Negative autocorrelation: the published factor alone would pass it (p=0.0113) -----------------------------------
my @swing = (1.997, 1.958, 1.896, 2.046, 1.796, 2.096, 2.052, 2.167, 2.041, 1.948, 2.14, 1.908, 2.209, 1.945, 2.203,
             2.219, 2.057, 2.296, 1.952, 2.116, 2.184, 2.187, 1.973, 2.168, 1.912, 2.191, 2.135, 2.081, 2.073, 2.004);
near(corrected(@swing)->{p_value}, 0.133965, 'alternating days: the p-value of the standard test');
is(corrected(@swing)->{adjustment_factor}, '1.0000', 'alternating days: the factor is not below 1');

# --- Ties, a step, a straight line, a constant -----------------------------------------------------------------------
near(standard((1) x 10, (3) x 21)->{p_value}, 1.00576e-05, 'a step: the variance is corrected for ties');
near(corrected((1) x 10, (3) x 21)->{p_value}, 0.043885, 'a step: its days are autocorrelated');
my $line = corrected(map { 1 + 0.03 * $_ } 0 .. 30);
is_deeply([ @$line{qw(passed trend adjustment_factor)} ], [ 1, 'increasing', '1.0000' ], 'a straight line: rounding in the residuals is no pattern');
is_deeply([ @{ corrected(map { 3 - 0.03 * $_ } 0 .. 30) }{qw(passed trend)} ], [ 1, 'decreasing' ], 'a falling line');
is_deeply([ @{ corrected((2) x 10) }{qw(passed trend p_value)} ], [ 0, 'none', 1 ], 'a constant: no trend');
is(corrected(1, 2, 3), undef, 'fewer than four days: no test');
is_deeply(UUT::_tied_ranks([ 3, 1, 2, 2 ], 1e-6), [ 4, 1, 2.5, 2.5 ], 'tied values share their mean rank');

# --- 600 series of 30 autocorrelated days without a trend (a fixed generator): fewer false trends than uncorrected ---
my $seed = 421;
my $uniform = sub { $seed = ($seed * 16807) % 2147483647; return $seed / 2147483647; };
my %found = (corrected => 0, standard => 0, above => 0);
for (1 .. 600)
{
    my ($e, @y) = (0);
    for (1 .. 50)
    {
        $e = 0.5 * $e + 0.1 * ($uniform->() + $uniform->() + $uniform->() - 1.5);
        push @y, 2 + $e;
    }
    @y = @y[20 .. 49];
    my ($c, $s) = (corrected(@y), standard(@y));
    $found{corrected} += $c->{passed};
    $found{standard}  += $s->{passed};
    $found{above}++ if ($c->{p_value} < $s->{p_value} - 1e-12);
}
is($found{above}, 0, 'the correction never lowers a p-value');
cmp_ok($found{corrected}, '<', 0.85 * $found{standard}, "false trends: $found{corrected} corrected, $found{standard} uncorrected of 600");

done_testing();
