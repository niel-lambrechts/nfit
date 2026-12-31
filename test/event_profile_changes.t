#!/usr/bin/env perl
# ==============================================================================
# NAME     : test/event_profile_changes.t
# PURPOSE  : What a profile measures changed after an event was measured on it (26 December 2026). Extracts the subs
#            from ../nfit-profile (or $NFIT_PROFILE) and pins: what a profile measures, from its flags and from a stored
#            daily series; what counts as a difference; which stored occurrences are not read, for records of each age, with
#            the profile file an older record was made on where its fingerprint proves it;
#            what the run, the row and the plan say; and the daily series of a month measured again, which readers take
#            only where it covers every stored day.
# USAGE    : perl test/event_profile_changes.t   (or through dev/run-tests)
# ==============================================================================
use strict;
use warnings;
no warnings 'once';
use Test::More;

my $SRC = $ENV{NFIT_PROFILE} // '../nfit-profile';
open my $fh, '<', $SRC or die "cannot read $SRC: $!\n";
my $src = do { local $/; <$fh> };
close $fh;
my $code = "package UUT;\nuse Scalar::Util qw(looks_like_number);\nuse List::Util qw(min max);\nuse Time::Piece;\nuse JSON;\n"
         . "our (%PROFILE_MEASUREMENTS_NOW, \%SEASONAL_DATES_CHANGED, \%EVENT_DATES_WITHHELD, \@profiles, \@SITE, \%OWN_HOURS);\n"
         . "our (\$DEFAULT_AVG_METHOD, \$DEFAULT_DECAY_LEVEL, \$DEFAULT_NFIT_RUNQ_AVG_METHOD, \$MANDATORY_PEAK_PROFILE_FOR_HINT) = ('ema', 'medium', 'ema', 'P-99W1');\n"
         . "our (\$nfit_runq_avg_method_str, \$runq_perc_behavior_mode, \$PROFILE_HOURS_CLOCK_NAME, \$CURRENT_MGSYS) = ('ema', 'none', 'Africa/Johannesburg', 'SYN');\n"
         . "our \%DAILY_COVERAGE_RANK = (provisional => 1, 'complete-seeded' => 2, complete => 3);\n"
         . "sub _fingerprint_site_terms { return \@SITE; }\n"
         . "sub _profile_calendar_binding { return { default => {}, by_vm => { map { (\$_ => { online => 'cal-late' }) } keys \%OWN_HOURS } }; }\n"
         . "sub _calendar_of_vm { my (\$key, \$vm) = \@_; return (\$OWN_HOURS{\$vm // ''} && \$key =~ /^online/) ? 'cal-late' : \$key; }\n"
         . "my \%calendar = (none => [ [ [ 0, 1440 ] ], [ 0 .. 6 ] ], 'none+no-weekends' => [ [ [ 0, 1440 ] ], [ 1 .. 5 ] ], online => [ [ [ 480, 1020 ] ], [ 0 .. 6 ] ],\n"
         . "                'online+no-weekends' => [ [ [ 480, 1020 ] ], [ 1 .. 5 ] ], 'batch+no-weekends' => [ [ [ 0, 360 ], [ 1080, 1440 ] ], [ 1 .. 5 ] ],\n"
         . "                batch => [ [ [ 0, 360 ], [ 1080, 1440 ] ], [ 0 .. 6 ] ], 'cal-late' => [ [ [ 720, 1200 ] ], [ 1 .. 5 ] ]);\n"
         . "sub _profile_calendar { my \$c = \$calendar{\$_[0]}; return { ranges => \$c->[0], days => { map { (\$_ => 1) } \@{ \$c->[1] } } }; }\n";
foreach my $name (qw(_safe_dig _profile_options _episode_class _episode_population _calendar_population_of_flags build_transform_manifest _profile_measurement _measurement_calendar _measurement_fields _measurement_differences _profile_measurements_now
                     _event_profile_definitions _daily_series_measurement _profile_definitions_fingerprint _profiles_of_fingerprint _profile_change _daily_series_change _profiles_changed _month_series_definitions
                     _event_date_change_text _note_event_date_change _event_dates_withheld _event_dates_withheld_rows _event_dates_request _event_changes_reason _event_changes_text
                     _event_changes_marks _event_dates_action_text _divert_changed_definitions _merge_daily_with_coverage))
{
    $src =~ /^(sub \Q$name\E\s*\{.*?^\})/ms or die "could not extract $name\n";
    $code .= "$1\n";
}
eval "$code\n1;" or die "harness eval failed: $@\n";

@UUT::SITE = ('@dates=operating-day-1');
my $set = sub
{
    my (%flags) = @_;
    @UUT::profiles = map { { name => $_, flags => $flags{$_} } } sort keys %flags;
    %UUT::PROFILE_MEASUREMENTS_NOW = ();
};
my %flags = (G3 => '-p 95 -w 15 --filter-above-perc 20 --decay medium', O3 => '-p 95 -w 15 -online --filter-above-perc 20 --decay medium');

# --- What a profile measures --------------------------------------------------------------------------
$set->(%flags);
is_deeply(UUT::_profile_measurements_now('app1'), {
    G3 => { percentile => 95, smoothing => 'EMA 15 min medium', low_load_filter => 20, hours => '00:00-24:00', days => 'Sun Mon Tue Wed Thu Fri Sat' },
    O3 => { percentile => 95, smoothing => 'EMA 15 min medium', low_load_filter => 20, hours => '08:00-17:00', days => 'Sun Mon Tue Wed Thu Fri Sat', time_zone => 'Africa/Johannesburg' } },
    'percentile, smoothing, filter, hours and days, with the time zone where hours are chosen');
my $measured = { %{ UUT::_profile_measurements_now('app1') } };
my $edit = sub { my ($name, $from, $to) = @_; return (%flags, $name => $flags{$name} =~ s/\Q$from\E/$to/r); };
my $differs = sub { my ($name) = @_; return join(', ', UUT::_measurement_differences($measured->{$name}, UUT::_profile_measurements_now('app1')->{$name})) };
$set->($edit->('G3', '-p 95', '-p 50'));
is($differs->('G3'), 'percentile 95, now 50', 'another percentile');
is($differs->('O3'), '', 'and no other profile');
$set->($edit->('G3', '-w 15', '-w 60'));
is($differs->('G3'), 'smoothing EMA 15 min medium, now EMA 60 min medium', 'another smoothing window');
$set->($edit->('G3', '--filter-above-perc 20', '--filter-above-perc 30'));
is($differs->('G3'), 'low-load filter 20, now 30', 'another low-load filter');
$set->($edit->('G3', '-w 15', '-w 15 -no-weekends'));
is($differs->('G3'), 'days Sun Mon Tue Wed Thu Fri Sat, now Mon Tue Wed Thu Fri', 'other days');
$set->($edit->('G3', '-w 15', '-w 15 --enable-growth-prediction --max-growth-inflation-percent 15 --runq-abs-perc "80,90" --enable-clipping-detection'));
is($differs->('G3'), '', 'growth, run queue and clipping settings measure nothing else');
{
    no warnings 'once';
    $set->(%flags);
    local $UUT::PROFILE_HOURS_CLOCK_NAME = 'UTC';
    is($differs->('O3'), 'time zone Africa/Johannesburg, now UTC', 'the hours read in another time zone');
    is($differs->('G3'), '', 'which means nothing for a profile of every hour');
    local $UUT::PROFILE_HOURS_CLOCK_NAME = "the host's local time";
    is($differs->('O3'), '', 'a clock that is not established is not compared');
}

# --- What an event measurement states, LPAR by LPAR -------------------------------------------------------
{
    no warnings 'once';
    local %UUT::OWN_HOURS = (app2 => 1);
    $set->(%flags);
    my %stated = UUT::_event_profile_definitions([ 'app1', 'app2' ]);
    is_deeply([ sort keys %{ $stated{profiles} } ], [ 'G3', 'O3' ], 'every profile once');
    is_deeply([ map { my $vm = $_; map { "$vm $_ $stated{lpar_profiles}{$vm}{$_}{hours}" } sort keys %{ $stated{lpar_profiles}{$vm} } } sort keys %{ $stated{lpar_profiles} } ],
              [ 'app2 O3 12:00-20:00' ], 'and what an LPAR with hours of its own measured on others');
    my $snapshot = { definitions => { %stated } };
    is(UUT::_profile_change($snapshot, {}, 'app2', 'O3'), undef, 'its own hours, unchanged');
    %UUT::OWN_HOURS = ();
    %UUT::PROFILE_MEASUREMENTS_NOW = ();
    is(UUT::_profile_change($snapshot, {}, 'app2', 'O3')->{differences}, 'hours 12:00-20:00, now 08:00-17:00, days Mon Tue Wed Thu Fri, now Sun Mon Tue Wed Thu Fri Sat', 'taken away');
    is(UUT::_profile_change($snapshot, {}, 'app1', 'O3'), undef, 'which concerns no other LPAR');
    my $c = UUT::_profiles_changed($snapshot, {}, [ 'app1', 'app2' ]);
    is_deeply([ @{$c}{qw(kind lpars)}, $c->{profiles} ], [ 'profile', 1, [ 'O3' ] ], 'and the run counts one');
}

# --- Records of each age ------------------------------------------------------------------------------
{
    $set->(%flags);
    my $then = UUT::_profile_definitions_fingerprint(\@UUT::profiles);
    my $new = { definitions => { profile_definitions => $then, UUT::_event_profile_definitions([ 'app1' ]) } };
    my $old = { definitions => { profile_definitions => $then } };
    my $series = sub
    {
        my ($percentile) = @_;
        return { percentile => $percentile, smoothing => { method => 'EMA', windowMinutes => 15, decay => 'medium' }, clock => 'utc',
                 calendar => { ranges => [ [ 0, 1440 ] ], days => [ 0 .. 6 ], timeZone => 'Africa/Johannesburg' } };
    };
    my $month = sub
    {
        my (%more) = @_;
        return { Metadata => { MeasurementDefinitions => { a => $series->(95), b => $series->(50) }, ($more{migrated} ? (DateBasisMigration => 'x') : ()) },
                 MonthlyWorkloadAnalysis => { app1 => { DailyProfileSeriesDefinition => { G3 => $more{main} // 'a', O3 => 'none' }, DailyProfileSeries => { G3 => {} },
                                                        ($more{apart} ? (DailyProfileSeriesByDefinition => { $more{apart} => { G3 => {} } }) : ()) } } };
    };
    my $says = sub { my ($snapshot, $of_month, $profile) = @_; my $c = UUT::_profile_change($snapshot, $of_month, 'app1', $profile // 'G3'); return !$c ? '' : $c->{known} ? $c->{differences} : 'unknown' };
    is($says->($new, $month->()), '', 'the profiles it was measured on');
    is($says->($old, $month->()), '', 'also for an older record');
    $set->($edit->('G3', '-p 95', '-p 50'));
    is($says->($new, $month->()), 'percentile 95, now 50', 'edited: a record that states its profiles');
    is($says->($new, $month->(), 'O3'), '', 'the profile not edited');
    is($says->($old, $month->()), 'percentile 95, now 50', 'an older record: the daily series written with it says so');
    is($says->($old, $month->(main => 'b')), 'unknown', 'or that what it states is the same, which leaves the low-load filter: it states none');
    is($says->($old, $month->(apart => 'b')), 'unknown', 'a month measured on two definitions cannot say on which the event was');
    is($says->($old, $month->(migrated => 1)), 'unknown', 'nor one whose daily series was rewritten since');
    is($says->($old, {}), 'unknown', 'nor one without them');
    is($says->({ definitions => { exclusion_definitions => 'NONE' } }, {}), '', 'a record that states nothing of its profiles is taken as it is');
    is($says->({ definitions => { profile_definitions => '0' x 32 } }, {}), '', 'as is a value of the scheme before it');
    $set->(%flags);
    is($says->($old, {}), '', 'the same file: nothing to establish');
    is($says->({ definitions => { %{ $new->{definitions} } } }, {}, 'Z9'), '', 'a profile there is no more');
    $set->($edit->('G3', '-p 95', '-p 50'));
    is(UUT::_daily_series_change($month->(), 'app1', 'G3')->{differences}, 'percentile 95, now 50', 'the daily values themselves');
    is(UUT::_daily_series_change($month->(main => 'b'), 'app1', 'G3'), undef, 'measured as now');
    is(UUT::_daily_series_change($month->(), 'app1', 'O3'), undef, 'without a definition: nothing to compare');
    is_deeply(UUT::_profiles_changed($old, UUT::_month_series_definitions($month->()), [ 'app1' ])->{profiles}, [ 'G3', 'O3' ], 'the run reads the same from what it keeps of a month');
}

# --- The file an older record was made on --------------------------------------------------------------
{
    my %three = (%flags, G1 => '-p 99 -w 5 --filter-above-perc 30 --decay medium');
    # A month as a build before this one stored it: the fingerprint of the file, and what each daily series measured.
    my $stored = sub
    {
        my (%file) = @_;
        $set->(%file);
        my (%ids, %registry);
        foreach my $name (keys %file)
        {
            my ($p) = $file{$name} =~ /-p\s+([0-9.]+)/;
            my ($w) = $file{$name} =~ /-w\s+(\d+)/;
            my $class = ($file{$name} =~ /-(online|batch)/ ? $1 : 'none') . ($file{$name} =~ /-no-weekends/ ? '+no-weekends' : '');
            my %calendar = UUT::_measurement_calendar($class);
            $ids{$name} = "id-$name";
            $registry{"id-$name"} = { percentile => 0 + $p, smoothing => { method => 'EMA', windowMinutes => 0 + $w, decay => 'medium' }, clock => 'utc',
                                      calendar => { ranges => $calendar{ranges}, days => $calendar{days}, timeZone => 'Africa/Johannesburg' } };
        }
        return ({ definitions => { profile_definitions => UUT::_profile_definitions_fingerprint(\@UUT::profiles) } },
                { Metadata => { MeasurementDefinitions => \%registry }, MonthlyWorkloadAnalysis => { app1 => { DailyProfileSeriesDefinition => \%ids } } });
    };
    my $after = sub
    {
        my ($now, @names) = @_;
        my ($snapshot, $of_month) = $stored->(%three);
        $set->(%$now);
        return join('; ', map { my $c = UUT::_profile_change($snapshot, $of_month, 'app1', $_); !$c ? "$_ as now" : $c->{known} ? "$_ $c->{differences}" : "$_ unknown" . ($c->{unchecked} ? " ($c->{unchecked})" : '') } @names);
    };
    my $now = sub { my ($name, $from, $to) = @_; my %f = %three; $f{$name} =~ s/\Q$from\E/$to/ or die $from; return \%f };
    is($after->({ %three }, qw(G1 G3 O3)), 'G1 as now; G3 as now; O3 as now', 'the same file');
    is($after->($now->('G3', '--filter-above-perc 20', '--filter-above-perc 90'), qw(G1 G3 O3)), 'G1 as now; G3 low-load filter 20, now 90; O3 as now',
       'a low-load filter, which the month does not state: the value before is the one that gives the fingerprint');
    is($after->($now->('G3', ' --filter-above-perc 20', ''), qw(G3 O3)), 'G3 unknown (low-load filter); O3 unknown (low-load filter)', 'taken out: where it stood is not known');
    is($after->($now->('G1', '-p 99', '-p 50'), qw(G1 G3 O3)), 'G1 percentile 99, now 50; G3 as now; O3 as now', 'another profile\'s percentile: the others are shown to be as they were');
    is($after->($now->('G1', '-w 5', '-w 10'), qw(G1 G3)), 'G1 smoothing EMA 5 min medium, now EMA 10 min medium; G3 as now', 'its smoothing');
    is($after->($now->('O3', ' -online', ''), qw(G3 O3)), 'G3 as now; O3 hours 08:00-17:00, now 00:00-24:00', 'its hours taken off: found where they stood');
    is($after->($now->('G1', '-w 5', '-w 5 -online -no-weekends'), qw(G1 G3)), 'G1 hours 00:00-24:00, now 08:00-17:00, days Sun Mon Tue Wed Thu Fri Sat, now Mon Tue Wed Thu Fri; G3 as now', 'or put on');
    is($after->({ %three, G4 => '-p 90 -w 15' }, qw(G1 G3 O3)), 'G1 as now; G3 as now; O3 as now', 'a profile added since');
    my $two = $now->('G3', '--filter-above-perc 20', '--filter-above-perc 90');
    $two->{G1} =~ s/--filter-above-perc 30/--filter-above-perc 35/;
    is($after->($two, qw(G1 G3 O3)), 'G1 unknown (low-load filter); G3 unknown (low-load filter); O3 unknown (low-load filter)', 'two filters edited: nothing gives the fingerprint, and nothing is guessed');
    $two->{G1} =~ s/-p 99/-p 97/;
    is($after->($two, qw(G1 G3)), 'G1 percentile 99, now 97; G3 unknown (low-load filter)', 'what the month does state is still told');
    is($after->($now->('G3', '--decay medium', '--decay medium --enable-growth-prediction'), 'G3'), 'G3 unknown (low-load filter)', 'a setting no record states, changed: not established');
    {
        my ($snapshot, $of_month) = $stored->(%three);
        local @UUT::SITE = ('@dates=operating-day-1', '@timezone=Africa/Johannesburg');
        $set->(%three);
        is(UUT::_profile_change($snapshot, $of_month, 'app1', 'G3'), undef, 'the site\'s time zone configured since, and read as before');
        my $c = UUT::_profile_change($snapshot, {}, 'app1', 'G3');
        is($c, undef, 'also where the month states no daily series');
    }
}

# --- What is said ---------------------------------------------------------------------------------------
{
    my $change = { kind => 'profile', profiles => [ 'G3' ], differences => 'percentile 95, now 50', known => 1 };
    is(UUT::_event_date_change_text('sale', '2026-03', { %$change, lpars => 2 }), 'sale in 2026-03 measured G3 on another definition than now (percentile 95, now 50) for 2 LPARs', 'the run');
    is(UUT::_event_date_change_text('sale', '2026-03', { kind => 'profile', profiles => [ qw(A B C D) ], known => 1 }), 'sale in 2026-03 measured 4 profiles on another definition than now', 'many at once');
    UUT::_note_event_date_change('sale', $_, $change, 'app1', 'G3') foreach (qw(2026-01 2026-02));
    UUT::_note_event_date_change('sale', '2026-02', { %$change, daily => 1 }, 'app1', 'G3');
    my @changes = UUT::_event_dates_withheld('app1', 'G3');
    is(UUT::_event_dates_action_text({ changes => \@changes }), 'Event window: Withheld: what a profile measures changed after the event was measured. G3 is measured on another definition now '
        . '(percentile 95, now 50) than in sale in 2026-01, 2026-02 and the daily values of 2026-02. Measure 2026-01 and 2026-02 again before changing the allocation.', 'the row: the months together');
    is_deeply([ UUT::_event_dates_withheld('app1', 'O3') ], [], 'another profile of the LPAR is not concerned');
    is_deeply([ map { $_->{tag} } UUT::_event_changes_marks(@changes) ], [ '[EVENT_PROFILE_CHANGED]' ], 'its flag');
    UUT::_note_event_date_change('sale', '2026-02', { %$change, profiles => [ 'B3-95W15' ] }, 'app2', 'B3-95W15');
    my $rows = sub { my ($source) = @_; return UUT::_event_dates_withheld_rows({ app2 => { Hinting => { PlanningPatternSource => $source } } }, { app2 => 'G3-95W15' }) };
    is_deeply($rows->('CONFIGURED_TIER'), {}, 'a tier is configured: another profile is not concerned');
    is(UUT::_event_changes_text(@{ $rows->('DEFAULT_PATTERN_G')->{app2}{changes} }), 'B3-95W15 is measured on another definition now (percentile 95, now 50) than in sale in 2026-02, '
        . 'and with no tier configured it helps to choose the planning profile', 'none is: O3 and B3 choose the planning profile');
    my $unknown = { kind => 'profile', profiles => [ 'G3' ], known => 0, unchecked => 'low-load filter' };
    is(UUT::_event_date_change_text('sale', '2026-03', $unknown), 'sale in 2026-03 cannot be shown to have measured G3 as now (the low-load filter then is not recorded)', 'what cannot be checked is named, and not said to have changed');
    UUT::_note_event_date_change('sale', '2026-03', $unknown, 'app3', 'G3');
    is(UUT::_event_dates_action_text({ changes => [ UUT::_event_dates_withheld('app3', 'G3') ] }), 'Event window: Withheld: the event cannot be shown to have been measured as its profile is defined now. '
        . 'G3 cannot be shown to have been measured as now in sale in 2026-03 (the low-load filter then is not recorded). Measure 2026-03 again before changing the allocation.', 'in the row too');
    like(UUT::_event_changes_text({ %$change, month => '2026-01', event => 'sale', daily => 1, incomplete => 1 }), qr/the daily values of 2026-01; 2026-01 was measured again without every reading of before: stage the whole month first$/,
         'a month measured again from less data: what would help');
    my $moved = { kind => 'moved', text => 'x', month => '2026-03', configured => [ '2026-03-26', '2026-03-27' ] };
    is_deeply([ map { $_->{unresolved} } UUT::_event_changes_marks($moved, @changes) ], [ 'event dates changed', 'event profile changed' ], 'both, where both changed');
    is(UUT::_event_changes_reason($moved, @changes), 'the event\'s dates or exclusions, and what a profile measures, changed after it was measured', 'and the reason');
    is(UUT::_event_changes_reason($moved), 'the event\'s dates or exclusions changed after it was measured', 'dates alone: as before');
}

# --- The daily series of a month measured again -------------------------------------------------------------
{
    my $ids = sub { my ($id) = @_; return { G3 => { series => [ $id ], peak => [ 'p' ] } } };
    my $vm = sub
    {
        my ($id, $value, $state, @days) = @_;
        return { DailyProfileSeries => { G3 => { map { ("2026-01-$_" => $value) } @days } }, DailyPeakSeries => { G3 => [ map { { date => "2026-01-$_", raw_peak_value => 9 } } @days ] },
                 DailyCoverage => { G3 => { map { ("2026-01-$_" => [ 100, 100, $state ]) } @days } },
                 (defined $id ? (DailyProfileSeriesDefinition => { G3 => $id }, DailyPeakSeriesDefinition => { G3 => 'p' }) : ()) };
    };
    my $merge = sub { my ($stored, $fresh, $id) = @_; my @said = UUT::_divert_changed_definitions($stored, $fresh, $ids->($id)); UUT::_merge_daily_with_coverage($stored, $fresh); return @said };
    my $fresh = $vm->(undef, 5, 'complete', qw(01 02 03));
    my ($apart, $again) = $merge->($vm->('old', 9, 'complete', qw(01 02)), $fresh, 'new');
    is_deeply([ $apart, $again ], [ [], [ 'G3 (old -> new)' ] ], 'every stored day measured again');
    is_deeply([ $fresh->{DailyProfileSeriesDefinition}{G3}, $fresh->{DailyProfileSeries}{G3} ], [ 'new', { map { ("2026-01-$_" => 5) } qw(01 02 03) } ], 'readers take the new series');
    is_deeply($fresh->{DailyProfileSeriesByDefinition}{old}{G3}{DailyProfileSeries}, { '2026-01-01' => 9, '2026-01-02' => 9 }, 'and the stored one is kept apart');
    is(scalar(@{ $fresh->{DailyPeakSeries}{G3} }), 3, 'the raw daily peak, whose definition is the same, stays one series');
    ok(!exists $fresh->{DailyPeakSeriesByDefinition}, 'with nothing kept apart');

    my $part = $vm->(undef, 5, 'complete', qw(02 03));
    ($apart, $again) = $merge->($vm->('old', 9, 'complete', qw(01 02)), $part, 'new');
    is_deeply([ $apart, $again ], [ [ 'G3 (old -> new)' ], [] ], 'a stored day not measured again');
    is_deeply([ $part->{DailyProfileSeriesDefinition}{G3}, $part->{DailyProfileSeries}{G3} ], [ 'old', { '2026-01-01' => 9, '2026-01-02' => 9 } ], 'the stored series stays, whole');
    is_deeply([ sort keys %{ $part->{DailyProfileSeriesByDefinition}{new}{G3}{DailyProfileSeries} } ], [ '2026-01-02', '2026-01-03' ], 'and the new days are kept apart');
    my $worse = $vm->(undef, 5, 'provisional', qw(01 02));
    ($apart) = $merge->($vm->('old', 9, 'complete', qw(01 02)), $worse, 'new');
    is_deeply($apart, [ 'G3 (old -> new)' ], 'nor is a day replaced by one with fewer readings');

    # Days the new definition leaves out (January 2026: the 3rd and 4th are a weekend), with a profile of every hour, G1.
    my $weekdays = { ranges => [ [ 480, 1020 ] ], days => [ 1 .. 5 ] };
    my $every = { ranges => [ [ 0, 1440 ] ], days => [ 0 .. 6 ] };
    my $narrow = { G1 => { series => [ 'g', { calendar => $every } ], peak => [ 'gp', { calendar => $every } ] },
                   G3 => { series => [ 'new', { calendar => $weekdays } ], peak => [ 'newp', { calendar => $weekdays } ] } };
    my $both = sub
    {
        my ($id, $value, $of_g3, $of_g1) = @_;              # each { day => [ readings, state ] }
        my $v = {};
        foreach my $p ([ 'G3', $of_g3, $id, "${id}p" ], [ 'G1', $of_g1, 'g', 'gp' ])
        {
            my ($name, $days, $series, $peak) = @$p;
            next unless ($days);
            $v->{DailyProfileSeries}{$name} = { map { ("2026-01-$_" => $value) } keys %$days };
            $v->{DailyPeakSeries}{$name} = [ map { { date => "2026-01-$_", raw_peak_value => $value } } sort keys %$days ];
            $v->{DailyCoverage}{$name} = { map { ("2026-01-$_" => [ $days->{$_}[0], 100, $days->{$_}[1] ]) } keys %$days };
            ($v->{DailyProfileSeriesDefinition}{$name}, $v->{DailyPeakSeriesDefinition}{$name}) = ($series, $peak) if ($id ne '');
        }
        return $v;
    };
    my $days = sub { my ($state, @days) = @_; return { map { ($_ => [ 100, $state ]) } @days } };
    my $all = $days->('complete', qw(01 02 03 04 05));
    my $outcome = sub
    {
        my ($g3, $g1_now, $g1_then) = @_;
        my $new = $both->('', 5, $g3, $g1_now);
        UUT::_divert_changed_definitions(my $old = $both->('old', 9, $all, $g1_then // $all), $new, $narrow);
        UUT::_merge_daily_with_coverage($old, $new);
        return ($new->{DailyProfileSeriesDefinition}{G3} . ':' . join(' ', map { substr($_, 8) } sort keys %{ $new->{DailyProfileSeries}{G3} }), $new);
    };
    my ($got, $new) = $outcome->($days->('complete', qw(01 02 05)), $all);
    is($got, 'new:01 02 05', 'the weekend the calendar leaves out is not missing');
    is_deeply([ sort keys %{ $new->{DailyCoverage}{G3} } ], [ map { "2026-01-$_" } qw(01 02 05) ], 'nor is its coverage kept with a series that does not hold it');
    is(scalar(@{ $new->{DailyPeakSeries}{G3} }), 3, 'the raw daily peak, on the same calendar, goes with it');
    is(scalar(keys %{ $new->{DailyProfileSeriesByDefinition}{old}{G3}{DailyProfileSeries} }), 5, 'and every stored day is kept apart');
    my ($without) = $outcome->($days->('complete', qw(01 05)), $days->('complete', qw(01 03 04 05)));
    is($without, 'old:01 02 03 04 05', 'a weekday that is not staged any more is missing');
    my ($fewer) = $outcome->($days->('complete', qw(01 05)), { %$all, '02' => [ 40, 'provisional' ] });
    is($fewer, 'old:01 02 03 04 05', 'so is one staged with fewer readings than before');
    my $outage = { %$all, '02' => [ 40, 'provisional' ] };
    is(($outcome->($days->('complete', qw(01 05)), $outage, $outage))[0], 'new:01 05', 'one without readings in the new hours, staged as it was before, is not');
    is(($outcome->({ %{ $days->('complete', qw(01 05)) }, '02' => [ 20, 'provisional' ] }, $outage, $outage))[0], 'new:01 02 05', 'nor one with only some of them');
    is(($outcome->($days->('complete', qw(01 05)), undef, undef))[0], 'old:01 02 03 04 05', 'without a profile of every hour in the run the weekday alone decides');
    is(($outcome->($days->('complete', qw(01 02 05)), undef, undef))[0], 'new:01 02 05', 'which is enough for the weekend');

    # Measured in part first, then whole.
    my $whole = $vm->(undef, 6, 'complete', qw(01 02 03));
    ($apart, $again) = $merge->($part, $whole, 'new');
    is_deeply([ $again, $whole->{DailyProfileSeriesDefinition}{G3}, [ sort keys %{ $whole->{DailyProfileSeries}{G3} } ] ], [ [ 'G3 (old -> new)' ], 'new', [ map { "2026-01-$_" } qw(01 02 03) ] ], 'then whole');
    is_deeply([ sort keys %{ $whole->{DailyProfileSeriesByDefinition} } ], [ 'old' ], 'the days kept apart have joined the main series');
    # And measured once more, unchanged.
    my $same = $vm->(undef, 6, 'complete', qw(01 02 03));
    is_deeply([ $merge->($whole, $same, 'new') ], [ [], [] ], 'once more: nothing to say');
    is_deeply([ $same->{DailyProfileSeriesDefinition}{G3}, sort keys %{ $same->{DailyProfileSeriesByDefinition} } ], [ 'new', 'old' ], 'and nothing lost');
}

done_testing();
