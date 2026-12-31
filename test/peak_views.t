#!/usr/bin/perl
# Regression cover for the credible peak per calendar in nfit-profile (v10 step 3): the peak views a profile set needs,
# the view a profile reads, and the run-queue density of a view (its own block only). Extracts the live subroutines.
use strict;
use warnings;
use Test::More;
use List::Util qw(max);
use Scalar::Util qw(looks_like_number);

my $SRC = $ENV{NFIT_PROFILE} // '../nfit-profile';
open my $fh, '<', $SRC or die "cannot open $SRC: $!";
my $src = do { local $/; <$fh> };
close $fh;
my $code = "package UUT;\nuse List::Util qw(max);\nuse Scalar::Util qw(looks_like_number);\n"
         . "our \$MANDATORY_PEAK_PROFILE_FOR_HINT = 'Peak_P-99W1'; our \$LEGACY_MANDATORY_PEAK_PROFILE_FOR_HINT = 'P-99W1';\n"
         . "our \$MISSION_CRITICAL_PROFILE_NAME = 'P-99W1'; our \$P_SELECTION; sub _p_peak_selection { return \$P_SELECTION; }\n";
for my $name (qw(_peak_view_name _peak_view_profiles _profile_peak_view _max_defined _resolve_peak_runnable_density
                 _calendar_population_of_flags _profile_options _episode_class _episode_population _calendar_flags))
{
    $src =~ /^(sub \Q$name\E\s*\{.*?^\})/ms or die "could not extract $name from $SRC\n";
    $code .= "$1\n\n";
}
$code .= q{
our $PROFILE_HOURS_CLOCK_NAME = 'UTC';
our @YIELD_CALLS;
# Stubs: vmR has its online hours rebound to a configured calendar; the yield floor records its arguments.
sub _calendar_of_vm { my ($key, $vm) = @_; return (($vm // '') eq 'vmR' && ($key // '') =~ /^online/) ? 'cal-day7' : ($key // 'none'); }
sub _profile_calendar { return { name => 'day7', text => '07:00-19:00 mon-sun' }; }
sub _resolve_tier_throughput_retention { return (0.80); }
sub _yield_aware_active_core_floor { my ($peak, $threads, $retention) = @_; push @YIELD_CALLS, [ $peak, $threads, $retention ]; return ($peak * $retention); }
};
for my $name (qw(_peak_floor_vcpu_all_hours _peak_views_record _peak_hours_record _exposure_population_label))
{
    $src =~ /^(sub \Q$name\E\s*\{.*?^\})/ms or die "could not extract $name from $SRC\n";
    $code .= "$1\n\n";
}
eval "$code\n1;" or die "harness eval failed: $@\n";

my $peak = { name => 'Peak_P-99W1', flags => '-p 99.75 -w 1 --decay high', csv_output => 0 };
my @profiles = ($peak, { name => 'G1-99W5', flags => '-p 99 -w 5' }, { name => 'O1-99W5', flags => '-p 99 -w 5 -online -no-weekends' },
                { name => 'O2-98W10', flags => '-p 98 -w 10 -online -no-weekends' }, { name => 'B2-98W10', flags => '-p 98 -w 10 -batch' },
                { name => 'Z1-99W5', flags => '-p 99 -w 5 --calendar cal-day7' });
my @views = UUT::_peak_view_profiles(\@profiles);
is_deeply([ map { $_->{name} } @views ], [ 'Peak_P-99W1@batch', 'Peak_P-99W1@cal-day7', 'Peak_P-99W1@online+no-weekends' ],
          'one view per hours class the profiles use, all hours excepted');
is($views[2]{flags}, '-p 99.75 -w 1 --decay high -online -no-weekends', 'a view is the measurement profile on those hours');
is($views[1]{flags}, '-p 99.75 -w 1 --decay high --calendar cal-day7', 'a configured calendar as --calendar');
is($views[0]{csv_output}, 0, 'views are not CSV columns');
is_deeply([ UUT::_peak_view_profiles([ grep { $_ ne $peak } @profiles ]) ], [], 'no measurement profile, no views');

my $map = { CoreResults => { ProfileValues => { 'Peak_P-99W1' => 6.52, 'Peak_P-99W1@online+no-weekends' => 6.82, 'Peak_P-99W1@batch' => 0 } },
            RunQMetricsByProfile => { 'Peak_P-99W1' => { 'NormRunQ_P99.75' => 0.30 }, 'Peak_P-99W1@online+no-weekends' => { 'NormRunQ_P99' => 0.42 } },
            RunQMetrics => { 'NormRunQ_P90' => 0.11 } };
is_deeply([ UUT::_profile_peak_view($map, $profiles[2]) ], [ 6.82, 'Peak_P-99W1@online+no-weekends', 'online+no-weekends' ], 'an O profile reads its own hours');
is_deeply([ UUT::_profile_peak_view($map, $profiles[1]) ], [ 6.52, 'Peak_P-99W1', 'none' ], 'a G profile reads all hours');
is_deeply([ UUT::_profile_peak_view($map, $profiles[4]) ], [ 6.52, 'Peak_P-99W1', 'none' ], 'a view without a value falls back to all hours');
is_deeply([ UUT::_profile_peak_view($map, $profiles[5]) ], [ 6.52, 'Peak_P-99W1', 'none' ], 'and so does a view not measured');
is((UUT::_resolve_peak_runnable_density($map))[0], 0.30, 'all hours: the peak profile\'s own density');
is((UUT::_resolve_peak_runnable_density($map, 'Peak_P-99W1@online+no-weekends'))[0], 0.42, 'a view: its own density, at its finest tail');
ok(!defined((UUT::_resolve_peak_runnable_density($map, 'Peak_P-99W1@batch'))[0]), 'a view without a block has none: no other hours\' queue');
delete $map->{RunQMetricsByProfile};
is((UUT::_resolve_peak_runnable_density($map))[0], 0.11, 'all hours still falls back to the unified collation');
is(UUT::_max_defined(undef, 3, 'x', 5), 5, 'the larger of the defined numbers');
ok(!defined UUT::_max_defined(undef), 'none defined');

# The saved plan's records (v10 step 3).
my $values = { 'Peak_P-99W1' => 6.523456, 'Peak_P-99W1@online+no-weekends' => 6.82, 'Peak_P-99W1@batch' => 'N/A', 'G1-99W5' => 4.1 };
is_deeply({ UUT::_peak_views_record($values, 'vmA') }, { crediblePeaks => [
    { view => 'Peak_P-99W1', calendar => 'none', hours => 'all hours', value => 6.5235 },
    { view => 'Peak_P-99W1@online+no-weekends', calendar => 'online+no-weekends', hours => 'online hours (08:00-17:00 UTC), weekdays only', value => 6.82 } ] },
    'every measured peak view of an LPAR, all hours first; other profiles and values without a number are left out');
is(({ UUT::_peak_views_record($values, 'vmR') })->{crediblePeaks}[1]{hours}, 'calendar day7 (07:00-19:00 mon-sun, UTC)',
   'a view is named by the LPAR\'s own calendar');
is(({ UUT::_peak_views_record($values, 'vmR') })->{crediblePeaks}[1]{calendar}, 'cal-day7', 'and so is its calendar');
is_deeply([ UUT::_peak_views_record({ 'G1-99W5' => 4 }, 'vmA') ], [], 'no peak views, no record');
my $explain = { PeakEntitlement => { value => '6.8200', view => 'Peak_P-99W1@online+no-weekends', population => 'online+no-weekends' },
                PeakFloorGoverning => 'all hours', PeakFloorProfileHours => 7, PeakFloorAllHours => 8 };
is_deeply({ UUT::_peak_hours_record($explain, 'vmA') }, { peakHours => {
    entitlement => { view => 'Peak_P-99W1@online+no-weekends', hours => 'online hours (08:00-17:00 UTC), weekdays only', value => 6.82 },
    vpFloor => { governing => 'all hours', profileHoursVPs => 7, allHoursVPs => 8 } } }, 'a profile: the view its entitlement read and its VP floors');
is_deeply({ UUT::_peak_hours_record({ PeakEntitlement => { value => '6.5235', view => 'Peak_P-99W1', population => 'none' } }, 'vmA') },
          { peakHours => { entitlement => { view => 'Peak_P-99W1', hours => 'all hours', value => 6.5235 } } }, 'an all-hours profile has no second floor');
is_deeply([ UUT::_peak_hours_record({}, 'vmA') ], [], 'no peak read, no record');

# The all-hours VP floor: the yield floor on the all-hours density, the factor, then the ceiling.
my $dmap = { RunQMetricsByProfile => { 'Peak_P-99W1' => { 'NormRunQ_P99' => 0.50 }, 'Peak_P-99W1@online+no-weekends' => { 'NormRunQ_P99' => 0.90 } } };
@UUT::YIELD_CALLS = ();
is(UUT::_peak_floor_vcpu_all_hours($dmap, 7.6, 'O3', 3, 4, 1.10, 1.00), 7, 'ceil(7.6 x 0.80 retention) = 7');
is_deeply($UUT::YIELD_CALLS[0], [ 7.6, 0.50 * 1.10 * 4, 0.80 ], 'on the all-hours density only, corrected and times the SMT');
is(UUT::_peak_floor_vcpu_all_hours($dmap, 7.6, 'O3', 3, 4, 1.10, 1.25), 8, 'the headroom factor applies after the yield floor');
is(UUT::_peak_floor_vcpu_all_hours({}, 7.6, 'O3', 3, 4, 1.10, undef), 8, 'no paired density: the raw peak, rounded up');
is(UUT::_peak_floor_vcpu_all_hours({}, 0.2, 'O3', 3, 4, 1.10, 1.00), 1, 'at least one VP');
ok(!defined UUT::_peak_floor_vcpu_all_hours($dmap, undef, 'O3', 3, 4, 1.10, 1.00), 'no all-hours peak, no floor');
done_testing();
