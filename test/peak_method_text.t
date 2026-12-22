#!/usr/bin/env perl
# ==============================================================================
# TEST FILE: test/peak_method_text.t
# PURPOSE:   How the reports describe a profile's percentile (22 December
#            2026), extracted from nfit-profile: _engine_bin_mode,
#            _engine_bins_of_result, _engine_bin_text, _engine_aggregation_text
#            and _percentile_method_text.
#            - the binning follows the engine: hybrid bins configuration states,
#              windowed decay time windows, and the state-based model runs
#              windowed decay when a profile enables growth prediction;
#            - the method is read from the profile's flags: EMA by default with
#              its weight per one-minute reading, a simple moving average only
#              where asked for, the low-load filter per bin, the interpolated
#              percentile;
#            - the EMA weights nfit-profile describes are the engine's own.
# USAGE:     perl test/peak_method_text.t   (or through dev/run-tests)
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
foreach my $name (qw(_engine_bin_mode _engine_bins_of_result _engine_bin_text _engine_aggregation_text _percentile_method_text))
{
    $src =~ /^(sub \Q$name\E\s*\{.*?^\})/ms or die "could not extract $name\n";
    $code .= "$1\n";
}
my ($alphas) = $src =~ /^my %PRESSURE_EMA_ALPHAS\s*=\s*(\(.*?\));/m or die "PRESSURE_EMA_ALPHAS not found\n";
my ($avg) = $src =~ /^my \$DEFAULT_AVG_METHOD\s*=\s*'(\w+)';/m or die "DEFAULT_AVG_METHOD not found\n";
my ($level) = $src =~ /^my \$DEFAULT_DECAY_LEVEL\s*=\s*'([\w-]+)';/m or die "DEFAULT_DECAY_LEVEL not found\n";
eval "package UUT; our %PRESSURE_EMA_ALPHAS = $alphas; our \$DEFAULT_AVG_METHOD = '$avg'; our \$DEFAULT_DECAY_LEVEL = '$level';\n$code 1;"
    or die "harness eval failed: $@\n";

# --- The mirrored EMA weights and defaults are the engine's ----------------------------------------------------------
open my $efh, '<', $ENGINE or die "cannot read $ENGINE: $!\n";
my $engine = do { local $/; <$efh> };
close $efh;
my ($engine_alphas) = $engine =~ /^my %EMA_ALPHAS\s*=\s*(\(.*?\));/ms or die "engine EMA_ALPHAS not found\n";
my %engine_alphas = eval $engine_alphas;
is_deeply({ %UUT::PRESSURE_EMA_ALPHAS }, \%engine_alphas, 'the EMA weights described are the engine\'s');
my ($engine_avg) = $engine =~ /^my \$DEFAULT_AVG_METHOD\s*=\s*'(\w+)';/m;
my ($engine_level) = $engine =~ /^my \$DEFAULT_DECAY_LEVEL\s*=\s*'([\w-]+)';/m;
is($avg, $engine_avg, 'the default averaging method is the engine\'s');
is($level, $engine_level, 'the default decay level is the engine\'s');

# --- The binning ------------------------------------------------------------------------------------------------------
is(UUT::_engine_bin_mode(1, 0, 1), 'states', 'hybrid: configuration states');
is(UUT::_engine_bin_mode(0, 1, 0), 'windows', 'windowed decay: time windows');
is(UUT::_engine_bin_mode(0, 0, 1), 'windows', 'state-based with a growth-enabled profile: the engine runs windowed decay');
is(UUT::_engine_bin_mode(0, 0, 0), 'none', 'state-based without growth: each state, no recency weighting');
is_deeply(UUT::_engine_bins_of_result({ analysisType => 'hybrid_decay_aggregated', metadata => { binBasis => 'state' } }, 30),
          { mode => 'states', halfLife => 30 }, 'an engine result: hybrid');
is_deeply(UUT::_engine_bins_of_result({ analysisType => 'windowed_decay_aggregated', metadata => { binBasis => 'window_days_2' } }, 14),
          { mode => 'windows', unit => 'days', size => 2, halfLife => 14 }, 'an engine result: windowed, its window from binBasis');
is(UUT::_engine_bins_of_result({ analysisType => 'windowed_decay_aggregated' }, 30)->{mode}, 'windows', 'windowed without binBasis');
is(UUT::_engine_bins_of_result({}, 30)->{mode}, 'none', 'no aggregation reported: per state');
is(UUT::_engine_bin_text({ mode => 'windows', unit => 'weeks', size => 1 }), 'each 1-week window from the start of the period', 'a window in words');
is(UUT::_engine_bin_text({ mode => 'windows', unit => 'days', size => 3 }), 'each 3-day window from the start of the period', 'days');
is(UUT::_engine_bin_text({ mode => 'states' }), 'each configuration state', 'a state in words');

# --- The aggregation line of the base demand (5.3.1) ------------------------------------------------------------------
is(UUT::_engine_aggregation_text({ mode => 'states', halfLife => 30 }, 1),
   'the percentile of the one configuration state (a recency weight changes nothing with one state)', 'hybrid, one state');
is(UUT::_engine_aggregation_text({ mode => 'states', halfLife => 30 }, 3),
   'recency-weighted average of the percentiles of 3 configuration states (half-life 30 days, by the end of each)', 'hybrid, three states');
is(UUT::_engine_aggregation_text({ mode => 'windows', unit => 'weeks', size => 1, halfLife => 30 }, 1),
   'recency-weighted average of the percentile of each 1-week window from the start of the period (half-life 30 days, by the end of each); '
   . '1 configuration state in the period', 'windowed: the windows, not the states, are weighted');
like(UUT::_engine_aggregation_text({ mode => 'none' }, 2), qr/^the percentile of 2 configuration states, without recency weighting$/, 'state-based proper');

# --- The method sentence -----------------------------------------------------------------------------------------------
my $peak = '-p 99.75 -w 1 --filter-above-perc 30 --decay high';
my $text = UUT::_percentile_method_text($peak, { mode => 'windows', unit => 'weeks', size => 1, halfLife => 30 });
like($text, qr/^PhysC is smoothed by an exponential moving average \(decay high: each new one-minute reading weighs 15%, adjusted for other sampling intervals\); /,
     'EMA by default, with its weight');
like($text, qr/readings below the 30th percentile of their window are left out; the 99\.75th percentile of the rest is taken, interpolating between neighbouring readings, /,
     'the filter per bin and the interpolated percentile');
like($text, qr/in each 1-week window from the start of the period, and the windows are combined by recency weight \(half-life 30 days\)\.$/, 'and the windows');
unlike($text, qr/SMA|unfiltered/, 'never SMA or unfiltered for this profile');
is(UUT::_percentile_method_text($peak, undef),
   'PhysC is smoothed by an exponential moving average (decay high: each new one-minute reading weighs 15%, adjusted for other sampling intervals); '
   . 'readings below the 30th percentile are left out; the 99.75th percentile of the rest is taken, interpolating between '
   . 'neighbouring readings.', 'without a binning (a seasonal report): the measurement alone');
like(UUT::_percentile_method_text('-p 95 -w 15 --avg-method sma', { mode => 'states', halfLife => 30 }),
     qr/^PhysC is averaged over 15-minute moving windows \(simple moving average\); the 95th percentile of the readings is taken/, 'SMA only where asked for');
like(UUT::_percentile_method_text('-p 95 --decay very-high', { mode => 'none' }), qr/decay very-high: each new one-minute reading weighs 30%/, 'another decay level');
like(UUT::_percentile_method_text('-p 95 --decay unknown-level', { mode => 'none' }), qr/decay unknown-level: each new one-minute reading weighs \?%/,
     'an unknown level is not given a weight');

done_testing();
