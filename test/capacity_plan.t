#!/usr/bin/env perl
# ==============================================================================
# TEST FILE: test/capacity_plan.t
# PURPOSE:   The Seasonal Capacity Plan (v10 C6), extracted from nfit-profile:
#            _capacity_plan_pair, _capacity_plan_pools, _capacity_plan_event_days,
#            _capacity_plan_calendar, _capacity_plan_time_basis,
#            _capacity_plan_member_figures, _capacity_plan_step_limit,
#            _capacity_plan_build, _capacity_plan_lines. The cases follow the
#            worked example of the design note (rules P1-P10):
#              - the planned pair keeps what is installed where the event needs
#                less, and is made valid before additions and pool totals are
#                taken from it; what validity adds is kept apart from demand;
#              - a pool on the planned entitlements, its maximum in whole units;
#              - overlaps from the calendar; combined only where this run's
#                forecast took in the other event's multiplier; events on the
#                same days are alternatives;
#              - VIOS pairs on the pair figure; PowerHA stated as not assessed;
#              - the normal plan compared only; an increase never hides an
#                unresolved dependency.
# USAGE:     perl test/capacity_plan.t   (or through dev/run-tests)
# ==============================================================================
use strict;
use warnings;
use Test::More;
use File::Temp qw(tempdir);
use File::Spec;

my $SRC = $ENV{NFIT_PROFILE} or die "NFIT_PROFILE not set\n";
open my $fh, '<', $SRC or die "cannot read $SRC: $!\n";
my $src = do { local $/; <$fh> };
close $fh;
my $code = "package UUT; use Scalar::Util qw(looks_like_number); use List::Util qw(sum0 max min); use JSON; use File::Spec;\n"
         . "use Time::Piece; use Time::Seconds; use File::Basename qw(basename);\n"
         . "our \$FLOAT_EPSILON = 1e-9; our \$MIN_ENT_PER_VP = 0.05; our \$STRUCTURAL_ENT_TOLERANCE = 0.005;\n";
foreach my $name (qw(_safe_dig _rationale_wrap add_months days_in_month _get_recurring_monthly_period determine_event_period _explicit_event_windows
                     _detect_concurrent_events_strict _event_windows_between _events_linked_as_alternatives _parse_day_of_week _capacity_plan_pair _capacity_plan_pools _capacity_plan_event_days
                     _capacity_plan_calendar _capacity_plan_time_basis _capacity_plan_member_figures _capacity_plan_step_limit
                     _processor_mode _structural_shown_value _plain_day _last_sampled_text _event_changes_marks _seasonal_frame_count_lines _event_historic_lines _capacity_plan_build _capacity_plan_frame_lines _event_withheld_lines _capacity_plan_lines _selection_combination))
{
    $src =~ /^(sub \Q$name\E\s*\{.*?^\})/ms or die "could not extract $name\n";
    $code .= "$1\n";
}
eval "$code 1;" or die "harness eval failed: $@\n";

# -- P1-P3: the planned pair --------------------------------------------------------------
my $p = UUT::_capacity_plan_pair(2.00, 4, 2.60, 4);
is_deeply([ @{$p}{qw(Ent VP AddEnt AddVP WorkloadEnt WorkloadVP WidthVP PlatformEnt)} ], [ 2.6, 4, 0.6, 0, 0.6, 0, 0, 0 ],
          'entitlement only: +0.60, VPs kept');
$p = UUT::_capacity_plan_pair(1.60, 2, 1.50, 3);
is_deeply([ @{$p}{qw(Ent VP AddEnt AddVP WorkloadEnt WorkloadVP)} ], [ 1.6, 3, 0, 1, 0, 1 ],
          'enough entitlement, too few VPs: +1 VP, entitlement retained');
$p = UUT::_capacity_plan_pair(2.00, 4, 1.40, 3);
is_deeply([ @{$p}{qw(Ent VP AddEnt AddVP)} ], [ 2, 4, 0, 0 ], 'already large enough: installed retained, nothing cut');
is_deeply([ @{$p}{qw(EventEnt EventVP)} ], [ 1.4, 3 ], 'the lower event requirement is kept beside the retained pair');
$p = UUT::_capacity_plan_pair(1.00, 1, 1.50, 1);
is_deeply([ @{$p}{qw(Ent VP AddVP WorkloadVP WidthVP)} ], [ 1.5, 2, 1, 0, 1 ],
          'retained VPs too few for the raised entitlement: VPs rise to carry it, apart from the workload');
$p = UUT::_capacity_plan_pair(0.20, 2, 0.15, 5);
is_deeply([ @{$p}{qw(Ent VP AddEnt WorkloadEnt PlatformEnt AddVP)} ], [ 0.25, 5, 0.05, 0, 0.05, 3 ],
          'retained entitlement below 0.05 per VP: raised to the PowerVM minimum, shown apart from demand');
$p = UUT::_capacity_plan_pair(1.00, 2, 1.20, undef);
is($p->{VP}, 2, 'an event requirement without a VP figure keeps the installed VPs');
ok(!defined UUT::_capacity_plan_pair(undef, 2, 1.2, 2) && !defined UUT::_capacity_plan_pair(1, 2, undef, 2),
   'no plan without an installed pair or an event entitlement');

# -- P5: pools on the planned entitlements --------------------------------------------------
my $pools = UUT::_capacity_plan_pools([
    { vm => 'DB01', pool_id => 7, pool_cpu => 7, ent => 2.60 }, { vm => 'APP02', pool_id => 7, pool_cpu => 7, ent => 1.50 },
    { vm => 'OTH', pool_id => 7, pool_cpu => 7, ent => 3.30 }, { vm => 'ERP05', pool_id => 9, pool_cpu => 3, ent => 3.10 },
    { vm => 'DEF', pool_id => 0, pool_cpu => 32, ent => 9 } ]);
is(scalar(@$pools), 2, 'the default pool is not assessed here');
is_deeply([ @{ $pools->[0] }{qw(PoolId Planned Verdict RequiredMax)} ], [ 7, 7.4, 'raise', 8 ], 'pool 7: 7.40 against 7 -> at least 8');
is_deeply([ @{ $pools->[1] }{qw(PoolId Planned Verdict RequiredMax)} ], [ 9, 3.1, 'raise', 4 ], 'pool 9: 3.10 against 3 -> at least 4');
$pools = UUT::_capacity_plan_pools([ { vm => 'a', pool_id => 5, pool_cpu => 7, ent => 4.00 }, { vm => 'b', pool_id => 5, pool_cpu => 7, ent => 3.00 } ]);
is($pools->[0]{Verdict}, 'fits', 'exactly the maximum fits');
$pools = UUT::_capacity_plan_pools([ { vm => 'a', pool_id => 5, pool_cpu => 3, ent => 2.80, relied => 0.50 } ]);
is_deeply([ @{ $pools->[0] }{qw(Verdict Requirement RequiredMax)} ], [ 'borrowing', 3.3, 4 ], 'only the borrowing relied on exceeds it');
$pools = UUT::_capacity_plan_pools([ { vm => 'a', pool_id => 5, pool_cpu => 3, ent => 1 }, { vm => 'b', pool_id => 5, pool_cpu => 4, ent => 1 } ]);
is($pools->[0]{Verdict}, 'unknown', 'members disagreeing on the maximum: not assessed');
$pools = UUT::_capacity_plan_pools([ { vm => 'a', pool_id => 5, pool_cpu => 1, ent => 0.25, platform => 0.05 }, { vm => 'b', pool_id => 5, pool_cpu => 1, ent => 0.80 } ]);
is_deeply([ @{ $pools->[0] }{qw(Verdict Platform RequiredMax)} ], [ 'raise', 0.05, 2 ], 'the PowerVM minimum is carried in the pool total and named');

# -- P6/P7: the event calendar -------------------------------------------------------------
my %config = (
    Global => { min_history_days => 1 },
    'month-end-adaptive'   => { model => 'adaptive_peak', source_event => 'month-end-predictive' },
    'month-end-predictive' => { model => 'predictive_peak', period => 'monthly', day_of_period => -1, duration_days => 7 },
    'month-end-strategic'  => { model => 'multiplicative_seasonal', period => 'monthly', day_of_period => -1, duration_days => 7, fallback_event => 'month-end-predictive' },
    'black-friday'         => { model => 'multiplicative_seasonal', dates => '2025-11-21:2025-11-28, 2026-11-20:2026-11-27' },
    'payday'               => { model => 'multiplicative_seasonal', dates => '2026-11-15', duration_days => 3 },
    'quarter-end'          => { model => 'multiplicative_seasonal', period => 'monthly', day_of_period => -1, duration_days => 3 },
);
my $cal = UUT::_capacity_plan_calendar('month-end-adaptive', '2026-11-24', '2026-11-30', \%config);
is_deeply([ sort @{ $cal->{Alternatives} } ], [ 'month-end-predictive', 'month-end-strategic' ],
          'other forecasts of the same days are alternatives, not overlaps');
is_deeply([ map { [ @{$_}{qw(event start end overlapStart overlapEnd)} ] } @{ $cal->{Overlaps} } ],
          [ [ 'black-friday', '2026-11-20', '2026-11-27', '2026-11-24', '2026-11-27' ], [ 'quarter-end', '2026-11-28', '2026-11-30', '2026-11-28', '2026-11-30' ] ],
          'overlaps from the calendar with their own days and the shared days');
# v10 D-036: an event on the same days that nothing links to this one is a distinct event, so an overlap, marked as on the same dates.
$cal = UUT::_capacity_plan_calendar('month-end-adaptive', '2026-11-24', '2026-11-30', { %config, 'payroll-close' => { model => 'multiplicative_seasonal', period => 'monthly', day_of_period => -1, duration_days => 7 } });
is_deeply([ map { [ $_->{event}, $_->{sameDates} // 0 ] } grep { $_->{event} eq 'payroll-close' } @{ $cal->{Overlaps} } ], [ [ 'payroll-close', 1 ] ],
          'the same dates without a link: an overlap, marked so');
ok(!grep({ $_ eq 'payroll-close' } @{ $cal->{Alternatives} }), 'and not taken as another model of the event');
$cal = UUT::_capacity_plan_calendar('payday', '2026-11-16', '2026-11-16', { payday => $config{payday}, x => { dates => '2026-11-17', duration_days => 2 } });
is_deeply($cal->{Overlaps}, [], 'an event outside the occurrence is not an overlap');
my @days = UUT::_capacity_plan_event_days($config{payday}, Time::Piece->strptime('2026-11-16', '%Y-%m-%d'), Time::Piece->strptime('2026-11-16', '%Y-%m-%d'));
is_deeply(\@days, [ '2026-11-15', '2026-11-17' ], 'a single date runs for duration_days');

# -- P4: the time basis ---------------------------------------------------------------------
my $dir = tempdir(CLEANUP => 1);
my $write = sub { open my $m, '>', File::Spec->catfile($dir, '.nfit.cache.manifest') or die; print {$m} @_; close $m };
$write->("cache_build_status: success\nstaged_by: nfit-stage-influxdb.py v1.9\n");
is_deeply(UUT::_capacity_plan_time_basis($dir), { Basis => 'UTC', Verified => 1 }, 'InfluxDB-staged data: UTC');
$write->("cache_build_status: success\nbuild_timestamp: 2026-11-01T10:00:00+0200\n");
is(UUT::_capacity_plan_time_basis($dir)->{Verified}, 0, 'NMON-staged data: not verified');
is(UUT::_capacity_plan_time_basis(File::Spec->catdir($dir, 'none'))->{Basis}, 'not confirmed', 'no manifest: not confirmed');

# -- the worked example ---------------------------------------------------------------------
sub member
{
    my ($ient, $ivp, $profile, $ent, $vp, $cent, $cvp, %extra) = @_;
    return { installedEntitlement => $ient, installedVPs => $ivp, planningProfile => $profile,
             profiles => { $profile => { entitlement => $ent, recommendedVPs => $vp,
                                         currentCycle => { entitlement => $cent, VPs => $cvp, binding => $extra{binding} // [] } } },
             (defined $extra{role} ? (role => $extra{role}) : ()) };
}
my %members = (
    DB01  => member(2.00, 4, 'G1', 2.60, 4, 2.60, 4),
    APP02 => member(1.50, 3, 'G3', 1.30, 3, 1.30, 3),
    BAT04 => member(1.60, 2, 'B3', 1.50, 3, 1.60, 2),
    ERP05 => member(2.40, 4, 'G2', 3.10, 4, 3.00, 4, binding => [ 'POOL_SIZE' ]),
    WEB03 => member(2.00, 4, 'G3', 1.40, 3, 1.40, 3),
    OTH   => member(3.30, 4, 'G3', 3.30, 4, 3.30, 4),
    vios1 => member(1.00, 2, 'P', 1.20, 2, 1.20, 2, role => { type => 'viosPair', profile => 'P', partners => [ 'vios2' ],
                                                               targetEntitlement => 1.50, targetVPs => 2, entitlement => 1.50, VPs => 2 }),
    vios2 => member(1.00, 2, 'P', 1.10, 2, 1.10, 2, role => { type => 'viosPair', profile => 'P', partners => [ 'vios1' ],
                                                               targetEntitlement => 1.50, targetVPs => 2, entitlement => 1.50, VPs => 2 }),
    DBHA  => member(0.50, 2, 'G3', 0.30, 1, 0.30, 1),
);
my %configuration = (DB01 => { pool_id => 7, pool_cpu => 7 }, APP02 => { pool_id => 7, pool_cpu => 7 }, OTH => { pool_id => 7, pool_cpu => 7 },
                     ERP05 => { pool_id => 9, pool_cpu => 3 }, BAT04 => { pool_id => 0, pool_cpu => 32 }, WEB03 => { pool_id => 0, pool_cpu => 32 },
                     vios1 => { pool_id => 0, pool_cpu => 32 }, vios2 => { pool_id => 0, pool_cpu => 32 }, DBHA => { pool_id => 0, pool_cpu => 32 });
my $normal = { Status => 'matching', Snapshot => 'n.json', Record => { members => {
    APP02 => member(1.50, 3, 'G3', 1.20, 3, 1.20, 3), DB01 => member(2.00, 4, 'G1', 2.70, 4, 2.70, 4) } } };
my $bf = { Status => 'matching', Snapshot => 'b.json', Record => { members => {
    DB01 => { %{ member(2.00, 4, 'G1', 2.40, 4, 2.40, 4) }, capacityPlan => { combinedEvents => [] } } } } };
my %ctx = (event => 'month-end-adaptive', start => '2026-11-24', end => '2026-11-30', timeBasis => { Basis => 'UTC', Verified => 1 },
           vmOrder => [ qw(DB01 APP02 BAT04 ERP05 WEB03 OTH vios1 vios2 DBHA) ], configuration => \%configuration,
           calendar => { Overlaps => [ { event => 'black-friday', start => '2026-11-20', end => '2026-11-27', overlapStart => '2026-11-24', overlapEnd => '2026-11-27' } ],
                         Alternatives => [ 'month-end-predictive' ] },
           references => { 'black-friday' => $bf }, normal => $normal, normalModel => 'hybrid-state-decay',
           clusters => [ [ 'DB01', 'DBHA' ] ], combined => {}, windowPlan => { Members => {} }, roleBinding => {},
           evidence => { DB01 => 'the run queue is implausibly high (XRQ); find its cause', WEB03 => 'x' },
           standbyPolicy => { DB01 => 0.10, DBHA => 0.10 });
my $plan = UUT::_capacity_plan_build(\%members, \%ctx);
my %row = map { ($_->{vm} => $_) } @{ $plan->{Rows} };

is_deeply([ $row{DB01}{action}, $row{DB01}{pair}{Ent}, $row{DB01}{pair}{AddEnt} ], [ 'increase', 2.6, 0.6 ], 'DB01: +0.60 ENT');
ok((grep { $_ eq 'overlapping event' } @{ $row{DB01}{unresolved} }) && (grep { $_ eq 'PowerHA role' } @{ $row{DB01}{unresolved} }),
   'an increase does not hide the overlap or the role dependency');
is_deeply([ $row{DB01}{overlaps}[0]{reference}{entitlement}, !!$row{DB01}{overlaps}[0]{combined} ], [ 2.4, '' ],
          'the overlapping event\'s stored requirement is a reference; the combined requirement is not assessed');
is_deeply([ $row{APP02}{action}, $row{APP02}{pair}{Ent}, $row{APP02}{normalConflict}{entitlement} ], [ 'retain', 1.5, 1.2 ],
          'APP02: installed retained; the normal plan\'s 1.20 below the event requirement 1.30 is reported');
ok(!$row{DB01}{normalConflict}, 'a normal plan at or above the event requirement is no conflict');
is_deeply([ @{ $row{BAT04}{pair} }{qw(Ent VP AddVP)}, $row{BAT04}{step}{VP} ], [ 1.6, 3, 1, 2 ],
          'BAT04: +1 VP; this cycle\'s VP step is shown beside it');
is($row{BAT04}{step}{Limit}, 'it adds VPs only to carry the entitlement', 'a VP figure short of the plan without a VP limit is the normal step');
is_deeply([ $row{DB01}{confirm}, @{ $row{DB01}{pair} }{qw(Ent VP)} ], [ 'the run queue is implausibly high (XRQ); find its cause', 2.6, 4 ],
          'an evidence concern marks the increase for confirmation; the full figure stays');
ok((grep { $_ eq 'confirm before the event' } @{ $row{DB01}{unresolved} }) && !defined $row{WEB03}{confirm},
   'confirmation is unresolved beside the increase; nothing to confirm where nothing is added');
ok(!defined $row{BAT04}{confirm}, 'the normal step alone is no evidence concern');
is_deeply([ @{ $row{ERP05}{pair} }{qw(Ent VP)}, @{ $row{ERP05}{step} }{qw(Ent VP)} ], [ 3.1, 4, 3, 4 ],
          'ERP05: the full requirement 3.10 is planned, the step 3.00 shown beside it, never in its place');
is($row{ERP05}{step}{Limit}, "limited by pool 9's maximum (3)", 'the step\'s limit is the pool\'s size');
is_deeply([ $row{WEB03}{action}, @{ $row{WEB03}{pair} }{qw(Ent VP)} ], [ 'retain', 2, 4 ], 'WEB03: already large enough, nothing cut');
is_deeply([ map { [ $row{$_}{pair}{Ent}, $row{$_}{pair}{AddEnt}, $row{$_}{role} ] } qw(vios1 vios2) ],
          [ [ 1.5, 0.5, 'VIOS pair with vios2' ], [ 1.5, 0.5, 'VIOS pair with vios1' ] ], 'the VIOS pair is planned together on its pair figure');
like($row{DBHA}{roleLimitation}, qr/^PowerHA roles are not assessed for events: confirm this node can take over the event allocation of DB01 \(2\.60 \/ 4\)$/,
     'DBHA: PowerHA role not assessed, the peer\'s event allocation named');
is_deeply([ @{ $row{DBHA}{pair} }{qw(Ent VP)} ], [ 0.5, 2 ], 'nothing of a PowerHA node is lowered');
# A fixed standby entitlement is configured for both nodes (B13): the node with an event increase is marked for
# confirmation against that policy, its figure unchanged; the node without an increase is not marked.
like($row{DB01}{roleLimitation}, qr/\[STANDBY_POLICY_CONFIRM\] A fixed standby entitlement of 0\.10 is configured for this node while it is the standby\. The increase is the forecast of its own workload and does not by itself replace that policy: confirm which applies for the event$/,
     'DB01: a seasonal increase on a fixed-policy node is flagged for confirmation');
ok((grep { $_ eq 'standby policy' } @{ $row{DB01}{unresolved} }), 'and listed as unresolved');
is_deeply([ $row{DB01}{pair}{Ent}, $row{DB01}{pair}{AddEnt} ], [ 2.6, 0.6 ], 'its seasonal figure is unchanged');
unlike($row{DBHA}{roleLimitation}, qr/STANDBY_POLICY_CONFIRM/, 'DBHA: no increase, no flag');
my %pool = map { ($_->{PoolId} => $_) } @{ $plan->{Pools} };
is_deeply([ @{ $pool{7} }{qw(Planned RequiredMax)}, @{ $pool{9} }{qw(Planned RequiredMax)} ], [ 7.4, 8, 3.1, 4 ],
          'pools on the retained and increased allocations: 7.40 -> 8, 3.10 -> 4');
like($row{APP02}{poolPrerequisite}, qr/^raise pool 7's maximum to at least 8 first/, 'a retained member carries its pool\'s prerequisite');
is_deeply([ @{ $plan->{Totals} }{qw(Increases AddEnt AddVP Retained)} ], [ 5, 2.3, 1, 4 ], 'increases: 5 LPARs, +2.30, +1 VP');

my $text = join("\n", UUT::_capacity_plan_lines($plan, \%ctx));
(my $flat = $text) =~ s/\s+/ /g;
diag($text) if $ENV{SHOW};          # the worked example's section, for the design note
like($text, qr/Capacity available before the event starts: 24 Nov 2026 00:00 UTC \(the time zone of the collected data\)\./, 'required by the event start, UTC');
like($flat, qr/Pool 7: calculated requirement 7\.40 processing units; raise the pool's maximum to at least 8 \(now 7\)\./, 'pool 7 prerequisite');
like($flat, qr/Pool 9: calculated requirement 3\.10 processing units; raise the pool's maximum to at least 4 \(now 3\)\./, 'pool 9 prerequisite');
like($flat, qr/black-friday \(20 Nov to 27 Nov 2026\) overlaps this occurrence on 24 Nov to 27 Nov 2026; combined requirement not assessed for all 9 LPARs analysed\./,
     'the overlap is unresolved');
like($flat, qr/Each event's own requirement, month-end-adaptive and black-friday \(black-friday from its saved plan on the same data\): DB01 2\.60 and 2\.40\./, 'separate requirements as references');
like($flat, qr/Normal recommendation below the event requirement \(hybrid-state-decay run on the same data; reported only, not changed\):/, 'the conflict heading');
like($flat, qr/APP02: the normal recommendation of 1\.20 \/ 3 is below the event requirement 1\.30 \/ 3 for 24 Nov to 30 Nov 2026\./, 'the conflict, reported only');
like($text, qr/\n    ERP05  2\.40 \/ 4  ->  3\.10 \/ 4   \(\+0\.70 ENT;/, 'ERP05 line, columns kept');
like($flat, qr/ERP05 2\.40 \/ 4 -> 3\.10 \/ 4 \(\+0\.70 ENT; this cycle's recommendation is 3\.00 \/ 4: limited by pool 9's maximum \(3\)\)/, 'ERP05: the step beside the full requirement');
like($flat, qr/BAT04 1\.60 \/ 2 -> 1\.60 \/ 3 \(\+1 VP; entitlement sufficient;/, 'BAT04 line');
like($flat, qr/Other forecasts of the same event days \(for reference; not overlapping events\): month-end-predictive\./, 'alternatives listed');
like($flat, qr/DB01 2\.00 \/ 4 -> 2\.60 \/ 4 \(\+0\.60 ENT; confirm before the event: the run queue is implausibly high \(XRQ\); find its cause\)/,
     'the increase line keeps the figure and asks for confirmation');
like($flat, qr/Of these, 1 LPAR \(\+0\.60 processing units, \+0 VPs\) rests on run-queue readings flagged as doubtful: confirm that increase before the event\. The figures stay in the plan\./,
     'how many additions need confirmation');
like($flat, qr/1 LPAR needs more VPs than this cycle's recommendation adds \(it adds VPs only to carry the entitlement\): prepare the event figure, not this cycle's\./,
     'the normal step is secondary');
like($flat, qr/Already sufficient: 4 LPARs \(APP02, WEB03, OTH, DBHA\)/, 'already sufficient, summarised');
like($text, qr/Post-event allocation is determined by the normal capacity review\.\n*\z/, 'one footer, last');
unlike($text, qr/partition profile|return to|rerun|re-run/i, 'no profile-maximum warning, no return schedule, no rerun date');

# Unverified time basis; a missing normal plan; a combined forecast; borrowing relied on.
$ctx{timeBasis} = { Basis => 'not verified', Verified => 0 };
$ctx{normal} = { Status => 'absent' };
$ctx{combined} = { DB01 => [ 'black-friday' ] };
$ctx{windowPlan} = { Members => { ERP05 => { allowanceWithheld => 1, entitlement => 3.10, borrowingReliedOn => 1.20 } } };
$configuration{ERP05}{pool_cpu} = 4;
$plan = UUT::_capacity_plan_build(\%members, \%ctx);
%row = map { ($_->{vm} => $_) } @{ $plan->{Rows} };
ok($row{DB01}{overlaps}[0]{combined} && !grep({ $_ eq 'overlap' } @{ $row{DB01}{unresolved} }),
   'combined only where this run\'s forecast took in the other event');
%pool = map { ($_->{PoolId} => $_) } @{ $plan->{Pools} };
is_deeply([ @{ $pool{9} }{qw(Verdict Planned Relied Requirement RequiredMax)} ], [ 'borrowing', 3.1, 1.2, 4.3, 5 ],
          'only the borrowing relied on exceeds pool 9');
$text = join("\n", UUT::_capacity_plan_lines($plan, \%ctx));
($flat = $text) =~ s/\s+/ /g;
like($flat, qr/24 Nov 2026 00:00 in the time zone of the collected data\. nFit confirms that time zone \(UTC\) only for data collected through InfluxDB\./, 'an unconfirmed time zone is said so');
like($flat, qr/Normal recommendation \(hybrid-state-decay run\): none saved for this system; not compared\./, 'a missing normal plan is stated');
like($text, qr/Overlaps combined in this forecast:\n\s+black-friday .*\n?.*combined in this forecast for 1 LPAR \(DB01\)\./, 'the combined overlap');
like($flat, qr/combined requirement not assessed for 8 LPARs \(APP02, BAT04, ERP05, WEB03, OTH, vios1, vios2, DBHA\)\./, 'the others stay unresolved');
like($flat, qr/Pool 9: the planned entitlements \(3\.10\) fit the maximum of 4, but with the capacity its LPARs are expected to draw above their entitlement \(1\.20\) the requirement is 4\.30: raise the maximum to at least 5, or accept that this capacity may not be there\./,
     'borrowing-only wording') or diag($text);

# LPARs no longer sampled at the analysis end (28 December 2026): a record, in no figure of the plan.
{
    my %gone = (lastDay => '2026-10-18', daysBefore => 13, left => 1);
    my $historic = UUT::_capacity_plan_build(\%members, { %ctx, normal => $normal, historic => { APP02 => { %gone }, ERP05 => { %gone }, DBHA => { %gone } } });
    my %r = map { ($_->{vm} => $_) } @{ $historic->{Rows} };
    is_deeply([ map { [ $r{$_}{action}, $r{$_}{pair}, $r{$_}{provisional}{EventEnt}, $r{$_}{installedEnt} ] } qw(APP02 ERP05) ],
              [ [ 'historic', undef, 1.3, 1.5 ], [ 'historic', undef, 3.1, 2.4 ] ], 'a historic LPAR has no planned pair; its estimate and last allocation stay');
    is_deeply([ scalar(@{ $r{APP02}{overlaps} }), map { $r{APP02}{$_} } qw(normalConflict poolPrerequisite roleLimitation step) ], [ 0, (undef) x 4 ],
              'no comparison, overlap, prerequisite, role or step for it');
    is_deeply($r{APP02}{unresolved}, [ 'not sampled at the analysis end' ], 'its row says why');
    is_deeply([ @{ $historic->{Totals} }{qw(Increases Retained)} ], [ 4, 2 ], 'it is neither an increase nor already sufficient');
    is_deeply([ map { [ $_->{PoolId}, $_->{Planned} ] } @{ $historic->{Pools} } ], [ [ 7, 5.9 ] ], 'its entitlement is in no pool; a pool with no other LPAR is not listed');
    like($r{DB01}{roleLimitation}, qr/DBHA \(historic: not sampled at the analysis end\)/, 'the cluster partner names the state of its peer');
    (my $said = join(' ', UUT::_capacity_plan_lines($historic, { %ctx, normal => $normal }))) =~ s/\s+/ /g;
    like($said, qr/Historic \(3 LPARs\), no longer sampled at the analysis end\. No change is recommended for them on this managed system, and no list or total of this plan counts them\. Sampling can stop without a move: confirm where they run\./, 'the section says so once');
    like($said, qr/ERP05: last sampled on 18 Oct 2026, 13 days before the analysis end; last known allocation 2\.40 \/ 4; event estimate 3\.10 \/ 4, for reference\./, 'with each record');
    unlike($said, qr/ERP05 2\.40|Pool 9|Already sufficient[^.]*APP02|APP02: the normal/, 'and nowhere else');

    # Saved plans that record the LPAR as historic, of an event model and of a standard one.
    my $record = { members => { DB01 => { %{ member(2.00, 4, 'G1', 2.40, 4, 1.00, 4) }, historic => { lastSampled => '2026-10-18' } },
                                WEB03 => { %{ member(2.00, 4, 'G3', 1.10, 3, 1.10, 3) }, published => { alerts => [ '[HISTORIC]' ] } } } };
    my $with = UUT::_capacity_plan_build(\%members, { %ctx, combined => {}, normal => { Status => 'matching', Record => $record }, references => { 'black-friday' => { Status => 'matching', Record => $record } } });
    %r = map { ($_->{vm} => $_) } @{ $with->{Rows} };
    is_deeply([ map { ($r{$_}{normalConflict}, $r{$_}{overlaps}[0]{reference}, $r{$_}{overlaps}[0]{referenceStatus}) } qw(DB01 WEB03) ],
              [ (undef, undef, 'its saved plan records the LPAR as historic; not used') x 2 ], 'their figures are no requirement and no conflict');
}

# A stored plan of the overlapping event that combined this one is flagged as such.
$bf->{Record}{members}{DB01}{capacityPlan}{combinedEvents} = [ 'month-end-adaptive' ];
$ctx{combined} = {};
$plan = UUT::_capacity_plan_build(\%members, \%ctx);
%row = map { ($_->{vm} => $_) } @{ $plan->{Rows} };
ok($row{DB01}{overlaps}[0]{reference}{combinedThisEvent}, 'the reference states that its plan combined this event');
is(UUT::_capacity_plan_member_figures($normal->{Record}, 'APP02')->{CycleEnt}, 1.2, 'a stored plan\'s current-cycle entitlement');

# An adaptive run (v10 D-023 with the candidate admission contract): the selection states the chosen forecast's combination
# and the pair's assessment. A scenario is applied only where the chosen forecast is that scenario.
my $scenario = { outcome => 'A', label => 'Combination scenario', participants => [ { event => 'month-end-adaptive' }, { event => 'black-friday' } ] };
my $selection = sub { { source => 'selection', model => $_[0], combination => { chosen => $_[1], assessed => $_[2] } } };
my ($c, $events) = UUT::_selection_combination($selection->('multiplicative_seasonal', $scenario, $scenario));
is_deeply([ $c->{outcome}, $c->{notSelected}, $events ], [ 'A', undef, [ 'month-end-adaptive', 'black-friday' ] ],
          'the scenario chosen: applied, its participants combined in the forecast');
($c, $events) = UUT::_selection_combination($selection->('arima_event', undef, $scenario));
is_deeply([ $c->{outcome}, $c->{notSelected}, $events ], [ 'A', 1, undef ], 'another forecast chosen: the scenario is not selected');
my $assessed_c = { outcome => 'C', reason => 'not every participant has its minimum', participants => [ { event => 'black-friday' } ] };
($c) = UUT::_selection_combination($selection->('arima_event', undef, $assessed_c));
is($c->{outcome}, 'C', 'C stands whichever forecast is chosen');
ok(!defined((UUT::_selection_combination({ source => 'source model' }))[0]), 'no selection: nothing from it');

$ctx{combination} = { DB01 => { %$scenario, notSelected => 1 } };
$plan = UUT::_capacity_plan_build(\%members, \%ctx);
%row = map { ($_->{vm} => $_) } @{ $plan->{Rows} };
my $o = $row{DB01}{overlaps}[0];
is_deeply([ $o->{outcome}, !!$o->{resolved}, !!$o->{combined}, !!$o->{scenarioSelected}, $o->{assessment} ],
          [ 'A', '', '', '', 'Combination scenario not selected: the selected forecast is for the primary event alone; combined requirement not assessed' ],
          'a scenario not selected leaves the overlap open, and says why');
ok((grep { $_ eq 'overlapping event' } @{ $row{DB01}{unresolved} }), 'and listed as unresolved');
$ctx{combination} = { DB01 => $scenario };
$ctx{combined} = { DB01 => [ 'month-end-adaptive', 'black-friday' ] };
$plan = UUT::_capacity_plan_build(\%members, \%ctx);
%row = map { ($_->{vm} => $_) } @{ $plan->{Rows} };
$o = $row{DB01}{overlaps}[0];
is_deeply([ $o->{outcome}, !!$o->{resolved}, !!$o->{combined}, $o->{assessment} ], [ 'A', 1, 1, 'Combination scenario' ],
          'the scenario selected: combined in this forecast');
$ctx{combination} = { DB01 => $assessed_c };
$ctx{combined} = {};
$plan = UUT::_capacity_plan_build(\%members, \%ctx);
%row = map { ($_->{vm} => $_) } @{ $plan->{Rows} };
is($row{DB01}{overlaps}[0]{assessment}, 'Combined requirement not assessed: not every participant has its minimum', 'C: the reason, open');

done_testing();
