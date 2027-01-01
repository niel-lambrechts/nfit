#!/usr/bin/env perl
# ==============================================================================
# NAME     : test/event_date_changes.t
# PURPOSE  : Stored occurrences whose dates the event's calendar no longer gives (26 December 2026), extracted from
#            nfit-profile: which are moved (to be measured again), which are removed, and what proves nothing (a date
#            added for the future, another order, an unknown start, an old record without the generator's stamp); the
#            past windows never measured, and exclusions changed after measuring, LPAR by LPAR and for records of each age; the
#            rows withheld for them, the partners of a VIOS group among them; and the Seasonal Capacity Plan of a
#            withheld LPAR. The whole path is in event_date_changes_test.py.
# USAGE    : perl test/event_date_changes.t   (or through dev/run-tests)
# ==============================================================================
use strict;
use warnings;
use Test::More;
use Time::Piece;

my $SRC = $ENV{NFIT_PROFILE} // '../nfit-profile';
open my $fh, '<', $SRC or die "cannot read $SRC: $!\n";
my $src = do { local $/; <$fh> };
close $fh;
my $code = "package UUT;\nuse Scalar::Util qw(looks_like_number); use List::Util qw(sum0 max min); use JSON;\nuse Time::Piece; use Time::Seconds;\n"
         . "our (%SEASONAL_DATES_CHANGED, %EVENT_DATES_WITHHELD);\nour (\$STRUCTURAL_ENT_TOLERANCE, \$FLOAT_EPSILON, \$MIN_ENT_PER_VP) = (0.005, 1e-9, 0.05);\n";
$code .= "our %SEASONAL_CLIPPING_RESTATED;\n" . ($src =~ /^(our %CLIPPING_RULE = .*?\);)\n/ms ? "$1\n" : die "no clipping rule\n");
foreach my $name (qw(_clipping_as_read _occurrence_entry _event_clipping_as_read _clipping_change _snapshot_clipping_state _remeasure_event_span _event_window_changes _stored_occurrence_start _event_date_changes _analysed_month _analysed_months_without_event _event_change_concerns _exclusion_change _occurrence_wholly_measured
                     _lpars_with_changed_exclusions _lpars_to_measure _exclusion_definitions_fingerprint _exclusion_days_for_vm _expand_date_range _resolve_layer_a_peak_from_snapshot _event_date_change_text _note_event_date_change _event_dates_withheld
                     _event_dates_withheld_rows _event_dates_request _event_changes_reason _event_changes_text _event_changes_marks _event_dates_action_text _explicit_event_windows determine_event_period
                     _get_recurring_monthly_period add_months days_in_month _safe_dig _snapshot_observations_usable
                     _processor_mode _capacity_plan_build _capacity_plan_pair _capacity_plan_pools _capacity_plan_step_limit))
{
    $src =~ /^(sub \Q$name\E\s*\{.*?^\})/ms or die "could not extract $name\n";
    $code .= "$1\n";
}
eval "$code\n1;" or die "harness eval failed: $@\n";
%UUT::SEASONAL_DATES_CHANGED = ();

my $sale = '2026-01-28:2026-01-30, 2026-02-25:2026-02-27, 2026-03-25:2026-03-27, 2026-04-27:2026-04-29';
my %measured = ('2026-01' => [ '2026-01-28', '2026-01-30' ], '2026-02' => [ '2026-02-25', '2026-02-27' ], '2026-03' => [ '2026-03-25', '2026-03-27' ]);
# month:kind:configured window, in order
my $changes = sub
{
    my ($cfg, $stored, $as_of, $analysed) = @_;
    my $c = UUT::_event_window_changes((ref($cfg) ? $cfg : { dates => $cfg }), $stored // \%measured, $as_of // '2026-03-31', $analysed);
    return join(' ', map { "$_:$c->{$_}{kind}" . ($c->{$_}{configured} ? ':' . join('/', @{ $c->{$_}{configured} }) : '') } sort keys %$c);
};
my $with = sub { my ($from, $to) = @_; return $sale =~ s/\Q$from\E/$to/r; };

is($changes->($sale), '', 'the calendar it was measured on: every occurrence agrees');
is($changes->("$sale, 2026-05-27:2026-05-29"), '', 'a date added for the future: still agrees');
is($changes->(join(', ', reverse split(/, /, $sale))), '', 'the same dates in another order: still agree');
is($changes->("$sale, 2026-02-04:2026-02-05"), '', 'another occurrence listed after the one measured in its month: still agrees');
# History holds one observation per month, of the first occurrence listed that ends in it.
is($changes->("2026-02-04:2026-02-05, $sale"), '2026-02:moved:2026-02-04/2026-02-05', 'one listed before it: that one is to be measured');
is($changes->("2026-02-04:2026-02-05, $sale", { '2026-02' => [ undef, '2026-02-27' ] }), '2026-02:moved:2026-02-04/2026-02-05', 'also where the start measured is not stored');
is($changes->("2026-03-25:2026-03-27, 2026-03-16:2026-03-18", { '2026-03' => [ '2026-03-16', '2026-03-18' ] }), '2026-03:moved:2026-03-25/2026-03-27', 'the two put in another order');
is($changes->("2026-03-25:2026-03-27, 2026-03-16:2026-03-18", { '2026-03' => [ '2026-03-16', '2026-03-18' ] }, '2026-03-18'), '2026-03:removed',
   'and before the one listed first is complete: not read, and nothing to measure yet');
{
    my $c = UUT::_event_window_changes({ dates => "2026-02-04:2026-02-05, $sale" }, \%measured, '2026-03-31');
    is(UUT::_event_date_change_text('sale', '2026-02', $c->{'2026-02'}),
       'sale in 2026-02 was measured over 2026-02-25 to 2026-02-27; the event now lists 2026-02-04 to 2026-02-05 first in that month', 'what is said of it');
}
is($changes->($with->('2026-03-25:', '2026-03-26:')), '2026-03:moved:2026-03-26/2026-03-27', 'a later start: moved');
is($changes->($with->('2026-03-25:2026-03-27', '2026-03-25:2026-03-28')), '2026-03:moved:2026-03-25/2026-03-28', 'a later end: moved');
is($changes->($with->('2026-03-25:2026-03-27', '2026-03-11:2026-03-12')), '2026-03:moved:2026-03-11/2026-03-12', 'other days of the month: moved');
is($changes->($with->('2026-01-28:2026-01-30', '2026-01-30:2026-02-02')), '2026-01:moved:2026-01-30/2026-02-02 2026-02:moved:2026-01-30/2026-02-02',
   'across the month end: moved, to be measured in the month it now ends in, where it is now the first listed');
is($changes->("2026-02-25:2026-02-27, 2026-01-30:2026-02-02, 2026-03-25:2026-03-27"), '2026-01:moved:2026-01-30/2026-02-02' =~ s/moved.*/removed/r,
   'listed after the one of that month: history would not hold it');
is($changes->($with->('2026-01-28:2026-01-30', '2026-01-30:2026-02-02'), { '2026-01' => $measured{'2026-01'}, '2026-02' => [ '2026-01-30', '2026-02-02' ] }),
   '2026-01:removed', 'and once that is measured, the old record is only taken off the calendar');
is($changes->($with->('2026-02-25:2026-02-27, ', '')), '2026-02:removed', 'taken off the calendar: removed');
is($changes->($with->('2026-03-25:2026-03-27', '2026-03-26:2026-04-01')), '2026-03:removed', 'its replacement not complete by the as-of day: nothing could be measured yet');
is($changes->('2026-01-14', { '2026-01' => [ '2026-01-14', '2026-01-14' ] }), '', 'a single date agrees with itself');

# The as-of day of a forecast is the end of the corrected occurrence: the old measurement ends after it.
is($changes->($with->('2026-03-27', '2026-03-26'), undef, '2026-03-26'), '2026-03:moved:2026-03-25/2026-03-26', 'an earlier end: moved, though the old measurement ends later');
is($changes->($with->('2026-03-25:2026-03-27, ', ''), undef, '2026-02-27'), '', 'an occurrence taken off after the as-of day is not its concern');
is($changes->($with->('2026-03-25:', '2026-03-26:'), undef, '2026-02-27'), '', 'nor one corrected after it');

# --- Past windows never measured ---
{
    my %without = map { ($_ => $measured{$_}) } qw(2026-01 2026-03);
    my $months = { '2026-02' => [ '0000-00-00', '2026-02-28' ] };
    is($changes->($sale, \%without, undef, $months), '2026-02:unmeasured:2026-02-25/2026-02-27', 'a past date added in an analysed month: to be measured');
    is($changes->($sale, \%without, undef, {}), '', 'a month history has not analysed says nothing');
    is($changes->($sale, \%without, '2026-01-31', $months), '', 'not yet complete by the as-of day');
    is($changes->($sale, {}, undef, $months), '', 'an event without any stored occurrence is a new event: its own cold start');
    is($changes->($sale, \%without, undef, { '2026-02' => [ '2026-02-25', '2026-02-28' ] }), '', 'no day before it was analysed: it could not be measured');
    is($changes->($sale, \%without, undef, { '2026-02' => [ '2026-02-01', '2026-02-26' ] }), '', 'the readings end inside it: nor then');
    is($changes->($with->('2026-03-25:2026-03-27, ', ''), \%without, undef, $months), '2026-02:unmeasured:2026-02-25/2026-02-27 2026-03:removed',
       'put in place of an occurrence of another month: the one removed, the other to be measured');
    is($changes->($with->('2026-01-28:2026-01-30', '2026-01-30:2026-02-02'), { '2026-01' => $measured{'2026-01'} }, '2026-02-10', $months),
       '2026-01:moved:2026-01-30/2026-02-02', 'a window named by a moved occurrence is not named twice');
    my $month = sub { my ($from, $to, @events) = @_; return { MonthlyWorkloadAnalysis => {}, Metadata => { ProcessedStartDate => $from, ProcessedEndDate => $to },
                                                              SeasonalEventSnapshots => { map { ($_ => { results => {} }) } @events } } };
    my $analysed = { '2026-01' => UUT::_analysed_month($month->('2026-01-05', '2026-01-31', 'sale')), '2026-02' => UUT::_analysed_month($month->('2026-02-01', '2026-02-28')),
                     '2026-04' => UUT::_analysed_month($month->('2026-04-03', '2026-04-30')) };
    is_deeply(UUT::_analysed_months_without_event($analysed, 'sale'), { '2026-02' => [ '0000-00-00', '2026-02-28' ], '2026-04' => [ '2026-04-03', '2026-04-30' ] },
              'the analysed months without a result of the event, and whether a day before them is in history');
    is(UUT::_analysed_month({ SeasonalEventSnapshots => {} }), undef, 'a month with event results alone was not analysed');
}

# --- Exclusions, LPAR by LPAR ---
{
    my $day = 'app1:2026-03-25:2026-03-25';
    my $hash = sub { return UUT::_exclusion_definitions_fingerprint({ exclude_dates => $_[0] }) };
    my $record = sub { return { periodEndDate => '2026-03-27', definitions => { profile_definitions => 'p', @_ }, results => {} } };
    my $change = sub
    {
        my ($snapshot, $now, $vm) = @_;
        my $c = UUT::_exclusion_change($snapshot, { exclude_dates => $now }, $vm // 'app1', '2026-03-25', '2026-03-27');
        return $c ? ($c->{known} ? 'changed' : 'unknown') . ':' . join(' ', @{ $c->{days} }) : '';
    };
    my $stated = sub { my ($then) = @_; return $record->(exclusions => $then, exclusion_definitions => $hash->($then)) };
    is($change->($stated->(''), $day), 'changed:2026-03-25', 'a new exclusion');
    is($change->($stated->(''), $day, 'app2'), '', 'which is another LPAR\'s: nothing changed for this one');
    is($change->($stated->($day), ''), 'changed:', 'an exclusion removed');
    is($change->($stated->('app1:2026-03-25:2026-03-26'), $day), 'changed:2026-03-25', 'an exclusion shortened');
    is($change->($stated->($day), "$day, *:2026-04-27"), '', 'one added for the future only');
    is($change->($stated->("$day,*:2026-01-05"), $day), '', 'one of another month removed');
    is($change->($stated->($day), 'app*:2026-03-25'), '', 'the same day, written another way');
    # Records that state only a fingerprint, or nothing.
    is($change->($record->(exclusion_definitions => 'NONE'), $day), 'changed:2026-03-25', 'older record without exclusions: a new one is told apart');
    is($change->($record->(exclusion_definitions => 'NONE'), '*:2026-04-27'), '', 'and a future one');
    is($change->($record->(exclusion_definitions => $hash->($day)), $day), '', 'older record with the exclusions of now');
    is($change->($record->(exclusion_definitions => $hash->($day)), ''), 'unknown:', 'older record with others: what was left out is not known');
    my $whole = $record->(exclusion_definitions => $hash->('*:2026-01-05'));
    $whole->{results}{OccurrencePeaks} = [ { vm => 'app1', profile => 'O', occurrence_start => '2026-03-25', occurrence_end => '2026-03-27', sample_days_in_window => 2 },
                                           { vm => 'app1', profile => 'P', occurrence_start => '2026-03-25', occurrence_end => '2026-03-27', sample_days_in_window => 3 } ];
    is($change->($whole, ''), '', 'unless its own record has readings on every day of the window');
    is($change->($whole, '', 'app2'), 'unknown:', 'of that LPAR');
    is($change->({ periodEndDate => '2026-03-27', results => {} }, ''), '', 'a record that states nothing, and no exclusion now: taken as it is');
    is($change->({ periodEndDate => '2026-03-27', results => {} }, $day), 'unknown:2026-03-25', 'but not where a day of it is excluded now');
    my $concerned = sub { my ($then, $now) = @_; return join(' ', UUT::_lpars_with_changed_exclusions($stated->($then), { exclude_dates => $now }, [ qw(app1 app2) ], '2026-03-25', '2026-03-27')) };
    is_deeply([ $concerned->('', $day), $concerned->($day, ''), $concerned->('', '*:2026-03-26'), $concerned->('', 'other:2026-03-25'), $concerned->($day, "$day, *:2026-04-27"), $concerned->($day, $day) ],
              [ 'app1', 'app1', 'app1 app2', '', '', '' ], 'the LPARs of the system it concerns: none for one that is not on it, nor for a future day');
    is($concerned->('', 'app1:2026-03-25:2026-03-27, app2:2026-03-25:2026-03-26'), 'app2', 'one whose whole window is excluded now has nothing to measure in it');
    is(UUT::_event_date_change_text('sale', '2026-03', { kind => 'exclusions', lpars => 2 }),
       'sale in 2026-03 was measured with other excluded days than the event has now for 2 LPARs', 'the run says how many');
    is(UUT::_event_date_change_text('sale', '2026-03', { kind => 'exclusions', days => [ '2026-03-25' ], known => 1 }),
       'sale in 2026-03 was measured with other excluded days than the event has now (now 2026-03-25)', 'what is said of it');
}

my $legacy = { '2026-03' => [ undef, '2026-03-27' ] };
is($changes->($sale, $legacy), '', 'no start stored, the same end: agrees');
is($changes->($with->('2026-03-25:', '2026-03-26:'), $legacy), '', 'no start stored, only the start changed: not shown');
is($changes->($with->('2026-03-27', '2026-03-28'), $legacy), '2026-03:moved:2026-03-25/2026-03-28', 'no start stored, another end: moved');
is($changes->($with->('2026-03-25:2026-03-27, ', ''), $legacy), '', 'no start stored, taken off the calendar: its window is unknown, kept');

my %close = (model => 'multiplicative_seasonal', period => 'monthly', day_of_period => -1, duration_days => 7);
my $january = { '2026-01' => [ '2026-01-25', '2026-01-31' ] };
is($changes->({ %close }, $january), '', 'a recurrence as measured');
is($changes->({ %close, duration_days => 5 }, $january), '2026-01:moved:2026-01-27/2026-01-31', 'a shorter window every month: moved');
is($changes->({ period => 'weekly', day_of_week => 'fri' }, $january), '', 'a weekly event has no single window to compare');

# --- Only observations are compared ---
{
    my $snapshot = sub { return { generatedOn => '2026-04-01', periodStartDate => '2026-03-25', periodEndDate => '2026-03-27', results => {}, @_ } };
    my $history = sub { return { '2026-03' => { SeasonalEventSnapshots => { sale => $snapshot->(@_) } } } };
    my $kinds = sub { my ($h, $as_of) = @_;
        my $c = UUT::_event_date_changes($h, 'sale', { dates => $with->('2026-03-25:', '2026-03-26:') }, Time::Piece->strptime($as_of // '2026-03-31', '%Y-%m-%d'));
        return join(' ', map { "$_:$c->{$_}{kind}" } sort keys %$c) };
    is($kinds->($history->()), '2026-03:moved', 'a measured occurrence');
    is($kinds->($history->(generatedOn => undef)), '', 'an old record without the generator\'s stamp is no evidence either way');
    is($kinds->($history->(), '2026-02-28'), '', 'an occurrence after the as-of day is not read and not compared');
    is($kinds->($history->(periodStartDate => undef, results => { OccurrencePeaks => [ { occurrence_start => '2026-03-25', occurrence_end => '2026-03-27' } ] })),
       '2026-03:moved', 'the start its occurrence peaks record');
}

# --- The rows withheld ---
UUT::_note_event_date_change('sale', '2026-03', { kind => 'moved', measured => [ '2026-03-25', '2026-03-27' ], configured => [ '2026-03-26', '2026-03-27' ] }, 'vios1', 'P');
UUT::_note_event_date_change('sale', '2026-02', { kind => 'removed', measured => [ '2026-02-25', '2026-02-27' ] });
my $rows = UUT::_event_dates_withheld_rows({ vios1 => { CoreResults => { RoleResult => { Partners => [ 'vios2' ] } } } }, { vios1 => 'P', vios2 => 'P', app1 => 'P', app2 => 'G' });
is_deeply([ sort keys %$rows ], [ 'vios1', 'vios2' ], 'the LPAR concerned and the partner of its VIOS group');
is_deeply([ UUT::_event_dates_withheld('vios1', 'G') ], [], 'only on the profile concerned');
is(UUT::_event_dates_action_text($rows->{vios1}), 'Event window: Withheld: the event\'s dates or exclusions changed after it was measured. sale in 2026-03 was measured over '
   . '2026-03-25 to 2026-03-27; its dates are now 2026-03-26 to 2026-03-27. Measure 2026-03 again before changing the allocation.', 'what the row says');
like(UUT::_event_dates_action_text($rows->{vios2}), qr/^Event window: Withheld, as its VIOS group is sized with vios1: /, 'and the partner\'s');
is(UUT::_event_dates_request({ kind => 'exclusions', month => '2026-03' }, { kind => 'unmeasured', month => '2026-02', configured => [ '2026-02-25', '2026-02-27' ] }), 'Measure 2026-02 and 2026-03 again', 'each month to be measured');
is(UUT::_event_dates_request({ kind => 'removed' }), 'Make the selected forecast again with nfit-forecast', 'a selection that may rest on an occurrence taken off the calendar');
is({ %UUT::SEASONAL_DATES_CHANGED }->{'sale 2026-02'}, 'sale in 2026-02 was measured over 2026-02-25 to 2026-02-27; its dates are now without that occurrence', 'a removed one, for the record');

# --- The Seasonal Capacity Plan ---
my $member = sub { my ($ent, $vp) = @_; return { planningProfile => 'P', installedEntitlement => 2, installedVPs => 4, profiles => { P => { entitlement => $ent, recommendedVPs => $vp } } } };
my $plan = UUT::_capacity_plan_build({ app1 => $member->(3.6, 4), app2 => $member->(2.5, 4) },
    { event => 'sale', vmOrder => [ 'app1', 'app2' ], configuration => { map { ($_ => { pool_id => 1, pool_cpu => 5 }) } qw(app1 app2) },
      datesWithheld => { app1 => $rows->{vios1} } });
my ($held, $other) = @{ $plan->{Rows} };
is_deeply([ @$held{qw(action pair)}, $held->{unresolved} ], [ 'withheld', undef, [ 'event dates changed' ] ], 'withheld: no plan, unresolved');
is($held->{provisional}{EventEnt}, 3.6, 'its estimate kept as provisional');
is($other->{action}, 'increase', 'another LPAR is planned as before');
is_deeply([ @{ $plan->{Totals} }{qw(Increases AddEnt Retained)} ], [ 1, 0.5, 0 ], 'the totals count only what is planned');
is_deeply([ @{ $plan->{Pools}[0] }{qw(Planned Verdict Provisional)} ], [ 4.5, 'fits', 1.6 ],
          'its pool counts it with what it has, and states what the provisional estimate would add');

done_testing();
