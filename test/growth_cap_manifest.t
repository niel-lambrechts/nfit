#!/usr/bin/env perl
# ==============================================================================
# TEST FILE: test/growth_cap_manifest.t
# PURPOSE:   The growth cap of each profile reaches the engine (defect found
#            2026-12-10). build_transform_manifest (extracted from nfit-profile)
#            carries --max-growth-inflation-percent on the profile's PhysC
#            directives; without it the engine applied its own default of 25%
#            to every profile. Two profiles sharing one PhysC transform keep
#            their own caps; an explicit 0 is kept; the last value given wins;
#            a profile without growth, or without a cap, carries none (the
#            engine's default applies, as before).
# USAGE:     perl test/growth_cap_manifest.t   (or through dev/run-tests)
# ==============================================================================
use strict;
use warnings;
use Test::More;
use File::Basename qw(dirname);

my $SRC = $ENV{NFIT_PROFILE} or die "NFIT_PROFILE not set\n";
open my $fh, '<', $SRC or die "cannot read $SRC: $!\n";
my $src = do { local $/; <$fh> };
close $fh;
my $subs = join("\n", map { $src =~ /^(sub $_\s*\{.*?^\})/ms ? $1 : die "could not extract $_\n" } qw(_profile_options build_transform_manifest));
eval "package UUT; use Scalar::Util qw(looks_like_number); "
   . "our (\$DEFAULT_AVG_METHOD, \$DEFAULT_DECAY_LEVEL, \$DEFAULT_NFIT_RUNQ_AVG_METHOD, \$MANDATORY_PEAK_PROFILE_FOR_HINT, "
   . "\$runq_perc_behavior_mode) = ('ema', 'medium', 'ema', 'Peak_P-99W1', 'match'); $subs 1;"
    or die "harness eval failed: $@\n";

# The PhysC directives of a profile in a manifest built from [name, flags] pairs.
sub physc_directives
{
    my ($profile, @profiles) = @_;
    my $m = UUT::build_transform_manifest([ map { +{ name => $_->[0], flags => $_->[1] } } @profiles ], 'ema', 'none');
    my @held = grep { ref($m->{$_}) eq 'HASH' && ($m->{$_}{metric} // '') eq 'PhysC'
                      && exists $m->{$_}{profiles}{$profile} } keys %$m;
    return (scalar(@held), (@held ? $m->{ $held[0] }{profiles}{$profile} : undef), \@held);
}

my $BASE = '-p 95 -w 15 --filter-above-perc 20 --decay medium --runq-decay medium';

# Two profiles on one PhysC transform, with different caps.
{
    my @p = ([ 'G3-95W15', "$BASE --enable-growth-prediction --max-growth-inflation-percent 15" ],
             [ 'X3-95W15', "$BASE --enable-growth-prediction --max-growth-inflation-percent 25" ]);
    my ($n_a, $a, $keys_a) = physc_directives('G3-95W15', @p);
    my ($n_b, $b, $keys_b) = physc_directives('X3-95W15', @p);
    is($n_a, 1, 'the first profile is in one PhysC transform');
    is_deeply($keys_a, $keys_b, 'both profiles share that transform');
    is($a->{max_growth_inflation_percent}, 15, 'the first keeps its own cap (15)');
    is($b->{max_growth_inflation_percent}, 25, 'the second keeps its own cap (25)');
    is($a->{enable_growth}, 1, 'growth stays enabled');
}

# An explicit 0, the = form and a repeated option.
{
    my (undef, $d) = physc_directives('G3-95W15', [ 'G3-95W15', "$BASE --enable-growth-prediction --max-growth-inflation-percent 0" ]);
    ok(defined $d->{max_growth_inflation_percent} && $d->{max_growth_inflation_percent} == 0, 'an explicit 0 is kept');
    (undef, $d) = physc_directives('G3-95W15', [ 'G3-95W15', "$BASE --enable-growth-prediction --max-growth-inflation-percent=20" ]);
    is($d->{max_growth_inflation_percent}, 20, 'the = form is read');
    (undef, $d) = physc_directives('G3-95W15',
        [ 'G3-95W15', "$BASE --max-growth-inflation-percent 10 --enable-growth-prediction --max-growth-inflation-percent 30" ]);
    is($d->{max_growth_inflation_percent}, 30, 'the last value given wins, as with the engine option parser');
}

# No cap given, or no growth: nothing is carried and the engine default applies as before.
{
    my (undef, $d) = physc_directives('G3-95W15', [ 'G3-95W15', "$BASE --enable-growth-prediction" ]);
    ok(!exists $d->{max_growth_inflation_percent}, 'growth without a cap carries none (engine default)');
    (undef, $d) = physc_directives('G3-95W15', [ 'G3-95W15', "$BASE --max-growth-inflation-percent 15" ]);
    ok(!exists $d->{enable_growth} && !exists $d->{max_growth_inflation_percent}, 'a cap without growth carries nothing');
}

# The shipped profiles: every growth profile reaches the engine with its configured cap.
{
    my $cfg = $ENV{NFIT_PROFILES_CFG} // (dirname($SRC) . '/etc/nfit.profiles.cfg');
    SKIP: {
        skip 'the profile configuration is not readable', 1 unless ($cfg && -r $cfg);
        open my $cf, '<', $cfg or die "cannot read $cfg: $!\n";
        my ($name, @checked, @wrong);
        while (my $line = <$cf>)
        {
            if ($line =~ /^\[([^\]:]+)\]\s*$/) { $name = $1; next; }
            next unless (defined $name && $line =~ /^nfit_flags\s*=\s*(.*?)\s*$/);
            my $flags = $1;
            next unless ($flags =~ /--enable-growth-prediction\b/ && $flags =~ /--max-growth-inflation-percent\s+(\d+)/);
            my $want = $1;
            my (undef, $d) = physc_directives($name, [ $name, $flags ]);
            push @checked, $name;
            push @wrong, $name unless (defined $d && defined $d->{max_growth_inflation_percent}
                                       && $d->{max_growth_inflation_percent} == $want);
        }
        ok(@checked && !@wrong, sprintf('the %d shipped growth profiles carry their configured cap%s',
                                        scalar(@checked), (@wrong ? ' (not: ' . join(', ', @wrong) . ')' : '')));
    }
}

done_testing();
