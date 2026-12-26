#!/usr/bin/env perl
# ==============================================================================
# NAME     : test/event_dates.t
# PURPOSE  : An event's explicit 'dates' (26 December 2026), extracted from nfit-profile. A single date and a range
#            across a month end are read the same way when an occurrence is discovered, measured, forecast and left out
#            of a baseline: before, only a range inside one month was measured, and a single date was not forecast or
#            left out of baselines either.
# USAGE    : perl test/event_dates.t   (or through dev/run-tests)
# ==============================================================================
use strict;
use warnings;
use Test::More;
use Time::Piece;

my $SRC = $ENV{NFIT_PROFILE} // '../nfit-profile';
open my $fh, '<', $SRC or die "cannot read $SRC: $!\n";
my $src = do { local $/; <$fh> };
close $fh;
my $code = "package UUT;\nuse Scalar::Util qw(looks_like_number);\nuse Time::Piece; use Time::Seconds;\n";
foreach my $name (qw(_explicit_event_windows determine_event_period find_all_historical_periods _get_recurring_monthly_period add_months
                     days_in_month _event_windows_between _parse_day_of_week _enumerate_event_occurrences _enumerate_monthly_occurrences
                     _enumerate_explicit_date_occurrences _parse_anchor_date_string))
{
    $src =~ /^(sub \Q$name\E\s*\{.*?^\})/ms or die "could not extract $name\n";
    $code .= "$1\n";
}
eval "$code\n1;" or die "harness eval failed: $@\n";

my $day  = sub { return Time::Piece->strptime($_[0], '%Y-%m-%d') };
my $text = sub { return join(' ', map { $_->[0]->ymd . ':' . $_->[1]->ymd } grep { defined $_->[0] } @_) };
my $period = sub { my ($cfg, $on, $context) = @_; return $text->([ UUT::determine_event_period($cfg, $day->($on), $context) ]) };

# --- Reading the entries ---
my $windows = sub { return $text->(UUT::_explicit_event_windows({ @_ })) };
is($windows->(dates => '2026-01-29'), '2026-01-29:2026-01-29', 'a single date: one day');
is($windows->(dates => '2026-01-29:2026-01-29'), $windows->(dates => '2026-01-29'), 'the same as a pair of equal dates');
is($windows->(dates => '2026-01-29', duration_days => 3), '2026-01-29:2026-01-31', 'a single date lasts duration_days where it is set');
is($windows->(dates => '2026-01-29:2026-01-30', duration_days => 5), '2026-01-29:2026-01-30', 'a range states its own end');
is($windows->(dates => ' 2026-01-29 , 2026-01-30 : 2026-02-02,2026-02-05 '), '2026-01-29:2026-01-29 2026-01-30:2026-02-02 2026-02-05:2026-02-05',
   'mixed entries and spaces, in the order given');
is($windows->(dates => 'soon, 2026-02-30x, 2026-02-03:2026-02-01, 2026-02-05'), '2026-02-05:2026-02-05', 'what is no date or range is left out');
is($windows->(), '', 'no dates: none');

# --- The occurrence of a history month ---
my $sale = { dates => '2026-01-14, 2026-01-30:2026-02-02, 2026-03-10:2026-03-12' };
is($period->($sale, '2026-01-01'), '2026-01-14:2026-01-14', 'a single date is measured in its month');
is($period->($sale, '2026-02-01'), '2026-01-30:2026-02-02', 'a range across a month end is measured in the month it ends in');
is($period->({ dates => '2026-01-30:2026-02-02' }, '2026-01-01'), '', 'and not in the month it begins in');
is($period->($sale, '2026-03-01'), '2026-03-10:2026-03-12', 'a range inside a month as before');
is($period->($sale, '2026-04-01'), '', 'a month without one: none');
is($period->({ dates => '2026-01-07, 2026-01-14' }, '2026-01-01'), '2026-01-07:2026-01-07', 'several in a month: the first listed, as before');

# --- The next occurrence ---
is($period->($sale, '2026-01-10', 'forecast'), '2026-01-14:2026-01-14', 'a single date is forecast');
is($period->($sale, '2026-01-15', 'forecast'), '2026-01-30:2026-02-02', 'then the range that follows it');

# --- Discovery and the days left out of baselines agree with it ---
my ($from, $to) = ($day->('2026-01-01'), $day->('2026-03-31'));
foreach my $cfg ($sale, { %$sale, duration_days => 2 }, { dates => '2026-01-31', duration_days => 3 })
{
    my $expected = $text->(UUT::_explicit_event_windows($cfg));
    is($text->(map { [ @{$_}{qw(start end)} ] } @{ UUT::_enumerate_event_occurrences($cfg, $from, $to) }), $expected, "discovered: $expected");
    is($text->(map { [ @{$_}{qw(start end)} ] } UUT::_event_windows_between($cfg, $from, $to)), $expected, 'found as a concurrent event');
    is($text->(UUT::find_all_historical_periods({ ev => $cfg }, $from, $to)), $expected, 'left out of baselines');
}

done_testing();
