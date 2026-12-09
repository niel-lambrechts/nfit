#!/usr/bin/perl
# Regression cover for the growth trend's operating days in nfit (v10 step 5): the part of a shift after midnight
# belongs to the day the shift started; the day runs of the packed values; the daily series kept by coverage.
# Extracts the live subroutines.
use strict;
use warnings;
use Test::More;

my $SRC = $ENV{NFIT_ENGINE} // '../nfit';
open my $fh, '<', $SRC or die "cannot open $SRC: $!";
my $src = do { local $/; <$fh> };
close $fh;
my $code = "package UUT;\nuse JSON::PP qw(decode_json);\nour (%CALENDAR, %CALENDAR_BY_VM, %CALENDAR_DEFAULT, \$CALENDARS_SPEC);\n";
for my $name (qw(_calendars_initialise _calendar_define _calendar_operating_day _growth_day_mark _growth_daily_values))
{
    $src =~ /^(sub \Q$name\E\s*\{.*?^\})/ms or die "could not extract $name from $SRC\n";
    $code .= "$1\n\n";
}
eval "$code\n1;" or die "harness eval failed: $@\n";

UUT::_calendars_initialise(undef);
my $C = do { no warnings 'once'; \%UUT::CALENDAR };
my $slot = sub { my ($weekday, $hh, $mm) = @_; return $weekday * 1440 + $hh * 60 + $mm; };

# Batch on every day is one shift with the same minutes as the two ranges it was.
my $bits = "\0" x (7 * 1440 / 8);
for my $w (0 .. 6) { vec($bits, $w * 1440 + $_, 1) = 1 for (0 .. 359, 1080 .. 1439); }
is($C->{batch}{bits}, $bits, 'batch admits 18:00 to before 06:00 every day, as before');
is($C->{batch}{minutes}, 720, 'twelve hours a day');
is(vec($C->{batch}{prev}, $slot->(6, 2, 0), 1), 1, 'Saturday 02:00 belongs to Friday night');
is(vec($C->{batch}{prev}, $slot->(6, 6, 0), 1), 0, '06:00 is not in the shift');
is(vec($C->{'batch+no-weekends'}{prev}, $slot->(2, 2, 0), 1), 0, 'weekday batch: each reading on its own day');
is($C->{'online+no-weekends'}{prev}, "\0" x (7 * 1440 / 8), 'online hours have no shift');

# Operating day: day number less one in the after-midnight part of a shift.
is(UUT::_calendar_operating_day('batch', 20000, $slot->(2, 3, 15)), 19999, 'batch Tuesday 03:15: Monday night');
is(UUT::_calendar_operating_day('batch', 20000, $slot->(2, 19, 0)), 20000, 'batch Tuesday 19:00: Tuesday night');
is(UUT::_calendar_operating_day('none', 20000, $slot->(2, 3, 15)), 20000, 'all hours: the local day');
UUT::_calendar_define('cal-night', [ [ 1320, 360 ] ], [ 1 .. 5 ]);
is(UUT::_calendar_operating_day('cal-night', 20001, $slot->(6, 3, 0)), 20000, 'a configured shift: Saturday 03:00 is Friday\'s');
is(vec($C->{'cal-night'}{bits}, $slot->(1, 3, 0), 1), 0, 'and Monday 03:00 is not admitted (no Sunday shift)');

# Runs of operating days in packing order.
my @runs;
UUT::_growth_day_mark(\@runs, $_) for (5, 5, 5, 6, 6, 5);
is_deeply(\@runs, [ [ 5, 3 ], [ 6, 2 ], [ 5, 1 ] ], 'runs of equal days');

# The daily series. Day 19 is a Tuesday ((19 + 4) % 7 = 2); online on weekdays expects 540 readings a day at one
# minute, 405 to keep a day.
my @bins = ([ [ (1) x 300, (2) x 100 ], [ [ 19, 300 ], [ 20, 100 ] ] ],
            [ [ (3) x 200, (4) x 540, (5) x 540, (6) x 450 ], [ [ 19, 200 ], [ 22, 540 ], [ 23, 540 ], [ 26, 460 ] ] ]);
my ($daily, $kept, $dropped) = UUT::_growth_daily_values(\@bins, 'online+no-weekends', 60);
is_deeply([ map { $_->[0] } @$daily ], [ 0, 3, 7 ], 'offsets in calendar days from the first day kept');
is_deeply($daily->[0][1], [ (1) x 300, (3) x 200 ], 'a day is gathered across bins');
is(scalar @{ $daily->[2][1] }, 450, 'a run longer than the trimmed samples is cut at their end');
is($kept, 3, 'three days kept');
is($dropped, 2, 'a day under 75% (Wednesday, 100) and a weekend day (Saturday, 540) left out');
($daily, $kept, $dropped) = UUT::_growth_daily_values([ [ [ (1) x 30 ], [ [ 19, 30 ] ] ] ], 'online+no-weekends', 900);
is($kept, 1, 'at fifteen minutes 36 readings expected, 27 to keep a day');
($daily, $kept) = UUT::_growth_daily_values([ [ [ (1) x 10 ], undef ] ], 'none', 60);
is($kept, 0, 'values without day tags give no series');
done_testing();
