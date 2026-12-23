#!/usr/bin/env perl
# ==============================================================================
# TEST FILE: test/state_based_model.t
# PURPOSE:   The state-based model (23 December 2026), extracted from
#            nfit-profile:
#            - _strip_growth_directives: a run without a decay model projects no
#              growth; the profiles' growth directives leave its manifest and
#              the metadata beside the transforms stays;
#            - _engine_bin_mode: the state-based model measures each
#              configuration state whatever the profiles' growth settings;
#            - _state_evidence_parts, _state_aggregation_text: each state's
#              dates, configuration and percentile in Base Demand (5.3.1), a
#              value that is not there stated as such (never as zero), and the
#              states with a value counted;
#            - _stored_plan_method_mismatch: a stored state-based plan from the
#              windowed fallback is not taken for a state-based plan.
# USAGE:     perl test/state_based_model.t   (or through dev/run-tests)
# ==============================================================================
use strict;
use warnings;
use Test::More;

my $SRC = $ENV{NFIT_PROFILE} // '../nfit-profile';
open my $fh, '<', $SRC or die "cannot read $SRC: $!\n";
my $src = do { local $/; <$fh> };
close $fh;
my $code = '';
foreach my $name (qw(_strip_growth_directives _engine_bin_mode _state_evidence_parts _state_aggregation_text _stored_plan_method_mismatch))
{
    $src =~ /^(sub \Q$name\E\s*\{.*?^\})/ms or die "could not extract $name\n";
    $code .= "$1\n";
}
eval "package UUT; use Scalar::Util qw(looks_like_number);\n$code 1;" or die "harness eval failed: $@\n";

# --- No growth in the state-based manifest ----------------------------------------------------------------------------
my $manifest = {
    'PhysC:ema:15:medium:20:online:1' => { metric => 'PhysC', profiles => {
        'O3-95W15' => { percentiles => [95], enable_growth => 1, max_growth_inflation_percent => 15 },
        'O3-50W15' => { percentiles => [50] } } },
    'PhysC:ema:5:medium:30:none:0'    => { metric => 'PhysC', profiles => {
        'G1-99W5'  => { percentiles => [99], enable_growth => 1, max_growth_inflation_percent => 15, enable_clipping => 1 } } },
    'NormRunQ:ema:15:medium:0:online:1' => { metric => 'NormRunQ', profiles => { 'O3-95W15' => { percentiles => [50, 90] } } },
    _exclusions => [ 'x' ],
    _exclusion_fingerprint => 'abc',
};
is(UUT::_strip_growth_directives($manifest), 2, 'two profiles requested growth');
my @left = grep { exists $_->{enable_growth} || exists $_->{max_growth_inflation_percent} }
           map { values %{ $_->{profiles} } } grep { ref($_) eq 'HASH' && ref($_->{profiles}) eq 'HASH' } values %$manifest;
is(scalar(@left), 0, 'no growth directive or cap is left');
is_deeply($manifest->{'PhysC:ema:5:medium:30:none:0'}{profiles}{'G1-99W5'}, { percentiles => [99], enable_clipping => 1 },
          'the other directives stay');
is_deeply([ $manifest->{_exclusions}, $manifest->{_exclusion_fingerprint} ], [ ['x'], 'abc' ], 'the metadata beside the transforms stays');
is(UUT::_strip_growth_directives($manifest), 0, 'a second pass finds nothing');
is(UUT::_strip_growth_directives(undef), 0, 'no manifest');

# --- The binning ------------------------------------------------------------------------------------------------------
is(UUT::_engine_bin_mode(0, 0), 'none', 'state-based: each configuration state');
is(UUT::_engine_bin_mode(1, 0), 'states', 'hybrid');
is(UUT::_engine_bin_mode(0, 1), 'windows', 'windowed');

# --- Each state's evidence --------------------------------------------------------------------------------------------
my $state = { analysisType => 'state_based',
              state => { id => 2, startTimeISO => '2026-01-11T00:00:00Z', endTimeISO => '2026-01-31T23:59:00Z', durationDays => 21 },
              metadata => { entitlement => 5, max_cpu => 12, virtual_cpus => 12, smt => 8, capped => 0 },
              metrics => { physc => { 'O3-95W15' => { P95 => '3' }, 'G1-99W5' => { P99 => 0 } } } };
my ($label, $text, $has) = UUT::_state_evidence_parts($state, 'O3-95W15', 'P95');
is($label, 'State 2, 2026-01-11 to 2026-01-31', 'the state and its dates');
is($text, 'Ent=5.00, MaxCPU=12.00, VPs=12, SMT=8, P95=3.0000', 'its configuration and the profile\'s percentile, from where the engine puts them');
is($has, 1, 'it has a value');
($label, $text, $has) = UUT::_state_evidence_parts($state, 'G1-99W5', 'P99');
is($text, 'Ent=5.00, MaxCPU=12.00, VPs=12, SMT=8, P99=0.0000', 'a percentile of zero is a value');
is($has, 1, 'zero counts as a value');
($label, $text, $has) = UUT::_state_evidence_parts($state, 'B3-95W15', 'P95');
is($text, 'Ent=5.00, MaxCPU=12.00, VPs=12, SMT=8, P95=not measured in this state', 'no readings in the profile\'s hours: not measured, not zero');
is($has, 0, 'and it does not count');
($label, $text, $has) = UUT::_state_evidence_parts({ state => { id => 1 }, metadata => { entitlement => 0, smt => 'x' },
                                                      metrics => { physc => { 'O3-95W15' => { P95 => 1 } } } }, 'O3-95W15', 'P95');
is($label, 'State 1, ? to ?', 'dates not reported');
is($text, 'Ent=0.00, MaxCPU=not reported, VPs=not reported, SMT=not reported, P95=1.0000', 'a configuration value not reported is named; zero stays zero');
($label, $text, $has) = UUT::_state_evidence_parts(undef, 'O3-95W15', 'P95');
is($has, 0, 'no result at all');

# --- How the states were combined -------------------------------------------------------------------------------------
is(UUT::_state_aggregation_text(2, 2), 'the mean of the percentiles of 2 configuration states, each weighted equally', 'two states');
is(UUT::_state_aggregation_text(2, 3), 'the mean of the percentiles of 2 configuration states, each weighted equally (2 of 3 states have a value)',
   'a state without a value is not counted');
is(UUT::_state_aggregation_text(1, 1), 'the percentile of the one configuration state', 'one state');
is(UUT::_state_aggregation_text(1, 3), 'the percentile of the one configuration state with a value (1 of 3 states)', 'one of three with a value');
is(UUT::_state_aggregation_text(0, 2), 'no configuration state has a value for this profile', 'none with a value');

# --- Stored plans -----------------------------------------------------------------------------------------------------
like(UUT::_stored_plan_method_mismatch('state-based', { settings => { options => {} } }), qr/before that model measured each configuration state/,
     'a state-based plan without its binning: the windowed fallback, not reused');
like(UUT::_stored_plan_method_mismatch('state-based', { settings => { engineBins => { mode => 'windows' } } }), qr/windowed decay/,
     'a state-based plan binned by windows: not reused');
is(UUT::_stored_plan_method_mismatch('state-based', { settings => { engineBins => { mode => 'none' } } }), undef, 'a state-based plan of each state');
is(UUT::_stored_plan_method_mismatch('hybrid-state-decay', { settings => {} }), undef, 'other models: unchanged');
is(UUT::_stored_plan_method_mismatch('month-end', undef), undef, 'a seasonal plan: unchanged');

done_testing();
