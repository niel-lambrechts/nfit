#!/usr/bin/env perl
# ==============================================================================
# _ceiling_evidence (nfit, v10 D-049): how long one window's PhysC stayed near
# its configuration ceiling. The sub and its constants are extracted from
# ../nfit. Checked: time at each level; the longest run, ended by a sample below
# the run level and by a missing sample (a gap); time at another sampling
# interval; the run queue per VP near the ceiling and at mid load; no run-queue
# figure without the VPs; no evidence where the times are missing or not paired.
# Run from the test directory: perl ceiling_evidence.t
# ==============================================================================
use strict;
use warnings;
use Test::More;

my $source = do { open my $fh, '<', '../nfit' or die "cannot open ../nfit: $!"; local $/; <$fh> };
my ($constants) = $source =~ /^(my \$CEILING_EVIDENCE_VERSION.*?my \@CEILING_MID_BAND[^\n]*\n)/ms or die "constants not found";
my ($sub) = $source =~ /^(sub _ceiling_evidence\n\{.*?\n\})\n/ms or die "_ceiling_evidence not found";
our ($CEILING_EVIDENCE_VERSION, @CEILING_EVIDENCE_LEVELS, $CEILING_RUN_LEVEL, $CEILING_GAP_FACTOR, @CEILING_MID_BAND);
eval $constants . $sub; die $@ if $@;

# A window of samples: [epoch, PhysC, RunQ] from a list of (PhysC, RunQ) at one interval, with optional gaps.
sub window
{
    my ($interval, $samples, %gap_before) = @_;
    my ($t, @physc, @runq, @epoch) = (1_790_000_000);
    for my $i (0 .. $#$samples)
    {
        $t += $gap_before{$i} // 0;
        push @epoch, $t;
        push @physc, $samples->[$i][0];
        push @runq,  $samples->[$i][1];
        $t += $interval;
    }
    return (\@physc, \@runq, \@epoch);
}

# Ceiling 4 VPs. 12 samples: 3 at mid load, 5 at 3.9 (97.5%), 1 at 3.7 (92.5%), 3 at 4.0.
my @samples = ((map { [2.4, 4] } 1 .. 3), (map { [3.9, 16] } 1 .. 5), [3.7, 8], (map { [4.0, 20] } 1 .. 3));
my $e = _ceiling_evidence(window(60, \@samples), 4, 4);
is($e->{version}, 1, 'version');
is($e->{samplingIntervalS}, 60, 'interval from the sample times');
is($e->{samples}, 12, 'samples');
is($e->{minutesAt90}, 9, 'minutes at 90%: 5 + 1 + 3');
is($e->{minutesAt95}, 8, 'minutes at 95%');
is($e->{minutesAt99}, 3, 'minutes at 99%');
is($e->{longestRunMinutes}, 5, 'a sample below the run level ends a run');
is($e->{runqPerVpNear}, 4, 'run queue per VP near the ceiling: median 16 / 4');
is($e->{runqPerVpMid}, 1, 'run queue per VP at mid load: 4 / 4');

# The same samples with a missing sample (a gap of 5 minutes) inside the run of five.
$e = _ceiling_evidence(window(60, \@samples, 6 => 300), 4, 4);
is($e->{longestRunMinutes}, 3, 'a gap ends a run');
is($e->{minutesAt95}, 8, 'a gap does not change the time at a level');

# At 300 seconds the same samples are five times as long.
$e = _ceiling_evidence(window(300, \@samples), 4, 4);
is($e->{samplingIntervalS}, 300, '300-second interval');
is($e->{longestRunMinutes}, 25, 'run in minutes at 300 seconds');

# Without the VPs there is no run-queue figure; the rest stands.
$e = _ceiling_evidence(window(60, \@samples), 4, undef);
ok(!exists $e->{runqPerVpNear} && !exists $e->{runqPerVpMid}, 'no run-queue figure without the VPs');
is($e->{minutesAt95}, 8, 'time at a level without the VPs');

# No evidence without paired times.
my ($physc, $runq, $epoch) = window(60, \@samples);
ok(!defined _ceiling_evidence($physc, $runq, [], 4, 4), 'no times');
ok(!defined _ceiling_evidence($physc, $runq, [ @$epoch[0 .. 5] ], 4, 4), 'times not paired with the values');
ok(!defined _ceiling_evidence($physc, $runq, $epoch, 0, 4), 'no ceiling');

done_testing();
