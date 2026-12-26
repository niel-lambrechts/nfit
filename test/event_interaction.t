#!/usr/bin/env perl
# ==============================================================================
# NAME     : test/event_interaction.t
# PURPOSE  : Event interaction, repair group 1 (v10 D-023b, D-030 to D-033, D-035, D-036), by sub-extraction:
#            - the seasonality configuration: [Global] interaction_policy reaches an event that sets none;
#              invalid interaction_policy, aggregation_method and interaction_dampening_factor stop the run;
#              interaction_proximity_days is reported as not implemented;
#            - the occurrence windows of an event: explicit dates and ranges, month-end and a day of the month
#              with their duration, weekly and daily recurrences, an occurrence reaching into the span, the turn
#              of the year;
#            - the overlap detector on a target window: a future-only overlap is found, a past-only one is not,
#              each overlap keeps its dates; another model of the same event (same window, linked by
#              fallback_event or source_event) is marked as such, an unlinked event on the same dates is not;
#            - the target of an event and the events that meet it (D-038);
#            - the VM scope of an event.
# USAGE    : perl event_interaction.t      (from test/; or via dev/run-tests)
# ==============================================================================
use strict;
use warnings;
use Test::More;
use File::Temp qw(tempfile);

my $SRC = $ENV{NFIT_PROFILE} // '../nfit-profile';
open my $fh, '<', $SRC or die "cannot open $SRC: $!";
my $src = do { local $/; <$fh> };
close $fh;
my $code = "package UUT;\nuse Scalar::Util qw(looks_like_number);\nuse Time::Piece; use Time::Seconds;\nour \$FLOAT_EPSILON = 1e-9;\n";
for my $name (qw(parse_seasonality_config _build_vm_scope_filter_from_strings _event_windows_between _event_applies_to_vm
                 _events_linked_as_alternatives _detect_concurrent_events_strict _get_recurring_monthly_period add_months
                 days_in_month _parse_day_of_week determine_event_period _explicit_event_windows _seasonal_forecast_target _seasonal_target_overlaps))
{
    $src =~ /^(sub \Q$name\E\s*\{.*?^\})/ms or die "could not extract $name from $SRC\n";
    $code .= "$1\n\n";
}
eval "$code\n1;" or die "harness eval failed: $@\n";

my $day = sub { return Time::Piece->strptime($_[0], '%Y-%m-%d'); };
my $parse = sub
{
    my ($text) = @_;
    my ($out, $path) = tempfile(UNLINK => 1);
    print {$out} $text;
    close $out;
    my @warnings;
    local $SIG{__WARN__} = sub { push @warnings, $_[0] };
    my $cfg = eval { UUT::parse_seasonality_config($path) };
    return ($cfg, $@, \@warnings);
};
my $windows = sub
{
    my ($cfg, $from, $to) = @_;
    return [ map { $_->{start}->ymd . ':' . $_->{end}->ymd } UUT::_event_windows_between($cfg, $day->($from), $day->($to)) ];
};

# --- The configuration (D-030, D-031, D-035) ------------------------------------------------
{
    my ($cfg, $err) = $parse->("[Global]\ninteraction_policy = combined\naggregation_method = max\n[ev]\nmodel = multiplicative_seasonal\n"
                               . "[own]\ninteraction_policy = Exclusive\n[none]\nmodel = predictive_peak\n");
    is($err, '', 'a valid configuration is read');
    is($cfg->{ev}{interaction_policy}, 'combined', '[Global] interaction_policy reaches an event that sets none of its own (D-030)');
    is($cfg->{own}{interaction_policy}, 'exclusive', 'an event\'s own policy wins, whatever its case');
    is($cfg->{ev}{aggregation_method}, 'max', 'aggregation_method is inherited as before');
    ($cfg) = $parse->("[Global]\nmin_history_days = 21\n[ev]\nmodel = multiplicative_seasonal\n");
    is($cfg->{ev}{interaction_policy}, 'exclusive', 'without a policy anywhere, the built-in exclusive');

    my (undef, $bad) = $parse->("[Global]\naggregation_method = average\n[ev]\ninteraction_policy = both\ninteraction_dampening_factor = 1.5\n"
                                . "[two]\ninteraction_dampening_factor = half\n");
    like($bad, qr/interaction_policy must be exclusive or combined; 'both' is not/, 'an invalid policy stops the run (D-031)');
    like($bad, qr/\[Global\] aggregation_method must be one of median, mean, max, p75; 'average' is not/, 'and an invalid aggregation method');
    like($bad, qr/\[ev\] interaction_dampening_factor must be a number from 0 to 1; '1\.5' is not/, 'and a dampening factor above 1');
    like($bad, qr/\[two\] interaction_dampening_factor must be a number from 0 to 1; 'half' is not/, 'and one that is not a number');
    my ($ok, $none) = $parse->("[ev]\ninteraction_dampening_factor = 0\n[ev2]\ninteraction_dampening_factor = 1\n");
    is($none, '', 'dampening factors of 0 and 1 are valid');

    my (undef, undef, $warnings) = $parse->("[ev]\ninteraction_policy = combined\ninteraction_proximity_days = 3\n");
    like(join('', @$warnings), qr/interaction_proximity_days is not implemented in this version and has no effect \(\[ev\]\)/,
         'an unsupported proximity setting is reported, not silently accepted (D-035)');
    (undef, undef, $warnings) = $parse->("[ev]\nfallback_event = month-end\n[ad]\nsource_event = ev\n[pp]\nsource_event = gone\n");
    is(join('', @$warnings), "[WARN] Seasonality configuration: [ev] fallback_event = month-end; [pp] source_event = gone names no configured event, so it has no effect.\n",
       'a link to an event that is not configured is reported, and a valid one is not (D-037)');
}

# --- The occurrence windows of an event (D-032) ------------------------------------------------
{
    is_deeply($windows->({ dates => '2025-11-21:2025-11-28, 2026-11-20:2026-11-27' }, '2026-11-01', '2026-11-30'), [ '2026-11-20:2026-11-27' ],
              'explicit ranges: the one that meets the span');
    is_deeply($windows->({ dates => '2026-11-15', duration_days => 3 }, '2026-11-16', '2026-11-16'), [ '2026-11-15:2026-11-17' ],
              'a single date runs for duration_days, and reaches into the span');
    is_deeply($windows->({ dates => '2026-13-40, rubbish' }, '2026-11-01', '2026-11-30'), [], 'a date that cannot be read gives no window');
    is_deeply($windows->({ period => 'monthly', day_of_period => -1, duration_days => 7 }, '2026-11-20', '2026-12-02'), [ '2026-11-24:2026-11-30' ],
              'month-end: the seven days ending on the last day');
    is_deeply($windows->({ period => 'monthly', day_of_period => -1, duration_days => 7 }, '2026-12-28', '2027-01-20'), [ '2026-12-25:2026-12-31' ],
              'across the turn of the year: only the window that meets the span');
    is_deeply($windows->({ period => 'monthly', day_of_period => 15, duration_days => 2 }, '2026-10-01', '2026-11-30'), [ '2026-10-14:2026-10-15', '2026-11-14:2026-11-15' ],
              'a day of the month, in every month of the span');
    is_deeply($windows->({ period => 'weekly', day_of_week => 'mon', duration_days => 2 }, '2026-11-17', '2026-11-30'),
              [ '2026-11-16:2026-11-17', '2026-11-23:2026-11-24', '2026-11-30:2026-12-01' ], 'weekly: every occurrence, not one found through a midpoint');
    is_deeply($windows->({ period => 'weekly', day_of_week => 'sun', duration_days => 3 }, '2026-11-17', '2026-11-17'), [ '2026-11-15:2026-11-17' ],
              'weekly: an occurrence that began before the span and reaches into it');
    is_deeply($windows->({ period => 'weekly', duration_days => 2 }, '2026-11-17', '2026-11-30'), [], 'weekly without a day of the week: none');
    is(scalar(@{ $windows->({ period => 'daily', duration_days => 1 }, '2026-11-24', '2026-11-30') }), 7, 'daily: one a day');
}

# --- The overlap detector on the target window (D-023b, D-032, D-036) -----------------------------
{
    my %config = (
        Global => {},
        primary   => { model => 'multiplicative_seasonal', period => 'monthly', day_of_period => -1, duration_days => 7, interaction_policy => 'combined' },
        sale      => { model => 'multiplicative_seasonal', dates => '2026-09-10:2026-09-15, 2026-11-27:2026-12-03', interaction_policy => 'combined' },
        weekly    => { model => 'multiplicative_seasonal', period => 'weekly', day_of_week => 'thu', duration_days => 1 },
        predictor => { model => 'predictive_peak', period => 'monthly', day_of_period => -1, duration_days => 7, fallback_event => 'primary' },
        unlinked  => { model => 'multiplicative_seasonal', period => 'monthly', day_of_period => -1, duration_days => 7 },
    );
    my %found = map { ($_->{_eventName} => $_) } UUT::_detect_concurrent_events_strict($day->('2026-11-24'), $day->('2026-11-30'), 'primary', \%config);
    is_deeply([ sort keys %found ], [qw(predictor sale unlinked weekly)], 'the events that meet the target occurrence');
    is_deeply([ map { [ @{$_}{qw(start end overlapStart overlapEnd days)} ] } @{ $found{sale}{_overlaps} } ],
              [ [ '2026-11-27', '2026-12-03', '2026-11-27', '2026-11-30', 4 ] ], 'a future-only overlap is found, with its dates and shared days');
    is(scalar(@{ $found{weekly}{_overlaps} }), 1, 'a weekly event: its Thursday in the window');
    is($found{predictor}{_alternative}, 1, 'the same window, linked by fallback_event: another model of the same event');
    is($found{unlinked}{_alternative}, 0, 'the same window without a link: a distinct event');
    is($found{unlinked}{_sameWindow}, 1, 'marked as on the same dates');
    my @past = UUT::_detect_concurrent_events_strict($day->('2026-09-24'), $day->('2026-09-30'), 'primary', { %config, weekly => undef, predictor => undef, unlinked => undef });
    is_deeply([ map { $_->{_eventName} } @past ], [], 'a sale on 10-15 September does not overlap a target of 24-30 September: a past-only overlap is not taken');
    ok(UUT::_events_linked_as_alternatives({ a => { source_event => 'b' }, b => { fallback_event => 'c' }, c => {} }, 'a', 'c'),
       'a link through another event counts');
    ok(!UUT::_events_linked_as_alternatives({ a => { fallback_event => 'gone' }, c => {} }, 'a', 'c'), 'a link to an event not configured does not');
}

# --- The target and the events that meet it (D-038; shared by the predictive-peak column) ----------
{
    my %config = (
        primary   => { model => 'multiplicative_seasonal', period => 'monthly', day_of_period => -1, duration_days => 7 },
        sale      => { model => 'multiplicative_seasonal', dates => '2026-09-10:2026-09-15, 2026-11-27:2026-12-03' },
        predictor => { model => 'predictive_peak', period => 'monthly', day_of_period => -1, duration_days => 7, fallback_event => 'primary' },
        once      => { model => 'predictive_peak', dates => '2025-03-01:2025-03-07' },
    );
    my ($target, @meeting) = UUT::_seasonal_target_overlaps('primary', $config{primary}, \%config, $day->('2026-11-15'));
    is_deeply([ @$target{qw(target_start target_date)} ], [ '2026-11-24', '2026-11-30' ], 'the target: the next occurrence after the data end');
    is_deeply([ map { $_->{_eventName} } @meeting ], [ 'sale' ], 'the events meeting it; another model of the same event is left out');
    (undef, @meeting) = UUT::_seasonal_target_overlaps('primary', $config{primary}, \%config, $day->('2026-09-20'));
    is_deeply([ map { $_->{_eventName} } @meeting ], [], 'a sale earlier in the month does not meet the target');
    my @none = UUT::_seasonal_target_overlaps('once', $config{once}, \%config, $day->('2026-11-15'));
    is_deeply(\@none, [ undef ], 'no date after the data end: no target and no overlap');
}

# --- The VM scope of an event (D-033) ------------------------------------------------------
{
    my ($cfg) = $parse->("[in]\nvms = lpar1, lpar2\n[out]\nexclude_vms = lpar2\n[all]\nmodel = multiplicative_seasonal\n");
    ok(UUT::_event_applies_to_vm($cfg->{in}, 'lpar1') && !UUT::_event_applies_to_vm($cfg->{in}, 'lpar3'), 'vms: only the LPARs named');
    ok(!UUT::_event_applies_to_vm($cfg->{out}, 'lpar2') && UUT::_event_applies_to_vm($cfg->{out}, 'lpar1'), 'exclude_vms: all but those named');
    ok(UUT::_event_applies_to_vm($cfg->{all}, 'anything'), 'no scope: every LPAR');
}

done_testing();
