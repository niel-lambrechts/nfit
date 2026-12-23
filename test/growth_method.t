#!/usr/bin/env perl
# ==============================================================================
# TEST FILE: test/growth_method.t
# PURPOSE:   How a trend result is named (23 December 2026), extracted from
#            nfit-profile, and the engine's code for it:
#            - a significant trend with a negligible median slope is
#              sen_slope_too_small, never sen_slope_not_significant (the code of
#              a failed test); results cached or written to history before the
#              engine changed are read the same way (_growth_method_code);
#            - its Growth Status is not "Increasing" but states the p-value,
#              the slope and that nothing is added (_growth_status_text).
#            End to end: test/growth_method_test.py.
# USAGE:     perl test/growth_method.t   (or through dev/run-tests)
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
foreach my $name (qw(_growth_method_code _growth_status_text map_growth_confidence))
{
    $src =~ /^(sub \Q$name\E\s*\{.*?^\})/ms or die "could not extract $name\n";
    $code .= "$1\n";
}
eval "package UUT; use Scalar::Util qw(looks_like_number);\n$code 1;" or die "harness eval failed: $@\n";

# --- The method -------------------------------------------------------------------------------------------------------
my $step = { method_used => 'sen_slope_too_small', sen_is_significant => 1, sen_p_value => 0.0034, sen_slope => 0, sen_trend => 'increasing' };
is(UUT::_growth_method_code($step), 'sen_slope_too_small', 'a significant trend with a negligible slope');
is(UUT::_growth_method_code({ %$step, method_used => 'sen_slope_not_significant' }), 'sen_slope_too_small',
   'the same result from an engine before 23 December 2026 (cached or in history): read as too small');
is(UUT::_growth_method_code({ method_used => 'sen_slope_not_significant', sen_is_significant => 0, sen_p_value => 0.778 }),
   'sen_slope_not_significant', 'a failed test stays not significant');
is(UUT::_growth_method_code({ method_used => 'sen_slope', sen_is_significant => 1 }), 'sen_slope', 'an applied trend');
is(UUT::_growth_method_code({ method_used => 'sen_slope_falling', sen_is_significant => 1 }), 'sen_slope_falling', 'a falling trend');
is(UUT::_growth_method_code(undef), 'none', 'no result');
is(UUT::map_growth_confidence(0.0034, UUT::_growth_method_code($step)), 'n/a', 'no confidence where nothing is applied');

# --- The status line --------------------------------------------------------------------------------------------------
is(UUT::_growth_status_text($step),
   'No material trend: significant (p=0.0034), but the median slope is negligible (+0.000000 cores/day); nothing is added',
   'a step and a plateau: not called increasing');
is(UUT::_growth_status_text({ %$step, method_used => 'sen_slope_not_significant' }),
   'No material trend: significant (p=0.0034), but the median slope is negligible (+0.000000 cores/day); nothing is added',
   'the same from an older result');
is(UUT::_growth_status_text({ method_used => 'sen_slope', sen_is_significant => 1, sen_trend => 'increasing', sen_slope => 0.03 }),
   'Increasing (+0.0300 cores/day)', 'a material trend');
is(UUT::_growth_status_text({ method_used => 'sen_slope_not_significant', sen_trend => 'none', skip_reason => 'Trend not significant (p=0.7780 > alpha=0.05)' }),
   'Skipped (Trend not significant (p=0.7780 > alpha=0.05))', 'a failed test');
is(UUT::_growth_status_text({}), 'Stable (no significant trend detected)', 'nothing assessed');

# --- The engine names it so -------------------------------------------------------------------------------------------
open my $efh, '<', $ENGINE or die "cannot read $ENGINE: $!\n";
my $engine = do { local $/; <$efh> };
close $efh;
my ($branch) = $engine =~ /(# Trend is significant but slope is trivial.*?\$method_used = '(\w+)';)/s;
ok(defined $branch, 'the engine\'s negligible-slope branch is found');
like($branch // '', qr/\$method_used = 'sen_slope_too_small';\z/, 'the engine names a negligible slope after a passed test too small');

done_testing();
