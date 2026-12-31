#!/usr/bin/env perl
# ==============================================================================
# TEST FILE: test/runq_transform.t
# PURPOSE:   The RunQ transforms nfit-profile requests of the engine
#            (build_transform_manifest, extracted from nfit-profile), v10 D-047.
#            Each profile is in exactly one NormRunQ transform, on its own RunQ
#            smoothing (--runq-decay, else its PhysC decay). With
#            --runq-perc-behavior match the PhysC percentile is requested there,
#            also without a --runq-norm-perc list. A profile whose two decays
#            agree is requested exactly as before, so its cached engine results
#            stay valid. AbsRunQ is unchanged.
# USAGE:     perl test/runq_transform.t   (or through dev/run-tests)
# ==============================================================================
use strict;
use warnings;
use Test::More;
use File::Basename qw(dirname);
use File::Spec;

my $SRC = $ENV{NFIT_PROFILE} or die "NFIT_PROFILE not set\n";
open my $fh, '<', $SRC or die "cannot read $SRC: $!\n";
my $src = do { local $/; <$fh> };
close $fh;
my $subs = join("\n", map { $src =~ /^(sub $_\s*\{.*?^\})/ms ? $1 : die "could not extract $_\n" } qw(_profile_options build_transform_manifest));
eval "package UUT; use Scalar::Util qw(looks_like_number); "
   . "our (\$DEFAULT_AVG_METHOD, \$DEFAULT_DECAY_LEVEL, \$DEFAULT_NFIT_RUNQ_AVG_METHOD, \$MANDATORY_PEAK_PROFILE_FOR_HINT, "
   . "\$runq_perc_behavior_mode) = ('ema', 'medium', 'ema', 'Peak_P-99W1', 'match'); $subs 1;"
    or die "harness eval failed: $@\n";

my $PEAK = '-p 99.75 -w 1 --filter-above-perc 30 --decay high --runq-decay low --runq-abs-perc "90,99.75" '
         . '--runq-norm-perc "50,90" --enable-growth-prediction --max-growth-inflation-percent 15';
my $G1   = '-p 99 -w 5 --filter-above-perc 30 --decay medium --runq-decay medium --runq-abs-perc 90 '
         . '--runq-norm-perc "50,90" --enable-growth-prediction --max-growth-inflation-percent 15';

# The transforms of one metric that hold a profile: [key, transform] pairs, in key order.
sub holding
{
    my ($manifest, $metric, $profile) = @_;
    return [ map { [ $_, $manifest->{$_} ] }
             sort grep { $manifest->{$_}{metric} eq $metric && exists $manifest->{$_}{profiles}{$profile} } keys %$manifest ];
}
sub manifest
{
    my ($behaviour, @profiles) = @_;
    return UUT::build_transform_manifest([ map { +{ name => $_->[0], flags => $_->[1] } } @profiles ], 'ema', $behaviour);
}

# The peak profile: PhysC on high, RunQ on low. One NormRunQ transform, on low, with the matched tail first.
{
    my $m = manifest('match', [ 'Peak_P-99W1', $PEAK ], [ 'G1-99W5', $G1 ]);
    my $norm = holding($m, 'NormRunQ', 'Peak_P-99W1');
    is(scalar @$norm, 1, 'the peak profile is in one NormRunQ transform');
    is($norm->[0][1]{decay}, 'low', 'on its own RunQ smoothing (--runq-decay low), not its PhysC decay');
    is($norm->[0][1]{window}, 1, 'with its window');
    is_deeply($norm->[0][1]{profiles}{'Peak_P-99W1'}{percentiles}, [ 99.75, 50, 90, 25, 75 ],
              'holding the PhysC-aligned tail and the distribution the pressure checks read');
    my $abs = holding($m, 'AbsRunQ', 'Peak_P-99W1');
    is(scalar @$abs, 1, 'AbsRunQ: one transform');
    is($abs->[0][1]{decay}, 'low', 'AbsRunQ on low, as before');
    is_deeply($abs->[0][1]{profiles}{'Peak_P-99W1'}{percentiles}, [ 90, 99.75 ], 'AbsRunQ percentiles as before');
}

# A profile whose two decays agree is requested exactly as before (the old mirror and its own transform were one).
{
    my $m = manifest('match', [ 'G1-99W5', $G1 ]);
    my $norm = holding($m, 'NormRunQ', 'G1-99W5');
    is(scalar @$norm, 1, 'a profile with agreeing decays: one NormRunQ transform');
    is($norm->[0][0], 'NormRunQ:ema:5:medium:0:none:0', 'under the same key as before');
    is_deeply($norm->[0][1]{profiles}{'G1-99W5'}{percentiles}, [ 99, 50, 90, 25, 75 ], 'with the same percentiles, in the same order');
    is_deeply([ sort keys %$m ],
              [ 'AbsRunQ:ema:5:medium:0:none:0', 'NormRunQ:ema:5:medium:0:none:0', 'PhysC:ema:5:medium:30:none:0' ],
              'and no other transform');
}

# With match and no --runq-norm-perc list: the PhysC percentile alone, still on the RunQ smoothing.
{
    my $m = manifest('match', [ 'X', '-p 95 -w 15 --decay high --runq-decay low' ]);
    my $norm = holding($m, 'NormRunQ', 'X');
    is(scalar @$norm, 1, 'match without a list: one NormRunQ transform');
    is($norm->[0][1]{decay}, 'low', 'on the RunQ smoothing');
    is_deeply($norm->[0][1]{profiles}{X}{percentiles}, [ 95 ], 'holding the PhysC percentile');
    is(scalar @{ holding(manifest('none', [ 'X', '-p 95 -w 15 --decay high --runq-decay low' ]), 'NormRunQ', 'X') }, 0,
       'without match and without a list: no NormRunQ transform');
}

# Without --runq-decay the RunQ smoothing is the PhysC decay, as before.
{
    my $norm = holding(manifest('match', [ 'Y', '-p 95 -w 15 --decay high --runq-norm-perc 50' ]), 'NormRunQ', 'Y');
    is(scalar @$norm, 1, 'no --runq-decay: one NormRunQ transform');
    is($norm->[0][1]{decay}, 'high', 'on the PhysC decay');
}

# The supplied profiles: none is in more than one transform of a metric.
{
    my $cfg = File::Spec->catfile(dirname($SRC), 'etc', 'nfit.profiles.cfg');
    SKIP:
    {
        skip 'no etc/nfit.profiles.cfg beside nfit-profile', 1 unless (-f $cfg);
        open my $cf, '<', $cfg or die "cannot read $cfg: $!\n";
        my (@profiles, $name);
        while (my $line = <$cf>)
        {
            $name = $1 if ($line =~ /^\s*\[([^\]]+)\]/);
            push @profiles, [ $name, $1 ] if (defined $name && $line =~ /^\s*nfit_flags\s*=\s*(.+?)\s*$/);
        }
        close $cf;
        my $m = manifest('match', @profiles);
        my @doubled = grep
        {
            my $p = $_->[0];
            grep { scalar(@{ holding($m, $_, $p) }) > 1 } qw(PhysC NormRunQ AbsRunQ)
        } @profiles;
        is_deeply([ map { $_->[0] } @doubled ], [], sprintf('none of the %d supplied profiles is in two transforms of one metric', scalar @profiles));
    }
}

done_testing();
