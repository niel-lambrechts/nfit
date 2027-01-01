#!/usr/bin/env perl
# ==============================================================================
# NAME     : test/dependency_fingerprint.t
# PURPOSE  : The upstream dependency fingerprint of a seasonal bucket (v10 D-039, candidate admission contract):
#            - it is read from the history directory the history locator gives (history/SERIAL), not the stage;
#            - it covers the observed part of the event's occurrences, and of the events combined with it, that ended
#              by the anchor day: a changed input value changes it without any change to an event definition;
#            - generated content (generatedOn, model forecasts, candidates, scoring, selections) and later occurrences
#              do not change it: storing a forecast or a selection never invalidates the bucket;
#            - 'NONE' only where no history is found; history without these occurrences is 'verified-empty';
#            - the gate makes a result again when the value changed (whatever its window), once when the stored result
#              does not record it, and not when it matches; 'NONE' this run establishes nothing either way;
#            - a result made under earlier seasonal rules is made again; a richer one is kept and says so (v10 D-047).
# USAGE    : NFIT_PROFILE=./nfit-profile prove test/dependency_fingerprint.t   (from nmon-fit)
# ==============================================================================
use strict;
use warnings;
use Test::More;
use JSON;
use File::Temp qw(tempdir);
use File::Path qw(make_path);
use File::Spec;

my $SRC = $ENV{NFIT_PROFILE} // '../nfit-profile';
open my $fh, '<', $SRC or die "cannot open $SRC: $!";
my $src = do { local $/; <$fh> };
close $fh;
my $code = "package UUT;\nuse Scalar::Util qw(looks_like_number);\nuse Time::Piece; use Time::Seconds; use JSON;\n"
         . "use File::Spec; use File::Basename qw(basename dirname);\n"
         . "our (\$FLOAT_EPSILON, \$SEASONAL_ENGINE_VERSION, \$debug, \$verbose, \$seasonality_config) = (1e-9, 'test', 0, 0, undef);\n"
         . "our \$STORED; sub _load_stored_bucket_fingerprint { return \$STORED; }\n"
         . "our (\@profiles, \$PROFILES_CHANGED); sub _profile_definitions_fingerprint { return 'flags-1:now'; } sub _profiles_changed { return \@{ \$_[2] } ? \$PROFILES_CHANGED : undef; }\n"
         . "my %_observation_digest_cache;\n";      # the memo nfit-profile declares in the block around its sub
$code .= "our %SEASONAL_CLIPPING_RESTATED;\n" . ($src =~ /^(our %CLIPPING_RULE = .*?\);)\n/ms ? "$1\n" : die "no clipping rule\n");
foreach my $name (qw(_clipping_as_read _occurrence_entry _event_clipping_as_read _clipping_change _snapshot_clipping_state _remeasure_event_span _history_clipping_restated _get_history_dir _safe_dig _snapshot_observations_usable _event_window_changes _analysed_month _analysed_months_without_event _exclusion_change _occurrence_wholly_measured _lpars_with_changed_exclusions _lpars_to_measure _month_series_definitions _exclusion_definitions_fingerprint _exclusion_days_for_vm _expand_date_range _stored_occurrence_start _event_date_change_text _history_observation_digests _history_event_changes _resolve_upstream_dependency_fingerprint
                     _seasonal_target_overlaps _seasonal_forecast_target determine_event_period _explicit_event_windows _detect_concurrent_events_strict
                     _event_windows_between _events_linked_as_alternatives _get_recurring_monthly_period add_months days_in_month
                     _parse_day_of_week _compute_event_definition_fingerprint _compute_execution_context_fingerprint
                     _combined_fingerprint _compute_bucket_fingerprint _should_reprocess_bucket))
{
    # A sub at the top level, or one declared inside a block that holds its memo (indented).
    my $at = index($src, "    sub $name\n");
    if ($src =~ /^(sub \Q$name\E\s*\{.*?^\})/ms)
    {
        $code .= "$1\n\n";
    }
    elsif ($at >= 0 && substr($src, $at) =~ /\A( +)(sub \Q$name\E\s*\{.*?^\1\})/ms)
    {
        $code .= "$2\n\n";
    }
    else
    {
        die "could not extract $name from $SRC\n";
    }
}
eval "$code\n1;" or die "harness eval failed: $@\n";

my $root = tempdir(CLEANUP => 1);
my $stage = File::Spec->catdir($root, 'stage', 'SER1');
my $history = File::Spec->catdir($root, 'history', 'SER1');
make_path($stage);
my $day = sub { Time::Piece->strptime($_[0], '%Y-%m-%d') };

my $config = {
    'fy'     => { _eventName => 'fy', model => 'multiplicative_seasonal', interaction_policy => 'combined',
                  dates => '2025-03-25:2025-03-31, 2026-03-25:2026-03-31, 2027-03-25:2027-03-31' },
    'easter' => { _eventName => 'easter', model => 'multiplicative_seasonal', interaction_policy => 'combined',
                  dates => '2025-04-15:2025-04-21, 2026-04-08:2026-04-14, 2027-03-23:2027-03-29' },
};
my %month;
my $snapshot = sub
{
    my ($event, $start, $end, $value) = @_;
    return { eventName => $event, periodStartDate => $start, periodEndDate => $end, generatedOn => '2026-04-01T00:00:00',
             results => { HistoricPeak => { vmA => { P => $value } } },
             definitions => { profile_definitions => 'flags-1:p', exclusion_definitions => 'NONE' } };
};
my $write = sub
{
    make_path($history);
    foreach my $key (keys %month)
    {
        open my $out, '>', File::Spec->catfile($history, "nfit.hist.$key.json") or die $!;
        print {$out} JSON->new->canonical->encode({ $key => $month{$key} });
        close $out;
    }
};
my $fp = sub { UUT::_resolve_upstream_dependency_fingerprint($stage, 'fy', $config->{fy}, $config, $day->('2026-03-31')) };

is($fp->(), 'NONE', 'no history directory: nothing can be verified');
$month{'2025-01'} = { SeasonalEventSnapshots => {} };
$write->();
is($fp->(), 'deps-1:verified-empty', 'history without these occurrences: verified empty');

$month{'2025-03'} = { SeasonalEventSnapshots => { fy => $snapshot->('fy', '2025-03-25', '2025-03-31', 2.0) } };
$month{'2025-04'} = { SeasonalEventSnapshots => { easter => $snapshot->('easter', '2025-04-15', '2025-04-21', 1.5) } };
$month{'2026-03'} = { SeasonalEventSnapshots => { fy => $snapshot->('fy', '2026-03-25', '2026-03-31', 2.2) } };
$write->();
my $first = $fp->();
like($first, qr/^deps-1:[0-9a-f]{32}$/, 'the observed history, fingerprinted');

# Generated content does not change it: no self-invalidation when a forecast, a score or a selection is stored.
my $fy = $month{'2026-03'}{SeasonalEventSnapshots}{fy};
$fy->{generatedOn} = '2026-05-01T00:00:00';
$fy->{ModelForecasts} = { multiplicative_seasonal => { _meta => { fingerprints => { combined => 'x' } }, vmA => { forecast => { P => 3 } } } };
$month{'2026-03'}{SeasonalEventSnapshots}{ad} = { AdaptiveForecast => { selection => { vmA => { P => { forecast => 3.1 } } }, scoring => {} } };
$fy->{forecast} = { ensemble_forecast => {} };
$fy->{scores_valid} = 0;
$write->();
is($fp->(), $first, 'forecasts, candidates, scores and selections written: unchanged');

# A later occurrence does not change it.
$month{'2027-03'} = { SeasonalEventSnapshots => { fy => $snapshot->('fy', '2027-03-25', '2027-03-31', 9.9) } };
$write->();
is($fp->(), $first, 'an occurrence after the anchor day: unchanged');

# A changed input value changes it, without any change to an event definition.
$month{'2025-03'}{SeasonalEventSnapshots}{fy}{results}{HistoricPeak}{vmA}{P} = 2.25;
$write->();
my $second = $fp->();
isnt($second, $first, 'an earlier occurrence rewritten with another value: changed');

# The events combined with it: their occurrences are inputs too (the target 2027-03-25 to 31 meets Easter's 23 to 29).
$month{'2025-04'}{SeasonalEventSnapshots}{easter}{results}{HistoricPeak}{vmA}{P} = 1.75;
$write->();
my $third = $fp->();
isnt($third, $second, 'a combined event\'s earlier occurrence rewritten: changed');
local $config->{fy}{interaction_policy} = 'exclusive';
my $exclusive = $fp->();
$month{'2025-04'}{SeasonalEventSnapshots}{easter}{results}{HistoricPeak}{vmA}{P} = 1.95;
$write->();
is($fp->(), $exclusive, 'nothing combined: another event\'s history is not an input');
$config->{fy}{interaction_policy} = 'combined';

# Exclusions changed for a measured occurrence: named for the LPARs with results of it, however old the month file.
{
    my $now = { %{ $config->{fy} }, exclude_dates => 'vmA:2025-03-26' };
    is_deeply(UUT::_history_event_changes($history, 'fy', $now, '2026-03-31'), { '2025-03' => { kind => 'exclusions', lpars => 1 } }, 'an exclusion of a measured day: one LPAR');
    is_deeply(UUT::_history_event_changes($history, 'fy', { %$now, exclude_dates => 'vmB:2025-03-26' }, '2026-03-31'), {}, 'of an LPAR without results there: none');
    {
        no warnings 'once';
        local $UUT::PROFILES_CHANGED = { kind => 'profile', profiles => [ 'P' ], lpars => 1, known => 1 };
        is_deeply([ sort keys %{ UUT::_history_event_changes($history, 'fy', $now, '2026-03-31') } ], [ '2025-03', '2025-03 profiles' ], 'a profile change beside it, by itself');
        is_deeply(UUT::_history_event_changes($history, 'fy', { %$now, exclude_dates => '*:2025-03-25:2025-03-31' }, '2025-03-31'), {}, 'nothing to measure in an occurrence that is wholly excluded');
        isnt($fp->(), $third, 'and the forecast consumes other evidence');
    }
}

# --- The gate ---------------------------------------------------------------------------
my $exec = { effective_start_date => $day->('2026-01-01'), effective_end_date => $day->('2026-03-31'),
             cache_start_date => $day->('2026-01-01'), cache_end_date => $day->('2026-03-31'), anchor_bucket => '2026-03' };
my $current = $fp->();
my $stored_fp = UUT::_compute_bucket_fingerprint($config->{fy}, $exec, 'multiplicative_seasonal', 'NONE', $current, 'NONE');
my $gate = sub
{
    my ($stored, $deps, $window_days) = @_;
    no warnings 'once';
    local $UUT::STORED = { %$stored, (defined $window_days ? (analysis_window_days => $window_days) : ()) };
    return UUT::_should_reprocess_bucket($stage, 'fy', $config->{fy}, 'multiplicative_seasonal', '2026-03', $exec, 'NONE', $deps, 0, undef, 'NONE');
};
is($gate->($stored_fp, $current)->{reprocess}, 0, 'the observed history as stored: not made again');
my $changed = $gate->($stored_fp, 'deps-1:' . ('0' x 32), 9999);
is($changed->{reprocess}, 1, 'the observed history changed: made again, even where the stored result has a longer window');
like($changed->{reason}, qr/observed history consumed changed/, 'with the reason');
my %legacy = %$stored_fp;
delete $legacy{dependencies};
my $unrecorded = $gate->(\%legacy, $current);
is($unrecorded->{reprocess}, 1, 'a result stored before the value was kept: made again once');
like($unrecorded->{reason}, qr/observed history consumed not recorded with the stored result/, 'with the reason');
my $none_stored = UUT::_compute_bucket_fingerprint($config->{fy}, $exec, 'multiplicative_seasonal', 'NONE', 'NONE', 'NONE');
unlike(($gate->($none_stored, 'NONE')->{reason} // ''), qr/observed history consumed/, 'no history this run: no dependency verdict either way');

# The profiles the stored result was made on (26 December 2026).
is($gate->({ %$stored_fp, profile_definitions => 'flags-1:now' }, $current)->{reprocess}, 0, 'the same profiles: not made again');
my $profiles = $gate->({ %$stored_fp, profile_definitions => 'flags-1:then' }, $current, 9999);
is($profiles->{reprocess}, 1, 'other profile definitions: made again, even where the stored result has a longer window');
like($profiles->{reason}, qr/profile definitions changed/, 'with the reason');
is($gate->({ %$stored_fp, profile_definitions => '0' x 32 }, $current)->{reprocess}, 0, 'a value of the scheme before it says nothing of them');

# The seasonal rules version (v10 D-047): a stored result made under earlier rules is made again, though every other
# fingerprint matches. One with a longer window than this run can give is kept, and says which rules made it.
my %old_rules = (%$stored_fp, engine_version => '1.0.0');
my $rules = $gate->(\%old_rules, $current);
is($rules->{reprocess}, 1, 'made under earlier seasonal rules: made again');
like($rules->{reason}, qr/engine version changed \(1\.0\.0 -> test\)/, 'with the reason');
is($rules->{reason_category}, 'rules_changed', 'as a rules change');
my $richer = $gate->(\%old_rules, $current, 9999);
is($richer->{reprocess}, 0, 'a richer stored result made under earlier rules: kept (it cannot be made again as rich)');
like($richer->{reason}, qr/made under seasonal rules 1\.0\.0 \(its peak RunQ basis is uncertain\)/, 'and says which rules made it');
unlike($gate->($stored_fp, $current, 9999)->{reason}, qr/seasonal rules/, 'a richer result under the current rules: no such note');
my ($declared) = $src =~ /^my \$SEASONAL_ENGINE_VERSION = '([^']+)';/m;
isnt($declared // '1.0.0', '1.0.0', 'nfit-profile declares seasonal rules later than those before the peak RunQ fix');

done_testing();
