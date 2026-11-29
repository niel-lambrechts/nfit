# Regression for D-023: overlap without a usable secondary multiplier must not dampen the primary.
use strict; use warnings; use Test::More;
use Time::Piece; use Time::Seconds; use File::Spec; use Scalar::Util qw(looks_like_number); use List::Util qw(sum0); use JSON::PP;

our (@profiles,%SEASONAL_MULTIPLIER_BASIS,%SEASONAL_UNVERIFIED_SNAPSHOTS,%seasonal_debug_info,%outlier_warnings,$verbose,$MANDATORY_PEAK_PROFILE_FOR_HINT,$DEFAULT_PERCENTILE,$HISTORY);
@profiles=({name=>'P'}); $verbose=0; $MANDATORY_PEAK_PROFILE_FOR_HINT='measurement'; $DEFAULT_PERCENTILE=95;
sub _get_cache_date_range { return (Time::Piece->strptime('2026-09-01','%Y-%m-%d'),Time::Piece->strptime('2026-09-30','%Y-%m-%d')); }
sub read_unified_history { return $HISTORY; }
sub determine_event_period {return (Time::Piece->strptime('2026-10-01','%Y-%m-%d'),Time::Piece->strptime('2026-10-07','%Y-%m-%d'));}
sub _safe_dig {my $v=shift; for (@_) {return undef unless ref($v) eq 'HASH'; $v=$v->{$_};} return $v;}
sub _resolve_layer_a_peak_from_snapshot {my ($r,$vm,$p)=@_; return {value=>$r->{HistoricPeak}{$vm}{$p},layer_a_source=>'legacy_historicpeak_fallback'};}
sub _format_layer_a_source_summary {return 'synthetic';} sub _get_warning_for_vm_forecast {return '';}

# Production forecast orchestration and combination arithmetic are extracted.
# Storage, calendar target and peak decoding are synthetic boundary stubs above.
my $path = $ENV{NFIT_PROFILE} // '../nfit-profile';
open my $fh, '<', $path or die "$path: $!";
my $source = do { local $/; <$fh> };
my $code = '';
for my $name (qw(calculate_multiplicative_forecast _detect_concurrent_events_strict calculate_recency_weighted_average _snapshot_observations_usable _capacity_observation _capacity_series_basis)) {
    $source =~ /^(sub \Q$name\E\s*\{.*?^\})/ms or die "missing $name";
    $code .= "$1\n";
}
eval $code; die $@ if $@;
sub run_case {
 my ($label,$other_dates,$secondary,$damp,$primary_value)=@_;
 $primary_value //= 20;
 %seasonal_debug_info=();
 my $primary={model=>'multiplicative_seasonal',interaction_policy=>'combined'};
 $primary->{interaction_dampening_factor}=$damp if defined $damp;
 my $config={ev=>$primary,bf=>{model=>'multiplicative_seasonal',interaction_policy=>'combined',dates=>$other_dates}};
 my $snapshot=sub { my ($name,$v)=@_; return {eventName=>$name,generatedOn=>'2026-08-02',periodEndDate=>'2026-08-01',results=>{HistoricPeak=>{vm=>{P=>$v}},HistoricBaseline=>{vm=>{P=>10}},PeakResidual=>{vm=>{P=>0}}}};};
 $HISTORY={'2026-08'=>{SeasonalEventSnapshots=>{ev=>$snapshot->('ev',$primary_value)}}};
 $HISTORY->{'2026-08'}{SeasonalEventSnapshots}{bf}=$snapshot->('bf',15) if $secondary;
 my ($forecast)=calculate_multiplicative_forecast('/unused','SYN','ev',$primary,$config,{},undef,undef,undef,{vm=>{P=>10}},undef);
 my $d=$seasonal_debug_info{vm}{P};
 is($forecast->{vm}{P},$primary_value,$label . ': missing secondary multiplier leaves primary demand unchanged');
 is_deeply($d->{combined_events},[],$label . ': no combined effect claimed');
}

run_case('no secondary history, no dampening','2026-09-15:2026-10-07',0,undef);
run_case('no secondary history, dampening 0.5','2026-09-15:2026-10-07',0,0.5);
run_case('primary below baseline, no secondary history','2026-09-15:2026-10-07',0,0.5,8);
done_testing();
