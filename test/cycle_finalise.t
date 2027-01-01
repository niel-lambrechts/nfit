#!/usr/bin/env perl
# ==============================================================================
# TEST FILE: test/cycle_finalise.t
# PURPOSE:   The finalisation of one frame of a planning cycle (v10 C7 with
#            B11), extracted from nfit-profile: _cycle_finalise_frame,
#            _cycle_rewrite_csv, _cycle_finalise_lines.
#            - a standby is set from its primary's plan in the cycle: the floor
#              is the share of the primary's target, and may be an increase;
#            - the pool of the standby is assessed again on the final figures:
#              every row of a pool that no longer holds its entitlements says
#              so, and the standby's increase waits for the pool;
#            - without the primary's plan the standby stays as the analysis left
#              it, with the reason (frame not analysed, analysis not completed,
#              other options, primary installed differently);
#            - role evidence read on another capture than the primary's frame
#              was analysed on is an integrity error;
#            - the provisional plan is not changed, and finalising twice gives
#              the same result;
#            - a CSV row is replaced cell by cell; every other byte stays;
#            - the allocation footprint (B11): the shared capacity of a frame is
#              what its default-pool LPARs agree on; entitlements are compared
#              with it per frame, pool maxima are listed and never added up, and
#              a missing or conflicting capacity is "not assessed".
# USAGE:     perl test/cycle_finalise.t   (or through dev/run-tests)
# ==============================================================================
use strict;
use warnings;
use Test::More;

my $SRC = $ENV{NFIT_PROFILE} // '../nfit-profile';
open my $fh, '<', $SRC or die "cannot read $SRC: $!\n";
my $src = do { local $/; <$fh> };
close $fh;
my $code = '';
foreach my $name (qw(_safe_dig _cycle_canonical _option_differences _ha_peer_plan_mismatch _ha_target_of_member _ha_standby_target _ha_takeover_width _ha_width_review _ha_cycle_step _ha_widen_target _ha_width_record _ha_width_text _ha_width_tags _fixed_standby_primary _cycle_finalise_fixed_standby _ha_fixed_standby_resolve _ha_fixed_standby_action _ha_fixed_raised_text _policy_source_text
                     _ha_standby_action _resolve_current_cycle_pair _ceil_ratio _current_cycle_action_text _coarse_note_text
                     _coarse_review_text _coarse_review_advisories _coarse_review_action _assess_pool_entitlement_feasibility
                     _structural_shown_value _pool_units_text _pool_prerequisites _structural_csv_tags _rationale_wrap _pool_reduction_parts _cycle_action_lines _rationale_present _rationale_contents_wrap _rationale_working _rationale_title_table _rationale_group_table _rationale_phrase_table _rationale_purpose_table _rationale_detail_purpose _rationale_table _rationale_table_rows _rationale_layout _rationale_layout_file _rationale_align_labels _rationale_fit_prose quote_csv
                     _cycle_finalise_frame _cycle_finalise_lines _cycle_rewrite_csv _csv_title _csv_role_label _csv_capped_label _planner_csv_header
                     _frame_shared_capacity _cycle_footprint_frame _cycle_footprint_lines _cycle_group_totals _cycle_group_lines _cycle_role_lines _footprint_workload _unallocated_text _table_with_label _cycle_attention_lines _cycle_frame_attention _days_before_end _lpar_present
                     _plain_day _historic_action _cycle_membership _mgsys_name _mgsys_configured_name _days_earlier_text _credible_peak_term_lines _percentile_method_text _engine_bin_text _pool_verdict _thousands _pool_use_cells _pool_use_record _pool_use_basis _pool_epoch _pool_iso _pool_day_text _evidence_hours_text _pool_coverage_text _pool_earlier_text _share_text _evidence_count_text _cycle_estate_headline
                     _pool_whole_units _exposure_tolerance _pool_reduction_members _pool_reduction_candidate _pool_reduction_text
                     _joint_members _joint_check_record _joint_replay _joint_completeness _joint_evidence_for_plan _joint_check_lines _joint_check_pool_lines _joint_check_level_lines _joint_csv_cells _frame_check _frame_allocation _frame_check_lines _frame_check_csv_cells _frame_use_summary _cycle_fixed_takeovers
                     _protected_level_outcome _protected_level_held_pair _protected_level_hold _ha_standby_level_hold _ha_width_after_hold
                     _plan_refresh_text _plan_derived_blocks _plan_pool_lines _plan_pool_measured _plan_pool_notes _plan_lpar_records _plan_lpar_status_text
                     _plan_counts _plan_capacity_text _plan_summary_lines _plan_lpar_table_lines _structural_pool_lines _pool_shortfall_action
                     _plan_lpar_summary_blocks _cycle_finalised_notices _cycle_finalise_trials _cycle_finalised_trials _pool_member_reach _pool_increase_assessment _pool_increase_helps _pool_increase_text _pool_trial_note
                     _entitlement_totals_table _cycle_guarantee_check _assert_budget_invariant _plan_frame_action_lines _plan_place_frame_action))
{
    $src =~ /^(sub \Q$name\E\s*\{.*?^\})/ms or die "could not extract $name\n";
    $code .= "$1\n";
}
my %constant = map { my ($v) = $src =~ /^my \$$_\s*=\s*([0-9.e-]+);/m or die "$_ not found\n"; ($_ => $v) }
               qw(MIN_ENT_PER_VP STRUCTURAL_ENT_TOLERANCE FLOAT_EPSILON VCPU_RATIO_MAX);
my ($use_rule) = $src =~ /^my \$POOL_USE_RULE\s*=\s*'([^']+)';/m or die "POOL_USE_RULE not found\n";
my ($increase_rule) = $src =~ /^our %POOL_INCREASE_RULE\s*=\s*(\(.*?\));/m or die "POOL_INCREASE_RULE not found\n";
my ($grace) = $src =~ /^my \$PRESENCE_GRACE_DAYS\s*=\s*(\d+);/m or die "PRESENCE_GRACE_DAYS not found\n";
my ($interval) = $src =~ /^my %EVIDENCE_INTERVAL\s*=\s*(\(.*?\));/m or die "EVIDENCE_INTERVAL not found\n";
my ($alphas) = $src =~ /^my %PRESSURE_EMA_ALPHAS\s*=\s*(\(.*?\));/m or die "PRESSURE_EMA_ALPHAS not found\n";
eval "package UUT; use JSON; use POSIX qw(ceil floor); use List::Util qw(sum sum0 min max uniq); use Scalar::Util qw(looks_like_number);\n"
   . join('', map { "our \$$_ = $constant{$_};\n" } sort keys %constant) . "use Time::Piece; our \$PEAK_PROFILE_NAME = 'Peak'; our \$vms_config; our \$RATIONALE_LINE_WIDTH = 118; our \$RATIONALE_UNBREAKABLE = 60; our \$MANDATORY_PEAK_PROFILE_FOR_HINT = 'Peak_P-99W1'; our \$apply_seasonality_event; our \$POOL_USE_RULE = '$use_rule'; our \$PRESENCE_GRACE_DAYS = $grace; our %EVIDENCE_INTERVAL = $interval; our %PRESSURE_EMA_ALPHAS = $alphas; our \$DEFAULT_AVG_METHOD = 'ema'; our \$DEFAULT_DECAY_LEVEL = 'medium';\n"
   . "our %MEMBER_EXPOSURE_RULES = (localScarceAbsCores => 0.10, localScarceRel => 0.02); our %POOL_REDUCTION_RULE = (minDays => 28, minCoverage => 0.99, minDayCoverage => 0.90); our %JOINT_CHECK_RULE = (version => 'joint-check-1', maxReadings => 5000); our %FRAME_USE_RULE = (wholeTolerance => 0.02); our %POOL_INCREASE_RULE = $increase_rule;\n$code 1;"
   or die "harness eval failed: $@\n";

# -- Two frames: standby sa (with x1, in pool 5 of 4.00) on FA; its primary pb on FB --
my %settings = (options => { enddate => '2026-09-21', 'guarantee-policy' => 'normal' }, filesSHA256 => { profiler => 'p1', engine => 'e1' },
                guaranteePolicy => 'tier', contestedLevel => 'off', vmFilter => undef);
my %capture_b = (kind => 'size and time (weaker)', data => { revision => undef, size => 10, modified => 5 }, states => 'absent', pool => 'absent');
my $evidence = sub
{
    my ($role) = @_;
    return { cluster => [qw(sa pb)], role => { effective => $role }, sizing => { policy => 'standby_share', share => 0.5 },
             caches => { FA => undef, FB => undef }, configuration => { sa => { entitlement => 2, VPs => 4 }, pb => { entitlement => 4, VPs => 8 } } };
};
my $standby_doc = sub
{
    return { window => { end => '2026-09-21' }, settings => { %settings }, cycle => { id => 'C1', state => 'provisional' },
        members => {
            sa => { planningProfile => 'P-95', installedEntitlement => 2, installedVPs => 4, poolId => 5, poolSize => 4,
                    profiles => { 'P-95' => { entitlement => 0.8, recommendedVPs => 1, tacticalVPs => 3 } },
                    role => { type => 'haStandby', profile => 'P-95', targetEntitlement => 2, targetVPs => 2, entitlement => 2, VPs => 4,
                              primary => 'pb', unresolved => 'its floor is set when the planning cycle is finalised' },
                    pendingRole => { type => 'haStandby', primary => 'pb', share => 0.5, cluster => [qw(sa pb)], primaryFrames => ['FB'],
                                     roleSource => 'configured', primaryRole => 'active' },
                    roleEvidence => $evidence->('standby'),
                    poolMember => { pool_id => 5, pool_cpu => 4, current_ent => 2, proposed_ent => 2, cycle_ent => 2, lowest_ent => 0.8,
                                    planning_profile => 'P-95', tier_source => 'configured' },
                    published => { entitlement => '2.00', VPs => 4, action => 'Provisional: floor pending. No change.',
                                   ownAction => 'Provisional: floor pending. No change.', comments => 'note', ownComments => 'note', alerts => [] } },
            x1 => { planningProfile => 'P-95', installedEntitlement => 1.5, installedVPs => 2, poolId => 5, poolSize => 4,
                    profiles => { 'P-95' => { entitlement => 1.5, recommendedVPs => 2, tacticalVPs => 2 } },
                    poolMember => { pool_id => 5, pool_cpu => 4, current_ent => 1.5, proposed_ent => 1.5, cycle_ent => 1.5, lowest_ent => 1.5,
                                    planning_profile => 'P-95', tier_source => 'configured' },
                    published => { entitlement => '1.50', VPs => 2, action => 'No change.', ownAction => 'No change.',
                                   comments => '[VP_MISMATCH]; kept', ownComments => 'kept', alerts => ['[VP_MISMATCH]'] } } } };
};
my $primary_doc = sub
{
    my (%over) = @_;
    return { window => { end => '2026-09-21' }, settings => { %settings, %{ $over{settings} // {} } }, cycle => { id => 'C1', state => 'provisional' },
        members => { pb => { planningProfile => 'P-99', installedEntitlement => 4, installedVPs => 8,
                             profiles => { 'P-99' => { entitlement => 6, recommendedVPs => 7 } }, roleEvidence => $evidence->('active'),
                             %{ $over{member} // {} } } } };
};
my %plan = (planA => $standby_doc->(), planB => $primary_doc->());
my $plan_of = sub { return $plan{ $_[0] }; };
my $reg_a = { system => 'FA', model => 'state-based', plan => 'planA', peers => { FB => { %capture_b } },
              pending => [ { lpar => 'sa', primary => 'pb' } ] };
my $reg_b = { system => 'FB', model => 'state-based', plan => 'planB', capture => { %capture_b }, pending => [] };
my $before = UUT::_cycle_canonical($plan{planA});

my $r = UUT::_cycle_finalise_frame($plan{planA}, $reg_a, { FA => $reg_a, FB => $reg_b }, {}, $plan_of, 'C1');
is($r->{integrity}, undef, 'no integrity error');
is(UUT::_cycle_canonical($plan{planA}), $before, 'the provisional plan is not changed');
my $sa = $r->{doc}{members}{sa};
is_deeply([ $r->{standbys}[0]{state}, $sa->{role}{floor}, $sa->{role}{targetEntitlement}, $sa->{role}{primaryTarget}{source} ],
          [ 'resolved', 3, 3, 'cycle' ], 'the floor is the share of the primary\'s target in the cycle, here an increase');
ok(!exists $sa->{pendingRole} && !exists $sa->{role}{unresolved}, 'nothing is left pending');
is_deeply($r->{doc}{cycle}, { id => 'C1', state => 'final', provisionalPlan => 'planA' }, 'the final plan names the cycle and its provisional plan');
like($r->{rows}{sa}{action}, qr/PowerHA standby for pb \(configured\): 50% of its 6\.00 target \(its plan in this planning cycle\) = 3\.00 entitlement; own workload needs 0\.80\./,
     'the action states the floor and its source');
is($sa->{finalisation}{provisional}{entitlement}, '2.00', 'the provisional figure is kept beside the final one');
# The pool on the final figures: 3.00 + 1.50 against a maximum of 4.
is_deeply([ map { ($_->{PoolId}, $_->{Status}) } @{ $r->{pools} } ], [ 5, 'SHORTFALL' ], 'the standby\'s pool is assessed again and no longer holds the targets');
is($r->{rows}{sa}{comments}, '[POOL_SHORTFALL]; note', 'the standby\'s row carries the pool alert before its own comment');
is($r->{rows}{x1}{comments}, '[POOL_SHORTFALL]; [VP_MISMATCH]; kept', 'so does the other LPAR of the pool, with its own alert and comment kept');
like($r->{rows}{sa}{action}, qr/pool 5 raised to at least 5 processing units|raise the maximum of pool 5 from .* to at least 5 processing units/,
     'the increase waits for the pool maximum');
is_deeply([ @{ $r->{rows}{x1} }{qw(entitlement VPs action)} ], [ '1.50', 2, 'No change.' ], 'an LPAR that does not rise keeps its figures and action');
ok(abs($r->{delta}{All}{Target} - 1) < 1e-9 && abs($r->{delta}{Standby}{Target} - 1) < 1e-9, 'the frame totals move by the standby\'s change');
my $again = UUT::_cycle_finalise_frame($plan{planA}, $reg_a, { FA => $reg_a, FB => $reg_b }, {}, $plan_of, 'C1');
is(UUT::_cycle_canonical($again->{doc}), UUT::_cycle_canonical($r->{doc}), 'finalising again gives the same plan: the floor does not compound');

# A primary whose reductions were held after it took over: its held pair is the reference.
$plan{planB} = $primary_doc->(member => { profiles => { 'P-99' => { entitlement => 1, recommendedVPs => 2 } },
                                          role => { type => 'haHold', entitlement => 4, VPs => 8 } });
$r = UUT::_cycle_finalise_frame($plan{planA}, $reg_a, { FA => $reg_a, FB => $reg_b }, {}, $plan_of, 'C1');
is_deeply([ $r->{standbys}[0]{state}, $r->{doc}{members}{sa}{role}{floor} ], [ 'resolved', 2 ], 'a held primary counts at its held pair');

# -- Unresolved: the standby stays as analysed, with the reason --
my $unresolved = sub
{
    my ($label, $frames, $incomplete, $pattern) = @_;
    my $u = UUT::_cycle_finalise_frame($plan{planA}, $reg_a, $frames, $incomplete, $plan_of, 'C1');
    my $role = $u->{doc}{members}{sa}{role};
    like($u->{standbys}[0]{reason} // '', $pattern, "$label: the reason");
    is_deeply([ $u->{standbys}[0]{state}, $role->{primaryTarget}{source}, $role->{floor}, $u->{rows}{sa}{entitlement} ],
              [ 'unresolved', 'installed', 2, '2.00' ], "$label: the installed primary limits a cut and adds no increase");
    like($u->{rows}{sa}{action}, qr/^PowerHA standby for pb \(configured\): unresolved, /, "$label: the row says unresolved");
    return;
};
$plan{planB} = $primary_doc->();
$unresolved->('primary frame not in the cycle', { FA => $reg_a }, {}, qr/^pb's frame is not analysed in this cycle$/);
$unresolved->('primary frame begun and not completed', { FA => $reg_a }, { FB => 1 }, qr/^the analysis of pb's frame was not completed in this cycle$/);
$plan{planB} = $primary_doc->(settings => { options => { enddate => '2026-09-21', 'guarantee-policy' => 'strict' } });
$unresolved->('primary analysed with other options', { FA => $reg_a, FB => $reg_b }, {}, qr/other options/);
$plan{planB} = $primary_doc->(member => { installedEntitlement => 5 });
$unresolved->('primary installed differently', { FA => $reg_a, FB => $reg_b }, {}, qr/installed configuration differs/);
$plan{planB} = $primary_doc->();
$plan{planB}{cycle}{id} = 'C0';
$unresolved->('a provisional plan of another cycle', { FA => $reg_a, FB => $reg_b }, {}, qr/provisional/);
$plan{planB} = $primary_doc->();

# -- The role evidence read another capture than the one analysed --
$r = UUT::_cycle_finalise_frame($plan{planA}, { %$reg_a, peers => { FB => { %capture_b, data => { revision => undef, size => 11, modified => 5 } } } },
                                { FA => $reg_a, FB => $reg_b }, {}, $plan_of, 'C1');
like($r->{integrity} // '', qr/^the staged data of frame FB read for the PowerHA roles is not the data that frame was analysed on$/, 'another capture of the peer is an integrity error');

# -- The rationale block --
$r = UUT::_cycle_finalise_frame($plan{planA}, $reg_a, { FA => $reg_a, FB => $reg_b }, {}, $plan_of, 'C1');
my @block = UUT::_cycle_finalise_lines('C1', $r, { All => { Installed => 3.5, CurrentCycle => 4.5, Target => 4.5 } });
is_deeply([ @block[0 .. 3], $block[-2] ], [ '', '=' x 70, 'Cycle Finalisation (planning cycle C1)', '=' x 70, '[End of Cycle Finalisation]' ], 'the block is delimited');
ok((grep { /^    sa: 2\.00 \/ 4 provisional, now / } @block), 'the standby with its provisional and final pair');
like(join(' ', @block), qr/Pool 5: entitlements 4\.50 this cycle, 4\.50 at the targets; maximum 4: raise it to at least 5\s+processing units/, 'the pool on the final figures');
ok(!(grep { /\d\d:\d\d/ } @block), 'no time of day: a repeat writes the same block');

# -- CSV rows --
my $csv = join("\n", '"VM","Current EC","Cycle EC","Cycle VP","Action","Flags"',
               '"sa","2.00","2.00","4","Provisional: ""floor"" pending, later","note"', '"x1","1.50","1.50","2","No change.","[VP_MISMATCH]; kept"', '');
my $out = UUT::_cycle_rewrite_csv($csv, { sa => { entitlement => '3.00', VPs => 4, action => 'Raise, then "check"', comments => '[POOL_SHORTFALL]; note' },
                                          x1 => { entitlement => '1.50', VPs => 2, action => 'No change.', comments => '[VP_MISMATCH]; kept' } });
my @in = split /\n/, $csv, -1;
my @got = split /\n/, $out, -1;
is($got[1], '"sa","2.00","3.00","4","Raise, then ""check""","[POOL_SHORTFALL]; note"', 'the row is replaced cell by cell, quotes kept');
is_deeply([ @got[0, 2, 3] ], [ @in[0, 2, 3] ], 'the header, an unchanged row and the end of the file are byte for byte as they were');
is(UUT::_cycle_rewrite_csv($out, { sa => { entitlement => '3.00', VPs => 4, action => 'Raise, then "check"', comments => '[POOL_SHORTFALL]; note' } }), $out,
   'rewriting with the same cells changes nothing');
# -- The published CSV (v10 step 2b): titles, order, the new cells --
{
    my %profiles = ('G3-95W15' => 1, 'P-99W1' => 1);
    is_deeply([ map { UUT::_csv_title($_, \%profiles) } ('VM', 'TIER', 'Serial', 'SystemType', 'Current - ENT', 'Current - VCPU', 'NFIT - ENT', 'NFIT - VCPU',
                                                          'NFIT - Action', 'VM_Comments', 'Pressure', 'PressureDetail', 'Peak', 'Peak_P-99W1') ],
              [ 'VM', 'Tier', 'System Serial', 'System Type', 'Current EC', 'Current VP', 'Cycle EC', 'Cycle VP', 'Action', 'Flags', 'Pressure', 'Pressure Detail',
                'Peak PhysC', 'Credible Peak' ], 'titles: Current, Cycle and Target with EC and VP; Pressure keeps its name');
    is_deeply([ map { UUT::_csv_title($_, \%profiles) } ('G3-95W15', 'G3-95W15_rVCPU', 'P-99W1', 'P-99W1_rVCPU', 'X9_rVCPU', 'Target EC', 'Min Pool Size') ],
              [ 'G3-95W15 EC', 'G3-95W15 VP', 'P-99W1 EC', 'P-99W1 VP', 'X9_rVCPU', 'Target EC', 'Min Pool Size' ], 'titles: a profile is a pair, EC and VP; another name stays');
    is_deeply([ map { UUT::_csv_title($_) } ('GrowthAdj_Source', 'T3_SeasonalMultiplier', 'MultiplierN', 'P99_PredictedDelta', 'DemandSource', 'G3-95W15') ],
              [ 'Growth Source', 'Seasonal Multiplier', 'Occurrences', 'Predicted P99 Delta', 'Demand Source', 'G3-95W15' ], 'titles: the model columns; no pair without the profiles');
    ok(!(grep { /_|[a-z][A-Z]| - / } map { UUT::_csv_title($_, \%profiles) =~ s/PhysC//r }
         @{ UUT::_planner_csv_header([ 'VM', 'GrowthAdj', 'GrowthMethod', 'SeasonalEvents', 'BaselineSource', 'ForecastBasis', 'PredictionConfidence' ],
                                     [ { name => 'Peak_P-99W1' }, { name => 'G3-95W15' }, { name => 'P-99W1' } ]) }), 'titles: no underscore, CamelCase or " - " in a published header');
    my $header = UUT::_planner_csv_header([ 'VM', 'G3-95W15', 'G3-95W15_rVCPU', 'G3-95W15_rVCPU_EntBounded', 'G3-95W15_rVCPU_Tactical', 'G3-95W15_rENT_Tactical', 'RunQ_Source', 'GrowthAdj' ],
                                          [ { name => 'Peak_P-99W1' }, { name => 'G3-95W15' }, { name => 'P-99W1' } ]);
    is_deeply($header, [ 'VM', 'Role', 'TIER', 'Hint', 'Pattern', 'Planning Profile', 'Serial', 'SystemType', 'Pool ID', 'Pool Name', 'Pool Size', 'Min Pool Size', 'SMT', 'Capped',
                         'Current - ENT', 'Current - VCPU', 'NFIT - ENT', 'NFIT - VCPU', 'Target EC', 'Target VP', 'NFIT - Action', 'VM_Comments', 'Pressure', 'PressureDetail',
                         'Peak', 'Peak_P-99W1', 'G3-95W15', 'G3-95W15_rVCPU', 'P-99W1', 'P-99W1_rVCPU', 'GrowthAdj', 'SystemName' ],
              'order: identity, placement, decision, evidence, each profile as its pair, the model columns, the managed system\'s name last; no pair for this cycle of a profile');
    is(UUT::_csv_title('SystemName'), 'System Name', 'title: System Name beside System Serial');
    # The Credible Measured Peak (review of 4 December 2026): Credible Peak in the CSV, defined once in the reference with the
    # percentile and window of the run and the weighting of its model; Peak_P-99W1 stays the profile's identifier.
    is(UUT::_csv_title('Peak_P-99W1', \%profiles), 'Credible Peak', 'title: Credible Peak, beside Peak PhysC');
    # The method as the engine applies it (22 December 2026): EMA by default, its weight from the decay level, the low-load
    # filter per bin, the interpolated percentile and the binning of the run; never "SMA" or "unfiltered" for an EMA.
    my @term = UUT::_credible_peak_term_lines('-p 99.75 -w 1 --filter-above-perc 30 --decay high', { mode => 'states', halfLife => 30 });
    like($term[0], qr/^  Credible Measured  A high-percentile measure of physical CPU consumption \(PhysC\), in cores, that/, 'the term, on two label lines');
    like($term[1], qr/^  Peak               \S/, 'and its second label line');
    my $term = join(' ', map { substr($_, 21) } @term);
    like($term, qr/In this run \(profile Peak_P-99W1\): PhysC is smoothed by an exponential moving average \(decay high: each new one-minute reading weighs 15%, adjusted for other sampling intervals\); readings below the 30th percentile of their configuration state are left out; the 99\.75th percentile of the rest is taken, interpolating between neighbouring readings, in each configuration state, and the states are combined by recency weight \(half-life 30 days\)\./,
         'hybrid: smoothing, filter, percentile and the states combined by recency');
    unlike($term, qr/SMA|unfiltered/, 'no simple moving average and no unfiltered data claimed for an EMA');
    like(join(' ', map { substr($_, 21) } UUT::_credible_peak_term_lines('-w 5 -p 98 --avg-method sma', { mode => 'windows', unit => 'weeks', size => 1, halfLife => 30 })),
         qr/PhysC is averaged over 5-minute moving windows \(simple moving average\); the 98th percentile of the readings is taken, interpolating between neighbouring readings, in each 1-week window from the start of the period, and the windows are combined by recency weight \(half-life 30 days\)\./,
         'a simple moving average where the profile asks for one; windowed decay; no filter');
    like(join(' ', map { substr($_, 21) } UUT::_credible_peak_term_lines(undef, { mode => 'none' })),
         qr/decay medium: each new one-minute reading weighs 8%.*the 99th percentile of the readings is taken, interpolating between neighbouring readings, in each configuration state, and several states are averaged with equal weight\./,
         'no profile flags: the engine defaults; the state-based model without recency weighting');
    ok(!(grep { length($_) > 98 } @term), 'within the line width');
    # The role as read, never forced; the capped mode as reported, never guessed.
    is_deeply([ map { UUT::_csv_role_label(@$_) } ([ 0, undef ], [ 1, 'standby' ], [ 0, 'active' ], [ 0, 'standby', 0 ], [ 0, 'standby', 1 ], [ 0, 'multiple' ], [ 0, 'unknown' ]) ],
              [ '', 'VIOS', 'PowerHA active', 'PowerHA standby', 'PowerHA workload-bearing', 'PowerHA active (both nodes)', 'PowerHA unresolved' ],
              'role: blank for an ordinary LPAR; a workload-bearing or unresolved node is said to be that');
    is_deeply([ map { UUT::_csv_capped_label($_) } (1, 0, undef, '', 'yes') ], [ 'Yes', 'No', 'Unknown', 'Unknown', 'Unknown' ], 'capped: what is not reported is Unknown, never No');
    # Finalisation sets the resolved target and the pool size with the pair of the cycle.
    my $wide = join("\n", '"VM","Min Pool Size","Cycle EC","Cycle VP","Target EC","Target VP","Action","Flags"', '"sa","4","2.00","4","2.00","4","a",""', '');
    is((split /\n/, UUT::_cycle_rewrite_csv($wide, { sa => { entitlement => '3.00', VPs => 4, targetEntitlement => '3.50', targetVPs => 5, minPool => 6, action => 'a', comments => '' } }))[1],
       '"sa","6","3.00","4","3.50","5","a",""', 'rewrite: the target and the pool size follow the finalised plan');
}
is(UUT::_cycle_rewrite_csv($csv, { zz => { entitlement => '1.00' } }), undef, 'a row that is not there: the file is left alone');
is(UUT::_cycle_rewrite_csv("no header\n", { sa => { entitlement => '1.00' } }), undef, 'not a CSV of the analysis: left alone');

# -- The allocation footprint --
my $map = { a => { Configuration => { pool_id => 0, pool_cpu => 40 } }, b => { Configuration => { pool_id => 0, pool_cpu => 40 } },
            c => { Configuration => { pool_id => 5, pool_cpu => 4 } }, d => { Configuration => { pool_id => 0, pool_cpu => 0 } } };
my $capacity = UUT::_frame_shared_capacity($map, [qw(a b c d)]);
is_deeply([ @{$capacity}{qw(status processors reporters)} ], [ 'agreed', 40, 2 ], 'shared capacity: what the default-pool LPARs agree on; a user pool and a zero are no reporters');
$map->{b}{Configuration}{pool_cpu} = 38;
$capacity = UUT::_frame_shared_capacity($map, [qw(a b c d)]);
is_deeply([ $capacity->{status}, $capacity->{processors}, $capacity->{values} ], [ 'conflict', undef, { 38 => 1, 40 => 1 } ], 'shared capacity: reporters that disagree are a conflict, with no figure');
is(UUT::_frame_shared_capacity($map, [qw(c)])->{status}, 'absent', 'shared capacity: no default-pool reporter');

my $frame = sub
{
    my ($capacity_block, %ent) = @_;
    return { window => { end => '2026-10-31' }, frame => ($capacity_block ? { sharedProcessors => $capacity_block } : undef), members => {
        g1 => { installedVPs => 6, lastSampled => ($ent{g1} // '2026-09-13'), planningProfile => 'P', profiles => { P => { recommendedVPs => 1 } }, published => { VPs => 1 },
                poolMember => { pool_id => 5, pool_cpu => 4, current_ent => 19, proposed_ent => 0.5, cycle_ent => 9 } },
        v1 => { installedVPs => 2, estateRole => 'vios', lastSampled => '2026-10-30', planningProfile => 'P', profiles => { P => { recommendedVPs => 3 } }, role => { type => 'viosPair', targetVPs => 4 },
                published => { VPs => 3 }, poolMember => { pool_id => 0, pool_cpu => 8, current_ent => 1, proposed_ent => ($ent{v1} // 2), cycle_ent => 1.5 } },
        s1 => { installedVPs => 4, planningProfile => 'P', profiles => { P => { recommendedVPs => 1 } }, published => { VPs => '' },
                poolMember => { pool_id => 5, pool_cpu => 4, current_ent => 2, proposed_ent => ($ent{s1} // 3), cycle_ent => 2.5 } },
        x1 => { installedVPs => 2, planningProfile => 'P', profiles => { P => { recommendedVPs => 2 } }, published => { VPs => 2 },
                poolMember => { pool_id => 5, pool_cpu => 4, current_ent => 1.5, proposed_ent => undef, cycle_ent => undef } },
        n1 => { installedVPs => 1, planningProfile => 'P', profiles => { P => {} }, poolMember => { pool_id => undef, current_ent => 0.5 } } } };
};
my $fp = UUT::_cycle_footprint_frame($frame->({ status => 'agreed', processors => 8, reporters => 1, values => { 8 => 1 } }));
is_deeply($fp->{left}, { Count => 1, Moved => 0, Installed => 19, days => [48] }, 'an LPAR last sampled 48 days before the analysis end is stated apart, with its entitlement');
is_deeply($fp->{groups}{All}, { Count => 4, Installed => 5, Full => 7, CurrentCycle => 6 }, 'the frame totals count the LPARs still there; one sampled the day before the end is there');
is_deeply($fp->{groups}{Vios}, { Count => 1, Installed => 1, Full => 2, CurrentCycle => 1.5 }, 'VIOS subtotal from the role the analysis recorded');
is(UUT::_cycle_footprint_frame($frame->(undef, g1 => '2026-10-29'))->{left}{Count}, 0, 'two days without samples at the end is not a departure');
is_deeply([ UUT::_lpar_present(undef, '2026-10-31'), UUT::_lpar_present('2026-10-28', '2026-10-31'), UUT::_days_before_end('2026-09-13', '2026-10-31') ], [ 1, 0, 48 ],
          'presence: unknown counts as present; three days earlier does not');
is_deeply([ $fp->{lpars}, $fp->{modeUnknown}{Count}, $fp->{vps} ], [ 4, 1, { Installed => 9, Full => 8, CurrentCycle => 10 } ],
          'VPs: installed, the full requirement (a role figure before the profile\'s) and this cycle (installed where the row states none)');
# n1 has no pool ID and its plan records no processor mode: it is counted as shared (QA review of 4 December 2026).
is_deeply($fp->{shared}, { Count => 4, Installed => 5, Full => 7, CurrentCycle => 6 }, 'every resident LPAR, each once, the one of unknown processor mode counted as shared; an LPAR without a result keeps what it has');
is_deeply([ map { $fp->{shared}{$_} } qw(Installed Full CurrentCycle) ], [ map { $fp->{groups}{All}{$_} } qw(Installed Full CurrentCycle) ], 'and the same as the frame totals');
is_deeply($fp->{uncommitted}, { Installed => 3, Full => 1, CurrentCycle => 2 }, 'against the shared capacity: what is not committed as entitlement');
is($fp->{assessment}, 'the entitlements of the LPARs analysed are within the shared capacity reported', 'within: stated of the LPARs analysed, no frame verdict');
is_deeply([ map { [ @{$_}{qw(Pool Default Maximum Installed Full CurrentCycle MinFull MinCurrentCycle Status)} ] } @{ $fp->{pools} } ],
          [ [ 0, 1, 8, 1, 2, 1.5, undef, undef, 'the default pool: its limit is the shared capacity of the frame' ],
            [ 5, 0, 4, 3.5, 4.5, 4, 5, 4, 'below the target\'s entitlements' ] ],
          'pools: the default pool against the shared capacity; a user pool with its maximum and the maximum each basis needs');
$fp = UUT::_cycle_footprint_frame($frame->({ status => 'agreed', processors => 6, reporters => 1, values => { 6 => 1 } }, v1 => 3));
is($fp->{assessment}, 'the full requirement exceeds it by 2.00', 'an excess is named with its size, per basis');
$fp = UUT::_cycle_footprint_frame($frame->({ status => 'conflict', reporters => 2, values => { 6 => 1, 8 => 1 } }));
is_deeply([ $fp->{assessment}, $fp->{uncommitted} ], [ 'not assessed: the default-pool LPARs report different shared capacities (6 by 1, 8 by 1)', undef ], 'a conflict is not assessed');
$fp = UUT::_cycle_footprint_frame($frame->(undef));
like($fp->{assessment}, qr/^not assessed: no LPAR of the default Shared Processor Pool reports the shared capacity of the managed system$/, 'no capacity in the saved plan: not assessed');
# The same frame accounting at finalisation as in the analysis (QA review of 4 December 2026): a pool-0 member,
# a user-pool member and a confirmed shared-processor member with no pool ID.
{
    my $member = sub
    {
        my ($pool, $current, $cycle, $full) = @_;
        return { installedVPs => 2, lastSampled => '2026-10-31', planningProfile => 'P', profiles => { P => { recommendedVPs => 2 } }, published => { VPs => 2 },
                 poolMember => { pool_id => $pool, pool_cpu => (defined $pool ? ($pool ? 4 : 10) : undef), processor_mode => 'shared',
                                 processor_mode_basis => (defined $pool ? 'Shared Processor Pool reported' : 'uncapped'),
                                 current_ent => $current, proposed_ent => $full, cycle_ent => $cycle } };
    };
    my $doc = { window => { end => '2026-10-31' }, frame => { sharedProcessors => { status => 'agreed', processors => 10, reporters => 1, values => { 10 => 1 } } },
                members => { z0 => $member->(0, 2, 1.5, 1), u5 => $member->(5, 3, 2, 2), nx => $member->(undef, 2.7, 1.2, 1) } };
    my $f = UUT::_cycle_footprint_frame($doc);
    is_deeply($f->{shared}, { Count => 3, Installed => 7.7, Full => 4, CurrentCycle => 4.7 }, 'finalisation: the shared total counts the LPAR with no pool ID');
    is_deeply($f->{uncommitted}, { Installed => 2.3, Full => 6, CurrentCycle => 5.3 }, 'and its balance uses that EC');
    is_deeply($f->{uncommitted}, { map { ($_ => $f->{frameCheck}{remaining}{$_}) } qw(Installed Full CurrentCycle) }, 'one calculation: the footprint and the frame check agree');
    is_deeply([ $f->{poolUnknown}{Count}, $f->{poolUnknown}{CurrentCycle} ], [ 1, 1.2 ], 'pool membership unknown carried to the footprint');
    my $analysis = UUT::_frame_check($doc->{members}, $doc->{frame}{sharedProcessors}, undef, '2026-10-31');
    my @a = UUT::_frame_check_lines($analysis, 'analysis');
    my @c = UUT::_frame_check_lines($f->{frameCheck}, 'cycle');
    is_deeply([ @c[0 .. $#c - 3] ], [ @a[0 .. $#a - 3] ], 'the same section survives finalisation, apart from the line that says where it was made');
    is_deeply([ (UUT::_frame_check_csv_cells($f->{frameCheck}))[12 .. 15] ], [ '1.20', 0, '0.00', '0.00' ], 'cycle-footprint.csv: pool membership unknown, processor mode unknown, dedicated');
    # Reporting kept with the plan (QA check-in of 4 December 2026): pool names, and the LPARs without staged pool observations.
    my $r = UUT::_cycle_footprint_frame({ %$doc, reporting => { poolNames => { 5 => 'POOL_FIVE', 0 => 'DefaultPool' },
                                                                 poolReporting => { missing => [ 'nx' ], control => 'u5' } } });
    is_deeply({ map { ($_->{Pool} => $_->{Name}) } @{ $r->{pools} } }, { 0 => 'DefaultPool', 5 => 'POOL_FIVE' }, 'footprint: each pool with its name');
    is_deeply([ map { $r->{$_} } qw(shared uncommitted) ], [ map { $f->{$_} } qw(shared uncommitted) ], 'reporting changes no figure of the footprint');
    is_deeply([ map { [ @{$_}{qw(Pool Count Installed CurrentCycle Full)} ] } @{ $r->{pools} } ], [ map { [ @{$_}{qw(Pool Count Installed CurrentCycle Full)} ] } @{ $f->{pools} } ],
              'nor of its pools');
    my @todo = UUT::_cycle_action_lines([ { frame => 'FX', footprint => $r } ]);
    like(join(' ', map { s/^\s+//r } @todo), qr/^FX: check the pool reporting of 1 LPAR with CPU samples and no staged pool observations\. Detail: 1\.2 Sizing Actions in its rationale\.$/,
         'estate actions: the pool reporting of a frame, counted; the LPARs and what to check are in its rationale');
    my (undef, $pc, $pt) = UUT::_cycle_footprint_lines('C1', [ { model => 'state-based', frame => 'FX', state => 'final', lpars => 3, totals => {}, resolved => 0, unresolved => 0, footprint => $r } ], [ 'h' ]);
    like($pc->[0], qr/^"Cycle","Model","Group","System Name","System","Pool ID","Pool Name","LPARs",/, 'pool file: Pool Name beside Pool ID');
    ok((grep { /^"C1","state-based","","","FX","5","POOL_FIVE","1",/ } @$pc) && (grep { /^"C1","state-based","","","FX","0 \(default\)","DefaultPool",/ } @$pc), 'with each pool\'s name');
    like(join("\n", @$pt), qr/^  FX \| Shared Processor Pool 5 \(POOL_FIVE\) \| maximum: /m, 'cycle-footprint.txt: the pool\'s name beside its ID');
    is_deeply([ map { UUT::_days_earlier_text($_) } ([48], [48, 48], [15, 19, 48], [41, 48, 41, 45], [48, 48, 48, 48], []) ],
              [ '48', '48, 48', '15, 19, 48', '41 to 48', '48', '?' ], 'days before the analysis end: each value up to three, else the range');
}

my $good = UUT::_cycle_footprint_frame($frame->({ status => 'agreed', processors => 8, reporters => 1, values => { 8 => 1 } }));
my %groups;
my ($frames, $pools, $text) = UUT::_cycle_footprint_lines('C1', [
    { model => 'state-based', frame => 'FA', state => 'final', lpars => 4, totals => \%groups, resolved => 0, unresolved => 0, footprint => $good },
    { model => 'state-based', frame => 'FB', state => 'standbys unresolved', lpars => 4, totals => \%groups, resolved => 1, unresolved => 2, footprint => $good },
    { model => 'state-based', frame => 'FC', state => 'not analysed' } ], [ 'Planning cycle C1: INCOMPLETE' ]);
my $all = join("\n", @$text);
is_deeply([ @{$text}[0, 1] ], [ 'Estate Processor Allocation Plan', 'Planning cycle C1: INCOMPLETE' ], 'the footprint opens with its title and the completeness of the cycle');
like($all, qr/Model: hybrid-state-decay \(primary view\)\n-+\n  Not analysed in this cycle\.\n.*Model: state-based\n/s, 'hybrid-state-decay comes first, and says so when it was not analysed');
like($all, qr/^  FA\s+4\s+5\.00\s+6\.00\s+7\.00\s+9\/10\/8\s+final$/m, 'a frame: installed, this cycle and full, in the order of every other table');
like($all, qr/^  Managed System\s+LPARs\s+Current EC\s+Cycle EC\s+Target EC\s+VP \(Cur\/Cyc\/Tgt\)\s+State$/m, 'and the columns are named so');
unlike($all, qr/Managed System Group Actions/, 'no managed system has a group: no group subtotals');
my @frame_head = map { s/^"|"$//gr } split /,/, $frames->[0];
is_deeply([ @frame_head[0 .. 5] ], [ 'Cycle', 'Model', 'Group', 'System Name', 'System', 'State' ], 'frame file: which managed system comes first: group, name, serial, state');
is_deeply([ grep { /Uncommitted|Spare (?:Cycle|Target)/ } @frame_head ], [], 'frame file: a balance is called a balance');
require Text::ParseWords;
my $frame_cell = sub
{
    my ($line, $name) = @_;
    my %at;
    @at{@frame_head} = (0 .. $#frame_head);
    return (Text::ParseWords::parse_line(',', 0, $line))[ $at{$name} ];
};
is(scalar(Text::ParseWords::parse_line(',', 0, $frames->[1])), scalar(@frame_head), 'frame file: a cell for every column');

# --- Group subtotals (group_name; review of 4 December 2026): a reporting calculation on the footprints ---------
{
    my $member = sub
    {
        my ($pool, $current, $cycle, $full, $vp_now, $vp_cycle) = @_;
        return { installedVPs => $vp_now, lastSampled => '2026-10-31', planningProfile => 'P', profiles => { P => { recommendedVPs => $vp_cycle } }, published => { VPs => $vp_cycle },
                 poolMember => { pool_id => $pool, pool_cpu => 10, processor_mode => 'shared', current_ent => $current, proposed_ent => $full, cycle_ent => $cycle } };
    };
    my $plan = sub { my (%m) = @_; return UUT::_cycle_footprint_frame({ window => { end => '2026-10-31' },
        frame => { sharedProcessors => { status => 'agreed', processors => 10, reporters => 1, values => { 10 => 1 } } }, members => \%m }); };
    my $fa = $plan->(a1 => $member->(0, 2.00, 1.50, 1.00, 4, 2), a2 => $member->(0, 1.00, 1.40, 1.40, 2, 2));     # -0.50, +0.40; 2 VPs removed
    my $fb = $plan->(b1 => $member->(0, 3.00, 2.25, 2.00, 4, 4));                                                 # -0.75
    my $fc = $plan->(c1 => $member->(0, 0.50, 0.80, 0.80, 1, 2));                                                 # +0.30; 1 VP added
    my @rows = ({ model => 'state-based', frame => 'FA', state => 'final', group => 'DC1', footprint => $fa },
                { model => 'state-based', frame => 'FB', state => 'standbys unresolved', group => 'DC1', footprint => $fb },
                { model => 'state-based', frame => 'FD', state => 'not analysed', group => 'DC1' },
                { model => 'state-based', frame => 'FC', state => 'final', footprint => $fc });
    my $t = UUT::_cycle_group_totals(\@rows);
    is_deeply($t->{groups}[0], { name => 'DC1', frames => 3, counted => 2, final => 1, lpars => 3, Installed => 6, CurrentCycle => 5.15, Full => 4.4,
                                 reduced => -1.25, raised => 0.4, net => -0.85, vpNet => -2, vpTargetNet => -2, p99 => 0, p99Frames => 0,
                                 roles => { Workload => { Count => 3, Installed => 6, CurrentCycle => 5.15, Full => 4.4 },
                                            Vios => { Count => 0, Installed => 0, CurrentCycle => 0, Full => 0 },
                                            Standby => { Count => 0, Installed => 0, CurrentCycle => 0, Full => 0 } } },
              'group subtotal: allocations and their changes added; its coverage counted; by role (all workload here)');
    is_deeply([ $t->{groups}[1]{name}, $t->{groups}[1]{Installed}, $t->{groups}[1]{net}, $t->{groups}[1]{vpNet} ], [ undef, 0.5, 0.3, 1 ], 'a managed system without a group stands apart');
    foreach my $field (qw(frames counted final lpars Installed CurrentCycle Full reduced raised net vpNet))
    {
        is(0 + sprintf('%.2f', List::Util::sum(map { $_->{$field} } @{ $t->{groups} })), $t->{estate}{$field}, "the groups add up to the estate: $field");
    }
    is(0 + sprintf('%.2f', $t->{estate}{CurrentCycle} - $t->{estate}{Installed}), $t->{estate}{net}, 'and the net change is the difference of the totals');
    my ($gf, undef, $gt) = UUT::_cycle_footprint_lines('C1', \@rows, ['h']);
    my $g = join("\n", @$gt);
    like($g, qr/1\.1 Estate Summary\n.*Recommended Managed System Group Actions:.*\n\s+Group\s+Systems\s+LPARs\s+Current EC\s+Cycle EC\s+Target EC\s+EC reduced\s+EC raised\s+EC net\s+VP net\n  DC1\s+2 of 3\s+3\s+6\.00\s+5\.15\s+4\.40\s+-1\.25\s+\+0\.40\s+-0\.85\s+-2\n  \(no group\)\s+1 of 1\s+1\s+0\.50\s+0\.80\s+0\.80\s+0\.00\s+\+0\.30\s+\+0\.30\s+\+1\n  Estate\s+3 of 4\s+4\s+6\.50\s+5\.95\s+5\.20\s+-1\.25\s+\+0\.70\s+-0\.55\s+-1\n/s,
         'the subtotals in 1.1: each group, the managed systems without one, and the estate');
    # The change columns are this cycle's: one label over them (review of 14 December 2026).
    my ($label, $head) = $g =~ /Recommended Managed System Group Actions:\n(.*)\n(.*)\n/;
    is($label =~ s/^\s+//r, 'Change this cycle', 'the change columns are labelled as this cycle\'s');
    is(length($label) - length($label =~ s/^\s+//r), index($head, 'EC reduced'), 'the label stands over the first change column');
    my ($summary) = $g =~ /(1\.1 Estate Summary\n.*?)\n1\.2 Estate Actions/s;
    ok($summary && !(grep { length($_) > 110 } split /\n/, $summary), 'the estate summary keeps within the line width');
    unlike($g, qr/Entitlement by Role/, 'no role table where no VIO server or PowerHA standby is counted');
    ok(index($g, 'Recommended Managed System Group Actions') < index($g, 'Recommended Managed System Actions'), 'the groups above the managed systems');
    unlike($g, qr/A subtotal adds|of those expected in the group|EC in processing units; changes are/, 'no static note under the group table');
    like($gf->[1], qr/^"C1","[^"]+","DC1","",/, 'frame file: the group of the managed system, before its name (none set here)');
    # The headline of the estate plan (review of 5 December 2026): the change from today, how it is made up, and what stands
    # before it; the same totals as the group table.
    my @head = UUT::_cycle_estate_headline(\@rows);
    my $h = join("\n", @head);
    like($h =~ s/\s+/ /gr, qr/^ The plan would reduce CPU entitlement across the estate by 8\.5% this cycle, from 6\.50 to 5\.95 processing units\. At full target, entitlement would fall to 5\.20 units, 20\.0% below today's allocation\./,
         'the headline: this cycle and the full target against today');
    like($h, qr/^  This cycle         -0\.55 units      -1 VPs          0 units$/m, 'the table: entitlement, VPs and pool limits this cycle');
    like($h, qr/^  At full target     -1\.30 units      -1 VPs          0 units$/m, 'and at the full target');
    like($h =~ s/\s+/ /gr, qr/releases 1\.25 processing units of entitlement .* allocates 0\.70 more to higher-demand workloads, yielding a net reduction of 0\.55 units\./,
         'how the net change is made up (the estate total of the group table)');
    is(sprintf('%.2f', $t->{estate}{reduced} + $t->{estate}{raised}), sprintf('%.2f', $t->{estate}{net}), 'released plus allocated is the net change');
    like($h =~ s/\s+/ /gr, qr/No pool limit changes this cycle\./, 'no pool adjustment: said plainly');
    like($h, qr/^Capacity requiring attention\n  2 managed systems are not final in this cycle\.$/m, 'what stands before the plan: frames not final');
    ok(index($g, 'The plan would reduce') > index($g, '1.1 Estate Summary') && index($g, 'The plan would reduce') < index($g, 'Recommended Managed System Group Actions'),
       'the headline opens 1.1, before the tables');
    ok(!(grep { length($_) > 110 } @head), 'within the line width');
    # With pool verdicts and a frame short of shared capacity.
    my $fp = { %$fa, uncommitted => { Installed => 1, CurrentCycle => -5.67, Full => -5.39 },
               pools => [ { Pool => 0, Default => 1 },
                          { Pool => 6, Maximum => 10, MinCurrentCycle => 12, MinFull => 12, CurrentCycle => 11.64, Full => 11.64 },              # raise +2 this cycle
                          { Pool => 7, Maximum => 8, MinCurrentCycle => 7, MinFull => 9, CurrentCycle => 6.5, Full => 8.5 },                   # raise +1 at target
                          { Pool => 8, Maximum => 4, MinCurrentCycle => 2, MinFull => 2, Use => { trial => { from => 4, to => 5, lpars => ['x'] } } },  # trial +1
                          { Pool => 9, Maximum => 70, MinCurrentCycle => 5, MinFull => 2, Reduction => { verdict => 'candidate', candidate => 18, setBy => 'workload' } } ] };
    my $ph = join(' ', UUT::_cycle_estate_headline([ { model => 'state-based', frame => 'FA', state => 'final', footprint => $fp } ])) =~ s/\s+/ /gr;
    like($ph, qr/This cycle -0\.10 units -2 VPs -49 units At full target -0\.60 units -\d+ VPs -48 units/, 'pool limits: raises this cycle (needed now and trials) and at target, less the candidates');
    like($ph, qr/Pool adjustments this cycle raise limits by 3 units across 2 pools and reduce limits by 52 units across 1 pool, as conditional candidates\. Review the licensing impact pool by pool/,
         'the pool adjustments, the reductions stated as conditional');
    like($ph, qr/Capacity requiring attention One managed system has insufficient shared processor capacity for its plan\./, 'a frame short of shared capacity');
    # Capacity requiring attention (defect of 21 December 2026): a frame whose shared capacity is unknown is never counted as
    # holding its plan. Assessed and sufficient, assessed and short, not assessed and not final are stated independently.
    my $unknown = sub { my ($status, %m) = @_; return UUT::_cycle_footprint_frame({ window => { end => '2026-10-31' },
        frame => { sharedProcessors => ($status eq 'conflict' ? { status => 'conflict', values => { 10 => 1, 12 => 1 } } : { status => $status }) }, members => \%m }); };
    my $fu = $unknown->('none', u1 => $member->(0, 2.00, 1.50, 1.50, 4, 3));
    my $fv = $unknown->('none', v1 => $member->(0, 1.00, 0.80, 0.80, 2, 2));
    my $fw = $unknown->('conflict', w1 => $member->(0, 1.00, 0.80, 0.80, 2, 2));
    ok(!ref($fu->{uncommitted}) && !ref($fw->{uncommitted}) && ref($fa->{uncommitted}) eq 'HASH', 'fixtures: FU and FW not assessed, FA assessed');
    my $attention = sub
    {
        my (@frames) = @_;
        my ($block) = join("\n", UUT::_cycle_estate_headline([ map { { model => 'state-based', frame => $_->[0], state => $_->[1], ($_->[2] ? (footprint => $_->[2]) : ()) } } @frames ]))
                      =~ /\nCapacity requiring attention\n(.*?)\n\n/s;
        return ($block // '') =~ s/\s+/ /gr =~ s/^ //r;
    };
    my $none = qr/None: every managed system holds its plan/;
    my $not_assessed = sub { my ($n) = @_; return ($n == 1) ? 'One managed system could not be assessed against its shared processor capacity (2.1 gives the reason): confirm its available shared capacity before accepting the plan.'
                                                         : "$n managed systems could not be assessed against their shared processor capacity (2.1 gives the reason): confirm their available shared capacity before accepting the plan."; };
    my $sufficient = $attention->([ 'FA', 'final', $fa ], [ 'FC', 'final', $fc ]);
    like($sufficient, qr/^None: every managed system holds its plan within its shared processor capacity\.$/, 'all assessed, final and within capacity: the assurance stands');
    my $all_unknown = $attention->([ 'FU', 'final', $fu ], [ 'FV', 'final', $fv ], [ 'FW', 'final', $fw ]);
    is($all_unknown, $not_assessed->(3), 'all final, capacity unknown or conflicting: stated as not assessed');
    unlike($all_unknown, $none, 'and no assurance');
    my $single = $attention->([ 'FU', 'final', $fu ]);
    is($single, $not_assessed->(1), 'a single frame not assessed: singular wording');
    unlike($single, $none, 'and no assurance');
    my $mixed = $attention->([ 'FA', 'final', $fa ], [ 'FU', 'final', $fu ], [ 'FV', 'final', $fv ]);
    is($mixed, $not_assessed->(2), 'sufficient and unknown: the unknown frames only, no estate-wide assurance');
    unlike($mixed, $none, 'and no assurance');
    my $short_unknown = $attention->([ 'FP', 'final', $fp ], [ 'FU', 'final', $fu ]);
    is($short_unknown, 'One managed system has insufficient shared processor capacity for its plan. ' . $not_assessed->(1), 'short and unknown: both stated, the shortfall first');
    unlike($short_unknown, $none, 'and no assurance');
    my $incomplete = $attention->([ 'FU', 'standbys unresolved', $fu ], [ 'FA', 'final', $fa ]);
    is($incomplete, $not_assessed->(1) . ' One managed system is not final in this cycle.', 'not final and not assessed: both stated');
    my $missing = $attention->([ 'FA', 'final', $fa ], [ 'FD', 'not analysed' ]);
    is($missing, 'One managed system is not final in this cycle.', 'an expected frame not analysed: no assurance, and no capacity claim for it');
    unlike($missing, $none, 'and no assurance');
    is($attention->([ 'FA', 'standbys unresolved', $fa ], [ 'FC', 'final', $fc ]), 'One managed system is not final in this cycle.', 'before the cycle is finalised again: not final');
    like($attention->([ 'FA', 'final', $fa ], [ 'FC', 'final', $fc ]), $none, 'finalised again on the same capacity: the assurance returns');
    is($attention->([ 'FU', 'final', $fu ], [ 'FC', 'final', $fc ]), $not_assessed->(1), 'finalised again on unknown capacity: still not assessed');
    my @repeat = map { [ UUT::_cycle_estate_headline([ { model => 'state-based', frame => 'FU', state => 'final', footprint => $fu }, { model => 'state-based', frame => 'FA', state => 'final', footprint => $fa } ]) ] } (1, 2);
    is_deeply($repeat[0], $repeat[1], 'the same rows give the same summary (a repeated finalisation)');
    ok(!(grep { length($_) > 110 } @{ $repeat[0] }), 'the not-assessed line keeps within the line width');
    # A frame that clocks in later: the same calculation gives the refreshed subtotal and coverage.
    my $later = UUT::_cycle_group_totals([ @rows[0, 1], { model => 'state-based', frame => 'FD', state => 'final', group => 'DC1', footprint => $fc }, $rows[3] ]);
    is_deeply([ @{ $later->{groups}[0] }{qw(counted frames final Installed)} ], [ 3, 3, 2, 6.5 ], 'a later finalisation with one more frame: subtotal and coverage follow');
}
like($all, qr/of which VIOS\s+1\s+1\.00\s+1\.50\s+2\.00/, 'VIOS shown as part of the frame, not added to it');
# Workload apart from the VIO servers and the PowerHA standbys (review of 14 December 2026).
like($all, qr/of which workload\s+3\s+4\.00\s+4\.50\s+5\.00\n\s+of which VIOS\s+1\s+1\.00\s+1\.50\s+2\.00/, '2.1: the workload line before the VIOS line; the parts add up to the frame');
like($all =~ s/\s+/ /gr, qr/At full target, 10\.00 of the 14\.00 units carry workload; 4\.00 are VIO servers\. /, 'the headline: workload at full target, a part absent is not named');
like($all, qr/Entitlement by Role \(Workload = every LPAR except VIO servers and PowerHA standbys\):\n\s+This cycle\n\s+Role\s+LPARs\s+Current EC\s+Cycle EC\s+Target EC\s+EC net\n  Estate\s+Workload\s+6\s+8\.00\s+9\.00\s+10\.00\s+\+1\.00\n\s+VIO servers\s+2\s+2\.00\s+3\.00\s+4\.00\s+\+1\.00\n\s+Total\s+8\s+10\.00\s+12\.00\s+14\.00\s+\+2\.00\n/,
     'the role table: workload, VIO servers and the total of the estate, this cycle\'s net change beside them');
like($all, qr/Recommended Managed System Actions:\n\s+This cycle\n  Managed System\s+Shared\s+Current EC\s+Cycle EC\s+Target EC\s+EC net\s+Unallocated\s+Attention\n/, 'managed systems: this cycle\'s net change and what is left unallocated, labelled as this cycle\'s');
like($all, qr/^  FA\s+8\s+5\.00\s+6\.00\s+7\.00\s+\+1\.00\s+2\.00\s+1 pool maximum to raise;/m, 'net change signed, unallocated without a sign');
like($all, qr/^  This cycle: EC net = Cycle EC less Current EC; Unallocated = shared capacity less the Cycle EC\.$/m, 'the two columns explained in one line');
{
    my ($label, $head) = $all =~ /Recommended Managed System Actions:\n(.*)\n(.*)\n/;
    is(length($label) - length($label =~ s/^\s+//r), index($head, 'EC net'), 'the label stands over the first column of this cycle');
}
unlike($all, qr/Balance = shared capacity|balance counts|\| balance:/, 'no balance in the text: unallocated, or short');
like($all, qr/\| unallocated: 3\.00 \/ 2\.00 \/ 1\.00/, '2.1: unallocated, current, cycle and target');
is_deeply([ map { $frame_cell->($frames->[1], $_) } ('Workload Current EC', 'Workload Cycle EC', 'Workload Target EC') ], [ '4.00', '4.50', '5.00' ],
          'frame file: the workload columns, added at the end');
is_deeply([ map { UUT::_unallocated_text($_) } (-5.67, 2, -0.001, 0, undef) ], [ 'short 5.67', '2.00', '0.00', '0.00', '-' ], 'unallocated: a shortfall named, never a sign');
{
    my $role = sub { my ($n, $i, $c, $f) = @_; return { Count => $n, Installed => $i, CurrentCycle => $c, Full => $f }; };
    my $np = { name => 'NP', counted => 5, p99Frames => 4, p99 => 7.25, Installed => 10, CurrentCycle => 8.5, Full => 8,
               roles => { Workload => $role->(3, 6, 5, 5), Vios => $role->(2, 2, 2, 2), Standby => $role->(1, 2, 1.5, 1) } };
    my @lines = UUT::_cycle_role_lines({ groups => [ $np ], estate => { %$np, name => 'estate', counted => 5 } }, 1);
    my $r = join("\n", @lines);
    like($r, qr/^  NP\s+Workload\s+3\s+6\.00\s+5\.00\s+5\.00\s+-1\.00\n\s+PowerHA standbys\s+1\s+2\.00\s+1\.50\s+1\.00\s+-0\.50\n\s+VIO servers\s+2\s+2\.00\s+2\.00\s+2\.00\s+0\.00\n\s+Total\s+6\s+10\.00\s+8\.50\s+8\.00\s+-1\.50$/m,
         'a group: workload, standbys, VIO servers and their total');
    like($r =~ s/\s+/ /gr, qr/Measured use of the shared processors, P99 in cores, frames added \(not minute by minute\): NP 7\.25 \(4 of 5 managed systems measured\); Estate 7\.25 \(4 of 5 managed systems measured\)\./,
         'the measured P99 beside it, added frame by frame, with the frames it covers');
}
like($all, qr/Standbys across managed systems: 1 set, 2 UNRESOLVED/, 'unresolved standbys are stated on their frame');
like(join(' ', map { s/^\s+//r } @$text), qr/Not counted: 1 LPAR last sampled before the analysis end \(48 days earlier\), installed entitlement 19\.00\. It is marked \[HISTORIC\] in the CSV: its figures are a record, not an action for this frame\. Of these, 0 moved to another frame analysed and 1 is seen on no other frame analysed \(not confirmed as moved or removed\)\./, 'the LPAR that left is named as not counted');
is_deeply([ map { $frame_cell->($frames->[1], $_) } ('Current VP', 'Cycle VP', 'Target VP', 'LPARs Left', 'LPARs Moved', 'LPARs Left Current EC', 'LPARs On Two Systems') ],
          [ 9, 10, 8, 1, 0, '19.00', 0 ], 'frame file: LPARs that left (and how many are confirmed as moved), their installed entitlement, and LPARs on two frames');
# --- name (nfit.vms.cfg [MGSYS:<serial>]): the text names the managed system, the CSV keeps the serial beside it ----------
{
    no warnings 'once';
    local $UUT::vms_config = { names => { FA => 'PRD1-E1080' } };
    my ($nf, $np, $nt) = UUT::_cycle_footprint_lines('C1', [
        { model => 'state-based', frame => 'FA', state => 'final', lpars => 4, totals => \%groups, resolved => 0, unresolved => 0, footprint => $good },
        { model => 'state-based', frame => 'FB', state => 'final', lpars => 4, totals => \%groups, resolved => 0, unresolved => 0, footprint => $good } ], [ 'h' ]);
    my $named = join("\n", @$nt);
    is_deeply([ map { [ $frame_cell->($_, 'System Name'), $frame_cell->($_, 'System') ] } @{$nf}[1, 2] ], [ [ '', 'FB' ], [ 'PRD1-E1080', 'FA' ] ],
              'frame file: System Name beside the serial key, blank where none is set; in the order of the names as reported (FB, then PRD1-E1080)');
    like($named, qr/^  FB\s.*\n(?:.*\n)*?  PRD1-E1080\s/m, 'the estate report in the same order');
    like($named, qr/^  PRD1-E1080\s+4\s+5\.00\s+6\.00\s+7\.00/m, 'the estate report names the managed system');
    like($named, qr/^    Serial number    : FA$/m, 'and gives its serial once');
    unlike($named, qr/Serial number\s+: FB/, 'no serial line where the name is the serial');
    ok((grep { /^"C1","state-based","","PRD1-E1080","FA",/ } @$np), 'pool file: group, name and serial, as in the frame file');
}

like($all, qr/^  FC\s+not analysed$/m, 'an expected frame that was not analysed is listed without figures');
like(($all =~ s/\s+/ /gr), qr/Managed systems analysed\s+10\.00\s+12\.00\s+14\.00\s+\(2 analysed; a sum of EC, not a capacity statement\)/, 'the sum over frames is labelled as no capacity statement');
unlike($all =~ s/minutes? without spare capacity//gr, qr/\bfits\b|procure|consolidat|spare/i, 'no fit, procurement, consolidation or spare-capacity wording (the measured minutes without spare capacity aside)');
is(scalar(@$frames), 4, 'frame file: a header and one row per frame of the model');
is(scalar(@$pools), 5, 'pool file: each pool of each analysed frame on its own row');
{
    my @head = Text::ParseWords::parse_line(',', 0, $pools->[0]);
    my %row;
    @row{@head} = Text::ParseWords::parse_line(',', 0, $pools->[2]);
    is_deeply([ @row{'Pool ID', 'LPARs', 'Verdict', 'Pool Size', 'Proposed Pool Size', 'Size Change', 'Current EC', 'Cycle EC', 'Target EC', 'EC Net',
                     'Cycle Min Pool Size', 'Target Min Pool Size'} ],
              [ 5, 2, 'Raise', 4, 5, '+1', '3.50', '4.00', '4.50', '+0.50', 4, 5 ],
              'a pool row counts the LPARs still there: a target-only raise to the larger structural minimum, the ceiling change apart from the EC change');
    like($row{Reason}, qr/^This cycle's member entitlements \(4\.00\) fit; at target they total 4\.50 processing units: needed at target\.$/, 'and says when it is needed');
    like($row{Prerequisites}, qr/^Raise the pool maximum before the later EC increases that need it; check licensing\.$/, 'not a prerequisite of this cycle');
    is_deeply([ @row{'Days Observed', 'Median Use', 'Time Below 50%', 'Minutes At Maximum'} ], [ '', '', '', '' ], 'no pool observations: utilisation blank, not zero');
}

# -- Where an LPAR is at the analysis end, across the frames of a cycle (B15) --
my $t = sub { my ($ymd, $hms) = @_; return Time::Piece->strptime("$ymd " . ($hms // '00:00:00'), '%Y-%m-%d %H:%M:%S')->epoch; };
my $span = sub { my ($from, $to, @time) = @_; return { first => $t->($from), last => $t->($to, ($time[0] // '23:59:00')), lastDay => $to }; };
my $where = UUT::_cycle_membership({ FA => { m1 => $span->('2026-08-08', '2026-09-13', '10:00:00'), s1 => $span->('2026-08-08', '2026-09-13'),
                                            c1 => $span->('2026-08-08', '2026-10-31'), l1 => $span->('2026-08-08', '2026-10-30', '09:00:00'),
                                            a1 => $span->('2026-08-08', '2026-11-02', '08:00:00'), p1 => $span->('2026-08-08', '2026-10-31') },
                                     FB => { m1 => { first => $t->('2026-09-13', '10:00:30'), last => $t->('2026-10-31', '23:59:00'), lastDay => '2026-10-31' },
                                            c1 => $span->('2026-08-20', '2026-10-31'),
                                            l1 => { first => $t->('2026-10-30', '09:05:00'), last => $t->('2026-10-31', '23:59:00'), lastDay => '2026-10-31' },
                                            a1 => { first => $t->('2026-11-02', '08:01:00'), last => $t->('2026-11-05', '10:00:00'), lastDay => '2026-11-05' } } }, '2026-10-31');
is_deeply($where->{FA}{m1}, { class => 'moved', to => 'FB', from => '2026-09-13', lastDay => '2026-09-13' }, 'a confirmed move: stopped on one frame as it began on the other');
ok(!exists $where->{FB}{m1}, 'the frame it moved to holds it as an ordinary LPAR');
is_deeply($where->{FA}{s1}, { class => 'unconfirmed', lastDay => '2026-09-13' }, 'collection stopped and no other frame shows it: not confirmed as moved');
is_deeply([ $where->{FA}{c1}, $where->{FB}{c1} ], [ { class => 'conflict', with => 'FB' }, { class => 'conflict', with => 'FA' } ],
          'sampled on two frames over the same time: a conflict on both, neither chosen');
is($where->{FA}{l1}{class}, 'moved', 'a move in the last two days is settled from the sample times, not the days');
ok(!exists $where->{FA}{a1} && !exists $where->{FB}{a1}, 'a move after the analysis end changes nothing: the LPAR is where it was at the end');
ok(!exists $where->{FA}{p1}, 'an LPAR on one frame to the end needs no entry');
like(UUT::_historic_action({ lastDay => '2026-09-13' }, 'Reduce entitlement 2.00 to 1.00.', $where->{FA}{m1}),
     qr/^Historic: moved to frame FB \(last sampled on this frame 13 Sep 2026, sampled there from 13 Sep 2026\); its plan is the row on that frame\. Not counted in this frame's totals\. As analysed: Reduce entitlement 2\.00 to 1\.00\.$/,
     'the historic action names the frame once the move is established');
like(UUT::_historic_action({ lastDay => '2026-09-13', daysBefore => 48 }, undef), qr/^Historic: not sampled on this frame since 13 Sep 2026 \(48 days before the analysis end\); not counted in this frame's totals\.$/,
     'without a destination the wording stays neutral');

# A frame of the cycle with an LPAR that moved in the last two days (still counted by the analysis) and one on two frames.
my $moved_doc = $standby_doc->();
$moved_doc->{members}{x1}{lastSampled} = '2026-09-20';
$moved_doc->{members}{x1}{estateRole} = '';
$moved_doc->{members}{sa}{lastSampled} = '2026-09-21';
$plan{planM} = $moved_doc;
my $reg_m = { system => 'FA', model => 'state-based', plan => 'planM', peers => { FB => { %capture_b } }, pending => [ { lpar => 'sa', primary => 'pb' } ] };
my $mv = UUT::_cycle_finalise_frame($plan{planM}, $reg_m, { FA => $reg_m, FB => $reg_b }, {}, $plan_of, 'C1',
                                    { x1 => { class => 'moved', to => 'FB', from => '2026-09-20', lastDay => '2026-09-20' } }, {});
like($mv->{rows}{x1}{action}, qr/^Historic: moved to frame FB \(last sampled on this frame 20 Sep 2026, sampled there from 20 Sep 2026\); its plan is the row on that frame\./, 'the row of the LPAR that moved becomes historic and names the frame');
is($mv->{rows}{x1}{entitlement}, '1.50', 'its figures stay as a record');
like($mv->{rows}{x1}{comments}, qr/^\[HISTORIC\]; /, 'and the row is tagged');
is_deeply($mv->{delta}{ExclStandby}, { Count => -1, Installed => -1.5, Target => -1.5, CurrentCycle => -1.5 }, 'it leaves the frame totals it was counted in');
is_deeply([ map { ($_->{PoolId}, $_->{Status}, 0 + sprintf('%.2f', $_->{ProposedSum})) } @{ $mv->{pools} } ], [ 5, 'FITS', 3 ], 'and its pool: the standby\'s increase now fits');
is($mv->{rows}{sa}{comments}, 'note', 'so the standby\'s row carries no pool alert');
ok((grep { /x1: moved to frame FB/ } UUT::_cycle_finalise_lines('C1', $mv, {})), 'the finalisation block states the move');
my $cf = UUT::_cycle_finalise_frame($plan{planM}, $reg_m, { FA => $reg_m, FB => $reg_b }, {}, $plan_of, 'C1', { x1 => { class => 'conflict', with => 'FB' } }, {});
like($cf->{rows}{x1}{action}, qr/^Also sampled on frame FB over the same time: which frame holds this LPAR is unresolved, and the totals of both frames may include it twice\. No change\.$/, 'a conflict is stated on the row');
like($cf->{rows}{x1}{comments}, qr/\[ON_TWO_FRAMES\]/, 'and tagged');
ok(!$cf->{delta}{ExclStandby}, 'it stays counted: nothing is dropped silently');
my $cfp = UUT::_cycle_footprint_frame({ %{ $cf->{doc} }, frame => { sharedProcessors => { status => 'agreed', processors => 8, reporters => 1, values => { 8 => 1 } } } });
like($cfp->{assessment}, qr/^not assessed: 1 LPAR is sampled on this frame and on another over the same time; which frame holds it is unresolved$/, 'and the frame\'s capacity is not assessed while it is unresolved');

# -- Pool reduction candidate in the footprint (B6): worked out from the plan's figures, again after finalisation --
my $reduction_evidence = { 7 => { pool => 7, maximum => 12, cadenceMinutes => 1, days => 30, daysObserved => 30, coverage => 1, worstDayCoverage => 1, peak => 1.20,
    peakDay => '2026-09-12T00:00:00Z', secondDayPeak => 1.10, daysNearPeak => 2, routineDayPeak => 1.00, atMaximum => { minutes => 0, days => 0 }, changes => [],
    contestedMembers => [], frame => { assessed => 1, observations => 43200, withoutSpareCores => 0 }, events => [] } };
my $pool_doc = sub
{
    my ($standby) = @_;
    return { window => { end => '2026-10-31' }, poolReduction => { evidence => $reduction_evidence }, members => {
        act => { installedVPs => 4, lastSampled => '2026-10-31', planningProfile => 'P', profiles => { P => { currentCycle => { VPs => 4 } } }, published => { VPs => 4 },
                 poolMember => { pool_id => 7, pool_cpu => 12, current_ent => 4, proposed_ent => 1, cycle_ent => 1 } },
        sb  => { installedVPs => 4, lastSampled => '2026-10-31', estateRole => 'standby', planningProfile => 'P', profiles => { P => { currentCycle => { VPs => 4 } } },
                 published => { VPs => 4 }, %$standby } } };
};
# Before finalisation: the standby is pending, on its primary's installed figure. Its takeover need is not known.
my $before_fp = UUT::_cycle_footprint_frame($pool_doc->({ pendingRole => { type => 'haStandby', primary => 'pb' },
    role => { type => 'haStandby', primaryTarget => { entitlement => 4, source => 'installed' } },
    poolMember => { pool_id => 7, pool_cpu => 12, current_ent => 3, proposed_ent => 1, cycle_ent => 1 } }));
my ($before_pool) = grep { $_->{Pool} == 7 } @{ $before_fp->{pools} };
is_deeply([ @{ $before_pool->{Reduction} }{qw(verdict candidate normalOperation)}, $before_pool->{Reduction}{takeover}{state} ], ['withheld', 2, 2, 'unknown'],
          'footprint before finalisation: the standby\'s takeover need is not known, the reduction is withheld; the normal-operation figure is shown');
# After finalisation: the role is set from the primary's plan (target 2.40) and the standby's own figures changed (0.60).
my $after_fp = UUT::_cycle_footprint_frame($pool_doc->({ role => { type => 'haStandby', primaryTarget => { entitlement => 2.4, source => 'cycle' } },
    poolMember => { pool_id => 7, pool_cpu => 12, current_ent => 3, proposed_ent => 0.6, cycle_ent => 0.6 } }));
my ($after_pool) = grep { $_->{Pool} == 7 } @{ $after_fp->{pools} };
is_deeply([ @{ $after_pool->{Reduction} }{qw(verdict candidate setBy)}, $after_pool->{Reduction}{takeover}{full}, $after_pool->{Reduction}{structural}{full} ],
          ['candidate', 4, 'takeover', 4, 2],
          'after finalisation: candidate, verdict and reasons are worked out again from the finalised figures on the same evidence (1.00 + 2.40 at takeover = 4)');
is_deeply([ map { $_->{code} } @{ $after_pool->{Reduction}{prerequisites} } ], [qw(memberReductions reserve futureEvents licensing)],
          'with its dependencies: the members total 7.00 installed, so they are reduced first');
my (undef, $pool_csv, $fp_text) = UUT::_cycle_footprint_lines('c1', [ { model => 'state-based', frame => 'FA', state => 'final', lpars => 2, totals => \%groups, resolved => 1, unresolved => 0, footprint => $after_fp } ], [ 'h' ]);
like($pool_csv->[0], qr/^"Cycle","Model","Group","System Name","System","Pool ID","Pool Name","LPARs","Verdict","Pool Size","Proposed Pool Size","Size Change","Reason","Prerequisites","Cycle Min Pool Size","Target Min Pool Size","Measured Use Min Size","Takeover Min Size","Current EC","Cycle EC","Target EC","EC Net","Days Observed","Coverage %","Median Use","P95 Use","P99 Use","Highest Use","Peak % of Current Size","Peak % of Proposed Size","Time Below 50%","Time 50-80%","Time High","Time At Maximum","Minutes At Maximum","Days At Maximum","Longest At Maximum \(min\)","Joint Check","Joint Evidence","Joint Pool Minutes","Joint Core Minutes","Outside Hours Pool Minutes"$/, 'cycle-pools.csv: verdict, candidate, reasons and prerequisites in columns of their own');
my ($pool_row) = grep { /,"FA","7",/ } @$pool_csv;
like($pool_row, qr/,"Reduction candidate","12","4","-8","The smallest maximum that holds the known takeover provision is 4; a candidate for review, not an instruction\.","Reduce the members' entitlements first: installed they total 7\.00, so the maximum cannot go below 7 until then; confirm the pool reserve/,
     'a conditional reduction: verdict, sizes, reason and the prerequisites kept apart');
like(join(' ', map { s/^\s+//r } @$fp_text), qr/FA \| Shared Processor Pool 7 \| maximum: 12 \| .* \| holds this cycle's and the target's entitlements \| Reduction candidate, 12 to 4, on conditions Reduction candidates are for the planner, never an instruction\. The reasons and the conditions of each verdict are in cycle-pools\.csv \(Reason, Prerequisites\), with the measured utilisation of each pool, and in 2\. Shared Processor Pool Plan of each rationale\./,
     'cycle-footprint.txt carries the candidate as a review item, in one line, and says where its conditions are');
# --- Pool verdicts (cycle-pools.csv, review of 5 December 2026): the size proposed apart from the authority to act on it ---
{
    my $base = sub { my (%o) = @_; return { Default => 0, Pool => 6, Maximum => 10, MinCurrentCycle => 12, MinFull => 12, Installed => 5.70,
                                            CurrentCycle => 11.64, Full => 11.64, %o }; };
    my $v = UUT::_pool_verdict($base->());
    is_deeply([ @{$v}{qw(verdict proposed change when)} ], [ 'Raise', 12, 2, 'this cycle' ], 'a raise needed this cycle: 10 to 12 (+2)');
    is($v->{reason}, "This cycle's member entitlements total 11.64 processing units.", 'its reason: the entitlements, not the ceiling change');
    is($v->{prerequisites}, 'Raise the pool maximum before applying the affected EC increases; check licensing.', 'and a prerequisite of this cycle');
    $v = UUT::_pool_verdict($base->(MinCurrentCycle => 9, MinFull => 13, CurrentCycle => 8.20, Full => 12.40));
    is_deeply([ @{$v}{qw(verdict proposed change when)} ], [ 'Raise', 13, 3, 'at target' ], 'target only: the larger minimum, needed at target');
    $v = UUT::_pool_verdict($base->(MinCurrentCycle => 9, MinFull => 9, Use => { trial => { from => 10, to => 11, lpars => [qw(a b)] }, atMaximum => { minutes => 856, days => 85 } }));
    is_deeply([ @{$v}{qw(verdict proposed change)} ], [ 'Trial raise', 11, 1 ], 'a trial raise: one unit');
    like($v->{reason}, qr/^At its maximum of 10 in 856 minutes on 85 days, with busy work above entitlement on 2 LPARs in their profile hours\. A trial, not a measured requirement\.$/, 'stated as a trial');
    $v = UUT::_pool_verdict($base->(MinCurrentCycle => 12, MinFull => 12, Use => { trial => { from => 10, to => 11, lpars => ['a'] } }));
    is($v->{verdict}, 'Raise', 'a required raise covers a trial');
    my $withheld = sub { return $base->(MinCurrentCycle => 2, MinFull => 2, Reduction => { verdict => 'withheld', reasons => [ map { { code => $_->[0], text => $_->[1] } } @_ ] }); };
    $v = UUT::_pool_verdict($withheld->([ 'takeover', 'the takeover requirement of s1 is not known to nFit' ], [ 'coverage', '91.6% of the minutes hold a credible reading, 99% needed' ]));
    is_deeply([ @{$v}{qw(verdict proposed)} ], [ 'Hold', undef ], 'a known reason to keep the maximum: Hold, whatever the evidence');
    like($v->{reason}, qr/^Reduction withheld: the takeover requirement of s1 is not known to nFit; 91\.6% of the minutes/, 'with every reason');
    is(UUT::_pool_verdict($withheld->([ 'coverage', '91.6% of the minutes hold a credible reading, 99% needed' ]))->{verdict}, 'Not assessed',
       'evidence that cannot support a verdict: Not assessed');
    $v = UUT::_pool_verdict($base->(MinCurrentCycle => 2, MinFull => 2));
    is_deeply([ @{$v}{qw(verdict reason)} ], [ 'Not assessed', 'No pool observations for this pool in the period.' ], 'no observations: Not assessed');
    $v = UUT::_pool_verdict($base->(MinCurrentCycle => 2, MinFull => 2, Reduction => { verdict => 'none', needed => 10 }, Use => { verdict => 'fullRarely' }));
    is_deeply([ @{$v}{qw(verdict proposed)} ], [ 'Hold', undef ], 'no lower maximum: Hold');
    like($v->{reason}, qr/^No lower maximum: the largest of the size needs .* is 10\.$/, 'with what sets it');
    like(UUT::_pool_verdict($base->(MinCurrentCycle => 2, MinFull => 2, Reduction => { verdict => 'none', needed => 11 },
                                    Use => { verdict => 'fullRarely', atMaximum => { minutes => 40, days => 1 } }))->{reason},
         qr/^No lower maximum: the pool was at its maximum in 40 minutes, so its measured use is a lower bound\. Too seldom to act on\.$/,
         'at its maximum: measured use is a lower bound');
    is(UUT::_pool_verdict({ Default => 1, Pool => 0 }, 47.67)->{reason}, "Its limit is the frame's shared processor capacity, not a pool maximum: the frame has a balance of 47.67 at the cycle allocation (cycle-footprint.csv).",
       'the default pool: the frame check, no size');
    like(UUT::_pool_verdict({ Default => 1, Pool => 0 }, -5.67)->{reason}, qr/short of shared capacity by 5\.67/, 'and a frame shortfall');
    is(UUT::_pool_verdict({ Default => 1, Pool => 0 }, 1)->{verdict}, 'Default pool', 'verdict Default pool');
    # The utilisation cells: bands of the credible minutes, which add to 100%; blank where nothing was measured, 0 where it was measured as none.
    my $use = UUT::_pool_use_record({ 6 => { Observed => 1000, P50 => 5.28, P95 => 8.13, P99 => 9.63, Peak => 9.94, Full => 0, FullDays => 0, Longest => 0, Cadence => 1,
                                             Bands => { low => 333, medium => 333, high => 334, atMaximum => 0 }, Verdict => 'open', Maximum => 10, Earlier => [], Period => { Observed => 1000 },
                                             Current => { maximum => 10, from => 0, to => 86400, observed => 1000, coverage => 0.69, full => 0, days => 0, longest => 0 } } }, {});
    my $c = UUT::_pool_use_cells({ Pool => 6, Maximum => 10, Use => $use->{6}, Evidence => { daysObserved => 85, coverage => 0.9991, peak => 9.94 } }, 12);
    is_deeply([ @{$c}{'Days Observed', 'Coverage %', 'Median Use', 'P95 Use', 'P99 Use', 'Highest Use', 'Peak % of Current Size', 'Peak % of Proposed Size'} ],
              [ 85, '99.9', '5.28', '8.13', '9.63', '9.94', '99.4', '82.8' ], 'measured utilisation, and the peak against the current and the proposed size');
    is_deeply([ @{$c}{'Time Below 50%', 'Time 50-80%', 'Time High', 'Time At Maximum', 'Minutes At Maximum', 'Days At Maximum', 'Longest At Maximum (min)'} ],
              [ '33.3', '33.3', '33.4', '0.0', 0, 0, 0 ], 'time bands, and a measured zero at the maximum');
    is(List::Util::sum(@{$c}{'Time Below 50%', 'Time 50-80%', 'Time High', 'Time At Maximum'}), 100, 'the bands add to 100%');
    is($c->{'Peak % of Proposed Size'}, '82.8', 'proposed size given');
    is(UUT::_pool_use_cells({ Pool => 6, Maximum => 10 }, undef)->{'Time Below 50%'}, '', 'no evidence: blank');
}
{
    # The note after the pools is one sentence wrapped to the width: no line over it, and no fragment between its lines.
    my ($from) = grep { $fp_text->[$_] =~ /^  Reduction candidates are for the planner/ } (0 .. $#$fp_text);
    my @note;
    for (my $i = $from // scalar(@$fp_text); $i <= $#$fp_text && $fp_text->[$i] =~ /\S/; $i++)
    {
        push @note, $fp_text->[$i];
    }
    ok(@note >= 2 && !(grep { length($_) > 110 } @note) && !(grep { length($_) < 60 } @note[0 .. $#note - 1]),
       'cycle-footprint.txt: the note on reduction reviews is wrapped to the width, with no short line inside it');
}
like(join(' ', map { s/^\s+//r } @$fp_text), qr/Takeover check +: known single takeover; standby: 1; requirement known for: 1; largest increment this cycle: 1\.80.*, at target: 1\.80.* Detail +: 1\.3 Managed System Shared Processor Capacity Summary, in the rationale of this managed system/,
     'cycle-footprint.txt states the frame check in a few lines and refers to the rationale for the whole');
# A plan without pool evidence: the footprint is as before.
my $plain_fp = UUT::_cycle_footprint_frame({ window => { end => '2026-10-31' }, members => $pool_doc->({ poolMember => { pool_id => 7, pool_cpu => 12, current_ent => 3 } })->{members} });
ok(!exists((grep { $_->{Pool} == 7 } @{ $plain_fp->{pools} })[0]{Reduction}), 'no pool evidence in the plan: no candidate, the pool line as it was');

# -- The joint check of entitlement reductions at finalisation (v10 B7) --
# The primary's target is 1.00, so the standby's share is 0.50 and its own 0.80 stands: a reduction from 2.00,
# decided here and not in the analysis. x1 is reduced from 1.50 to 1.00 by the analysis. The evidence saved with
# the plan is replayed on the finalised figures; a member that does not change stays in the replay.
{
    my $T = 1_790_000_040;
    my $with_joint = sub
    {
        my (%over) = @_;
        my $doc = $standby_doc->();
        $doc->{members}{sa}{profiles}{'P-95'}{cutProtection} = $over{protection} if ($over{protection});
        my $x1 = $doc->{members}{x1};
        $x1->{profiles}{'P-95'}{entitlement} = 1;
        @{ $x1->{poolMember} }{qw(proposed_ent cycle_ent)} = (1, 1);
        $x1->{published}{entitlement} = '1.00';
        my $evidence = { members => [qw(sa x1)], cadence => 1, notAssessed => {},
                         support => { sa => { paired => 1000, classified => 1000, contested => 3 }, x1 => { paired => 1000, classified => 1000, contested => 3 } },
                         readings => [ [ $T, 0, 1.2, 1 ], [ $T, 1, 1.4, 1 ], [ $T + 60, 0, 1.2, 1 ], [ $T + 600, 0, 0.6, 0 ] ] };
        # The record of the analysis: only x1 is a reduction then (the standby's role is pending).
        my $record = UUT::_joint_check_record({ 5 => $evidence }, UUT::_joint_members($doc->{members}));
        if ($over{truncated})
        {
            $record->{evidence}{5} = UUT::_joint_evidence_for_plan($evidence, 3);
            $record->{results}{5}{completeness}{state} = 'limitReached';
        }
        $doc->{jointCheck} = $record;
        return $doc;
    };
    local $plan{planB} = $primary_doc->(member => { profiles => { 'P-99' => { entitlement => 1, recommendedVPs => 2 } } });

    local $plan{planA} = $with_joint->();
    is_deeply([ sort keys %{ $plan{planA}{jointCheck}{results}{5}{levels} } ], ['x1'], 'in the analysis the pending standby is followed in the evidence, and is not yet a reduction');
    is($plan{planA}{jointCheck}{results}{5}{target}{allHours}{lparMinutes}, 1, 'the analysis: x1 exposed in one minute');
    my $kept_before = UUT::_cycle_canonical($plan{planA}{jointCheck});

    # Replayed again on the finalised figures.
    my $j = UUT::_cycle_finalise_frame($plan{planA}, $reg_a, { FA => $reg_a, FB => $reg_b }, {}, $plan_of, 'C1');
    my $res = $j->{doc}{jointCheck}{results}{5};
    my ($cycle_ent, $target_ent) = @{ $res->{levels}{sa} };
    is($target_ent, 0.8, 'the standby is resolved to its own 0.80: a reduction made at finalisation');
    is($res->{state}, 'replayed', 'the saved evidence is replayed on the finalised figures');
    is_deeply([ @{ $res->{target}{profileHours} }{qw(poolMinutes lparMinutes mostTogether longestEpisode)}, $res->{target}{otherHours}{poolMinutes} ], [ 2, 3, 2, 2, 0 ],
        'at the full targets: the standby and the unchanged x1 together in one minute; the 0.60 outside its hours is not exposed');
    is($res->{target}{profileHours}{shortfall}, 1.2, 'shortfall 2 x (1.20 - 0.80) + (1.40 - 1.00)');
    is($res->{cycle}{allHours}{members}{sa}{minutes} // 0, ($cycle_ent < 1.2 - 0.005 ? 2 : 0), "this cycle's figure ($cycle_ent) is assessed apart from the target");
    is(ref($j->{joint}), 'HASH', 'the changed result is handed to the rationale block');
    like(join("\n", UUT::_cycle_finalise_lines('C1', $j, undef)), qr/Joint Check of Entitlement Reductions.*Made again on the finalised figures of the planning cycle.*Pool 5: 2 LPARs with an entitlement reduction\./s,
        'and the Cycle Finalisation block carries the section, said to be made again');
    is($j->{doc}{jointCheck}{protectedLevel}{sa}{target}{outcome}, 'notKnown', 'no protected level was recorded for it: not known');
    is(UUT::_cycle_canonical($plan{planA}{jointCheck}), $kept_before, 'the provisional record is not changed');
    is_deeply([ (UUT::_joint_csv_cells($res))[0, 1] ], [ 'exposed', 'complete' ], 'cycle-pools.csv: the check and the evidence, apart');

    # A protected level above the resolved figure, with no policy behind the figure: held at the installed pair.
    $plan{planA} = $with_joint->(protection => { status => 'bound', bound => { busy => 1.2, ladder => 1.3, consumed => 1.5 } });
    my $h = UUT::_cycle_finalise_frame($plan{planA}, $reg_a, { FA => $reg_a, FB => $reg_b }, {}, $plan_of, 'C1');
    is_deeply([ @{ $h->{rows}{sa} }{qw(entitlement VPs)} ], [ '2.00', 4 ], 'below its protected level of 1.30: held at the installed entitlement and VPs');
    like($h->{rows}{sa}{comments}, qr/^\[PROTECTED_LEVEL_HELD\]/, 'the row is tagged');
    like($h->{rows}{sa}{action}, qr/would leave the entitlement below its protected level of 1\.30/, 'and its action says why');
    is($h->{doc}{members}{sa}{role}{protectedLevelHold}{required}, 1.3, 'the plan records the hold and its level');
    is($h->{doc}{members}{sa}{role}{targetEntitlement}, 0.8, 'the full requirement stays visible as the target');
    is($h->{doc}{members}{sa}{poolMember}{cycle_ent}, 2, 'the pool check counts the held figure');
    is($h->{doc}{jointCheck}{protectedLevel}{sa}{cycle}{outcome}, 'heldUnexplained', 'the outcome of this cycle is the hold');
    is($h->{doc}{jointCheck}{protectedLevel}{sa}{target}{outcome}, 'heldUnexplained', 'and the full target is marked as below the level too');
    ok(!exists $h->{doc}{jointCheck}{results}{5}{cycle}{allHours}{members}{sa}, 'the joint result is made after the hold: the standby is not exposed this cycle');

    # Truncated evidence and a changed figure: not reassessed; the earlier result only as superseded.
    $plan{planA} = $with_joint->(truncated => 1);
    my $t = UUT::_cycle_finalise_frame($plan{planA}, $reg_a, { FA => $reg_a, FB => $reg_b }, {}, $plan_of, 'C1');
    my $tr = $t->{doc}{jointCheck}{results}{5};
    is_deeply([ @{$tr}{qw(state reason)} ], [ 'notReassessed', 'saved evidence limit reached' ], 'truncated evidence and a changed figure: not reassessed');
    ok(!exists $tr->{cycle} && !exists $tr->{target}, 'the earlier result is not carried forward as the verdict');
    is(UUT::_cycle_canonical($tr->{superseded}{levels}), '{"x1":[1,1]}', 'it is kept only as superseded, with the figures it was made on');
    is_deeply([ UUT::_joint_csv_cells($tr) ], [ 'not reassessed', 'limit reached', '', '', '' ], 'cycle-pools.csv says so, with no figures');
    like(join("\n", UUT::_joint_check_lines($t->{doc}{jointCheck}, 1)), qr/Not reassessed: saved evidence limit reached\..*limited to 5,000 readings.*Superseded \(made on the figures before the change/s,
        'the rationale says why, and labels the earlier result as superseded');
    is($t->{doc}{jointCheck}{protectedLevel}{sa}{target}{outcome}, 'notKnown', 'the protected-level check still runs: it needs no readings');

    # A member without PhysB beside them: after finalisation it is still not assessed, and the exposure measured on
    # the others still stands (missing evidence is neither zero nor a reason to hide what was measured).
    {
        my $doc = $with_joint->();
        $doc->{members}{x2} = { planningProfile => 'P-95', installedEntitlement => 1.0, installedVPs => 2, poolId => 5, poolSize => 4,
                                profiles => { 'P-95' => { entitlement => 0.4, recommendedVPs => 1, tacticalVPs => 1 } },
                                poolMember => { pool_id => 5, pool_cpu => 4, current_ent => 1.0, proposed_ent => 0.4, cycle_ent => 0.4, lowest_ent => 0.4,
                                                planning_profile => 'P-95', tier_source => 'configured' },
                                published => { entitlement => '0.40', VPs => 1, action => 'Reduce.', ownAction => 'Reduce.', comments => '', ownComments => '', alerts => [] } };
        $doc->{jointCheck}{evidence}{5}{notAssessed} = { x2 => 'no PhysB measurement in the period' };
        $doc->{jointCheck} = UUT::_joint_check_record($doc->{jointCheck}{evidence}, UUT::_joint_members($doc->{members}));
        local $plan{planA} = $doc;
        my $m = UUT::_cycle_finalise_frame($plan{planA}, $reg_a, { FA => $reg_a, FB => $reg_b }, {}, $plan_of, 'C1');
        my $mr = $m->{doc}{jointCheck}{results}{5};
        is_deeply([ $mr->{state}, $mr->{completeness}{state}, $mr->{completeness}{notAssessed} ], [ 'replayed', 'incomplete', { x2 => 'no PhysB measurement in the period' } ],
            'after finalisation: the member without PhysB is still not assessed');
        ok(!exists $mr->{target}{allHours}{members}{x2} && $mr->{target}{allHours}{poolMinutes} == 2, 'it is not counted as zero, and the exposure of the others stands');
        is_deeply([ UUT::_joint_csv_cells($mr) ], [ 'exposed', 'incomplete: 2 of 3 LPARs', $mr->{cycle}{allHours}{poolMinutes}, sprintf('%.2f', $mr->{cycle}{allHours}{shortfall}), 0 ],
            'cycle-pools.csv: exposed, and the evidence incomplete (this cycle\'s figures)');
    }

    # Truncated evidence and no change of figures (the primary's frame is not analysed): the analysis result stands.
    my $same = UUT::_cycle_finalise_frame($plan{planA}, $reg_a, { FA => $reg_a }, {}, $plan_of, 'C1');
    is($same->{doc}{jointCheck}{results}{5}{state}, 'replayed', 'unchanged figures: the complete result of the analysis stands');
    is($same->{doc}{jointCheck}{results}{5}{target}{allHours}{lparMinutes}, 1, 'with its figures');
    is($same->{joint}, undef, 'and nothing is added to the rationale');
}

# -- A fixed standby's takeover requirement from its primary's plan in the cycle (v10 B8) --
# A reporting dependency only: the standby's 0.10 and its VPs are not touched, and it is not pending.
{
    my $fixed_doc = sub
    {
        my $doc = $standby_doc->();
        my $sa = $doc->{members}{sa};
        delete $sa->{pendingRole};
        $sa->{role} = { type => 'haStandbyFixed', profile => 'P-95', primary => 'pb', fixedEntitlement => 0.1, targetEntitlement => 0.1, targetVPs => 1, entitlement => 0.1, VPs => 1 };
        $sa->{roleEvidence}{sizing} = { policy => 'standby_fixed' };
        @{ $sa->{poolMember} }{qw(proposed_ent cycle_ent)} = (0.1, 0.1);
        @{ $sa->{published} }{qw(entitlement VPs)} = ('0.10', 1);
        return $doc;
    };
    my $fixed_primary = sub
    {
        my (%over) = @_;
        my $doc = $primary_doc->(%over);
        $doc->{members}{pb}{roleEvidence}{sizing} = { policy => 'standby_fixed' };
        return $doc;
    };
    local $plan{planA} = $fixed_doc->();
    local $plan{planB} = $fixed_primary->();
    my $reg_fixed = { %$reg_a, pending => [] };
    my %frames = (FA => $reg_fixed, FB => $reg_b);
    my $look = UUT::_cycle_fixed_takeovers($plan{planA}, $reg_fixed, \%frames, $plan_of, 'C1');
    is_deeply($look, { sa => { requirement => 6, VPs => 7, source => 'the target of pb in its plan of this planning cycle (frame FB)' } },
        'a compatible plan of the primary, registered in the cycle: its planning-profile target is the requirement');
    my $fp = UUT::_cycle_footprint_frame($plan{planA}, $look);
    my ($case) = @{ $fp->{frameCheck}{takeover}{cases} };
    is_deeply([ $fp->{frameCheck}{takeover}{known}, $case->{requirement}, $case->{increment}{Full}, $case->{planned}{Full} ], [ 1, 6, 5.9, 0.1 ],
        'the frame check: increment 5.90 above the fixed 0.10');
    like(join(' ', @{ $case->{prerequisites}{Full} }), qr/VPs: 1 planned, at least 6 needed to carry 6\.00.*pool 5: maximum 4/, 'with its VP and pool prerequisites beside it');
    is_deeply([ @{ $plan{planA}{members}{sa}{role} }{qw(entitlement VPs)}, exists $plan{planA}{members}{sa}{pendingRole} ? 1 : 0 ], [ 0.1, 1, 0 ],
        'the standby keeps its fixed entitlement and VPs, and is not pending');
    # Finalising the frame changes nothing of the standby: no role sizing is applied again.
    my $f = UUT::_cycle_finalise_frame($plan{planA}, $reg_fixed, \%frames, {}, $plan_of, 'C1');
    is_deeply([ @{ $f->{doc}{members}{sa}{role} }{qw(type entitlement VPs)}, scalar @{ $f->{standbys} } ], [ 'haStandbyFixed', 0.1, 1, 0 ], 'finalisation leaves the fixed standby as it is');
    # Without the lookup (the analysis itself): unknown, saying where it becomes known.
    like(UUT::_cycle_footprint_frame($plan{planA})->{frameCheck}{takeover}{unknown}[0]{reason}, qr/the finalisation of a planning cycle looks for its plan/, 'in the analysis alone it is unknown');
    # The order in which the frames were analysed or are read makes no difference: the lookup reads registered plans only.
    is(UUT::_cycle_canonical(UUT::_cycle_fixed_takeovers($plan{planA}, $reg_fixed, { FB => $reg_b, FA => $reg_fixed }, $plan_of, 'C1')), UUT::_cycle_canonical($look), 'the same in either order');
    # Incompatible: other options; the primary's frame not in the cycle; another capture; no target. Each unknown, with its reason.
    $plan{planB} = $fixed_primary->(settings => { options => { enddate => '2026-09-21', 'guarantee-policy' => 'strict' } });
    like(UUT::_cycle_fixed_takeovers($plan{planA}, $reg_fixed, \%frames, $plan_of, 'C1')->{sa}{reason}, qr/^the plan of pb on frame FB is not used: its saved plan was made with other options$/, 'other options: not used');
    $plan{planB} = $fixed_primary->();
    like(UUT::_cycle_fixed_takeovers($plan{planA}, $reg_fixed, { FA => $reg_fixed }, $plan_of, 'C1')->{sa}{reason}, qr/^no frame analysed in this planning cycle holds its primary pb$/, 'no frame of the cycle holds the primary: unknown, no other saved plan looked for');
    like(UUT::_cycle_fixed_takeovers($plan{planA}, { %$reg_fixed, peers => { FB => { %capture_b, data => { size => 11 } } } }, \%frames, $plan_of, 'C1')->{sa}{reason},
         qr/^the staged data of frame FB read for its cluster is not the data that frame was analysed on$/, 'another capture: not used');
    $plan{planB} = $fixed_primary->(member => { roleEvidence => { %{ $evidence->('standby') }, sizing => { policy => 'standby_fixed' } } });
    like(UUT::_cycle_fixed_takeovers($plan{planA}, $reg_fixed, \%frames, $plan_of, 'C1')->{sa}{reason}, qr/read the cluster roles differently/, 'the primary read in another role: not used');
    # A share standby is not looked up here: its floor is the business of the role finalisation.
    is_deeply(UUT::_cycle_fixed_takeovers($standby_doc->(), $reg_a, \%frames, $plan_of, 'C1'), {}, 'only fixed standbys are looked up');
}

# --- The CPU and Pool Plan of a finalised frame's rationale (v10 B9) -------------------------------
{
    # The rationale as the analysis wrote it, from the provisional plan; then made again from the final plan.
    my $provisional = { %{ $plan{planA} }, cycle => { id => 'C1', state => 'provisional' } };
    my $final = UUT::_cycle_finalise_frame($plan{planA}, $reg_a, { FA => $reg_a, FB => $reg_b }, {}, $plan_of, 'C1');
    my ($summary, $table, $footprint) = UUT::_plan_derived_blocks($provisional);
    my ($pool_id) = map { $_->{Pool} } grep { !$_->{Default} } @{ $footprint->{pools} };
    my %measured = defined $pool_id ? ($pool_id => [ '    Measured use (cores): median 1.00, P95 2.00, P99 2.50, peak 2.70; never at', '      its maximum.' ]) : ();
    my $block = sub { return join("\n", @_) . "\n"; };
    my $written = "HEAD\n" . $block->(@$summary) . $block->('', '=' x 70, 'Recommended Actions (planning profile of each LPAR)', '=' x 70, '  ACTIONS', '')
                . $block->(UUT::_frame_check_lines($footprint->{frameCheck}, 'analysis')) . $block->(UUT::_plan_pool_lines($provisional, $footprint, \%measured))
                . $block->(@$table) . $block->('', '=' x 70, 'VIOS Pairs', '=' x 70, '  ROLES', '');
    # The detail: each LPAR's summary as the analysis wrote it, from the provisional plan (v10 B9b).
    my $lpar_before = UUT::_plan_lpar_summary_blocks($provisional, $footprint);
    my $banner = sub { return "\n" . ('#' x 70) . "\n# Rationale for VM: $_[0]\n" . ('#' x 70) . "\n\n"; };
    $written .= join('', map { $banner->($_) . $block->(@{ $lpar_before->{$_}{summary} }) . "\nPROFILE of $_\n" } sort keys %$lpar_before) . "DETAIL\n";
    my @record = UUT::_cycle_finalise_lines('C1', $final, undef, 1);
    my $once = UUT::_plan_refresh_text($written, $final->{doc}, \@record);
    my $twice = UUT::_plan_refresh_text($once, $final->{doc}, \@record);
    is($twice, $once, 'plan refresh: a second finalisation writes the same text');
    isnt($once, $written, 'plan refresh: the plan is made again');
    like($once, qr/Planning cycle +: C1: final\n/, 'plan refresh: the summary states the cycle as final');
    unlike($once, qr/provisional until the cycle is finalised/, 'plan refresh: nothing still calls the plan provisional');
    like($once, qr/Made on the finalised plans of the planning cycle\./, 'plan refresh: the frame check is the one made on the final plan');
    unlike($once, qr/A planning cycle makes this check again/, 'plan refresh: and the analysis-time frame check is gone');
    is(scalar(() = $once =~ /\n={70}\n(?:CPU and Pool Plan|Pools of the Plan|Default Pool and Frame Check|LPARs of the Plan \(planning profile\)|Cycle Finalisation[^\n]*)\n={70}\n/g), 5,
       'plan refresh: each derived section once, with the record of the finalisation');
    ok(index($once, 'CPU and Pool Plan') < index($once, 'Cycle Finalisation') && index($once, 'Cycle Finalisation') < index($once, "\nRecommended Actions (planning"),
       'plan refresh: the record follows the summary');
    like($once, qr/\AHEAD\n.*\n  ACTIONS\n.*\n  ROLES\n\n.*DETAIL\n\z/s, 'plan refresh: what the analysis alone can state is kept, in its place');
    # Each LPAR's summary is made again from the final plan: it states what the LPAR table and the CSV state.
    my $lpar_after = UUT::_plan_lpar_summary_blocks($final->{doc}, (UUT::_plan_derived_blocks($final->{doc}))[2]);
    my @changed = grep { join("\n", @{ $lpar_before->{$_}{summary} }) ne join("\n", @{ $lpar_after->{$_}{summary} }) } sort keys %$lpar_before;
    ok(scalar(@changed), 'plan refresh: the finalisation changes the summary of at least one LPAR (' . scalar(@changed) . ')');
    foreach my $lpar (sort keys %$lpar_after)
    {
        my $want = $banner->($lpar) . $block->(@{ $lpar_after->{$lpar}{summary} }) . "\nPROFILE of $lpar\n";
        ok(index($once, $want) >= 0, "plan refresh: the summary of $lpar is the one of the final plan, and what follows it is kept");
    }
    is(scalar(() = $once =~ /^Summary \(planning profile/mg), scalar(keys %$lpar_after), 'plan refresh: one summary an LPAR');
    SKIP:
    {
        skip 'no user-defined pool in this fixture', 3 unless (defined $pool_id);
        like($once, qr/\n  Shared Processor Pool \Q$pool_id\E\n    Verdict +: \S.*\n    Check +: /, 'plan refresh: the pool has its block');
        is(scalar(() = ($once =~ s/\s+/ /gr) =~ /Measured Utilisation : Median: 1\.00 cores \| P95: 2\.00 cores \| P99: 2\.50 cores \| Peak: 2\.70 cores \(never at its maximum\)/g), 1,
           'plan refresh: its measured use is carried over as written');
        like(join(' ', map { s/^\s+//r } @{ UUT::_plan_pool_measured($once =~ /(\n={70}\nPools of the Plan\n.*?)(?=\n={70}\n)/s ? $1 : '')->{$pool_id} // [] }),
             qr/^Measured Utilisation +: Median: 1\.00 cores \| P95: 2\.00 cores \| P99: 2\.50 cores \| Peak: 2\.70 cores \(never at its maximum\)$/, 'plan refresh: and can be read again');
    }
    # A rationale written before the plan existed keeps its text, with the record at its end.
    is(UUT::_plan_refresh_text("OLD\n", $final->{doc}, \@record), "OLD\n" . $block->(@record), 'plan refresh: an earlier rationale gets the record at its end');
    is(UUT::_plan_refresh_text("OLD\n", $final->{doc}, []), "OLD\n", 'plan refresh: and nothing where there is no record');
}

# --- One block a pool (v10 B9): the joint check in one line when nothing was observed, in full otherwise --------
{
    my $scope = sub { return { poolMinutes => $_[0], lparMinutes => $_[0], days => ($_[0] ? 1 : 0), shortfall => 0.5 * $_[0], mostTogether => ($_[0] ? 1 : 0),
                               longestEpisode => $_[0], members => ($_[0] ? { a1 => { minutes => $_[0], shortfall => 0.5 * $_[0] } } : {}) }; };
    my $result = sub { my ($exposed) = @_; return { state => 'replayed', cadence => 1, levels => { a1 => [ 1, 1 ], a2 => [ 1, 1 ] },
        completeness => { assessed => 2, members => 2, notAssessed => {} },
        cycle => { profileHours => $scope->($exposed), otherHours => $scope->(0) }, target => { profileHours => $scope->($exposed), otherHours => $scope->(0) } }; };
    my $doc = { jointCheck => { results => { 5 => $result->(0), 6 => $result->(12) }, evidence => { 5 => { support => { a1 => { contested => 3 } } } }, protectedLevel => {} } };
    my $pool = sub { return { Pool => $_[0], Default => 0, Maximum => 8, Count => 2, Installed => 4, CurrentCycle => 3, Full => 3, MinFull => 3, MinCurrentCycle => 3,
                              Status => "holds this cycle's and the target's entitlements", @_[1 .. $#_] }; };
    my $footprint = { pools => [ { Pool => 0, Default => 1, Count => 4, Installed => 6, CurrentCycle => 5.5, Full => 5 }, $pool->(5), $pool->(6), $pool->(7, Reduction => { verdict => 'none', needed => 8, pool => 7 }),
                                 $pool->(9, Reduction => { verdict => 'none', needed => 11, pool => 9 }) ] };
    my @lines = UUT::_plan_pool_lines($doc, $footprint, { 5 => ['    Measured use (cores): median 1.00, P95 1.50, P99 2.00, peak 2.20; never at its maximum.'] });
    my $text = join("\n", @lines);
    my $flat = $text =~ s/\s+/ /gr;
    like($flat, qr/Shared Processor Pool 5 Verdict : Not assessed Check : Within capacity \(maximum: 8; minimum pool size required this cycle: 3, at target: 3\) Allocation \(EC\) : 2 LPARs \| Current: 4\.00 \| Cycle: 3\.00 \| Target: 3\.00 \| Change, current to cycle: -1\.00 Measured Utilisation : Median: 1\.00 cores \| P95: 1\.50 cores \| P99: 2\.00 cores \| Peak: 2\.20 cores \(never at its maximum\)/,
         'pool block: the verdict, then the measured use as the analysis wrote it');
    like($flat, qr/Joint Check : Complete \(EC reductions replayed together: 2; LPAR-minutes with the pool full while others were busy: 3; no exposure this cycle or at target, in or outside profile hours\)/,
         'pool block: a joint check that found nothing is one sentence, with what it rests on');
    like($text, qr/\n    Joint Check      : See below \(EC reductions: 2\)\n      Evidence complete: every one of them was read\.\n      This cycle's entitlements:\n        In profile hours     : 12 pool-minutes on 1 day; 12 LPAR-minutes; 6\.00 core-minutes\./s,
         'pool block: an exposure is stated in full, under the pool');
    like($flat, qr/Shared Processor Pool 6 .*? Measured Utilisation : Not observed \(no pool observations for this pool in this analysis\)/, 'pool block: no measured use is said, not left out');
    like($flat, qr/Shared Processor Pool 7 .*? Joint Check : Not applicable \(no LPAR of this pool has an EC reduction\) Reduction Review : None \(pool size needed: 8\)/, 'pool block: no reduction of entitlements, and no lower maximum');
    like($flat, qr/Shared Processor Pool 9 .*? Reduction Review : None \(measured use needs: 11, above the maximum: 8\)/, 'pool block: measured use above the maximum is said as that, not as "11 needed" (v10 B9c)');
    like($flat, qr/Shared Processor Pool 5 .*? Reduction Review : Not assessed \(no pool observations in this analysis\)/, 'pool block: a reduction that was not assessed is said');
    like($flat, qr/Default Shared Processor Pool \(ID 0\) Status : No maximum of its own \(its limit is the shared capacity of the managed system: Default Pool and Frame Check\) Allocation \(EC\) : 4 LPARs \| Current: 6\.00 \| Cycle: 5\.50 \| Target: 5\.00 \| Change, current to cycle: -0\.50 Joint Check : Not applicable \(no LPAR of this pool has an EC reduction\) *$/,
         'pool block: the default pool refers to the frame for its limit and states its joint check');
    $doc->{jointCheck}{results}{0} = { %{ $result->(0) }, completeness => { assessed => 1, members => 2, notAssessed => { a2 => 'not an uncapped shared-pool LPAR in its current configuration state' } } };
    like(join("\n", UUT::_plan_pool_lines($doc, $footprint, {})), qr/\n  Default Shared Processor Pool \(ID 0\)\n.*\n    Joint Check      : See below \(EC reductions: 2\)\n      Evidence incomplete: 1 of 2 assessed\. What follows is for the LPARs assessed; for the others it is not known\.\n        Not assessed: a2 \(not an uncapped shared-pool LPAR in its current configuration state\)\./s,
         'pool block: the joint check of the default pool, with what was not assessed');
    is(scalar(() = $text =~ /^  Shared Processor Pool \d+$/mg), 4, 'pool block: one block for each user-defined pool');
    unlike($text, qr/not a simulation of how PowerVM dispatches/, 'pool block: the method is in Key Terminology, not repeated');
}

# --- What the analysis said of a finalisation to come, once the cycle is finalised (v10 B9c) ---
{
    my $R = '=' x 70;
    my $flat = sub { my ($t) = @_; $t =~ s/\s+/ /g; return $t; };
    my $groups = sub { my ($cycle, $target) = @_; return { All => { Count => 3, Installed => 6.00, CurrentCycle => $cycle, Target => $target },
        ExclStandby => { Count => 2, Installed => 4.00, CurrentCycle => 3.00, Target => 3.00 }, Standby => { Count => 1, Installed => 2.00, CurrentCycle => $cycle - 3, Target => $target - 3 },
        Vios => { Count => 0 }, ExclStandbyVios => { Count => 2, Installed => 4.00, CurrentCycle => 3.00, Target => 3.00 } }; };
    my $written = join("\n", '', $R, 'Entitlement Totals', $R, '  Entitled Capacity (EC), by role.', '',
        '  Provisional: 1 PowerHA standby floor is set when the planning cycle is finalised; these figures can', '  rise then (see Cycle Finalisation).', '',
        UUT::_entitlement_totals_table($groups->(3.50, 3.50)), '', '  Standby share sensitivity, target entitlement of the 1 standby: 25%: 0.50.', '',
        $R, 'Entitlement and VP Count', $R, '  Each LPAR against its VP count.', '',
        '  Provisional: 1 PowerHA standby floor is set when the planning cycle is finalised; these figures can', '  rise then (see Cycle Finalisation).', '', '  No finding.', '',
        $R, 'PowerHA Roles', $R, '    nodeA, nodeB', '        nodeA: provisional, its floor is set when the planning cycle', '          is finalised. 25% of the primary\'s installed 2.00 limits a cut to 0.50.', '');
    my $standby = { lpar => 'nodeA', state => 'resolved', before => [ 0.50, 1 ], after => [ '0.90', 1 ] };
    my $final = UUT::_cycle_finalised_notices($written, [$standby], $groups->(3.90, 3.90));
    unlike($final, qr/Provisional|set when the planning\s+cycle\s+is\s+finalised/, 'finalised: nothing still says that the finalisation is to come');
    like($flat->($final), qr/Entitlement Totals =+ Entitled Capacity \(EC\), by role\. Finalised: 1 PowerHA standby floor was set at the finalisation of the planning cycle \(see Cycle Finalisation\)\. The totals below are the final figures\. The standby share sensitivity below was calculated before the finalisation\./,
         'the Entitlement Totals say so, and which of their lines is of the analysis');
    like($final, qr/^\s+All LPARs\s+3\s+6\.00\s+3\.90\s+3\.90$/m, 'and their table is made again from the final groups');
    like($final, qr/^\s+PowerHA standbys\s+1\s+2\.00\s+0\.90\s+0\.90$/m, 'the standbys among them');
    like($final, qr/^\s+Ordinary LPARs\s+2\s+4\.00\s+3\.00\s+3\.00\n\s+PowerHA standbys[^\n]*\n\s+All LPARs\s+3\s+6\.00\s+3\.90\s+3\.90$/m, 'by role, then the total the roles add up to');
    like(join("\n", UUT::_entitlement_totals_table({ All => { Count => 3, Installed => 6, CurrentCycle => 3.9, Target => 3.9 }, Standby => { Count => 1, Installed => 2, CurrentCycle => 0.9, Target => 0.9 } })),
         qr/Ordinary LPARs\s+2\s+4\.00\s+3\.00\s+3\.00/, 'groups that hold the total and the roles only: the ordinary LPARs are what remains');
    like($flat->($final), qr/Each LPAR against its VP count\. Finalised: 1 PowerHA standby floor was set .*? The checks of this section were made before it: for nodeA the CSV, the LPAR table and Cycle Finalisation hold the final figures\. No finding\./,
         'the checks made before it name the LPAR whose figures changed');
    like($flat->($final), qr/nodeA: before finalisation - superseded \(final figures: Cycle Finalisation\)\. 25% of the primary's installed 2\.00 limits a cut to 0\.50\./,
         'the role entry is kept, marked as the calculation before the finalisation');
    is(UUT::_cycle_finalised_notices($final, [$standby], $groups->(3.90, 3.90)), $final, 'a second finalisation gives the same text');
    my $unchanged = UUT::_cycle_finalised_notices($written, [ { %$standby, after => [ '0.50', 1 ] } ], $groups->(3.50, 3.50));
    like($flat->($unchanged), qr/Each LPAR against its VP count\. Finalised: 1 PowerHA standby floor was set .*?\(see Cycle Finalisation\)\. No figure of this section changed\. No finding\./, 'a floor that changed no figure: the checks stand');
    my $open = UUT::_cycle_finalised_notices($written, [ { %$standby, state => 'unresolved' } ], $groups->(3.50, 3.50));
    like($flat->($open), qr/Finalised, not resolved: 1 PowerHA standby floor could not be set at the finalisation \(see Cycle Finalisation\); it stands as sized on its own workload\./, 'a standby the finalisation could not set is stated as such');
    like($flat->($open), qr/nodeA: before finalisation; not resolved at the finalisation \(see Cycle Finalisation\)\./, 'in its role entry too');
    is(UUT::_cycle_finalised_notices($written, [], $groups->(3.50, 3.50)), $written, 'a frame without a standby of the finalisation is left as written');
}


# --- Standby VP width at the finalisation (standby_vps; 14 December 2026) ---------------------------
# A standby keeps at least its primary's VPs at the same stage. For a primary on another frame of the cycle the
# width is set here, from the primary's plan: for a standby on a share with its floor, and for one on a fixed
# entitlement, whose VPs alone waited. Without standby_vps in the pending record (own) nothing above changes.
{
    my $share_doc = sub
    {
        my $doc = $standby_doc->();
        @{ $doc->{members}{sa}{pendingRole} }{qw(standbyVPs standbyVPsSource)} = ('match_primary', 'global');
        $doc->{members}{sa}{published}{alerts} = ['[STANDBY_VPS_UNKNOWN]'];
        return $doc;
    };
    local $plan{planA} = $share_doc->();
    # The primary: 8 VPs this cycle (as published), 7 at target.
    local $plan{planB} = $primary_doc->(member => { published => { entitlement => '4.00', VPs => 8 } });
    my $f = UUT::_cycle_finalise_frame($plan{planA}, $reg_a, { FA => $reg_a, FB => $reg_b }, {}, $plan_of, 'C1');
    my $sa = $f->{doc}{members}{sa};
    is_deeply([ @{ $sa->{role} }{qw(targetEntitlement targetVPs entitlement VPs)} ], [ 3, 7, 3, 8 ],
              'share standby, match_primary: the floor as before; 8 VPs this cycle and 7 at target, as its primary has');
    is_deeply([ @{ $sa->{role}{standbyVPs} }{qw(policy source basis primaryCycleVPs primaryTargetVPs ownTargetVPs)}, ($sa->{role}{standbyVPs}{matched} ? 1 : 0) ],
              [ 'match_primary', 'global', 'plan', 8, 7, 3, 1 ], 'the width is kept with the role, with what its own sizing gave');
    like($f->{rows}{sa}{action}, qr/Standby VPs \(standby_vps = match_primary\): keeps 8 VPs this cycle and 7 VPs at target to match its primary pb \(8 and 7\); its own sizing gives 3 VPs\. The VP increase is for takeover: check that the profile's maximum VPs allow it\./,
         'the action states the width, and that the increase is for takeover');
    is($f->{rows}{sa}{comments}, '[POOL_SHORTFALL]; [STANDBY_VPS_MATCHED]; note', 'the row is marked as matched, and no longer as unknown');
    is_deeply($f->{standbys}[0]{after}, [ '3.00', 8 ], 'the finalised row carries the VPs');
    is(UUT::_cycle_canonical(UUT::_cycle_finalise_frame($plan{planA}, $reg_a, { FA => $reg_a, FB => $reg_b }, {}, $plan_of, 'C1')->{doc}), UUT::_cycle_canonical($f->{doc}),
       'finalising again gives the same plan');
    # The primary's frame is not analysed in the cycle: the width is not guessed.
    my $u = UUT::_cycle_finalise_frame($plan{planA}, $reg_a, { FA => $reg_a }, {}, $plan_of, 'C1');
    my $ua = $u->{doc}{members}{sa};
    is_deeply([ $u->{standbys}[0]{state}, @{ $ua->{role} }{qw(entitlement VPs targetVPs)}, $ua->{role}{standbyVPs}{basis} ], [ 'unresolved', 2, 4, 4, 'installed' ],
              'no plan of the primary: the VPs are not reduced (installed 4; the primary has 8 installed) and not increased');
    like($u->{rows}{sa}{action}, qr/Standby VPs \(standby_vps = match_primary\): the VPs of pb are not known from a plan \(pb's frame is not analysed in this cycle\); its VPs are not reduced, and not increased to the primary's installed 8\. Takeover width not verified\./,
         'and the action says so');
    like($u->{rows}{sa}{comments}, qr/\[STANDBY_VPS_UNKNOWN\]/, 'the row stays marked: the width is not established');
    # standby_vps = own in the pending record: the VP step of the standby's own sizing, as before the rule.
    $plan{planA}{members}{sa}{pendingRole}{standbyVPs} = 'own';
    my $o = UUT::_cycle_finalise_frame($plan{planA}, $reg_a, { FA => $reg_a, FB => $reg_b }, {}, $plan_of, 'C1');
    is_deeply([ @{ $o->{doc}{members}{sa}{role} }{qw(targetVPs VPs)}, $o->{doc}{members}{sa}{role}{standbyVPs}{policy} ], [ 3, 3, 'own' ], 'own: 3 VPs carry the floor, whatever the primary has');
    like($o->{rows}{sa}{action}, qr/Standby VPs \(standby_vps = own\): it keeps 3 VPs this cycle and 3 VPs at target; its primary pb has 8 and 7\. The VPs it lacks must be added at takeover\./,
         'and the row says what a takeover then needs');
    unlike($o->{rows}{sa}{comments}, qr/STANDBY_VPS/, 'without a tag');

    # A fixed standby entitlement whose VP width waited for the primary's plan.
    my $pending_fixed = sub
    {
        my $doc = $standby_doc->();
        my $m = $doc->{members}{sa};
        # As the analysis left it: the fixed 0.10 raised to carry the installed 4 VPs, which stand in until the width is known.
        $m->{role} = { type => 'haStandbyFixed', profile => 'P-95', primary => 'pb', fixedEntitlement => 0.1, source => 'mgsys', targetEntitlement => 0.2, targetVPs => 4,
                       entitlement => 0.2, VPs => 4, status => 'APPLY', raised => { entitlement => 0.2, VPs => 4 },
                       standbyVPs => { policy => 'match_primary', source => 'built-in', basis => 'installed', primaryInstalledVPs => 8, ownTargetVPs => 1, matched => 1 } };
        $m->{pendingRole} = { type => 'haStandbyFixed', primary => 'pb', cluster => [qw(sa pb)], primaryFrames => ['FB'], roleSource => 'inferred', primaryRole => 'active',
                              standbyVPs => 'match_primary', standbyVPsSource => 'built-in' };
        $m->{standbyPolicy} = { type => 'fixed', fixedEntitlement => 0.1, source => 'mgsys', primary => 'pb', applied => 1, roleSource => 'inferred', raisedTo => 0.2,
                                ownRequirement => { entitlement => 0.8, VPs => 1 }, trace => { strategicVPs => 1, vpStep => 3, safetyState => 'CLEAR', widthVPs => 4, ownWidthVPs => 1 } };
        $m->{roleEvidence}{sizing} = { policy => 'standby_fixed', share => 0.25 };
        @{ $m->{poolMember} }{qw(proposed_ent cycle_ent)} = (0.2, 0.2);
        $m->{published} = { entitlement => '0.20', VPs => 4, action => 'Provisional.', ownAction => 'Provisional.', comments => '', ownComments => '',
                            alerts => [ '[STANDBY_VPS_UNKNOWN]', '[STANDBY_VPS_MATCHED]', '[STANDBY_FIXED_RAISED]', '[STANDBY_FIXED]' ] };
        return $doc;
    };
    $plan{planA} = $pending_fixed->();
    $plan{planB} = $primary_doc->(member => { published => { entitlement => '4.00', VPs => 8 } });
    $plan{planB}{members}{pb}{roleEvidence}{sizing} = { policy => 'standby_fixed', share => 0.25 };
    my $before_fixed = UUT::_cycle_canonical($plan{planA});
    my $x = UUT::_cycle_finalise_frame($plan{planA}, $reg_a, { FA => $reg_a, FB => $reg_b }, {}, $plan_of, 'C1');
    is($x->{integrity}, undef, 'fixed standby, match_primary: no integrity error');
    is(UUT::_cycle_canonical($plan{planA}), $before_fixed, 'the provisional plan is not changed');
    my $xa = $x->{doc}{members}{sa};
    is_deeply([ $x->{standbys}[0]{state}, @{ $xa->{role} }{qw(type fixedEntitlement targetEntitlement targetVPs entitlement VPs)} ], [ 'resolved', 'haStandbyFixed', 0.1, 0.35, 7, 0.4, 8 ],
              'its VPs are the primary\'s (8 this cycle, 7 at target), on the minimum entitlement for them; the customer\'s figure is kept beside it');
    is_deeply($xa->{role}{raised}, { entitlement => 0.35, VPs => 7 }, 'the raise is recorded on the target width');
    is_deeply([ @{ $xa->{role}{standbyVPs} }{qw(policy basis primaryCycleVPs primaryTargetVPs ownTargetVPs)}, ($xa->{role}{standbyVPs}{matched} ? 1 : 0) ],
              [ 'match_primary', 'plan', 8, 7, 1, 1 ], 'the width from the primary\'s plan');
    is_deeply([ $xa->{standbyPolicy}{raisedTo}, @{ $xa->{standbyPolicy}{trace} }{qw(widthVPs ownWidthVPs strategicVPs)} ], [ 0.35, 7, 1, 1 ], 'the policy record follows; the evidence of its own width stays');
    ok(!exists $xa->{pendingRole}, 'nothing is left pending');
    is_deeply([ $xa->{finalisation}{state}, $xa->{finalisation}{provisional}{entitlement}, $xa->{finalisation}{provisional}{VPs} ], [ 'resolved', '0.20', 4 ], 'the provisional figures are kept beside the final ones');
    is_deeply([ @{ $x->{rows}{sa} }{qw(entitlement VPs)} ], [ '0.40', 8 ], 'the row carries the final pair');
    like($x->{rows}{sa}{action}, qr/^PowerHA standby for pb \(inferred\): fixed standby entitlement 0\.10 \(its managed system's default\), raised to 0\.35, the minimum entitlement for a width of 7 VPs\./,
         'its action is made again');
    like($x->{rows}{sa}{action}, qr/keeps 8 VPs this cycle and 7 VPs at target to match its primary pb \(8 and 7\); its own sizing gives 1 VP\. The VP increase is for takeover: check that the profile's maximum VPs allow it\./, 'with the width');
    like($x->{rows}{sa}{action}, qr/The 8 VPs of this cycle need at least 0\.40 entitlement \(0\.05 a VP\)\. At failover it needs up to 6\.00 entitlement and 7 VPs;/, 'this cycle\'s minimum and the failover figure');
    is($x->{rows}{sa}{comments}, '[STANDBY_VPS_MATCHED]; [STANDBY_FIXED_RAISED]; [STANDBY_FIXED]', 'the tags on the final figures: matched and raised, no longer unknown');
    ok(abs($x->{delta}{All}{CurrentCycle} - 0.2) < 1e-9 && abs($x->{delta}{Standby}{Target} - 0.15) < 1e-9, 'the frame totals move by the standby\'s change');
    is_deeply([ @{ $xa->{poolMember} }{qw(proposed_ent cycle_ent)} ], [ 0.35, 0.4 ], 'and its pool counts the final figures');
    is(UUT::_cycle_canonical(UUT::_cycle_finalise_frame($plan{planA}, $reg_a, { FA => $reg_a, FB => $reg_b }, {}, $plan_of, 'C1')->{doc}), UUT::_cycle_canonical($x->{doc}),
       'finalising again gives the same plan');
    # No plan of the primary: the provisional figures already keep the installed VPs; they stand.
    my $n = UUT::_cycle_finalise_frame($plan{planA}, $reg_a, { FA => $reg_a }, {}, $plan_of, 'C1');
    my $na = $n->{doc}{members}{sa};
    is_deeply([ $n->{standbys}[0]{state}, @{ $na->{role} }{qw(entitlement VPs targetVPs)}, $na->{role}{standbyVPs}{basis}, exists $na->{pendingRole} ? 1 : 0 ],
              [ 'unresolved', 0.2, 4, 4, 'installed', 0 ], 'unresolved: 0.20 on the installed 4 VPs, as provisional');
    like($n->{rows}{sa}{comments}, qr/\[STANDBY_VPS_UNKNOWN\]/, 'and the row stays marked');
    like($n->{rows}{sa}{action}, qr/the VPs of pb are not known from a plan \(pb's frame is not analysed in this cycle\)/, 'with the reason');
    # A primary narrower than the standby's installed VPs: the reduction goes to the primary's width, not below.
    $plan{planB} = $primary_doc->(member => { installedVPs => 3, profiles => { 'P-99' => { entitlement => 2, recommendedVPs => 2 } }, published => { entitlement => '2.00', VPs => 3 } });
    $plan{planB}{members}{pb}{roleEvidence}{sizing} = { policy => 'standby_fixed', share => 0.25 };
    $plan{planB}{members}{pb}{installedEntitlement} = 4;
    $plan{planA}{members}{sa}{roleEvidence}{configuration}{pb} = { entitlement => 4, VPs => 3 };
    my $d = UUT::_cycle_finalise_frame($plan{planA}, $reg_a, { FA => $reg_a, FB => $reg_b }, {}, $plan_of, 'C1');
    is_deeply([ @{ $d->{doc}{members}{sa}{role} }{qw(targetEntitlement targetVPs entitlement VPs)}, exists $d->{doc}{members}{sa}{role}{raised} ? 1 : 0 ], [ 0.1, 2, 0.15, 3, 0 ],
              'a primary on 3 VPs this cycle and 2 at target: 0.15 on 3 VPs now, the fixed 0.10 on 2 VPs at target, which it carries unraised');
    is($d->{rows}{sa}{comments}, '[STANDBY_VPS_MATCHED]; [STANDBY_FIXED]', 'the raise tag is dropped with the raise');
}

# -- A trial increase of a pool maximum that rests on the provisional VPs of a standby (1 January 2027) --
{
    $plan{planA} = $standby_doc->();
    $plan{planB} = $primary_doc->();
    my $members = $plan{planA}{members};
    $members->{$_}{poolMember}{pool_cpu} = 6 foreach (qw(sa x1));
    $members->{$_}{poolSize} = 6 foreach (qw(sa x1));
    @{ $members->{sa}{poolMember} }{qw(capped installed_vp cycle_vp target_vp)} = (0, 4, 5, 5);
    @{ $members->{x1}{poolMember} }{qw(capped installed_vp cycle_vp target_vp)} = (0, 2, 2, 2);
    my $pressured = [ { vm => 'x1', minutes => 40, days => 4 } ];
    my $change = [ { lpar => 'sa', from => 4, to => 5, unit => 'VPs' } ];
    $plan{planA}{reporting}{poolUse}{5} = { rule => 'pool-use-2', cadence => 1, maximum => 6, verdict => 'trial', atMaximum => { minutes => 60, days => 6, longest => 20 },
        increase => { rule => 'pool-increase-1', outcome => 'withCycle', maximum => 6, observations => 60, accountedShare => 1, frameScarce => 0, reach => { installed => 6, cycle => 7, target => 7 },
                      changes => $change, pressured => $pressured }, trial => { from => 6, to => 7, lpars => ['x1'] } };
    $members->{x1}{published}{trialNote} = 'Pool 5: a trial.';
    my $w = UUT::_cycle_finalise_frame($plan{planA}, $reg_a, { FA => $reg_a, FB => $reg_b }, {}, $plan_of, 'C1');
    my ($set, $use) = ($w->{doc}{members}{sa}, $w->{doc}{reporting}{poolUse}{5});
    is_deeply([ @{ $set->{poolMember} }{qw(cycle_vp cycle_ent)} ], [ 0 + $w->{rows}{sa}{VPs}, 0 + $w->{rows}{sa}{entitlement} ], 'the pool counts the standby on its final VPs and entitlement');
    is_deeply([ $w->{rows}{sa}{VPs}, $use->{increase}{outcome}, $use->{increase}{analysed}, $use->{verdict}, $use->{trial} ], [ 3, 'cannotHelp', 'withCycle', 'noTrial', undef ],
              'finalised on 3 VPs, not 5: the trial that waited for the fifth is withdrawn');
    is($w->{rows}{x1}{action}, 'No change.', 'the action of the pressured LPAR no longer names it');
    like(join(' ', map { s/^\s+//r } UUT::_cycle_finalise_lines('C1', $w, undef, 1)), qr/Pool 5: the trial increase of its maximum is withdrawn on the final figures\. A higher maximum alone would release nothing:/, 'the finalisation states it');
    is_deeply($plan{planA}{reporting}{poolUse}{5}{trial}, { from => 6, to => 7, lpars => ['x1'] }, 'the plan of the analysis keeps its own');
    is(UUT::_cycle_canonical(UUT::_cycle_finalise_frame($plan{planA}, $reg_a, { FA => $reg_a, FB => $reg_b }, {}, $plan_of, 'C1')->{doc}), UUT::_cycle_canonical($w->{doc}), 'finalising again gives the same plan');
    # The same plan saved before the assessment existed: its trial stands, and nothing is added to its record.
    delete $plan{planA}{reporting}{poolUse}{5}{increase};
    $w = UUT::_cycle_finalise_frame($plan{planA}, $reg_a, { FA => $reg_a, FB => $reg_b }, {}, $plan_of, 'C1');
    is_deeply($w->{doc}{reporting}{poolUse}, $plan{planA}{reporting}{poolUse}, 'an earlier plan keeps its decision');
    like($w->{rows}{x1}{action}, qr/Pool 5: a trial\.$/, 'in the action too');
}

done_testing();
