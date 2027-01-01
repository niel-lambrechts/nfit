#!/usr/bin/env perl
# ==============================================================================
# Whether a higher pool maximum alone can release capacity (v10, 1 January 2027).
# A trial increase is withheld where the LPARs of the pool can use no more than
# its maximum altogether (an uncapped LPAR its VPs, a capped one its entitlement)
# and they account for the use of the pool: for the installed configuration and
# for this cycle's. Where a change of this cycle is what makes the trial useful,
# that change is named; where the use of the pool is not accounted for, the LPARs
# are to be confirmed first. An increase the entitlements require is untouched.
# The live evidence pass, rule, wording and finalisation on synthetic minutes.
# ==============================================================================
use strict;
use warnings;
use Test::More;
use List::Util qw(min max sum);

my $SRC = $ENV{NFIT_PROFILE} or die "NFIT_PROFILE not set\n";
open my $fh, '<', $SRC or die "cannot read $SRC: $!\n";
my $src = do { local $/; <$fh> };
close $fh;
my $code = '';
foreach my $v (qw($STRUCTURAL_ENT_TOLERANCE $POOL_TRIAL_MIN_MINUTES $POOL_TRIAL_MIN_DAYS $POOL_USE_RULE $POOL_MAXIMUM_STEP %POOL_INCREASE_RULE %MEMBER_EXPOSURE_RULES
                  @MEMBER_EXPOSURE_COLUMNS %POOL_REDUCTION %EVIDENCE_INTERVAL @AT_CEILING_STATES %VP_BURST_RULE %WIDTH_EVIDENCE_RULE))
{
    my $end = ($v =~ /^\$/) ? qr/;/ : qr/\);/;
    $code .= "our $1\n" if ($src =~ /^(?:my|our) (\Q$v\E\s*=.*?$end)/ms);
}
foreach my $name (qw(_incident_add _incident_close _incident_days _incident_time_text _incident_text _plain_day _pool_incident_text _exposure_evaluate_window _exposure_process_day _exposure_at_own_width _exposure_tolerance _evidence_cadence _evidence_nearest
                     _evidence_cadence_of _evidence_count_text _exposure_population_admits _population_admits_at _clock_window_at _profile_local_epoch _profile_utc_offset_at _calendar_of_vm
                     _profile_calendar_binding _profile_calendar _calendars_standard _calendar_build _pool_use_findings _pool_use_resolve _pool_use_report
                     _pool_use_record _pool_use_period _pool_day_text _evidence_hours_text _pool_coverage_text _pool_last_full_text _pool_earlier_text _pool_use_basis _pool_epoch
                     _pool_quantile _pool_units_text _share_text _thousands _rationale_wrap _safe_dig _pool_verdict _pool_use_cells _pool_state_span _pool_membership_spans
                     _pool_use_account _pool_member_reach _pool_increase_assessment _pool_increase_helps _pool_increase_text _pool_trial_note
                     _cycle_finalise_trials _cycle_finalised_trials _cycle_canonical _burst_vp_step))
{
    $code .= "$1\n" if ($src =~ /^(sub \Q$name\E\s*\{.*?^\})/ms);
}
our $DAY;                # sub (day number) => { pool, frame, cpu }
{
    no warnings;
    eval "package UUT; our \$PROFILE_HOURS_CLOCK_NAME = 'UTC'; sub _profile_local_epoch { return \$_[0]; } use File::Temp; use JSON; use List::Util qw(max min sum0 uniq); use Scalar::Util qw(looks_like_number); use Time::Piece qw(gmtime);\n"
       . "our \$FLOAT_EPSILON = 1e-9; our \$PLAN_LAYOUT = 0; our %PRESSURE_KIND_CODE; our \$MIN_ENT_PER_VP = 0.05;\n"
       . "our (\$PROFILE_LOCAL_TZ, %PROFILE_OFFSET_BY_HOUR, \$PROFILE_HOURS_CLOCK_NAME, \$CURRENT_MGSYS, \$vms_config, %PROFILE_CALENDAR, %PROFILE_CALENDAR_NAMED, %PROFILE_CALENDAR_BINDING_OF);\n"
       . "sub _subtask {} sub _pool_iso { return gmtime(\$_[0])->datetime . 'Z'; }\n"
       . "sub _pool_day_sources { my (\$c, \$w) = \@_; return ({ map { (\$_ => \$_) } int(\$w->[0][0]/86400) .. int((\$w->[0][1]-1)/86400) }, {}); }\n"
       . "sub _exposure_cpu_sources { return _pool_day_sources(\@_); }\n"
       . "sub _pool_day_reduction { my \$g = \$main::DAY->(\$_[0]); return (\$g->{pool}, \$g->{frame}); }\n"
       . "sub _exposure_read_cpu_day { return \$main::DAY->(\$_[0])->{cpu}; }\n$code\n1;" or die "harness: $@";
}

my $FIRST = 20698;       # 2 September 2026 (UTC)
my $DAYS = 6;
my $ten = sub { return ($_[1] >= 600 && $_[1] < 630) ? 1 : 0; };                 # 30 minutes every day
# One pool of $o{size} processing units.
#   lpars   { LPAR => { ec, vp, capped, cycle => [ EC, VP ], target => [ EC, VP ], full => PhysC in the full minutes, since => day of its present state,
#             pools => [ [ pool, from day, to day ], ... ], row => 0 (not in the pool now) } }
#   hidden  PhysC of an LPAR of the pool that is not analysed, in the full minutes (or a sub of the day)
#   idle    spare cores of the frame (day)        step  minutes between samples      shift  seconds between the clocks of the pool and the LPARs
sub analyse
{
    my (%o) = @_;
    my $step = $o{step} // 1;
    my %l = %{ $o{lpars} };
    my ($from, $to) = ($FIRST * 86400, ($FIRST + $DAYS) * 86400);
    local $DAY = sub
    {
        my ($d) = @_;
        my $i = $d - $FIRST;
        my (%cpu, %pool, %frame);
        for (my $m = 0; $m < 1440; $m += $step)
        {
            my $at = $d * 86400 + 60 * $m;
            my $full = $ten->($i, $m);
            my $busy = 0;
            foreach my $vm (sort keys %l)
            {
                my $c = $full ? (ref($l{$vm}{full}) ? $l{$vm}{full}->($i) : $l{$vm}{full}) : 0.3;
                next unless (defined $c);                        # no sample of it
                $cpu{$vm}{$at} = [ 1, $c, 1, 0.95 * $c ] unless ($l{$vm}{unseen} && $full);
                my $in = $l{$vm}{pools} ? (grep { $_->[0] == 7 && $i >= $_->[1] && $i < $_->[2] } @{ $l{$vm}{pools} }) : 1;
                $busy += $c if ($in);
            }
            $busy += ref($o{hidden}) ? $o{hidden}->($i) : $o{hidden} if ($full && $o{hidden});
            $pool{7}{ $at + ($o{shift} // 0) } = { value => $busy, size => $o{size} };
            $frame{ $at + ($o{shift} // 0) } = { idle => ($o{idle} ? $o{idle}->($i) : 40), size => 128 };
        }
        return { cpu => \%cpu, pool => \%pool, frame => \%frame };
    };
    my @here = grep { ($l{$_}{row} // 1) } sort keys %l;
    my @t = map { { vm => $_, pool => 7, population => 'none', profiles => ['G3-95W15'], from => ($FIRST + ($l{$_}{since} // 0)) * 86400, to => $to, entitlement => $l{$_}{ec}, vp => $l{$_}{vp},
                    capped => ($l{$_}{capped} // 0), ceiling => $o{size}, thresholds => [], runs => [], daily => {} } } grep { !$l{$_}{capped} } @here;
    push @t, map { { vm => $_, pool => (($l{$_}{row} // 1) ? 7 : 3), population => 'none', profiles => ['G3-95W15'], from => $to - 60, to => $to, entitlement => $l{$_}{ec}, vp => $l{$_}{vp},
                     capped => 1, ceiling => $o{size}, thresholds => [], runs => [], daily => {} } } grep { $l{$_}{capped} || !($l{$_}{row} // 1) } sort keys %l;
    my $state = sub { my ($p, $a, $b) = @_; return { start_epoch => ($FIRST + $a) * 86400, end_epoch => ($FIRST + $b) * 86400 - 1, metadata => { pool_id => $p } }; };
    my %states = map { my $x = $l{$_}; ($_ => [ $x->{pools} ? (map { $state->(@$_) } @{ $x->{pools} }) : defined $x->{since} ? ($state->(7, 0, $x->{since}), $state->(7, $x->{since}, $DAYS))
                                              : $state->(7, 0, $DAYS) ]) } keys %l;
    my $counts = UUT::_exposure_evaluate_window({}, {}, \@t, $from, $to, \%states);
    my $use = UUT::_pool_use_findings($counts->{poolUse}, \@t);
    my $rows = [ map { my $x = $l{$_}; my ($ce, $cv) = @{ $x->{cycle} // [ $x->{ec}, $x->{vp} ] }; my ($te, $tv) = @{ $x->{target} // [ $ce, $cv ] };
                       { Vm => $_, Capped => (exists $x->{capped} ? $x->{capped} : 0), Current => $x->{ec}, InstalledVP => $x->{vp}, Cycle => $ce, CycleVP => $cv, Proposed => $te, TargetVP => $tv } } @here ];
    my $need = sub { my ($k) = @_; my $sum = sum(map { $_->{$k} } @$rows); return ($sum > $o{size}) ? int($sum + 0.999) : $o{size}; };
    my $structural = { PoolId => 7, Ceiling => $o{size}, Members => $rows, RequiredMax => $need->('Proposed'), RequiredMaxCycle => $need->('Cycle') };
    my $report = UUT::_pool_use_report(undef, $use, [ $structural ]);
    my $record = UUT::_pool_use_record($use, $report->{Trials})->{7};
    my $v = UUT::_pool_verdict({ Default => 0, Pool => 7, Maximum => $o{size}, MinCurrentCycle => $structural->{RequiredMaxCycle}, MinFull => $structural->{RequiredMax},
                                 CurrentCycle => sum(map { $_->{Cycle} } @$rows), Full => sum(map { $_->{Proposed} } @$rows), Use => $record });
    return { use => $use->{7}, trial => $report->{Trials}{7}, record => $record, verdict => $v, structural => $structural, outcome => ($record->{increase} // {})->{outcome},
             actions => join(' ', @{ $report->{Actions} }), observed => join(' ', @{ $report->{Observed} }), notes => join(' ', values %{ $report->{Members} // {} }), members => $report->{Members} // {},
             all => join(' ', @{ $report->{Actions} }, @{ $report->{Observed} }, values %{ $report->{Members} // {} }, map { @$_ } values %{ $report->{PoolLines} // {} }) };
}
sub withheld
{
    my ($r, $what) = @_;
    ok(!$r->{trial} && !$r->{notes} && !$r->{record}{trial}, "$what: no trial, in the report, the actions of the LPARs or the saved plan");
    unlike(join(' ', $r->{all}, $r->{verdict}{verdict}, $r->{verdict}{reason}), qr/trial/i, "$what: and no word of one");
}

# --- The VPs of the LPARs below, equal to and above the maximum ------------------------------------------------
my $r = analyse(size => 8, lpars => { lpA => { ec => 2, vp => 6, full => 6 }, lpB => { ec => 1, vp => 2, full => 2 } });
is($r->{outcome}, 'cannotHelp', 'VPs equal to the maximum (6 + 2 = 8): a higher one releases nothing');
withheld($r, 'equal');
like($r->{observed}, qr/^Pool 7 was at its maximum of 8 in 180 minutes .* on 6 days, last on 2026-09-07, with busy work above entitlement on 2 LPARs in their profile hours \(lpA, lpB\)\. A higher maximum alone would release nothing: the LPARs analysed account for the use of the pool \(in 100% of those observations\), and with their VPs \(a capped LPAR: its entitlement\) they can use at most 8 cores now and 8 with this cycle's changes\. Review their VPs first\.$/,
     'the observation stands, with the reason');
is_deeply([ @{ $r->{verdict} }{qw(verdict short change)} ], [ 'Hold', 'a higher maximum alone would release nothing', undef ], 'the verdict is Hold');
like($r->{verdict}{reason}, qr/^At its maximum of 8 in 180 minutes on 6 days, last on 2026-09-07, with busy work above entitlement on 2 LPARs in their profile hours\. A higher maximum alone would release nothing:/, 'with the evidence and its last day');
is($r->{record}{verdict}, 'noTrial', 'the saved plan: full with recurring pressure, no trial');
is_deeply([ map { $_->{vm} } @{ $r->{record}{increase}{pressured} } ], [qw(lpA lpB)], 'and which LPARs were pressured');
$r = analyse(size => 8, lpars => { lpA => { ec => 2, vp => 5, full => 5 }, lpB => { ec => 1, vp => 2, full => 2.9 } });
is($r->{outcome}, 'cannotHelp', 'VPs below the maximum (5 + 2, measured to 7.9): none');
$r = analyse(size => 8, lpars => { lpA => { ec => 2, vp => 6, full => 4 }, lpB => { ec => 2, vp => 6, full => 4 } });
is($r->{outcome}, 'possible', 'VPs above the maximum: the trial stands');
is_deeply($r->{trial}, { from => 8, to => 9, lpars => [qw(lpA lpB)] }, 'unchanged, from 8 to 9');
is($r->{members}{lpA}, "Pool 7 was at its maximum with this LPAR's busy work above its entitlement on 180 minutes over 6 days: a trial increase of the pool to 9 is recommended.", 'the sentence of the LPAR is as before');
is($r->{verdict}{verdict} . ' | ' . $r->{verdict}{prerequisites}, 'Trial raise | Re-measure after the change; check licensing.', 'the verdict too');

# --- One LPAR at its own limit, another with room --------------------------------------------------------------
$r = analyse(size => 8, lpars => { lpA => { ec => 2, vp => 4, full => 4 }, lpB => { ec => 2, vp => 6, full => 4 } });
ok($r->{trial}, 'lpA runs at its 4 VPs, lpB could use 2 more: the trial stands');
$r = analyse(size => 8, lpars => { lpA => { ec => 2, vp => 6, full => 5.95 }, lpB => { ec => 1, vp => 3, full => 2.05 } });
ok($r->{trial}, 'near a VP limit is not taken for exhaustion: one VP beyond the maximum is enough');

# --- Capped LPARs, and a single one ----------------------------------------------------------------------------
$r = analyse(size => 8, lpars => { lpA => { ec => 2, vp => 5, full => 5 }, lpC => { ec => 3, vp => 8, capped => 1, full => 3 } });
is_deeply([ $r->{outcome}, $r->{record}{increase}{reach}{installed} ], [ 'cannotHelp', 8 ], 'a capped LPAR can use its entitlement (3), not its 8 VPs');
withheld($r, 'capped');
$r = analyse(size => 8, lpars => { lpA => { ec => 2, vp => 5, full => 5 }, lpC => { ec => 3, vp => 8, full => 3 } });
ok($r->{trial}, 'the same LPAR uncapped: a trial');
$r = analyse(size => 8, lpars => { lpA => { ec => 2, vp => 5, full => 5 }, lpC => { ec => 3, vp => 8, capped => undef, full => 3 } });
is($r->{outcome}, 'unverified', 'its mode not known: nothing is concluded');
like($r->{actions}, qr/the capped mode, the entitlement or the VPs of lpC are not known/, 'and the planner is asked');
$r = analyse(size => 4, lpars => { lpA => { ec => 1, vp => 4, full => 4 } });
is($r->{outcome}, 'cannotHelp', 'a single LPAR whose VPs equal the maximum');
$r = analyse(size => 4, lpars => { lpA => { ec => 1, vp => 8, full => 4 } });
ok($r->{trial}, 'a single LPAR with more VPs: a trial');

# --- What this cycle changes -----------------------------------------------------------------------------------
$r = analyse(size => 8, lpars => { lpA => { ec => 2, vp => 6, full => 6, cycle => [ 2, 7 ] }, lpB => { ec => 1, vp => 2, full => 2 } });
is($r->{outcome}, 'withCycle', 'this cycle adds a VP: the trial can help, after that');
ok($r->{trial}, 'so it is given');
like($r->{actions}, qr/A trial, not a measured requirement\. It can help only after this cycle's change of lpA \(6 to 7 VPs\): as installed, the LPARs of the pool can use no more than 8 cores\. Make that change first\. Check licensing\.$/, 'the prerequisite is stated');
like($r->{members}{lpB}, qr/a trial increase of the pool to 9 is recommended after this cycle's VP and entitlement changes in the pool\.$/, 'in the action of the LPARs too');
like($r->{verdict}{prerequisites}, qr/^It can help only after this cycle's change of lpA \(6 to 7 VPs\)/, 'and in cycle-pools.csv');
$r = analyse(size => 8, lpars => { lpA => { ec => 2, vp => 5, full => 5 }, lpC => { ec => 3, vp => 8, capped => 1, full => 3, cycle => [ 4, 8 ] } });
like($r->{actions}, qr/after this cycle's change of lpC \(3 to 4 entitlement\)/, 'a capped LPAR: its entitlement is the change');
$r = analyse(size => 8, lpars => { lpA => { ec => 2, vp => 7, full => 6, cycle => [ 2, 6 ] }, lpB => { ec => 1, vp => 2, full => 2 } });
is($r->{outcome}, 'notAfterCycle', 'this cycle takes the VP away that could have used it');
withheld($r, 'not after the cycle');
$r = analyse(size => 8, lpars => { lpA => { ec => 2, vp => 6, full => 6, target => [ 4, 9 ] }, lpB => { ec => 1, vp => 2, full => 2 } });
is($r->{outcome}, 'cannotHelp', 'only the target VPs are wider: not this cycle');
like($r->{observed}, qr/with this cycle's changes\. It would help only together with an increase this cycle leaves for later: lpA \(6 to 9 VPs\), with which they could use 11\. Decide on the two together, and raise the maximum before applying that increase\.$/,
     'the two are named together: neither waits for the other');
unlike($r->{observed}, qr/Review their VPs first/, 'and no order the action of the LPAR contradicts');

# --- An increase the entitlements require ---------------------------------------------------------------------
$r = analyse(size => 8, lpars => { lpA => { ec => 2, vp => 6, full => 6, cycle => [ 6, 6 ], target => [ 7, 7 ] }, lpB => { ec => 1, vp => 2, full => 2, cycle => [ 2, 2 ], target => [ 2, 2 ] } });
is_deeply([ $r->{verdict}{verdict}, $r->{verdict}{proposed} ], [ 'Raise', 9 ], 'the increase the entitlements require is not suppressed');
like($r->{observed}, qr/The pool increase its members' entitlements require covers this; re-measure after it\./, 'and covers the pressure as before');

# --- Who uses the pool is not established -----------------------------------------------------------------------
$r = analyse(size => 8, lpars => { lpA => { ec => 2, vp => 3, full => 3 }, lpB => { ec => 1, vp => 2, full => 2 } }, hidden => 3);
is($r->{outcome}, 'unverified', 'the LPARs analysed account for 5 of 8 cores: another one uses the pool');
withheld($r, 'not accounted for');
like($r->{actions}, qr/Before any increase, confirm on the HMC which LPARs use the pool, with their VPs and capped mode: the LPARs analysed can use at most 5 cores now and 5 with this cycle's changes, and account for the use of the pool in only 0% of those observations \(in the others the difference averages \+3\.00 cores\)\. An LPAR that is not analysed, one that moved, or samples that do not match can be the reason\. Whether a higher maximum would help is not known\.$/,
     'an action: confirm the LPARs first');
unlike($r->{all}, qr/would release nothing/, 'it is not said that none could benefit');
is($r->{verdict}{verdict}, 'Not assessed', 'the verdict: not assessed');
$r = analyse(size => 8, lpars => { lpA => { ec => 2, vp => 6, full => 4, unseen => 1 }, lpB => { ec => 1, vp => 2, full => 4 } });
is($r->{outcome}, 'unverified', 'an LPAR without samples in those minutes: not accounted for');
$r = analyse(size => 8, lpars => { lpA => { ec => 2, vp => 6, full => 6 }, lpB => { ec => 1, vp => 2, full => sub { $_[0] == 5 ? 0.5 : 2 } } }, hidden => sub { $_[0] == 5 ? 1.5 : 0 });
is_deeply([ $r->{outcome}, $r->{record}{increase}{accountedShare} ], [ 'unverified', 0.8333 ], 'accounted for on 5 days of 6: not enough');
# The sum of the VPs alone proves nothing: 9 VPs of the LPARs known is enough for a trial, whoever else there is.
$r = analyse(size => 8, lpars => { lpA => { ec => 2, vp => 6, full => 3 }, lpB => { ec => 1, vp => 3, full => 2 } }, hidden => 3);
ok($r->{trial}, 'the LPARs known could use more than the maximum: a trial, with another LPAR or without');

# --- LPARs that changed or moved ------------------------------------------------------------------------------
$r = analyse(size => 8, lpars => { lpA => { ec => 2, vp => 6, full => 6, since => 3 }, lpB => { ec => 1, vp => 2, full => 2 } });
is_deeply([ $r->{outcome}, $r->{record}{increase}{accountedShare} ], [ 'cannotHelp', 1 ], 'an LPAR reconfigured in the period counts throughout');
$r = analyse(size => 8, lpars => { lpA => { ec => 2, vp => 6, full => 6, row => 1 }, lpB => { ec => 1, vp => 2, full => sub { $_[0] < 3 ? 0 : 2 } },
                                   lpM => { ec => 1, vp => 4, full => 2, row => 0, pools => [ [ 7, 0, 3 ], [ 3, 3, 6 ] ] } });
is_deeply([ $r->{outcome}, $r->{record}{increase}{accountedShare} ], [ 'cannotHelp', 1 ], 'an LPAR that moved to another pool: what it used here is known, and its VPs count no more');
$r = analyse(size => 8, lpars => { lpA => { ec => 2, vp => 6, full => 6 }, lpB => { ec => 1, vp => 2, full => sub { $_[0] < 3 ? 0 : 2 } } }, hidden => sub { $_[0] < 3 ? 2 : 0 });
is($r->{outcome}, 'unverified', 'one that left the frame and is not analysed: to be confirmed');

# --- The frame -------------------------------------------------------------------------------------------------
$r = analyse(size => 8, lpars => { lpA => { ec => 2, vp => 6, full => 4 }, lpB => { ec => 2, vp => 6, full => 4 } }, idle => sub { 0 });
is($r->{outcome}, 'frame', 'the frame had no spare cores in any of those minutes');
withheld($r, 'frame short');
like($r->{actions}, qr/The frame had no spare cores in any of those observations, so a higher pool maximum alone would have released nothing: review the shared capacity of the frame first\.$/, 'an action on the frame');
$r = analyse(size => 8, lpars => { lpA => { ec => 2, vp => 6, full => 4 }, lpB => { ec => 2, vp => 6, full => 4 } }, idle => sub { $_[0] ? 40 : 0 });
ok($r->{trial}, 'in some of them only: the trial stands');
like($r->{actions}, qr/The frame had no spare cores in 30 of those minutes: check the frame's capacity as well\.$/, 'with the remark it had');

# --- Coarse samples on clocks that do not agree ---------------------------------------------------------------
$r = analyse(size => 8, step => 5, shift => 120, lpars => { lpA => { ec => 2, vp => 6, full => 6 }, lpB => { ec => 1, vp => 2, full => 2 } });
is_deeply([ $r->{outcome}, $r->{record}{increase}{accountedShare} ], [ 'cannotHelp', 1 ], 'five-minute samples two minutes apart are matched by interval');

# --- Saved decisions ------------------------------------------------------------------------------------------
my $v = UUT::_pool_verdict({ Default => 0, Pool => 7, Maximum => 8, MinCurrentCycle => 3, MinFull => 3, Use => { observed => 100, atMaximum => { minutes => 20, days => 2, longest => 20 },
                             verdict => 'trial', trial => { from => 8, to => 9, lpars => ['lpA'] } } });
is($v->{verdict}, 'Trial raise', 'a plan saved before this rule keeps its decision');

SKIP:
{
    skip 'this build has no assessment at finalisation', 9 unless (defined &UUT::_cycle_finalise_trials);
    my $plan = sub
    {
        my ($r) = @_;
        return { reporting => { poolUse => { 7 => $r->{record} } }, members => { map { ($_ => { published => { trialNote => $r->{members}{$_} } }) } qw(lpA lpB) } };
    };
    my $with = sub { my ($r, $vm, %c) = @_; my %s = %{ $r->{structural} }; $s{Members} = [ map { { %$_, ($_->{Vm} eq $vm ? %c : ()) } } @{ $s{Members} } ]; return [ \%s ]; };
    # lpB is a standby whose pair is set at the finalisation: 3 VPs in the analysis, 2 in the end.
    my $then = analyse(size => 8, lpars => { lpA => { ec => 2, vp => 6, full => 6 }, lpB => { ec => 1, vp => 2, full => 2, cycle => [ 1, 3 ] } });
    ok($then->{trial}, 'analysis: a trial that waits for the third VP of lpB');
    my $final = $plan->($then);
    my $changed = UUT::_cycle_finalise_trials($final, $with->($then, 'lpB', CycleVP => 2, TargetVP => 2));
    is_deeply([ map { "$_->{pool} $_->{before} $_->{after}" } @$changed ], [ '7 withCycle cannotHelp' ], 'finalised at 2 VPs: withdrawn');
    my $use = $final->{reporting}{poolUse}{7};
    ok(!$use->{trial} && $use->{verdict} eq 'noTrial' && $use->{increase}{analysed} eq 'withCycle', 'the final plan holds no trial, and what the analysis found');
    ok(!(grep { defined $_->{published}{trialNote} } values %{ $final->{members} }), 'nor does the action of any LPAR');
    like($changed->[0]{text}, qr/^the trial increase of its maximum is withdrawn on the final figures\. A higher maximum alone would release nothing:/, 'the reason is given');
    # The other way round.
    $then = analyse(size => 8, lpars => { lpA => { ec => 2, vp => 6, full => 6 }, lpB => { ec => 1, vp => 2, full => 2 } });
    $final = $plan->($then);
    $changed = UUT::_cycle_finalise_trials($final, $with->($then, 'lpB', CycleVP => 4, TargetVP => 4));
    is_deeply($final->{reporting}{poolUse}{7}{trial}, { from => 8, to => 9, lpars => [qw(lpA lpB)] }, 'finalised at 4 VPs: a trial, after that change');
    like($final->{members}{lpA}{published}{trialNote}, qr/a trial increase of the pool to 9 is recommended after this cycle's VP and entitlement changes/, 'in the actions too');
    my $text = "x\n" . ('=' x 70) . "\nRecommended Actions (planning profile of each LPAR)\n" . ('=' x 70) . "\n  1. Pool 17 (other): trial increase of it.\n\n  Observed (no action):\n"
             . "    - Pool 7 (pool7) was at its maximum of 8 in 180 minutes,\n      last on 2026-09-07.\n    - Pool 8 (p) was at its maximum.\n\n" . ('=' x 70) . "\nNext\n";
    my $now = UUT::_cycle_finalised_trials($text, $changed);
    like($now, qr/      last on 2026-09-07\.\n      Superseded at the finalisation of the planning cycle: a trial increase of its maximum from 8\n      to 9 is now recommended .*?    - Pool 8/s, 'the entry of the rationale says what holds now');
    # A plan saved without the assessment, and final figures that change nothing.
    delete $then->{record}{increase};
    is_deeply(UUT::_cycle_finalise_trials($plan->($then), $with->($then, 'lpB', CycleVP => 9)), [], 'an earlier plan keeps its decision');
}

# --- The burst check says that it counts runs with room in the pool --------------------------------------------
{
    my $pair = sub { return { Ent => 5.82, VP => 6, Status => 'INCREASE' }; };
    my $ctx = { current_ent => 2, current_vp => 6, capped => 0, mode => 'shared', role => '', pool_id => 7, pool_size => 8 };
    my %ev = (assessable => 1, installedVPs => 6, days => 0, runs => 0, minutes => 0, longest => 0, nearMinutes => 900, nearBusy => 0.95, referenceBusy => 0.80, poolFullMinutes => 900, poolObservedMinutes => 900);
    my $p = $pair->();
    UUT::_burst_vp_step($p, { %ev, verdict => 'corroborates' }, $ctx);
    like($p->{BurstText}, qr/its busy CPU \(PhysB\) reached 90% of 6 VPs for 5 minutes or more, with room in the pool, on no day \(2 needed\): the VP increase stays for review\.$/, 'full pool: what was absent is a run with room in it');
    is_deeply([ @{$p}{qw(Ent VP)}, $p->{Burst}{outcome} ], [ 5.82, 6, 'review' ], 'the outcome is as before');
    $p = $pair->();
    UUT::_burst_vp_step($p, { %ev, verdict => 'lightly', nearBusy => 0.5, poolFullMinutes => 0 }, $ctx);
    like($p->{BurstText}, qr/and it was not saturated for 5 minutes or more, with room in the pool, on 2 days: another VP is unlikely to add useful work\.$/, 'open pool, lightly busy: the same condition');
    $p = $pair->();
    UUT::_burst_vp_step($p, { %ev, verdict => 'corroborates', days => 3, runs => 3, minutes => 90, longest => 30, poolFullMinutes => 0 }, $ctx);
    like($p->{BurstText}, qr/reached 90% of 6 VPs for 5 minutes or more on 3 days \(90 minutes, longest 30\), with room in the pool/, 'open pool, saturated: as before');
}

done_testing();
