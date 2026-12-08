#!/usr/bin/env perl
# ==============================================================================
# NAME     : test/occurrence_pool_state.t
# PURPOSE  : The pool state stated for a stored occurrence's minutes at its ceiling (v10 D-049), by sub-extraction
#            of nfit-profile: _annotate_occurrence_pool_state sums the contested record's atCeiling over the window and
#            writes ceiling_evidence.pool_minutes for an assessed occurrence only
#            where every day of its window was evaluated in its profile's hours and kept the counts; nothing
#            otherwise; never twice; never for an unassessed occurrence. _at_ceiling_minutes gives the counts as
#            minutes at each day's sampling interval, for the states asked for, inside the range only. A weekday-only
#            population needs no weekend day; a profile the contested record does not list is placed by its
#            population (the peak helper, profiles not in the CSV). The
#            "At its VPs" reading of the Event-Window Evidence section names the most frequent observed state, "mixed"
#            where two share the largest count, and claims nothing of what more VPs would have given.
# USAGE    : perl occurrence_pool_state.t      (from test/; or via dev/run-tests)
# ==============================================================================
use strict;
use warnings;
use Test::More;
use JSON::PP;

my $SRC = $ENV{NFIT_PROFILE} // '../nfit-profile';
open my $fh, '<', $SRC or die "cannot open $SRC: $!";
my $src = do { local $/; <$fh> };
close $fh;
my $code = "package UUT;\nuse JSON::PP; BEGIN { *JSON:: = \\%JSON::PP:: unless defined &JSON::true; }\n"
         . "use Scalar::Util qw(looks_like_number);\nuse List::Util qw(sum sum0 min max);\nuse Time::Piece; use Time::Seconds;\n"
         . "our (\$PROFILE_HOURS_CLOCK_NAME, \$CURRENT_MGSYS, \$vms_config, \%PROFILE_CALENDAR, \%PROFILE_CALENDAR_NAMED, \%PROFILE_CALENDAR_BINDING_OF);\n";   # standard calendars, no rebinding (v10 step 1b)
foreach my $decl ('%MEMBER_EXPOSURE_RULES', '@AT_CEILING_STATES', '$CONTESTED_BUSY_PROJECTION', '$MEMBER_EXPOSURE_PROJECTION',
                  '$CONTESTED_BUSY_READER')
{
    my $name = quotemeta($decl);
    $src =~ /^(my $name\s*= .*?;)\n/ms or die "could not extract $decl\n";
    (my $line = $1) =~ s/^my /our /;
    $code .= "$line\n";
}
for my $name (qw(_annotate_occurrence_pool_state _population_window_days _at_ceiling_minutes _at_its_vps_reading _at_its_vps_report_lines
                  _exposure_population_label _calendar_of_vm _profile_calendar_binding _profile_calendar _calendars_standard _calendar_build
                  _contested_history_read _contested_month_reason _safe_dig))
{
    $src =~ /^(sub \Q$name\E\s*\{.*?^\})/ms or die "could not extract $name from $SRC\n";
    $code .= "$1\n\n";
}
eval "$code\n1;" or die "harness eval failed: $@\n";
no warnings 'once';
my %rules = %UUT::MEMBER_EXPOSURE_RULES;

# A month of member exposure and its contested record for one LPAR, population 'online' (profile P) and 'none'
# (profile Q); evaluated days given; atCeiling counts on some of them.
sub month
{
    my (%a) = @_;
    my $marker = { projection => $UUT::CONTESTED_BUSY_PROJECTION, schemaVersion => 1, rulesHash => 'r', poolRevision => 'p',
                   statesRevision => 's', dataRevision => 'd', windowStart => 'w0', windowEndExclusive => 'w1',
                   rules => ($a{old} ? { %rules, atCeiling => undef } : { %rules }) };
    delete $marker->{rules}{atCeiling} if $a{old};
    my $support = { projection => $UUT::MEMBER_EXPOSURE_PROJECTION, schemaVersion => 1,
                    map { ($_ => $marker->{$_}) } qw(rulesHash poolRevision statesRevision dataRevision windowStart windowEndExclusive) };
    my $daily = [ map { { date => $_, expectedMinutes => 540, pairedMinutes => 540, classifiedMinutes => 540 } } @{ $a{days} } ];
    my $state = { fromUTC => '2026-09-01T00:00:00Z', stateStartUTC => '2026-09-01T00:00:00Z' };
    return {
        Metadata       => { ContestedBusyEvidence => $marker, MemberExposureEvidence => $support },
        MemberExposure => { vmA => [ { %$state, populations => { online => { daily => $daily }, none => { daily => $daily } } } ] },
        ContestedBusy  => { vmA => [ { %$state, populations => {
            online => { profiles => [ 'P' ], cadenceMinutes => 1, evaluatedDays => scalar(@{ $a{days} }), atCeiling => $a{at} // {} },
            none   => { profiles => [ 'Q' ], cadenceMinutes => 1, evaluatedDays => scalar(@{ $a{days} }) } } } ] },
    };
}
my @week = map { sprintf('2026-09-%02d', $_) } 24 .. 30;
my $at = { '2026-09-29' => { open => 12, alone => 3 }, '2026-09-30' => { contested => 20, unknown => 1 } };
my $occurrence = sub { return { vm => 'vmA', profile => $_[0], occurrence_start => '2026-09-24', occurrence_end => '2026-09-30',
                                ceiling_evidence => { version => 1, status => $_[1] // 'assessed', longest_run_minutes => 14, %{ $_[2] // {} } } }; };

# --- The annotation -----------------------------------------------------------------------------------------------
my $history = { '2026-09' => { %{ month(days => \@week, at => $at) },
                               SeasonalEventSnapshots => { ev => { results => { OccurrencePeaks => [
                                   $occurrence->('P'), $occurrence->('Q'), $occurrence->('P', 'unassessed'),
                                   $occurrence->('P', 'assessed', { pool_minutes => { open => 1, contested => 0, alone => 0, unknown => 0 } }),
                                   $occurrence->('R') ] } } } } };
is(UUT::_annotate_occurrence_pool_state($history), 2, 'two occurrences given pool minutes');
my @peaks = @{ $history->{'2026-09'}{SeasonalEventSnapshots}{ev}{results}{OccurrencePeaks} };
is_deeply($peaks[0]{ceiling_evidence}{pool_minutes}, { open => 12, contested => 20, alone => 3, unknown => 1 },
          'profile P: the online hours, every state named');
is_deeply($peaks[1]{ceiling_evidence}{pool_minutes}, { open => 0, contested => 0, alone => 0, unknown => 0 },
          'profile Q: evaluated in its hours, no minute at the ceiling there');
ok(!exists $peaks[2]{ceiling_evidence}{pool_minutes}, 'an unassessed occurrence: nothing');
is($peaks[3]{ceiling_evidence}{pool_minutes}{open}, 1, 'stated already: left as it was');
ok(!exists $peaks[4]{ceiling_evidence}{pool_minutes}, 'a profile no population lists: nothing');
is(UUT::_annotate_occurrence_pool_state($history), 0, 'a second run writes nothing');

my $missing = { '2026-09' => { %{ month(days => [ @week[0 .. 5] ], at => $at) },
                               SeasonalEventSnapshots => { ev => { results => { OccurrencePeaks => [ $occurrence->('P') ] } } } } };
is(UUT::_annotate_occurrence_pool_state($missing), 0, 'a day of the window not evaluated: nothing written');
my $old = { '2026-09' => { %{ month(days => \@week, at => $at, old => 1) },
                           SeasonalEventSnapshots => { ev => { results => { OccurrencePeaks => [ $occurrence->('P') ] } } } } };
is(UUT::_annotate_occurrence_pool_state($old), 0, 'a month written before the counts: nothing written');

# --- Weekday-only populations and profiles the record does not list -------------------------------------------
is(UUT::_population_window_days('online+no-weekends', '2026-09-24', '2026-10-01'), 5, 'a weekday-only population: Thursday to Wednesday is 5 days');
is(UUT::_population_window_days('none', '2026-09-24', '2026-10-01'), 7, 'all hours: 7 days');
my $weekdays = [ grep { !/-2[67]$/ } @week ];
my $mixed = month(days => \@week, at => $at);
my $cb = $mixed->{ContestedBusy}{vmA}[0]{populations};
$cb->{'online+no-weekends'} = { profiles => [ 'O' ], cadenceMinutes => 1, atCeiling => { '2026-09-28' => { open => 7 } } };
$mixed->{MemberExposure}{vmA}[0]{populations}{'online+no-weekends'} = {
    daily => [ map { { date => $_, expectedMinutes => 540, pairedMinutes => 540, classifiedMinutes => 540 } } @$weekdays ] };
$mixed->{SeasonalEventSnapshots} = { ev => { results => { OccurrencePeaks => [
    $occurrence->('O'), $occurrence->('Peak'), $occurrence->('Half'), $occurrence->('Elsewhere') ] } } };
my $map = { O => 'online+no-weekends', Peak => 'none', Half => 'online', Elsewhere => 'batch' };
is(UUT::_annotate_occurrence_pool_state({ '2026-09' => $mixed }, $map), 3, 'three occurrences given pool minutes');
my @mixed = @{ $mixed->{SeasonalEventSnapshots}{ev}{results}{OccurrencePeaks} };
is_deeply($mixed[0]{ceiling_evidence}{pool_minutes}, { open => 7, contested => 0, alone => 0, unknown => 0 },
          'a weekday-only profile: its five weekdays evaluated suffice');
is_deeply($mixed[1]{ceiling_evidence}{pool_minutes}, { open => 0, contested => 0, alone => 0, unknown => 0 },
          'the peak helper, which no population lists: placed by its population');
is($mixed[2]{ceiling_evidence}{pool_minutes}{contested}, 20, 'a profile not in the CSV: placed by its population');
ok(!exists $mixed[3]{ceiling_evidence}{pool_minutes}, 'a population the record does not hold: nothing');
my $gap = month(days => \@week, at => $at);
$gap->{ContestedBusy}{vmA}[0]{populations}{'online+no-weekends'} = { profiles => [ 'O' ], cadenceMinutes => 1 };
$gap->{MemberExposure}{vmA}[0]{populations}{'online+no-weekends'} = {
    daily => [ map { { date => $_, expectedMinutes => 540, pairedMinutes => 540, classifiedMinutes => 540 } } @{$weekdays}[0 .. 3] ] };
$gap->{SeasonalEventSnapshots} = { ev => { results => { OccurrencePeaks => [ $occurrence->('O') ] } } };
is(UUT::_annotate_occurrence_pool_state({ '2026-09' => $gap }, $map), 0, 'a weekday of a weekday-only window missing: nothing written');

# --- The minutes -------------------------------------------------------------------------------------------------
my $coarse = month(days => \@week, at => $at);
$coarse->{ContestedBusy}{vmA}[0]{populations}{online}{cadenceByDate} = { '2026-09-30' => 15 };
my @pairs = ([ '2026-08', month(days => [], old => 1) ], [ '2026-09', $coarse ], [ '2026-10', month(days => [], old => 1) ]);
is_deeply(UUT::_at_ceiling_minutes(\@pairs, 'vmA', 'online', '2026-09-24', '2026-10-01'),
          { open => 12, contested => 300, alone => 3, unknown => 15, monthsNotKept => 0 },
          'observations at a 15-minute interval are 15 minutes each; months outside the range are not read');
is_deeply(UUT::_at_ceiling_minutes(\@pairs, 'vmA', 'online', '2026-09-24', '2026-09-30'),
          { open => 12, contested => 0, alone => 3, unknown => 0, monthsNotKept => 0 }, 'the end of the range is not included');
is_deeply(UUT::_at_ceiling_minutes(\@pairs, 'vmA', 'online', '2026-09-24', '2026-10-02'),
          { open => 12, contested => 300, alone => 3, unknown => 15, monthsNotKept => 1 }, 'a month of the range without the counts is counted apart');
is_deeply(UUT::_at_ceiling_minutes(\@pairs, 'vmA', 'online', '2026-09-24', '2026-10-01', sub { 0 }),
          { open => 0, contested => 0, alone => 0, unknown => 0, monthsNotKept => 0 }, 'a state not asked for adds nothing');

# --- The reading -------------------------------------------------------------------------------------------------
is(UUT::_at_its_vps_reading({ open => 30, contested => 8, alone => 4, unknown => 0 }), 'open', 'spare the largest');
is(UUT::_at_its_vps_reading({ open => 8, contested => 8, alone => 8, unknown => 0 }), 'mixed', 'a three-way tie: mixed');
is(UUT::_at_its_vps_reading({ open => 8, contested => 0, alone => 8, unknown => 0 }), 'mixed', 'spare tied with alone: mixed');
is(UUT::_at_its_vps_reading({ open => 40, contested => 35, alone => 25, unknown => 0 }), 'open', 'no majority: the most frequent');
is(UUT::_at_its_vps_reading({ open => 5, contested => 5, alone => 0, unknown => 10 }), 'unknown', 'not observed as often as observed: not known');
is(UUT::_at_its_vps_reading({ open => 6, contested => 5, alone => 0, unknown => 10 }), 'open', 'observed more often: read');
my @report = UUT::_at_its_vps_report_lines({
    vmA => { none => { atCeiling => { open => 30, contested => 8, alone => 4, unknown => 0, windowsNotKept => 0 } } },
    vmB => { none => { atCeiling => { open => 0, contested => 0, alone => 0, unknown => 0, windowsNotKept => 0 } } },
    vmC => { online => { atCeiling => { open => 9, contested => 0, alone => 0, unknown => 0, windowsNotKept => 2 } } } });
is(scalar(grep { /^  vmA\s+42 min: spare 30, tight with others busy 8, pool full with little other use 4, not observed 0\.$/ } @report), 1,
   'an LPAR at its VPs: its minutes');
is(scalar(grep { /Most frequent: spare capacity was observed while the LPAR was near its VP count\./ } @report), 1, '... and what was measured');
is(scalar(grep { /set the limit|could have/ } @report), 0, 'no claim of what more VPs would have given');
is(scalar(grep { /all hours/ } @report), 1, 'the hours it describes are named');
my @tight = UUT::_at_its_vps_report_lines({ vmF => { none => { atCeiling => { open => 2, contested => 9, alone => 0, unknown => 0, windowsNotKept => 0 } } } });
is(scalar(grep { /tight in the pool or on the frame; check both before adding VPs/ } @tight), 1, 'tight: pool or frame, both to check');
is(scalar(grep { /maximum/ } @tight), 0, 'tight: nothing said of the pool maximum');
my @online = UUT::_at_its_vps_report_lines({ vmO => { online => { atCeiling => { open => 5, contested => 0, alone => 0, unknown => 0, windowsNotKept => 0 } } } });
is(scalar(grep { /\(online hours/ } @online), 1, 'an LPAR without an all-hours population: its hours named on its line');
is(scalar(grep { /vmB/ } @report), 0, 'an LPAR never at its VPs: no line');
is(scalar(grep { /1 LPAR\(s\) not counted/ } @report), 1, 'an LPAR whose windows predate the counts: counted apart');

done_testing();
