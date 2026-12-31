#!/usr/bin/env perl
# ==============================================================================
# TEST FILE: test/pressure_detail.t
# PURPOSE:   The wording of Pressure Detail (CSV) and of the Result line of the
#            tier hint evidence (5.6), extracted from nfit-profile:
#            _pressure_detail_text. NormRunQ is the run queue over the consumed
#            CPU and its threads, RunQ / (PhysC x SMT): it is named the normalised
#            run queue, never a queue per VP. The percentile, its value, the
#            profile and the codes RunQNorm and RunQAbs stay.
# USAGE:     perl test/pressure_detail.t   (or through dev/run-tests)
# ==============================================================================
use strict;
use warnings;
use Test::More;

my $SRC = $ENV{NFIT_PROFILE} // '../nfit-profile';
open my $fh, '<', $SRC or die "cannot read $SRC: $!\n";
my $src = do { local $/; <$fh> };
close $fh;
my ($code) = $src =~ /^(sub _pressure_detail_text\s*\{.*?^\})/ms or die "could not extract _pressure_detail_text\n";
eval "package UUT;\n$code\n1;" or die "harness eval failed: $@\n";

my $norm = 'normalised run queue high (P90 2.22, Peak_P-99W1) (RunQNorm)';
my $abs = 'absolute run queue high (P99.75 32.00, Peak_P-99W1) (RunQAbs)';
is(UUT::_pressure_detail_text('RunQNorm_Peak_P-99W1(P90=2.22)'), $norm, 'the normalised run queue by its name, with percentile, value, profile and code');
is(UUT::_pressure_detail_text('RunQAbs_Peak_P-99W1(P99.75=32.00)'), $abs, 'the absolute run queue as before');
is(UUT::_pressure_detail_text('MaxCPU, RunQAbs_Peak_P-99W1(P99.75=32.00), RunQNorm_Peak_P-99W1(P90=2.22)'),
   "LPAR maximum (MaxCPU); $abs; $norm", 'all three together, in their order');
is(UUT::_pressure_detail_text('Pool(batch)'), 'pool maximum (batch)', 'a pool maximum as before');
is(UUT::_pressure_detail_text('None'), 'None', 'no pressure as before');
is(UUT::_pressure_detail_text(''), '', 'an empty cell stays empty');
is(UUT::_pressure_detail_text(undef), undef, 'an unknown value stays unknown');

# The one measure that is a queue over the installed VPs keeps its name.
like($src, qr/busy share %s%s; run queue per installed VP %s%s;/, 'width evidence: still the run queue per installed VP');

done_testing();
