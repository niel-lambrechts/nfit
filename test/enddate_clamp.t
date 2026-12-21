#!/usr/bin/env perl
# ==============================================================================
# NAME     : test/enddate_clamp.t
# PURPOSE  : --enddate-clamp last-complete-month-end, by sub-extraction (v10
#            release check of 21 December 2026). The clamp is judged on the
#            calendar date: a capture whose last reading falls late on the
#            last day of a month keeps that month (it was clamped a month
#            further back because the reading was compared with midnight).
#            The reference is the effective end before the clamp: the earlier
#            of --enddate and the cache's last day. Calendar boundaries, year
#            ends, Gregorian leap years and malformed dates are covered.
# USAGE    : perl enddate_clamp.t      (from test/; or via dev/run-tests)
# ==============================================================================
use strict;
use warnings;
use Test::More;

my $SRC = $ENV{NFIT_PROFILE} // '../nfit-profile';
open my $fh, '<', $SRC or die "cannot open $SRC: $!";
my $src = do { local $/; <$fh> };
close $fh;
my $code = '';
for my $name (qw(_enddate_clamp_reference _last_complete_month_end))
{
    $src =~ /^(sub \Q$name\E\s*\{.*?^\})/ms or die "could not extract $name from $SRC\n";
    $code .= "$1\n\n";
}
eval "package UUT;\n$code\n1;\n" or die "harness eval failed: $@\n";

my $clamp = \&UUT::_last_complete_month_end;
my $ref   = \&UUT::_enddate_clamp_reference;

# --- Month and year boundaries -------------------------------------------------------------------------
is($clamp->('2026-01-31'), '2026-01-31', 'the last day of January is kept');
is($clamp->('2026-01-30'), '2025-12-31', 'a day before the month end: the last day of the month before, across the year end');
is($clamp->('2026-02-01'), '2026-01-31', 'the first day of a month: the end of the month before');
is($clamp->('2026-12-31'), '2026-12-31', 'the year end is kept');
is($clamp->('2026-04-30'), '2026-04-30', 'a 30-day month end is kept');
is($clamp->('2026-05-30'), '2026-04-30', 'the 30th of a 31-day month is not its end');
is($clamp->('2026-03-01'), '2026-02-28', 'March 1st of a common year: 28 February');

# --- Leap years (Gregorian) -------------------------------------------------------------------------------
is($clamp->('2028-02-29'), '2028-02-29', 'leap year: 29 February is the month end');
is($clamp->('2028-02-28'), '2028-01-31', 'leap year: 28 February is not');
is($clamp->('2028-03-01'), '2028-02-29', 'leap year: March 1st gives 29 February');
is($clamp->('2027-02-28'), '2027-02-28', 'common year: 28 February is the month end');
is($clamp->('2000-02-29'), '2000-02-29', 'a year divisible by 400 is a leap year');
is($clamp->('2100-02-28'), '2100-02-28', 'a century not divisible by 400 is a common year');
is($clamp->('2100-03-01'), '2100-02-28', 'and its March 1st gives 28 February');

# --- Malformed dates ------------------------------------------------------------------------------------
is($clamp->('2100-02-29'), undef, 'a date that does not exist gives no end');
is($clamp->('2026-13-01'), undef, 'month 13 gives no end');
is($clamp->(undef), undef, 'no date, no end');

# --- Time of day: the reported defect -----------------------------------------------------------------------
is($clamp->($ref->(undef, '2026-01-31 23:59:00')), '2026-01-31', 'a capture ending 2026-01-31 23:59 keeps January (was clamped to 2025-12-31)');
is($clamp->($ref->(undef, '2026-01-31 00:00:00')), '2026-01-31', 'and one ending at midnight on the 31st');
is($clamp->($ref->(undef, '2026-02-01 00:30:00')), '2026-01-31', 'a capture ending early on the 1st: the month before');

# --- Explicit end dates ------------------------------------------------------------------------------------
is($ref->('2026-01-31', '2026-03-15'), '2026-01-31', '--enddate before the cache end is the reference');
is($clamp->($ref->('2026-01-31', '2026-03-15')), '2026-01-31', 'and a month end is kept');
is($clamp->($ref->('2026-02-10', '2026-03-15')), '2026-01-31', '--enddate inside a month: the month before');
is($ref->('2026-03-31', '2026-03-15'), '2026-03-15', '--enddate after the cache end: the cache end is the reference');
is($clamp->($ref->('2026-03-31', '2026-03-15')), '2026-02-28', 'so the analysis does not end inside March (was 2026-03-31, then cut to 2026-03-15)');
is($clamp->($ref->('2026-03-31', '2026-03-31 18:00:00')), '2026-03-31', '--enddate on the cache\'s last day, late reading: March kept');
is($ref->('2026-03-31', undef), '2026-03-31', 'no cache end known: --enddate is the reference');
is($ref->(undef, undef), undef, 'neither known: no reference');

done_testing();
