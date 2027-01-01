#!/usr/bin/env perl
# ==============================================================================
# TEST FILE: test/clipping_rule.t
# PURPOSE:   The run queue term of the engine's clipping test (1 January 2027),
#            extracted from nfit: the P95 run queue is divided by the logical
#            CPUs of the LPAR (VPs x SMT), not by the SMT mode alone. Equal load
#            on each thread gives an equal answer for any VP count and SMT mode;
#            real queue pressure still raises the confidence; the limit of 1.5 is
#            strict and read unrounded; unknown configurations are stated, never
#            assumed; readings of several configurations are each read against
#            their own; a cap or a pool as the ceiling changes nothing in the term.
#            End to end, on both reading paths: test/clipping_rule_test.py.
# USAGE:     perl test/clipping_rule.t   (or through dev/run-tests)
# ==============================================================================
use strict;
use warnings;
use Test::More;

my $ENGINE = $ENV{NFIT_ENGINE} // '../nfit';
open my $fh, '<', $ENGINE or die "cannot read $ENGINE: $!\n";
my $src = do { local $/; <$fh> };
close $fh;
my $code = '';
foreach my $name (qw(calculate_percentile _run_queue_per_logical_cpu _configurations_between _calculate_clipping_metrics))
{
    $src =~ /^(sub \Q$name\E\s*\{.*?^\})/ms or die "could not extract $name\n";
    $code .= "$1\n";
}
foreach my $name (qw(CLIPPING_DEFINITE_THRESHOLD CLIPPING_POTENTIAL_THRESHOLD PCR_LOW_CONFIDENCE_THRESHOLD PCR_HIGH_CONFIDENCE_THRESHOLD FLOAT_EPSILON))
{
    $src =~ /^(my \$$name\s*=[^;]*;)/m or die "could not extract $name\n";
    $code = "$1\n$code";
}
$src =~ /^(my %CLIPPING_RULE = [^;]*;)/m or die "could not extract the rule\n";
$code = "$1\n$code";
eval "package UUT; use List::Util qw(min max sum0); use Scalar::Util qw(looks_like_number);\nsub _ceiling_evidence { return undef; }\n$code 1;" or die "harness eval failed: $@\n";

# 200 readings with a flat top just below the ceiling (base 0.3 + 0.35), or at it (0.6 + 0.35).
sub load_of { my ($ceiling, $top) = @_; return [ map { $ceiling * ($_ < 100 ? 0.3 : $top) } 0 .. 199 ]; }
sub clip { my ($ceiling, $top, $queue, $smt, $vps, %more) = @_; return UUT::_calculate_clipping_metrics(load_of($ceiling, $top), (ref($queue) ? $queue : [ ($queue) x 200 ]), $ceiling, $smt, $more{epochs}, $vps, $more{threads}); }

# --- Equal load on each thread: one answer, whatever the width and SMT mode ---
foreach my $smt (1, 2, 4, 8)
{
    foreach my $vps (1, 2, 4, 12, 24, 48)
    {
        my $r = clip($vps, 0.93, 0.6 * $vps * $smt, $smt, $vps);
        is($r->{isClipped}, 0, "0.6 runnable a thread is no queue: $vps VPs, SMT$smt");
        is($r->{platformMarkers}{aix_runq_saturation}, '0.60', '... and the marker says so');
        $r = clip($vps, 0.93, 2 * $vps * $smt, $smt, $vps);
        is($r->{isClipped}, 1, "2 runnable a thread is a queue: $vps VPs, SMT$smt");
        cmp_ok(abs($r->{clippingConfidence} - 0.85), '<', 1e-9, '... and adds 0.2');
        cmp_ok(abs($r->{unmetDemandEstimate} - $vps * 0.93 * 0.85 * 0.3 * 0.25), '<', 1e-9, '... with the hidden demand in proportion');
    }
}

# --- Strict, and unrounded ---
is(clip(4, 0.93, 48, 8, 4)->{isClipped}, 0, 'exactly 1.5 a thread is not above the limit');
my $just = clip(4, 0.93, 48.01, 8, 4);
is_deeply([ $just->{isClipped}, $just->{platformMarkers}{aix_runq_saturation} ], [ 1, '1.50' ], 'just above it is, though the marker rounds to 1.50');
cmp_ok(abs($just->{runQueue}{perLogicalCpu} - 48.01 / 32), '<', 1e-12, '... and the unrounded value is stored');

# --- Identity and inputs ---
is($just->{rule}, 'clipping-2', 'the rule is stated');
is_deeply([ @{ $just->{runQueue} }{qw(status virtualProcessors smt logicalCpus)} ], [ 'assessed', 4, 8, 32 ], 'with the configuration');
cmp_ok(abs($just->{inputs}{p999} - 3.72), '<', 1e-9, 'and the percentiles it rests on');
is(UUT::_calculate_clipping_metrics([ 1 ], [ 1 ], 4, 8, undef, 4)->{rule}, 'clipping-2', 'also where there is too little to work on');

# --- The ceiling is a cap or the pool: the term is the queue for each logical CPU, as for any LPAR ---
foreach my $case ([ 'a cap of 2.0 on 4 VPs', 2, 4 ], [ 'a pool of 6 under 12 VPs', 6, 12 ])
{
    my ($name, $ceiling, $vps) = @$case;
    is(clip($ceiling, 0.93, 0.6 * $vps * 8, 8, $vps)->{isClipped}, 0, "$name, no queue");
    is(clip($ceiling, 0.93, 2 * $vps * 8, 8, $vps)->{isClipped}, 1, "$name, a queue");
    my $at = clip($ceiling, 0.99, 0.6 * $vps * 8, 8, $vps);
    is_deeply([ $at->{isClipped}, sprintf('%.2f', $at->{clippingConfidence}) ], [ 1, '0.95' ], "$name, at the ceiling: flagged without the term");
}

# --- Unknown configurations ---
foreach my $case ([ 'VPs', undef, 8, qr/virtual processors/ ], [ 'VPs of 0', 0, 8, qr/virtual processors/ ], [ 'SMT', 4, undef, qr/SMT mode/ ], [ 'SMT as text', 4, 'N/A', qr/SMT mode/ ])
{
    my ($name, $vps, $smt, $why) = @$case;
    my $r = clip(4, 0.93, 400, $smt, $vps);
    is_deeply([ $r->{isClipped}, $r->{runQueue}{status} ], [ 0, 'not assessed' ], "$name unknown: the term is left out");
    like($r->{runQueue}{reason}, $why, '... and the reason is stated');
    ok(!exists $r->{platformMarkers}{aix_runq_saturation}, '... with no marker');
}
is(clip(4, 0.93, [], 8, 4)->{runQueue}{reason}, 'no run queue readings', 'no run queue');

# --- Several configurations in one window ---
my @epochs = map { 1000 + 60 * $_ } 0 .. 199;
my $change = [ { from => 0, vps => 4, smt => 8 }, { from => $epochs[100], vps => 12, smt => 8 } ];
my $own = clip(12, 0.93, [ map { 0.6 * 8 * ($_ < 100 ? 4 : 12) } 0 .. 199 ], 8, 12, epochs => \@epochs, threads => $change);
is($own->{platformMarkers}{aix_runq_saturation}, '0.60', 'each reading against the logical CPUs of its own configuration');
is_deeply($own->{runQueue}{configurations}, [ { virtualProcessors => 4, smt => 8 }, { virtualProcessors => 12, smt => 8 } ], '... which are stated');
my $early = clip(12, 0.93, [ map { $_ < 100 ? 64 : 10 } 0 .. 199 ], 8, 12, epochs => \@epochs, threads => $change);
is($early->{platformMarkers}{aix_runq_saturation}, '2.00', 'a queue on the smaller width is not diluted by the later one');
is(clip(12, 0.93, 500, 8, 12, threads => $change)->{runQueue}{reason}, 'the configuration changed and the times of the readings are not known', 'without times: not assessed');
is(clip(12, 0.93, 200, 8, 12, threads => [ { from => 0, vps => 12, smt => 8 }, { from => 5, vps => 12, smt => 8 } ])->{runQueue}{logicalCpus}, 96, 'an entitlement change alone is one configuration here');

my $states = [ map { { start_epoch => $_->[0], metadata => { virtual_cpus => $_->[1], smt => 8 } } } ([ 200, 6 ], [ 100, 4 ], [ 300, 12 ]) ];
my $between = sub { return [ map { $_->{vps} } @{ UUT::_configurations_between($states, @_) } ]; };
is_deeply($between->(210, 250), [ 6 ], 'the configuration of a time');
is_deeply($between->(150, 250), [ 4, 6 ], 'those of a range, in time order');
is_deeply($between->(50, 1000), [ 4, 6, 12 ], 'a range that starts before the first');
is_deeply($between->(300, 400), [ 12 ], 'the last');
is_deeply(UUT::_configurations_between([], 1, 2), [], 'none');

# --- Both reading paths give the test the same streams, and no entry of an earlier rule is served ---
my ($format) = $src =~ /^my \$L2_CACHE_FORMAT_VERSION = (\d+);/m;
cmp_ok($format, '>=', 13, 'results cached under the earlier rule are not served');
my @calls = ($src =~ /= _calculate_clipping_metrics\(/g);
is(scalar(@calls), 1, 'one place works the test out, for both reading paths');

done_testing();
