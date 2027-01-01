#!/usr/bin/env perl
# ==============================================================================
# TEST FILE: test/clipping_as_read.t
# PURPOSE:   Stored clipping results of the earlier rule, read under the current
#            one (1 January 2027), extracted from nfit-profile. The engine's own
#            test (nfit) is the reference: random windows are worked out under
#            both rules, the earlier result is stored with two decimals, and
#            _clipping_as_read must give what the current rule gives, or say that
#            it cannot tell. Then: whose VPs are used, a configuration changed in
#            the window, no configuration stored, the limit itself, a cap and a
#            pool as the ceiling, records that state their rule, and the values
#            the seasonal models read (hidden demand, occurrence peak).
# USAGE:     perl test/clipping_as_read.t   (or through dev/run-tests)
# ==============================================================================
use strict;
use warnings;
use Test::More;

sub source_of { my ($path) = @_; open my $fh, '<', $path or die "cannot read $path: $!\n"; local $/; return scalar(<$fh>); }
sub subs_of { my ($src, @names) = @_; return join('', map { my $n = $_; $src =~ /^(sub \Q$n\E\s*\{.*?^\})/ms or die "could not extract $n\n"; "$1\n" } @names); }
my $src = source_of($ENV{NFIT_PROFILE} // '../nfit-profile');
my $engine = source_of($ENV{NFIT_ENGINE} // '../nfit');

my ($rule) = $src =~ /^(our %CLIPPING_RULE = .*?\);)\n/ms or die "no rule\n";
eval "package UUT; use Time::Piece; use Scalar::Util qw(looks_like_number); our %SEASONAL_CLIPPING_RESTATED; $rule\n"
    . subs_of($src, qw(_safe_dig _clipping_as_read _occurrence_entry _event_clipping_as_read _clipping_change _snapshot_clipping_state _stored_occurrence_start
                       _remeasure_event_span _resolve_layer_a_occurrence_value _resolve_layer_a_peak_from_snapshot)) . '1;' or die "harness eval failed: $@\n";
my $constants = join("\n", map { $engine =~ /^(my \$$_\s*=[^;]*;)/m or die "no $_\n"; $1 }
    qw(CLIPPING_DEFINITE_THRESHOLD CLIPPING_POTENTIAL_THRESHOLD PCR_LOW_CONFIDENCE_THRESHOLD PCR_HIGH_CONFIDENCE_THRESHOLD FLOAT_EPSILON));
my ($engine_rule) = $engine =~ /^(my %CLIPPING_RULE = [^;]*;)/m or die "no engine rule\n";
eval "package ENGINE; use List::Util qw(min max sum0); use Scalar::Util qw(looks_like_number);\n$constants\n$engine_rule\nsub rule { return %CLIPPING_RULE; }\nsub _ceiling_evidence { return undef; }\n"
    . subs_of($engine, qw(calculate_percentile _run_queue_per_logical_cpu _calculate_clipping_metrics)) . '1;' or die "engine eval failed: $@\n";

my %engine_rule = ENGINE::rule();
is_deeply([ @UUT::CLIPPING_RULE{qw(version queue)} ], [ @engine_rule{qw(version queue)} ], 'the engine and the reader name the same rule and limit');

# --- Random windows: both rules by the engine, the earlier one as it was stored ---
sub stored
{
    my ($physc, $queue, $ceiling, $smt) = @_;
    # The earlier rule: the run queue against the SMT mode alone, which is the current rule for an LPAR of one VP.
    my $m = ENGINE::_calculate_clipping_metrics($physc, $queue, $ceiling, $smt, undef, 1);
    return { isClipped => $m->{isClipped}, clippingConfidence => $m->{clippingConfidence}, capacityLimit => $ceiling, unmetDemandEstimate => $m->{unmetDemandEstimate},
             unclippedPeakEstimate => 3 + $m->{unmetDemandEstimate}, platformSpecificMarkers => { aix_runq_saturation => $m->{platformMarkers}{aix_runq_saturation} } };
}
sub months_of { return { Configuration_States => [ map { { Start => "$_->[0]T00:00:00Z", End => "$_->[1]T23:59:59Z", Generic => { MaxUsableCPU => $_->[3] // $_->[2] }, Platform => { AIX => { VirtualCPUs => $_->[2] } } } } @_ ] }; }
srand(20270101);
my %count;
my @wrong;
foreach my $n (1 .. 6000)
{
    my $vps = (1, 2, 3, 4, 6, 8, 12, 24, 48)[ int(rand(9)) ];
    my $smt = (1, 2, 4, 8)[ int(rand(4)) ];
    my $ceiling = (rand() < 0.3 && $vps > 1) ? sprintf('%.2f', $vps * (0.2 + 0.7 * rand())) + 0 : $vps;
    my ($top, $spread, $flat) = (0.86 + 0.15 * rand(), 0.15 * rand(), 20 + int(rand(80)));
    my $physc = [ map { $ceiling * ($_ < $flat ? 0.3 : $top - $spread * (199 - $_) / 200) } 0 .. 199 ];
    my $each = (rand() < 0.2) ? 1.45 + 0.1 * rand() : 3 * rand();
    my $queue = [ map { $each * $vps * $smt * ($_ < 100 ? 0.5 : 1) } 0 .. 199 ];
    my $old = stored($physc, $queue, $ceiling, $smt);
    my $new = ENGINE::_calculate_clipping_metrics($physc, $queue, $ceiling, $smt, undef, $vps);
    foreach my $known (1, 0)
    {
        my $as = UUT::_clipping_as_read($old, undef, ($known ? months_of([ '2026-03-01', '2026-03-31', $vps, $ceiling ]) : undef), '2026-03-30', '2026-03-31');
        $count{"$known $as->{status}"}++;
        next if ($as->{status} eq 'undecided');
        push @wrong, "$n known=$known VPs=$vps" if ($as->{isClipped} != $new->{isClipped} || abs($as->{unmetDemandEstimate} - $new->{unmetDemandEstimate}) > 1e-9
            || abs($as->{unclippedPeakEstimate} - 3 - $new->{unmetDemandEstimate}) > 1e-9 || ($new->{isClipped} && abs($as->{clippingConfidence} - $new->{clippingConfidence}) > 1e-9));
    }
}
is_deeply(\@wrong, [], '6,000 random windows: read as the current rule gives them, with and without the VPs');
cmp_ok($count{'1 restated'}, '>', 500, "many read otherwise than stored ($count{'1 restated'})");
cmp_ok($count{'1 undecided'} // 0, '<', 60, 'with the VPs known, only the limit itself is not settled (' . ($count{'1 undecided'} // 0) . ')');
cmp_ok($count{'0 undecided'}, '>', $count{'1 undecided'} // 0, "without them, more is ($count{'0 undecided'})");
note(join(', ', map { "$_: $count{$_}" } sort keys %count));

# --- Whose VPs ---
sub clip { my (%over) = @_; return { isClipped => 1, clippingConfidence => 0.85, capacityLimit => 12, unmetDemandEstimate => 0.85, unclippedPeakEstimate => 12.05, platformSpecificMarkers => { aix_runq_saturation => '7.20' }, %over }; }
sub read_as { my ($clip, $occurrence, $configuration, @days) = @_; return UUT::_clipping_as_read($clip, $occurrence, $configuration, (@days ? @days : ('2026-03-30', '2026-03-31'))); }
my $twelve = { ceiling => 12, ceiling_kind => 'virtual processors' };
is_deeply([ @{ read_as(clip(), $twelve) }{qw(status isClipped unmetDemandEstimate)} ], [ 'restated', 0, 0 ], 'the ceiling, where that was the VPs');
cmp_ok(abs(read_as(clip(), $twelve)->{unclippedPeakEstimate} - 11.2), '<', 1e-9, 'and the peak without the hidden demand');
my $small = clip(capacityLimit => 4);
is(read_as($small, undef, months_of([ '2026-01-01', '2026-03-31', 4 ]))->{status}, 'as stored', '7.2 a VP thread on 4 VPs is 1.8: a queue');
is(read_as($small, undef, months_of([ '2026-01-01', '2026-03-15', 4 ], [ '2026-03-16', '2026-05-31', 12 ]), '2026-03-02', '2026-03-03')->{status}, 'as stored', 'the VPs then, not those after the change');
is(read_as(clip(), undef, months_of([ '2026-01-01', '2026-03-15', 4 ], [ '2026-03-16', '2026-05-31', 12 ]))->{status}, 'restated', '... and after it');
my $capped = clip(capacityLimit => 2, platformSpecificMarkers => { aix_runq_saturation => '6.00' });
is(read_as($capped, undef, months_of([ '2026-03-01', '2026-03-31', 8, 2 ]))->{status}, 'restated', 'a cap of 2 on 8 VPs: the VPs, not the cap');
is(read_as($capped, { ceiling => 2, ceiling_kind => 'entitlement' }, months_of([ '2026-03-01', '2026-03-31', 3, 2 ]))->{status}, 'as stored', 'a cap of 2 on 3 VPs: 2.0 a logical CPU');
my $change = read_as($capped, undef, months_of([ '2026-03-01', '2026-03-30', 3, 2 ], [ '2026-03-31', '2026-03-31', 8, 2 ]));
is_deeply([ @{$change}{qw(status reason isClipped unmetDemandEstimate)} ], [ 'undecided', 'its VPs changed in the days it was measured on', 1, 0.85 ], 'two widths under one cap in the window: not decided, as stored');
is(read_as(clip(capacityLimit => 2, platformSpecificMarkers => { aix_runq_saturation => '20.00' }), undef, months_of([ '2026-03-01', '2026-03-30', 3, 2 ], [ '2026-03-31', '2026-03-31', 4, 2 ]))->{status}, 'as stored', '... unless both give one answer');
is(read_as($capped, undef, months_of([ '2026-04-10', '2026-05-31', 8, 2 ]))->{reason}, 'the VPs it was measured on are not recorded', 'a configuration of another time is not used');
is(read_as($capped, undef, undef)->{status}, 'undecided', 'no configuration stored');
is(read_as(clip(platformSpecificMarkers => { aix_runq_saturation => '9.00' }), undef, undef)->{status}, 'restated', 'none needed where the capacity limit alone settles it: at least 12 VPs');

# --- The limit, and records to leave alone ---
is(read_as(clip(platformSpecificMarkers => { aix_runq_saturation => '18.00' }), $twelve)->{reason}, 'its run queue is at the limit of the test, which two decimals do not settle', '18.00 on 12 VPs');
is(read_as(clip(platformSpecificMarkers => { aix_runq_saturation => '18.01' }), $twelve)->{status}, 'as stored', '18.01 is above it');
is(read_as(clip(platformSpecificMarkers => { aix_runq_saturation => '17.99' }), $twelve)->{status}, 'restated', '17.99 is below it');
is(read_as(clip(platformSpecificMarkers => { aix_runq_saturation => '1.50' }), $twelve)->{status}, 'restated', 'a stored 1.50 with 0.85: the term was in it');
is(read_as(clip(clippingConfidence => 0.75, platformSpecificMarkers => { aix_runq_saturation => '1.50' }), $twelve)->{status}, 'as stored', 'a stored 1.50 with 0.75: it was not');
is(read_as(clip(clippingConfidence => 0.95, platformSpecificMarkers => { aix_runq_saturation => '1.50' }), $twelve)->{status}, 'undecided', 'a stored 1.50 with 0.95: either way');
is(read_as(clip(clippingConfidence => 0.95, capacityLimit => 1, platformSpecificMarkers => { aix_runq_saturation => '1.50' }), { ceiling => 1, ceiling_kind => 'virtual processors' })->{status}, 'as stored', 'one VP: the two rules are one');
is(read_as(clip(clippingConfidence => 0.95, platformSpecificMarkers => { aix_runq_saturation => '0.60' }), $twelve)->{status}, 'as stored', 'a flag that did not rest on the run queue');
is(read_as(clip(rule => 'clipping-2'), $twelve)->{status}, 'as stored', 'a record that states its rule');
is(read_as(clip(isClipped => 0, clippingConfidence => 0.5), $twelve)->{status}, 'as stored', 'a record without the flag');
is(read_as(clip(clippingConfidence => 'unknown'), $twelve)->{reason}, 'its clipping record is incomplete', 'a record without its confidence');
is(read_as(undef, { clipped => 1 })->{reason}, 'its clipping record is missing', 'a flagged occurrence without its record');
is(read_as(undef, { clipped => 0 })->{status}, 'as stored', 'an unflagged one');
is(read_as(undef, undef), undef, 'nothing stored');

# --- What the seasonal models read ---
sub month_with
{
    my ($clip, %occurrence) = @_;
    my $entry = { vm => 'app1', profile => 'P', occurrence_start => '2026-03-30', occurrence_end => '2026-03-31', raw_peak_value => 11.5, latent_peak_value => 12.35, clipped => 1, %occurrence };
    return { MonthlyWorkloadAnalysis => {}, SeasonalEventSnapshots => { sale => { periodStartDate => '2026-03-30', periodEndDate => '2026-03-31',
             results => { PeakValue => { app1 => { P => 11.2 } }, ClippingInfo => { app1 => { P => $clip } }, OccurrencePeaks => [ $entry ] } } } };
}
sub resolve { my ($month, $purpose) = @_; return UUT::_resolve_layer_a_peak_from_snapshot($month->{SeasonalEventSnapshots}{sale}{results}, 'app1', 'P', 1, 'sale', '2026-03', $purpose, $month); }
my $month = month_with(clip(), %$twelve);
my $before = join('|', map { $month->{SeasonalEventSnapshots}{sale}{results}{OccurrencePeaks}[0]{$_} } qw(latent_peak_value clipped));
is_deeply([ @{ resolve($month, 'profile') }{qw(value hidden_demand)} ], [ 11.2, 0 ], 'the demand without the false hidden part');
is_deeply([ @{ resolve($month, 'peak') }{qw(value is_raw)} ], [ 11.5, 1 ], 'the occurrence peak as measured');
is(join('|', map { $month->{SeasonalEventSnapshots}{sale}{results}{OccurrencePeaks}[0]{$_} } qw(latent_peak_value clipped)), $before, 'the stored record is not changed');
is_deeply(\%UUT::SEASONAL_CLIPPING_RESTATED, { 'sale 2026-03' => { 'app1|P' => 1 } }, 'and it is counted once');
my $both = month_with(clip(clippingConfidence => 1, unmetDemandEstimate => 2), %$twelve);
cmp_ok(abs(resolve($both, 'profile')->{hidden_demand} - 1.9), '<', 1e-9, 'a flag that stands without the term keeps its hidden demand, in proportion');
cmp_ok(abs(resolve($both, 'peak')->{value} - 13.4), '<', 1e-9, '... in the occurrence peak too');
my $current = month_with(clip(rule => 'clipping-2'), %$twelve);
is_deeply([ resolve($current, 'profile')->{value}, resolve($current, 'peak')->{value} ], [ 11.2 + 0.85, 12.35 ], 'a current record as it is');

is(UUT::_clipping_change($month->{SeasonalEventSnapshots}{sale}, $month, 'app1', 'P'), undef, 'a decided record keeps nothing back');
my $open = month_with(clip(platformSpecificMarkers => { aix_runq_saturation => '18.00' }), %$twelve);
is_deeply(UUT::_clipping_change($open->{SeasonalEventSnapshots}{sale}, $open, 'app1', 'P'),
          { kind => 'clipping', known => 1, reason => 'its run queue is at the limit of the test, which two decimals do not settle', from => '2026-03-30', to => '2026-03-31', months => [ '2026-03' ], atLeast => 11.2 },
          'an undecided one does, with what was measured as a lower bound');
is_deeply(UUT::_snapshot_clipping_state($open->{SeasonalEventSnapshots}{sale}, $open), { undecided => { app1 => 1 }, restated => '', pairs => [ [ 'app1', 'P' ] ] }, 'the state of its snapshot');
is(UUT::_snapshot_clipping_state($current->{SeasonalEventSnapshots}{sale}, $current), undef, 'a snapshot of the current rule has none: nothing is made again for it');

done_testing();
