#!/usr/bin/env perl
# ==============================================================================
# The pool evidence belongs to the maximum in force (v10, 1 January 2027).
# The live evidence pass and the live pool use rule on synthetic minutes of one
# pool: a trial, its counts and its words rest on the latest uninterrupted period
# at the current maximum. What was seen at an earlier maximum is kept apart and
# stated as history; a change or a gap ends a run; where the maximum its LPARs
# report has not been observed, nothing is said of use against it. The reduction
# review keeps looking at every minute of the period.
# ==============================================================================
use strict;
use warnings;
use Test::More;
use List::Util qw(min max);

my $SRC = $ENV{NFIT_PROFILE} or die "NFIT_PROFILE not set\n";
open my $fh, '<', $SRC or die "cannot read $SRC: $!\n";
my $src = do { local $/; <$fh> };
close $fh;
my $code = '';
foreach my $v (qw($STRUCTURAL_ENT_TOLERANCE $POOL_TRIAL_MIN_MINUTES $POOL_TRIAL_MIN_DAYS $POOL_USE_RULE $POOL_MAXIMUM_STEP %POOL_INCREASE_RULE %MEMBER_EXPOSURE_RULES @MEMBER_EXPOSURE_COLUMNS
                  %EVIDENCE_INTERVAL @AT_CEILING_STATES %VP_BURST_RULE %WIDTH_EVIDENCE_RULE))
{
    my $end = ($v =~ /^\$/) ? qr/;/ : qr/\);/;
    $code .= "our $1\n" if ($src =~ /^(?:my|our) (\Q$v\E\s*=.*?$end)/ms);
}
foreach my $name (qw(_incident_add _incident_close _incident_days _incident_time_text _incident_text _plain_day _pool_incident_text _exposure_evaluate_window _exposure_process_day _exposure_at_own_width _exposure_tolerance _evidence_cadence _evidence_nearest
                     _evidence_cadence_of _evidence_count_text _exposure_population_admits _population_admits_at _clock_window_at _profile_local_epoch _profile_utc_offset_at _calendar_of_vm
                     _profile_calendar_binding _profile_calendar _calendars_standard _calendar_build _pool_use_findings _pool_use_resolve _pool_use_report
                     _pool_use_record _pool_use_period _pool_day_text _evidence_hours_text _pool_coverage_text _pool_last_full_text _pool_earlier_text _pool_use_basis _pool_epoch
                     _pool_quantile _pool_units_text _share_text _thousands _rationale_wrap _safe_dig _pool_verdict _pool_use_cells
                     _pool_member_reach _pool_increase_assessment _pool_increase_helps _pool_increase_text _pool_trial_note))
{
    $code .= "$1\n" if ($src =~ /^(sub \Q$name\E\s*\{.*?^\})/ms);
}
our $DAY;                # sub (day number) => { pool, frame, cpu }
{
    no warnings;
    eval "package UUT; our \$PROFILE_HOURS_CLOCK_NAME = 'UTC'; sub _profile_local_epoch { return \$_[0]; } use File::Temp; use List::Util qw(max min sum0 uniq); use Scalar::Util qw(looks_like_number); use Time::Piece qw(gmtime);\n"
       . "our \$FLOAT_EPSILON = 1e-9; our \$PLAN_LAYOUT = 0; our %PRESSURE_KIND_CODE;\n"
       . "our (\$PROFILE_LOCAL_TZ, %PROFILE_OFFSET_BY_HOUR, \$PROFILE_HOURS_CLOCK_NAME, \$CURRENT_MGSYS, \$vms_config, %PROFILE_CALENDAR, %PROFILE_CALENDAR_NAMED, %PROFILE_CALENDAR_BINDING_OF);\n"
       . "sub _subtask {} sub _pool_iso { return gmtime(\$_[0])->datetime . 'Z'; }\n"
       . "sub _pool_day_sources { my (\$c, \$w) = \@_; return ({ map { (\$_ => \$_) } int(\$w->[0][0]/86400) .. int((\$w->[0][1]-1)/86400) }, {}); }\n"
       . "sub _exposure_cpu_sources { return _pool_day_sources(\@_); }\n"
       . "sub _pool_day_reduction { my \$g = \$main::DAY->(\$_[0]); return (\$g->{pool}, \$g->{frame}); }\n"
       . "sub _exposure_read_cpu_day { return \$main::DAY->(\$_[0])->{cpu}; }\n$code\n1;" or die "harness: $@";
}

my $FIRST = 20698;       # 2 September 2026 (UTC)
# One pool of two LPARs (1.00 entitlement each) for $days days.
#   size(day, minute)  the maximum reported (undef: the reporters disagree)
#   full(day, minute)  1 where the two LPARs fill it
#   seen(day, minute)  0 where the pool is not observed (default 1)
#   from               the day of the LPARs' present configuration state (default: the first)
#   ceiling            the maximum of that state (undef: not recorded)
#   step               minutes between samples (default 1)
sub analyse
{
    my (%o) = @_;
    my $days = $o{days} // 10;
    my $step = $o{step} // 1;
    my (%cache, $cached);
    local $DAY = sub
    {
        my ($d) = @_;
        return $cached if (defined $cache{day} && $cache{day} == $d);
        my $i = $d - $FIRST;
        my (%cpu, %pool, %frame);
        for (my $m = 0; $m < 1440; $m += $step)
        {
            my $at = $d * 86400 + 60 * $m;
            my $size = $o{size}->($i, $m);
            my $full = $o{full}->($i, $m);
            my $each = $full ? (defined $full && $full > 1 ? $full : ($size // 4)) / 2 : 0.5;
            $cpu{$_}{$at} = [ 1, $each, 1, 0.95 * $each ] foreach (qw(lpA lpB));
            next if ($o{seen} && !$o{seen}->($i, $m));
            $pool{7}{$at} = { value => 2 * $each, size => $size };
            $frame{$at} = { idle => 40, size => 128 };
        }
        $cache{day} = $d;
        return $cached = { cpu => \%cpu, pool => \%pool, frame => \%frame };
    };
    my ($from, $to) = ($FIRST * 86400, ($FIRST + $days) * 86400);
    my @t = map { { vm => $_, pool => 7, population => 'none', profiles => ['G3-95W15'], from => ($FIRST + ($o{from} // 0)) * 86400, to => $to,
                    entitlement => 1, vp => 4, capped => 0, ceiling => $o{ceiling}, thresholds => [], runs => [], daily => {} } } qw(lpA lpB);
    my $counts = UUT::_exposure_evaluate_window({}, {}, \@t, $from, $to);
    my $use = UUT::_pool_use_findings($counts->{poolUse}, \@t);
    my $report = UUT::_pool_use_report(undef, $use, [ { PoolId => 7, Ceiling => $o{configured} // $o{ceiling},
                                                   Members => [ map { { Vm => $_, Capped => 0, InstalledVP => 4, Current => 1 } } qw(lpA lpB) ] } ]);
    return { use => $use->{7}, report => $report, record => UUT::_pool_use_record($use, $report->{Trials})->{7}, raw => $counts->{poolUse}{7},
             actions => join(' ', @{ $report->{Actions} }), observed => join(' ', @{ $report->{Observed} }),
             line => join(' ', map { s/^\s+//r } @{ $report->{PoolLines}{7} // [] }) };
}
my $ten = sub { my ($d, $m) = @_; return ($m >= 600 && $m < 630) ? 1 : 0; };      # 30 minutes every day

# --- One maximum throughout: as before, with the last day and the coverage ------------------------------------
my $r = analyse(size => sub { 4 }, full => $ten, ceiling => 4);
is($r->{use}{Verdict}, 'trial', 'control: full for 30 minutes a day at one maximum: a trial');
is_deeply([ @{ $r->{use} }{qw(Maximum Full FullDays Longest Observed)} ], [ 4, 300, 10, 30, 14400 ], 'every minute of the period counts');
is_deeply($r->{report}{Trials}{7}, { from => 4, to => 5, lpars => [qw(lpA lpB)] }, 'from 4 to 5');
like($r->{actions}, qr/The pool was at its maximum of 4 in 300 minutes \(2% of the time observed\) on 10 days, last on 2026-09-11, with busy work/, 'the last day is given');
unlike($r->{actions} . $r->{observed} . $r->{line}, qr/earlier|in force since|Not counted/, 'and nothing is said of a change');
$r = analyse(size => sub { 4 }, full => sub { 0 }, ceiling => 4, seen => sub { $_[0] % 2 });
like($r->{line}, qr/never at its maximum \(50% of 10 days observed\)\.$/, 'never at its maximum: with how much of the period was observed');
is($r->{observed}, '', 'an open pool is not mentioned elsewhere');

# --- Raised from 4 to 5, and not full since -------------------------------------------------------------------
my $raised = sub { $_[0] < 5 ? 4 : 5 };
$r = analyse(size => $raised, full => sub { $_[0] < 5 && $ten->(@_) }, ceiling => 5, from => 5);
is($r->{use}{Verdict}, 'open', 'raised and not full since: nothing at the current maximum');
is_deeply([ @{ $r->{use} }{qw(Maximum Full FullDays Observed)} ], [ 5, 0, 0, 7200 ], 'the counts are those of the five days at 5');
is($r->{actions}, '', 'no trial');
unlike($r->{observed} . $r->{line}, qr/at its maximum of 5 in/, 'nothing says that it was at its maximum of 5');
like($r->{observed}, qr/^Pool 7 has not been at its maximum of 5 since 2026-09-07 \(100% of 5 days observed\)\. Not counted: earlier in the period the pool was at its maximum of 4 in 150 minutes on 5 days \(100% of 5 days observed, to 2026-09-06\)\.$/,
     'both periods, each against its own maximum');
is_deeply([ @{ $r->{record}{atMaximum} }{qw(minutes days longest)}, $r->{record}{maximum}, $r->{record}{earlier}[0]{maximum}, $r->{record}{earlier}[0]{full} ], [ 0, 0, 0, 5, 4, 150 ],
          'the saved plan keeps them apart');
is($r->{use}{Period}{Full}, 150, 'the reduction review still counts the whole period');

# --- Raised, and full again -----------------------------------------------------------------------------------
$r = analyse(size => $raised, full => $ten, ceiling => 5, from => 5);
is_deeply($r->{report}{Trials}{7}, { from => 5, to => 6, lpars => [qw(lpA lpB)] }, 'fresh pressure at 5: a trial of 6');
is_deeply([ @{ $r->{use} }{qw(Full FullDays)}, $r->{use}{Pressured}[0]{minutes} ], [ 150, 5, 150 ], 'on the minutes at 5 alone, of the pool and of the LPAR');
like($r->{actions}, qr/at its maximum of 5 \(in force since 2026-09-07\) in 150 minutes .* Not counted: earlier in the period the pool was at its maximum of 4 in 150 minutes/, 'the earlier ones are named as not counted');

# --- Lowered from 5 to 4 --------------------------------------------------------------------------------------
$r = analyse(size => sub { $_[0] < 5 ? 5 : 4 }, full => sub { $_[0] >= 5 && $ten->(@_) }, ceiling => 4, from => 5);
is_deeply($r->{report}{Trials}{7}, { from => 4, to => 5, lpars => [qw(lpA lpB)] }, 'lowered and full since: a trial');
like($r->{actions}, qr/Not counted: earlier in the period the pool was never at its maximum of 5 \(100% of 5 days observed, to 2026-09-06\)/, 'it was never full at 5');
$r = analyse(size => sub { $_[0] < 5 ? 5 : 4 }, full => sub { $_[0] < 5 && $ten->(@_) }, ceiling => 4, from => 5);
is($r->{use}{Verdict}, 'open', 'lowered and not full since: none');

# --- 4, 5 and 4 again: the first period at 4 is history -------------------------------------------------------
my $back = sub { ($_[0] < 4 || $_[0] >= 8) ? 4 : 5 };
$r = analyse(size => $back, full => sub { $_[0] < 4 && $ten->(@_) }, ceiling => 4, from => 8);
is($r->{use}{Verdict}, 'open', 'back at 4: the first period at 4 does not count');
like($r->{observed}, qr/has not been at its maximum of 4 since 2026-09-10 .* never at its maximum of 5 \(.*?\); at its maximum of 4 in 120 minutes on 4 days/, 'the periods, latest first');
$r = analyse(size => $back, full => $ten, ceiling => 4, from => 8);
is_deeply([ $r->{use}{Verdict}, $r->{use}{Full}, $r->{use}{FullDays} ], [ 'trial', 60, 2 ], 'and full again there: a trial on the two latest days');

# --- A change within a day, in the middle of a full run -------------------------------------------------------
$r = analyse(size => sub { ($_[0] < 9 || ($_[0] == 9 && $_[1] < 620)) ? 4 : 5 }, full => $ten, ceiling => 5, from => 9);
is_deeply([ @{ $r->{use} }{qw(Maximum Full FullDays Longest Verdict)} ], [ 5, 10, 1, 10, 'fullRarely' ], 'changed at 10:20 in a full half hour: the run ends, ten minutes at 5');
like($r->{observed}, qr/too seldom to act on \(100% of 14 hours observed\)\./, 'too seldom, with how much was observed');

# --- Neither period has enough; together they would -----------------------------------------------------------
my $halves = sub { my ($d, $m) = @_; return (($d == 4 || $d == 5) && $m >= 600 && $m < 610) ? 1 : 0; };
$r = analyse(size => $raised, full => $halves, ceiling => undef, configured => 5);
is($r->{use}{Verdict}, 'fullRarely', '10 minutes at 4 and 10 at 5, each on one day: no trial from the two together');
is($r->{actions}, '', 'and no action');
is_deeply([ @{ $r->{use} }{qw(Full FullDays)}, $r->{use}{Seldom}[0]{minutes}, $r->{use}{Period}{Full} ], [ 10, 1, 10, 20 ], 'an LPAR whose own state records no maximum is counted by the same periods');

# --- The change, or what follows it, was not observed ---------------------------------------------------------
$r = analyse(size => $raised, full => $ten, ceiling => 5, from => 5, seen => sub { $_[0] < 5 });
is($r->{use}{Verdict}, 'notObserved', 'its LPARs report 5, the pool was last observed at 4: not known');
is($r->{actions}, '', 'no trial from what was seen at 4');
like($r->{observed}, qr/^Pool 7: its LPARs report a maximum of 5, and its latest observations \(to 2026-09-06\) a maximum of 4\. Its use against the current maximum is not known, and nothing follows from that\./,
     'the gap is not taken for a successful trial');
is($r->{record}{configured}, 5, 'the saved plan says so');
$r = analyse(size => $raised, full => $ten, ceiling => 5, from => 5, seen => sub { $_[0] < 4 || $_[0] >= 7 });
like($r->{actions}, qr/The maximum changed while the pool was not observed \(2026-09-05 to 2026-09-09\)\./, 'a change inside a gap: the gap is named');
$r = analyse(size => sub { 4 }, full => $ten, ceiling => 4, seen => sub { $_[0] < 3 || $_[0] >= 6 });
is_deeply([ scalar(@{ $r->{use}{Earlier} }), $r->{use}{Full}, $r->{use}{Verdict} ], [ 0, 210, 'trial' ], 'a gap at one maximum starts no new period');
$r = analyse(size => sub { ($_[1] == 615) ? undef : 4 }, full => $ten, ceiling => 4);
is_deeply([ scalar(@{ $r->{use}{Earlier} }), $r->{use}{Full}, $r->{use}{Longest} ], [ 0, 290, 15 ], 'reporters that disagree for a minute: no change, and the run ends there');

$r = analyse(size => sub { 4 + (($_[1] % 3) - 1) / 1000 }, full => $ten, ceiling => 4);
is_deeply([ scalar(@{ $r->{use}{Earlier} }), $r->{use}{Full}, $r->{use}{Verdict} ], [ 0, 300, 'trial' ], 'readings of 3.999 to 4.001: one maximum, no change');

# --- Coarse samples are counted as observations ---------------------------------------------------------------
$r = analyse(size => $raised, full => sub { $_[1] >= 600 && $_[1] < 690 }, ceiling => 5, from => 5, step => 15);
like($r->{actions}, qr/at its maximum of 5 \(in force since 2026-09-07\) in 30 of the 15-minute intervals .* at its maximum of 4 in 30 of the 15-minute intervals on 5 days/, 'both periods in intervals');

# --- The verdict of cycle-pools.csv and its figures -----------------------------------------------------------
$r = analyse(size => $raised, full => sub { $_[0] < 5 && $ten->(@_) }, ceiling => 5, from => 5);
my $row = { Default => 0, Pool => 7, Maximum => 5, MinCurrentCycle => 2, MinFull => 2, Use => $r->{record},
            Evidence => { atMaximum => { minutes => 150, days => 5 }, maximumChanged => [ 4, 5 ] }, Reduction => { verdict => 'none', needed => 5 } };
my $v = UUT::_pool_verdict($row);
is($v->{short}, 'at an earlier maximum in 150 minutes: measured use is a lower bound', 'held, for what was seen at the earlier maximum');
like($v->{reason}, qr/^No lower maximum: earlier in the period the pool was at the maximum then in force in 150 minutes, so its measured use is a lower bound\. Minutes, days and time at the maximum are those at the maximum of 5, in force since 2026-09-07 \(100% of 5 days observed\)\. Earlier in the period the pool was at its maximum of 4 in 150 minutes on 5 days/,
     'the reason says which maximum the figures belong to');
my $cells = UUT::_pool_use_cells($row, undef);
is_deeply([ @{$cells}{'Minutes At Maximum', 'Days At Maximum', 'Time At Maximum'} ], [ 0, 0, '0.0' ], 'the figures are those at the current maximum');
# A plan saved before this correction: its figures stand as saved, and what they are is said.
$v = UUT::_pool_verdict({ %$row, Use => { observed => 14400, cadence => 1, atMaximum => { minutes => 150, days => 5, longest => 30 }, verdict => 'trial', trial => { from => 5, to => 6, lpars => ['lpA'] } } });
is($v->{verdict}, 'Trial raise', 'an earlier plan keeps its decision');
like($v->{reason}, qr/The maximum changed in the period \(4 to 5\), and this plan was saved with the minutes at each maximum counted together: they do not show use against the current one\. Analyse again before acting on them\.$/,
     'with the warning that its minutes mix two maxima');
$v = UUT::_pool_verdict({ %$row, Evidence => { atMaximum => { minutes => 150, days => 5 } }, Use => { observed => 14400, cadence => 1, atMaximum => { minutes => 150, days => 5, longest => 30 }, verdict => 'trial', trial => { from => 5, to => 6, lpars => ['lpA'] } } });
unlike($v->{reason}, qr/changed/, 'an earlier plan without a change reads as before');

done_testing();
