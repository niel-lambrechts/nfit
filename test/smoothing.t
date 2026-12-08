#!/usr/bin/perl
# Regression cover for smoothing continuity in nfit (v10 step 2): which gaps between the readings a transform admits
# restart its smoothing, and what a restart clears. Extracts the live subroutines from nfit.
use strict;
use warnings;
use Test::More;

my $SRC = $ENV{NFIT_ENGINE} // '../nfit';
open my $fh, '<', $SRC or die "cannot open $SRC: $!";
my $src = do { local $/; <$fh> };
close $fh;
my $code = "package UUT;\nuse List::Util qw(sum0);\n";
for my $decl ('$SMOOTHING_GAP_INTERVALS', '$SMOOTHING_CADENCE_TOLERANCE')
{
    $src =~ /^my (\Q$decl\E\s*=\s*[0-9.]+;)/m or die "could not extract $decl\n";
    $code .= "our $1\n";
}
for my $name (qw(_smoothing_restarts _smoothing_restart update_transform_state))
{
    $src =~ /^(sub \Q$name\E\s*\{.*?^\})/ms or die "could not extract $name from $SRC\n";
    $code .= "$1\n\n";
}
eval "$code\n1;" or die "harness eval failed: $@\n";

my $r = \&UUT::_smoothing_restarts;
ok(!$r->(60, 60, 60), 'the next reading continues');
ok(!$r->(120, 60, 60), 'one missing reading is bridged');
ok(!$r->(150, 60, 60), 'a gap of 2.5 intervals is bridged');
ok($r->(180, 60, 60), 'two missing readings restart');
ok($r->(15 * 3600, 60, 60), 'the hours a calendar closes restart');
ok($r->(900, 60, 60), 'the first reading of a coarser stretch restarts');
ok(!$r->(900, 900, 60), 'a stretch sampled at a coarser interval continues at its own cadence');
ok(!$r->(950, 900, 60), 'within 10% of the gap before it');
ok($r->(1800, 900, 60), 'a missing reading within the coarser stretch restarts');
ok($r->(180, undef, 60), 'without a gap before it, the interval decides');
ok(!$r->(3600, 60, undef), 'without a known interval nothing restarts');

# A restart: the EMA seeds again from the next readings; the moving average refills.
my $ema = { method => 'EMA', window => 2, alpha => 0.5, prev_value => undef, warmup_queue => [] };
UUT::update_transform_state($_, $ema) for (4, 6, 10);
is($ema->{prev_value}, 7.5, 'EMA seeded with the mean of two readings, then smoothed');
UUT::_smoothing_restart($ema);
ok(!defined UUT::update_transform_state(2, $ema), 'after a restart the first reading only seeds');
is(UUT::update_transform_state(4, $ema), 3, 'and the seed is the new readings alone');
my $sma = { method => 'SMA', window => 2, queue => [] };
UUT::update_transform_state($_, $sma) for (1, 3);
UUT::_smoothing_restart($sma);
ok(!defined UUT::update_transform_state(5, $sma), 'a moving average refills after a restart');
done_testing();
