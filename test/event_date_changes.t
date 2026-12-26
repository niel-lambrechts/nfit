#!/usr/bin/env perl
# ==============================================================================
# NAME     : test/event_date_changes.t
# PURPOSE  : Stored occurrences whose dates the event's calendar no longer gives (26 December 2026), extracted from
#            nfit-profile: which are moved (to be measured again), which are removed, and what proves nothing (a date
#            added for the future, another order, an unknown start, an old record without the generator's stamp); the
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
foreach my $name (qw(_event_window_changes _stored_occurrence_start _event_date_changes _event_date_change_text _note_event_date_change _event_dates_withheld
                     _event_dates_withheld_rows _event_dates_request _event_dates_action_text _explicit_event_windows determine_event_period
                     _get_recurring_monthly_period add_months days_in_month _safe_dig _snapshot_observations_usable
                     _capacity_plan_build _capacity_plan_pair _capacity_plan_pools _capacity_plan_step_limit))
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
    my ($cfg, $stored, $as_of) = @_;
    my $c = UUT::_event_window_changes((ref($cfg) ? $cfg : { dates => $cfg }), $stored // \%measured, $as_of // '2026-03-31');
    return join(' ', map { "$_:$c->{$_}{kind}" . ($c->{$_}{configured} ? ':' . join('/', @{ $c->{$_}{configured} }) : '') } sort keys %$c);
};
my $with = sub { my ($from, $to) = @_; return $sale =~ s/\Q$from\E/$to/r; };

is($changes->($sale), '', 'the calendar it was measured on: every occurrence agrees');
is($changes->("$sale, 2026-05-27:2026-05-29"), '', 'a date added for the future: still agrees');
is($changes->(join(', ', reverse split(/, /, $sale))), '', 'the same dates in another order: still agree');
is($changes->("2026-02-04:2026-02-05, $sale"), '', 'another occurrence listed first in a measured month: the one measured is still listed');
is($changes->($with->('2026-03-25:', '2026-03-26:')), '2026-03:moved:2026-03-26/2026-03-27', 'a later start: moved');
is($changes->($with->('2026-03-25:2026-03-27', '2026-03-25:2026-03-28')), '2026-03:moved:2026-03-25/2026-03-28', 'a later end: moved');
is($changes->($with->('2026-03-25:2026-03-27', '2026-03-11:2026-03-12')), '2026-03:moved:2026-03-11/2026-03-12', 'other days of the month: moved');
is($changes->($with->('2026-01-28:2026-01-30', '2026-01-30:2026-02-02')), '2026-01:moved:2026-01-30/2026-02-02',
   'across the month end: moved, to be measured in the month it now ends in');
is($changes->($with->('2026-01-28:2026-01-30', '2026-01-30:2026-02-02'), { '2026-01' => $measured{'2026-01'}, '2026-02' => [ '2026-01-30', '2026-02-02' ] }),
   '2026-01:removed', 'and once that is measured, the old record is only taken off the calendar');
is($changes->($with->('2026-02-25:2026-02-27, ', '')), '2026-02:removed', 'taken off the calendar: removed');
is($changes->($with->('2026-03-25:2026-03-27', '2026-03-26:2026-04-01')), '2026-03:removed', 'its replacement not complete by the as-of day: nothing could be measured yet');
is($changes->('2026-01-14', { '2026-01' => [ '2026-01-14', '2026-01-14' ] }), '', 'a single date agrees with itself');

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
is(UUT::_event_dates_action_text($rows->{vios1}), 'Event window: Withheld: the event\'s dates changed after they were measured. sale in 2026-03 was measured over '
   . '2026-03-25 to 2026-03-27; its dates are now 2026-03-26 to 2026-03-27. Measure 2026-03 again before changing the allocation.', 'what the row says');
like(UUT::_event_dates_action_text($rows->{vios2}), qr/^Event window: Withheld, as its VIOS group is sized with vios1: /, 'and the partner\'s');
is(UUT::_event_dates_request({}), 'Make the selected forecast again with nfit-forecast', 'a selection that may rest on an occurrence taken off the calendar');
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
