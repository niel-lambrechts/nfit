#!/usr/bin/perl
# Regression cover for the calendars of the profile hours in nfit-profile (v10 step 1b): the parsing of hours and
# days, the standard key of a calendar that admits exactly the standard minutes, the flags a profile's calendar becomes,
# the profile fingerprint (a configured calendar's hours are part of it; standard profiles keep theirs), the LPAR's own
# calendar (its section, then the managed system's, then [GLOBAL]) and the planner text. Extracts the live subroutines.
use strict;
use warnings;
use Test::More;

my $SRC = $ENV{NFIT_PROFILE} // '../nfit-profile';
open my $fh, '<', $SRC or die "cannot open $SRC: $!";
my $src = do { local $/; <$fh> };
close $fh;
my $code = "package UUT;\nuse File::Basename qw(basename);\n"
         . "our (\$vms_config, \$CURRENT_MGSYS, \$PROFILE_HOURS_CLOCK_NAME, %PROFILE_CALENDAR, %PROFILE_CALENDAR_NAMED, %PROFILES_CFG_CALENDARS,"
         . " %PROFILE_CALENDAR_BINDING_OF);\n"
         . "our \@STANDARD_CALENDAR_KEYS = ('none', 'none+no-weekends', 'online', 'online+no-weekends', 'batch', 'batch+no-weekends');\n"
         . "our \@CALENDAR_DAY_NAMES = qw(sun mon tue wed thu fri sat);\n";
for my $name (qw(_calendars_standard _calendar_build _calendar_parse _calendar_days_text _profile_calendar _calendar_flags
                 _calendars_resolve _profile_calendar_binding _calendar_of_vm _calendar_population_of_flags _profile_options _episode_class
                 _episode_population _exposure_population_label _profile_definitions_fingerprint _fingerprint_site_terms))
{
    $src =~ /^(sub \Q$name\E\s*\{.*?^\})/ms or die "could not extract $name from $SRC\n";
    $code .= "$1\n\n";
}
eval "$code\n1;" or die "harness eval failed: $@\n";

# --- Parsing ----------------------------------------------------------------------------------------------------------
my ($r, $d, $e) = UUT::_calendar_parse('13:00-18:00, 07:00-12:00', 'mon-wed, sat');
is_deeply([ $r, $d, $e ], [ [ [ 420, 720 ], [ 780, 1080 ] ], [ 1, 2, 3, 6 ], undef ], 'ranges sorted, days by number');
($r, $d) = UUT::_calendar_parse('22:00-06:00', 'fri-mon');
is_deeply([ $r, $d ], [ [ [ 1320, 360 ] ], [ 0, 1, 5, 6 ] ], 'a shift, and a range of days across the weekend');
is_deeply([ (UUT::_calendar_parse('00:00-24:00', 'sun'))[0] ], [ [ [ 0, 1440 ] ] ], '24:00 ends a day');
like((UUT::_calendar_parse('08:00-08:00', 'mon'))[2], qr/is empty/, 'an empty range is refused');
like((UUT::_calendar_parse('8:00-17:00', 'mon'))[2], qr/not a range of hours/, 'hours are HH:MM');
like((UUT::_calendar_parse('22:00-06:00, 05:00-07:00', 'mon'))[2], qr/overlaps/, 'a range overlapping a shift is refused');
like((UUT::_calendar_parse('08:00-17:00', 'monday'))[2], qr/not a day/, 'days are three-letter names');
like((UUT::_calendar_parse('08:00-17:00', ''))[2], qr/days are missing/, 'days are required');
is(UUT::_calendar_days_text([ 0 .. 6 ]), 'every day', 'every day');
is(UUT::_calendar_days_text([ 1, 2, 3, 6 ]), 'mon-wed, sat', 'runs of three or more as a range');
is(UUT::_calendar_days_text([ 0, 1, 2 ]), 'mon, tue, sun', 'Monday first; a run of two is listed');

# --- Resolution ---------------------------------------------------------------------------------------------------------
%UUT::PROFILES_CFG_CALENDARS = (office => { line => 3, hours => '08:00-17:00', days => 'mon-fri' },
                                late   => { line => 7, hours => '18:00-24:00, 00:00-06:00', days => 'mon-sun' },
                                day7   => { line => 9, hours => '07:00-19:00', days => 'mon-sun' });
$UUT::vms_config = { calendars => { night => { line => 4, hours => '22:00-06:00', days => 'mon-fri' } },
                     global => { online_calendar => 'day7' }, mgsys => { FRAME_B => { online_calendar => 'office' } },
                     vms => { vm1 => { batch_calendar => 'night' }, vm2 => { online_calendar => 'office' } } };
my @profiles = ({ name => 'O1', flags => '-p 99 -w 5 -online -no-weekends' },
                { name => 'X1', flags => '-p 99 -w 5', calendar => 'office' },
                { name => 'X2', flags => '-p 99 -w 5', calendar => 'day7' },
                { name => 'X3', flags => '-p 99 -w 5', calendar => 'late' });
my $before = UUT::_profile_definitions_fingerprint([ $profiles[0] ]);
is_deeply([ UUT::_calendars_resolve(\@profiles, $UUT::vms_config) ], [], 'a valid configuration resolves without error');
is_deeply({ %UUT::PROFILE_CALENDAR_NAMED }, { office => 'online+no-weekends', late => 'batch', day7 => 'cal-day7', night => 'cal-night' },
          'a calendar of exactly the standard minutes takes the standard key; any other is cal-<name>');
is($profiles[1]{flags}, '-p 99 -w 5 -online -no-weekends', 'the standard online weekday hours become the standard flags');
is($profiles[2]{flags}, '-p 99 -w 5 --calendar cal-day7', 'a configured calendar becomes --calendar');
is($profiles[3]{flags}, '-p 99 -w 5 -batch', 'the batch hours as two ranges are the standard batch flag');
is(UUT::_episode_class($profiles[2]{flags}), 'cal-day7|0', 'the class of a configured calendar');
is(UUT::_calendar_population_of_flags($profiles[1]{flags}), 'online+no-weekends', 'and of the standard hours');
is(UUT::_profile_definitions_fingerprint([ $profiles[0] ]), $before, 'a standard profile keeps its fingerprint');
my $fp = UUT::_profile_definitions_fingerprint([ $profiles[2] ]);
$UUT::PROFILE_CALENDAR{'cal-day7'}{text} = 'edited';
$profiles[2]{calendar_text} = 'edited';
isnt(UUT::_profile_definitions_fingerprint([ $profiles[2] ]), $fp, "an edit of a configured calendar's hours changes the fingerprint");

# --- An LPAR's own calendar ----------------------------------------------------------------------------------------------
$UUT::CURRENT_MGSYS = 'FRAME_A';
is(UUT::_calendar_of_vm('online+no-weekends', 'vm1'), 'cal-day7', '[GLOBAL] rebinds the online hours of an LPAR without its own');
is(UUT::_calendar_of_vm('batch', 'vm1'), 'cal-night', "an LPAR's own batch calendar");
is(UUT::_calendar_of_vm('none', 'vm1'), 'none', 'all hours are never rebound');
$UUT::CURRENT_MGSYS = 'FRAME_B';
is(UUT::_calendar_of_vm('online+no-weekends', 'vm3'), 'online+no-weekends', 'the managed system comes before [GLOBAL]');
is(UUT::_calendar_of_vm('online', 'vm2'), 'online+no-weekends', "the LPAR's own setting comes first");
is(UUT::_calendar_of_vm('cal-day7', 'vm2'), 'cal-day7', "a profile's own configured calendar is not rebound");

# --- Planner text ----------------------------------------------------------------------------------------------------------
$UUT::PROFILE_HOURS_CLOCK_NAME = 'Africa/Johannesburg';
is(UUT::_exposure_population_label('online+no-weekends'), 'online hours (08:00-17:00 Africa/Johannesburg), weekdays only', 'the standard hours on the site clock');
is(UUT::_exposure_population_label('cal-night'), 'calendar night (22:00-06:00, mon-fri, Africa/Johannesburg)', 'a configured calendar');
is(UUT::_exposure_population_label('batch', 'vm1'), 'calendar night (22:00-06:00, mon-fri, Africa/Johannesburg)', "with an LPAR, its own calendar");
$UUT::PROFILE_HOURS_CLOCK_NAME = undef;
is(UUT::_exposure_population_label('batch'), 'batch hours (18:00-06:00 UTC)', 'without a clock: UTC, as before');

# --- Errors ----------------------------------------------------------------------------------------------------------------
%UUT::PROFILE_CALENDAR = ();
%UUT::PROFILE_CALENDAR_NAMED = ();
%UUT::PROFILES_CFG_CALENDARS = (night => { line => 2, hours => '22:00-06:00', days => 'mon-fri' }, bad => { line => 5, hours => '25:00-26:00', days => 'mon' });
my @errors = UUT::_calendars_resolve([ { name => 'O9', flags => '-p 99 -online', calendar => 'night' }, { name => 'O8', flags => '-p 99', calendar => 'nowhere' },
                                       { name => 'O7', flags => '-p 99', calendar => 'bad' } ],
                                     { calendars => { night => { line => 3, hours => '22:00-06:00', days => 'mon-fri' } }, vms => { vm9 => { online_calendar => 'gone' } } });
ok((grep { /calendar 'night' is defined in both/ } @errors), 'a name defined in both files is an error');
ok((grep { /\[O9\] has calendar = night and hour flags/ } @errors), 'a calendar and hour flags together are an error');
ok((grep { /\[O8\]: calendar 'nowhere' is not defined/ } @errors), 'an unknown calendar is an error');
ok((grep { /nfit\.profiles\.cfg line 5, calendar bad: '25:00-26:00' is not a range of hours/ } @errors), 'an invalid calendar names its file and line');
ok(!(grep { /\[O7\]/ } @errors), 'a profile naming an invalid calendar adds no second error');
ok((grep { /\[vm9\]: online_calendar = gone: the calendar is not defined/ } @errors), 'an unknown rebinding is an error');

done_testing();
