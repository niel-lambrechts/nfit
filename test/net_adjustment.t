#!/usr/bin/env perl
# ==============================================================================
# TEST FILE: test/net_adjustment.t
# PURPOSE:   Net Adjustment in Base Demand (5.3.1; 25 December 2026), extracted
#            from nfit-profile: _net_adjustment_text states the change from the
#            pre-growth base the report shows to the unrounded final
#            recommendation, signed, in cores and as a share of the base.
#            End to end: test/net_adjustment_test.py.
# USAGE:     perl test/net_adjustment.t   (or through dev/run-tests)
# ==============================================================================
use strict;
use warnings;
use Test::More;

my $SRC = $ENV{NFIT_PROFILE} // '../nfit-profile';
open my $fh, '<', $SRC or die "cannot read $SRC: $!\n";
my $src = do { local $/; <$fh> };
close $fh;
$src =~ /^(sub _net_adjustment_text\s*\{.*?^\})/ms or die "could not extract _net_adjustment_text\n";
eval "package UUT; use Scalar::Util qw(looks_like_number);\n$1\n1;" or die "harness eval failed: $@\n";

is(UUT::_net_adjustment_text(4.58, 5.18), '+0.6000 cores (Change: +13.1%)', 'growth: against the pre-growth base');
is(UUT::_net_adjustment_text(2.0, 3.1), '+1.1000 cores (Change: +55.0%)', 'growth and run-queue uplift together');
is(UUT::_net_adjustment_text(1.145, 1.145), '+0.0000 cores (Change: +0.0%)', 'unchanged');
is(UUT::_net_adjustment_text(2.0, 1.5), '-0.5000 cores (Change: -25.0%)', 'a reduction keeps its minus sign');
is(UUT::_net_adjustment_text(2.0, 1.99999), '+0.0000 cores (Change: +0.0%)', 'no "-0.0000"');
is(UUT::_net_adjustment_text(0, 0.5), '+0.5000 cores', 'a zero base: no percentage');
is(UUT::_net_adjustment_text(undef, 1), 'N/A', 'no base');
is(UUT::_net_adjustment_text(1, 'N/A'), 'N/A', 'no final value');

done_testing();
