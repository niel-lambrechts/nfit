#!/usr/bin/perl
# Regression cover for the local clock of the profile hours in nfit (v10 QA-1):
# the offset cache (including a change of offset inside a UTC hour), the inverse
# mapping, and the expected time of the paired transforms on local hours.
# Extracts the live subroutines from nfit, so the assertions run against
# production source.
use strict;
use warnings;
use POSIX ();

my $SRC = $ENV{NFIT_ENGINE} // '../nfit';
open my $fh, '<', $SRC or die "cannot open $SRC: $!";
my $src = do { local $/; <$fh> };
close $fh;

my $code = '';
for my $name (qw(_timezone_known _utc_offset_at _offset_entry _local_epoch _utc_from_local
                 _calendars_initialise _calendar_define _calendar_key _calendar_day_intervals _paired_expected_by_day))
{
    $src =~ /^(sub \Q$name\E\s*\{.*?^\})/ms or die "could not extract $name from $SRC\n";
    $code .= "$1\n\n";
}
my $harness = "package UUT;\nuse strict;\nuse warnings;\nuse Time::Piece;\nuse Time::Local qw(timegm);\n"
    . "our \$local_timezone;\nour %LOCAL_OFFSET_BY_HOUR;\nour \$PAIRED_SECONDS_PER_DAY = 86400;\n"
    . "our (\$CALENDARS_SPEC, %CALENDAR, %CALENDAR_BY_VM, %CALENDAR_DEFAULT);\nuse JSON::PP qw(decode_json);\n"
    . $code . "\n_calendars_initialise(undef);\n1;\n";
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
    ok(defined $got && $got == $want, $name . (defined $got && $got == $want ? '' : " (got " . ($got // 'undef') . ", want $want)"));
}
sub utc { return Time::Local::timegm($_[5] // 0, $_[4] // 0, $_[3] // 0, $_[2], $_[1] - 1, $_[0]); }
sub zone
{
    my ($name) = @_;
    $UUT::local_timezone = $name;
    %UUT::LOCAL_OFFSET_BY_HOUR = ();
    $ENV{TZ} = $name;
    POSIX::tzset();
}

# --- Names ---
ok(UUT::_timezone_known('UTC'), 'UTC is known');
ok(UUT::_timezone_known('Africa/Johannesburg'), 'an IANA name in the system database is known');
ok(!UUT::_timezone_known('Mars/Olympus'), 'an unknown name is refused');
ok(!UUT::_timezone_known('../etc/passwd'), 'a path is refused');

# --- Without a local clock nothing changes ---
$UUT::local_timezone = undef;
is_num(UUT::_local_epoch(utc(2026, 11, 2, 10, 0)), utc(2026, 11, 2, 10, 0), 'no time zone: the instant is unchanged');

# --- A fixed offset ---
zone('Africa/Johannesburg');
is_num(UUT::_local_epoch(utc(2026, 11, 2, 6, 0)) - utc(2026, 11, 2, 6, 0), 7200, 'Johannesburg: two hours ahead of UTC');
is_num(UUT::_utc_from_local(utc(2026, 11, 2, 8, 0)), utc(2026, 11, 2, 6, 0), 'Johannesburg: 08:00 local is 06:00 UTC');

# --- Daylight saving on the hour (Europe/London, 25 October 2026 01:00 UTC) ---
zone('Europe/London');
is_num(UUT::_local_epoch(utc(2026, 10, 25, 0, 59, 59)) - utc(2026, 10, 25, 0, 59, 59), 3600, 'London before the change: one hour ahead');
is_num(UUT::_local_epoch(utc(2026, 10, 25, 1, 0, 0)) - utc(2026, 10, 25, 1, 0, 0), 0, 'London from 01:00 UTC: on UTC');
is_num(UUT::_utc_from_local(utc(2026, 10, 26, 8, 0)), utc(2026, 10, 26, 8, 0), 'London after the change: 08:00 local is 08:00 UTC');
is_num(UUT::_utc_from_local(utc(2026, 10, 23, 8, 0)), utc(2026, 10, 23, 7, 0), 'London before the change: 08:00 local is 07:00 UTC');

# --- A change of offset inside a UTC hour (Australia/Lord_Howe: +10:30 to +11:00 on 4 October 2026, 15:30 UTC) ---
SKIP: {
    if (!UUT::_timezone_known('Australia/Lord_Howe')) { print "ok " . (++$tests) . " # skip Lord_Howe not installed\n" for 1 .. 3; last SKIP; }
    zone('Australia/Lord_Howe');
    is_num(UUT::_local_epoch(utc(2026, 10, 3, 15, 29, 59)) - utc(2026, 10, 3, 15, 29, 59), 37800, 'Lord Howe: +10:30 until 15:30 UTC');
    is_num(UUT::_local_epoch(utc(2026, 10, 3, 15, 30, 0)) - utc(2026, 10, 3, 15, 30, 0), 39600, 'Lord Howe: +11:00 from 15:30 UTC, inside the hour');
    ok(ref($UUT::LOCAL_OFFSET_BY_HOUR{ int(utc(2026, 10, 3, 15, 0) / 3600) }) eq 'ARRAY', 'the hour with the change is cached with its split second');
}

# --- Expected time of the paired transforms on local hours (Johannesburg) ---
zone('Africa/Johannesburg');
my $mon = utc(2026, 11, 2, 0, 0);            # Monday 2 November 2026, 00:00 UTC
my $sun_end = utc(2026, 11, 8, 23, 59, 59);  # Sunday 8 November, last second (UTC)
my $online = UUT::_paired_expected_by_day($mon, $sun_end, { time_filter => 'online', no_weekends => 1 });
my $d = int($mon / 86400);
is_num($online->{$d}, 9 * 3600, 'online weekday: 9 hours on Monday (06:00-15:00 UTC)');
is_num($online->{$d + 4}, 9 * 3600, 'online weekday: 9 hours on Friday');
ok(!$online->{$d + 5} && !$online->{$d + 6}, 'online weekday: none at the weekend');
my $batch = UUT::_paired_expected_by_day($mon, $sun_end, { time_filter => 'batch', no_weekends => 0 });
is_num($batch->{$d + 2}, 12 * 3600, 'batch: 12 hours on a full UTC day (16:00-04:00 UTC across two local evenings)');
my $all = UUT::_paired_expected_by_day($mon, $sun_end, { time_filter => 'none', no_weekends => 0 });
is_num($all->{$d + 3}, 86400, 'all hours: the whole UTC day');

# --- The same on UTC (no local clock): unchanged behaviour ---
$UUT::local_timezone = undef;
my $online_utc = UUT::_paired_expected_by_day($mon, $sun_end, { time_filter => 'online', no_weekends => 1 });
is_num($online_utc->{$d}, 9 * 3600, 'without a time zone: 9 hours on Monday as before');

print "1..$tests\n";
exit($fails ? 1 : 0);
