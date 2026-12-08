#!/usr/bin/perl
# Regression cover for the calendars of the profile hours in nfit (v10 step 1b): the built-in calendars reproduce the
# -online, -batch and -no-weekends filters minute by minute; a configured calendar's ranges are half-open, a range that
# crosses midnight is a shift belonging to the day it started; an LPAR's own online or batch calendar replaces the
# standard one for that LPAR only; the expected time follows the calendar (a shift that began before the period counts
# its part within it); an invalid calendars file is refused. Extracts the live subroutines from nfit.
use strict;
use warnings;
use File::Temp qw(tempdir);

my $SRC = $ENV{NFIT_ENGINE} // '../nfit';
open my $fh, '<', $SRC or die "cannot open $SRC: $!";
my $src = do { local $/; <$fh> };
close $fh;

my $code = '';
for my $name (qw(_calendars_initialise _calendar_define _calendar_key _calendar_admits _calendar_day_intervals
                 _calendars_check _local_epoch _utc_from_local _paired_expected_by_day))
{
    $src =~ /^(sub \Q$name\E\s*\{.*?^\})/ms or die "could not extract $name from $SRC\n";
    $code .= "$1\n\n";
}
my $harness = "package UUT;\nuse strict;\nuse warnings;\nuse JSON::PP qw(decode_json);\n"
    . "our \$local_timezone;\nour %LOCAL_OFFSET_BY_HOUR;\nour \$PAIRED_SECONDS_PER_DAY = 86400;\n"
    . "our (\$CALENDARS_SPEC, %CALENDAR, %CALENDAR_BY_VM, %CALENDAR_DEFAULT);\n" . $code . "\n1;\n";
eval $harness or die "harness eval failed: $@";

my ($tests, $fails) = (0, 0);
sub ok
{
    my ($cond, $name) = @_;
    $tests++;
    if ($cond) { print "ok $tests - $name\n"; }
    else       { $fails++; print "not ok $tests - $name\n"; }
}
sub is_num
{
    my ($got, $want, $name) = @_;
    ok(defined $got && $got == $want, $name . ((defined $got && $got == $want) ? '' : " (got " . ($got // 'undef') . ", want $want)"));
}
my $dir = tempdir(CLEANUP => 1);
my $files = 0;
sub calendars_file
{
    my ($json) = @_;
    my $f = "$dir/calendars." . (++$files) . ".json";
    open my $o, '>', $f or die $!;
    print {$o} $json;
    close $o;
    return $f;
}
sub admits { my ($key, $weekday, $hhmm) = @_; my ($h, $m) = split /:/, $hhmm; return UUT::_calendar_admits($key, $weekday * 1440 + $h * 60 + $m); }

# --- The built-in calendars are the flags, minute by minute ---------------------------------------------------------
UUT::_calendars_initialise(undef);
my $mismatch = 0;
foreach my $weekday (0 .. 6)
{
    foreach my $minute (0 .. 1439)
    {
        my $weekend = ($weekday == 0 || $weekday == 6) ? 1 : 0;
        my $hhmm = sprintf('%02d:%02d', int($minute / 60), $minute % 60);
        my %old = (none => 1, online => ($hhmm ge '08:00' && $hhmm lt '17:00') ? 1 : 0, batch => ($hhmm ge '18:00' || $hhmm lt '06:00') ? 1 : 0);
        foreach my $filter (keys %old)
        {
            $mismatch++ if (UUT::_calendar_admits($filter, $weekday * 1440 + $minute) != $old{$filter});
            $mismatch++ if (UUT::_calendar_admits("$filter+no-weekends", $weekday * 1440 + $minute) != ($weekend ? 0 : $old{$filter}));
        }
    }
}
is_num($mismatch, 0, 'built-in calendars admit exactly the minutes of the old filters, every weekday');
ok(admits('batch+no-weekends', 1, '02:00') && !admits('batch+no-weekends', 6, '02:00'), 'batch without weekends judges each reading on its own day, as before');
is_num($UUT::CALENDAR{online}{minutes}, 540, 'online: 540 minutes an operating day');
is_num($UUT::CALENDAR{'batch+no-weekends'}{minutes}, 720, 'batch: 720 minutes an operating day');
is_num($UUT::CALENDAR{none}{minutes}, 1440, 'all hours: 1440 minutes');

# --- Configured calendars: several ranges, a shift, rebinding ---------------------------------------------------------
my $file = calendars_file('{"definitions":{"cal-split":{"ranges":[[420,720],[780,1080]],"days":[1,2,3,4,5,6]},'
    . '"cal-night":{"ranges":[[1320,360]],"days":[1]},"cal-7day":{"ranges":[[420,1140]],"days":[0,1,2,3,4,5,6]}},'
    . '"by_vm":{"vmA":{"online":"cal-7day","batch":"cal-night"}}}');
UUT::_calendars_initialise($file);
ok(admits('cal-split', 6, '07:00') && admits('cal-split', 6, '11:59') && !admits('cal-split', 6, '12:00') && admits('cal-split', 6, '13:00')
   && !admits('cal-split', 6, '18:00'), 'two ranges, half-open, Saturday included');
ok(!admits('cal-split', 0, '09:00'), 'a day outside the calendar admits nothing');
ok(admits('cal-night', 1, '22:00') && admits('cal-night', 2, '05:59') && !admits('cal-night', 2, '06:00'), 'a shift runs past midnight into the next day');
ok(!admits('cal-night', 1, '05:00') && !admits('cal-night', 2, '22:00') && !admits('cal-night', 0, '23:00'), 'a shift belongs to the day it started: none on other days');
is_num($UUT::CALENDAR{'cal-night'}{minutes}, 480, 'a shift of 22:00-06:00 is 480 minutes');
is_num($UUT::CALENDAR{'cal-split'}{minutes}, 600, 'two ranges add up');
my @iv = UUT::_calendar_day_intervals('cal-night', 1);
ok(@iv == 1 && $iv[0][0] == 22 * 3600 && $iv[0][1] == 30 * 3600, 'the interval of a shift runs past 86400 seconds');
ok(!UUT::_calendar_day_intervals('cal-night', 2), 'no interval starts on a day outside the calendar');

my $online = { time_filter => 'online', no_weekends => 1 };
my $batch  = { time_filter => 'batch',  no_weekends => 0 };
is(UUT::_calendar_key($online, 'vmA'), 'cal-7day', "an LPAR's own online calendar replaces the standard one");
is(UUT::_calendar_key($batch, 'vmA'), 'cal-night', "and its own batch calendar");
is(UUT::_calendar_key($online, 'vmB'), 'online+no-weekends', 'another LPAR keeps the standard calendar');
is(UUT::_calendar_key({ time_filter => 'none', no_weekends => 0 }, 'vmA'), 'none', 'all hours are not rebound');
is(UUT::_calendar_key({ time_filter => 'cal-split', no_weekends => 0 }, 'vmA'), 'cal-split', "a profile's own configured calendar is not rebound");
sub is { my ($got, $want, $name) = @_; ok(defined $got && $got eq $want, $name . ((defined $got && $got eq $want) ? '' : " (got " . ($got // 'undef') . ")")); }

# --- A managed-system default rebinds every LPAR without its own -----------------------------------------------------
UUT::_calendars_initialise(calendars_file('{"definitions":{"cal-7day":{"ranges":[[420,1140]],"days":[0,1,2,3,4,5,6]}},'
    . '"default":{"online":"cal-7day"},"by_vm":{"vmC":{"online":"online+no-weekends"}}}'));
is(UUT::_calendar_key($online, 'vmB'), 'cal-7day', 'the managed-system default rebinds an LPAR without its own');
is(UUT::_calendar_key($online, 'vmC'), 'online+no-weekends', "an LPAR's own setting overrides the default, even back to the standard hours");
is(UUT::_calendar_key($batch, 'vmB'), 'batch', 'a default for online hours leaves batch hours alone');
UUT::_calendars_initialise($file);

# --- Expected time follows the calendar -------------------------------------------------------------------------------
my $mon = 1764547200;                 # Monday 2025-12-01 00:00 UTC
my $d = int($mon / 86400);
my $week = UUT::_paired_expected_by_day($mon, $mon + 7 * 86400, $batch, 'vmA');
is_num($week->{$d}, 2 * 3600, "a shift's first two hours count on the Monday");
is_num($week->{$d + 1}, 6 * 3600, 'its last six on the Tuesday');
ok(!grep({ $_ != $d && $_ != $d + 1 } keys %$week), 'and nothing on other days');
my $tue = UUT::_paired_expected_by_day($mon + 86400, $mon + 2 * 86400, $batch, 'vmA');
is_num($tue->{$d + 1}, 6 * 3600, 'a shift that began before the period counts its part within it');
my $std = UUT::_paired_expected_by_day($mon, $mon + 7 * 86400, $batch, 'vmB');
is_num($std->{$d + 5}, 12 * 3600, 'the standard batch calendar is unchanged for another LPAR (12 hours a day)');

# --- Invalid files are refused ------------------------------------------------------------------------------------------
foreach my $case ([ '{"definitions":{"night":{"ranges":[[0,60]],"days":[1]}}}', 'a name without cal-' ],
                  [ '{"definitions":{"cal-x":{"ranges":[[60,60]],"days":[1]}}}', 'an empty range' ],
                  [ '{"definitions":{"cal-x":{"ranges":[[0,60]],"days":[7]}}}', 'a weekday outside 0..6' ],
                  [ '{"by_vm":{"vmA":{"online":"cal-missing"}}}', 'a rebinding to an undefined calendar' ],
                  [ '{"definitions":{"cal-x":{"ranges":[[0,60]],"days":[1]}},"by_vm":{"vmA":{"none":"cal-x"}}}', 'a rebinding of all hours' ])
{
    ok(!eval { UUT::_calendars_initialise(calendars_file($case->[0])); 1 } && $@ =~ /^Error:/, "refused: $case->[1]");
}
UUT::_calendars_initialise(undef);
ok(!eval { UUT::_calendars_check({ k => { time_filter => 'cal-x' } }); 1 } && $@ =~ /not defined/, 'a transform with an undefined calendar is refused');
ok(eval { UUT::_calendars_check({ k => { time_filter => 'online', no_weekends => 1 } }); 1 }, 'a standard transform passes');
ok(eval { UUT::_calendars_check({ k => { time_filter => 'none' }, _exclusion_fingerprint => 'abc', _exclusions => [] }); 1 },
   'entries that are not transforms are passed over');

print "1..$tests\n";
exit($fails ? 1 : 0);
