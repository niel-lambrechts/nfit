# Regression for D-023: overlap without a usable secondary multiplier must not dampen the primary.
use strict; use warnings; use Test::More;
use Time::Piece; use Time::Seconds; our $FLOAT_EPSILON = 1e-9; use File::Spec; use Scalar::Util qw(looks_like_number); use List::Util qw(sum0); use JSON::PP;

our (@profiles,%SEASONAL_MULTIPLIER_BASIS,%SEASONAL_UNVERIFIED_SNAPSHOTS, %SEASONAL_DATES_CHANGED, %EVENT_DATES_WITHHELD, %SEASONAL_PARTIAL_WINDOWS,%seasonal_debug_info,%outlier_warnings,$verbose,$MANDATORY_PEAK_PROFILE_FOR_HINT,$DEFAULT_PERCENTILE,$HISTORY);
@profiles=({name=>'P'}); $verbose=0; $MANDATORY_PEAK_PROFILE_FOR_HINT='measurement'; $DEFAULT_PERCENTILE=95;
sub _get_cache_date_range { return (Time::Piece->strptime('2026-09-01','%Y-%m-%d'),Time::Piece->strptime('2026-09-30','%Y-%m-%d')); }
sub read_unified_history { return $HISTORY; }
sub determine_event_period {return (Time::Piece->strptime('2026-10-01','%Y-%m-%d'),Time::Piece->strptime('2026-10-07','%Y-%m-%d'));}
sub _safe_dig {my $v=shift; for (@_) {return undef unless ref($v) eq 'HASH'; $v=$v->{$_};} return $v;}
sub _resolve_layer_a_peak_from_snapshot {my ($r,$vm,$p)=@_; return {value=>$r->{HistoricPeak}{$vm}{$p},layer_a_source=>'legacy_historicpeak_fallback'};}
sub _format_layer_a_source_summary {return 'synthetic';} sub _get_warning_for_vm_forecast {return '';}
sub _profile_change {return undef;} sub _clipping_change {return undef;} sub _history_series_change {return undef;}

# Production forecast orchestration and combination arithmetic are extracted.
# Storage, calendar target and peak decoding are synthetic boundary stubs above.
my $path = $ENV{NFIT_PROFILE} // '../nfit-profile';
open my $fh, '<', $path or die "$path: $!";
my $source = do { local $/; <$fh> };
my $code = '';
for my $name (qw(calculate_multiplicative_forecast _detect_concurrent_events_strict calculate_recency_weighted_average _snapshot_observations_usable _event_window_changes _analysed_month _analysed_months_without_event _event_change_concerns _exclusion_change _occurrence_evidence_change _occurrence_wholly_measured _exclusion_definitions_fingerprint _explicit_event_windows _stored_occurrence_start _event_date_changes _event_date_change_text _note_event_date_change _capacity_observation _capacity_series_basis
                 _seasonal_forecast_target _event_windows_between _event_applies_to_vm _events_linked_as_alternatives
                 _compute_event_definition_fingerprint _participant_snapshots _occurrence_window _exclusion_days_for_vm _expand_date_range
                 _participant_minimum _combination_assessment _combination_record _occurrence_window_partial)) {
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
 # The data end on 30 September: the target occurrence is 1-7 October (the stub of determine_event_period), and the
 # other event's dates meet it there (v10 D-023b: overlaps are found on the target, not on the analysis window).
 my ($forecast)=calculate_multiplicative_forecast('/unused','SYN','ev',$primary,$config,{},undef,undef,Time::Piece->strptime('2026-09-30','%Y-%m-%d'),{vm=>{P=>10}},undef);
 my $d=$seasonal_debug_info{vm}{P};
 is($forecast->{vm}{P},$primary_value,$label . ': missing secondary multiplier leaves primary demand unchanged');
 is_deeply($d->{combined_events},[],$label . ': no combined effect claimed');
}

run_case('no secondary history, no dampening','2026-09-15:2026-10-07',0,undef);
run_case('no secondary history, dampening 0.5','2026-09-15:2026-10-07',0,0.5);
run_case('primary below baseline, no secondary history','2026-09-15:2026-10-07',0,0.5,8);
done_testing();
