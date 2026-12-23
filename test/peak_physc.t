#!/usr/bin/env perl
# ==============================================================================
# TEST FILE: test/peak_physc.t
# PURPOSE:   The Peak PhysC invariant (23 December 2026), extracted from
#            nfit-profile: _raw_peak_physc takes the engine's raw peak and its
#            timestamp from the last result that carries them, keeps a measured
#            zero, and returns nothing (never a smoothed peak) where no result
#            carries one; _peak_physc_text states the value or the gap. The
#            engine (nfit) sets its raw tracker from the first eligible reading,
#            a zero included. End to end: test/peak_physc_test.py.
# USAGE:     perl test/peak_physc.t   (or through dev/run-tests)
# ==============================================================================
use strict;
use warnings;
use Test::More;

my $SRC = $ENV{NFIT_PROFILE} // '../nfit-profile';
my $ENGINE = $ENV{NFIT_ENGINE} // '../nfit';
open my $fh, '<', $SRC or die "cannot read $SRC: $!\n";
my $src = do { local $/; <$fh> };
close $fh;
my $code = '';
foreach my $name (qw(_raw_peak_physc _peak_physc_text))
{
    $src =~ /^(sub \Q$name\E\s*\{.*?^\})/ms or die "could not extract $name\n";
    $code .= "$1\n";
}
eval "package UUT; use Scalar::Util qw(looks_like_number);\n$code 1;" or die "harness eval failed: $@\n";

my $smoothed = { metrics => { physc => { 'Peak_P-99W1' => { Peak => 6.95 } } } };
is_deeply([ UUT::_raw_peak_physc([ $smoothed, { metadata => { peakPhyscFromLatestState => '7.2', peakTimestampFromLatestState => '2026-01-06T10:00:00' } } ]) ],
          [ 7.2, '2026-01-06T10:00:00' ], 'the engine\'s raw peak and its timestamp, from the last state');
is_deeply([ UUT::_raw_peak_physc([ { metadata => { peakPhyscFromLatestState => 7.2 } }, { metadata => { entitlement => 4 } } ]) ],
          [ 7.2, undef ], 'from the last result that carries it');
is_deeply([ UUT::_raw_peak_physc([ { metadata => { peakPhyscFromLatestState => 0 } } ]) ], [ 0, undef ], 'a measured zero is a peak');
is_deeply([ UUT::_raw_peak_physc([ { metadata => { peakPhyscFromLatestState => '0' } } ]) ], [ 0, undef ], 'a zero as text too');
is_deeply([ UUT::_raw_peak_physc([ $smoothed, { metadata => {} } ]) ], [ undef, undef ], 'no raw peak: nothing, not the smoothed 6.95');
is_deeply([ UUT::_raw_peak_physc([ { metadata => { peakPhyscFromLatestState => 'N/A' } } ]) ], [ undef, undef ], 'not a number: nothing');
is_deeply([ UUT::_raw_peak_physc(undef) ], [ undef, undef ], 'no results');

is(UUT::_peak_physc_text(7.2, '2026-01-06T10:00:00'), '7.20 cores, the highest reading (at 2026-01-06T10:00:00)', 'the value and its time');
is(UUT::_peak_physc_text(0, undef), '0.00 cores, the highest reading', 'zero');
is(UUT::_peak_physc_text(undef, undef), 'not reported: the engine found no eligible reading', 'the gap, stated');

# The engine's two tracker paths start from the first eligible reading, a zero included.
open my $efh, '<', $ENGINE or die "cannot read $ENGINE: $!\n";
my $engine = do { local $/; <$efh> };
close $efh;
my @guards = ($engine =~ /(!defined \$(?:c->\{raw_peak_tracker\}\{\$vm\}|raw_peak_tracker->\{\$vm\}) \|\| \$physc > )/g);
is(scalar(@guards), 2, 'both raw-peak trackers take a first reading of zero');
unlike($engine, qr/\$physc > \(\$(?:c->\{raw_peak_tracker\}\{\$vm\}|raw_peak_tracker->\{\$vm\}) \/\/ 0\)/, 'no tracker compares against a default of zero');
unlike($engine, qr/peakPhyscFromLatestState\}\s*=\s*\$transform_states_href/, 'no path takes a transform\'s peak as the raw peak');
my ($format) = $engine =~ /^my \$L2_CACHE_FORMAT_VERSION = (\d+);/m;
cmp_ok($format, '>=', 9, 'results cached before the zero was kept are not served');

done_testing();
