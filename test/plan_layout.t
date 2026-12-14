#!/usr/bin/env perl
# ==============================================================================
# NAME     : test/plan_layout.t
# PURPOSE  : The CPU and Pool Plan of the rationale (v10 B9), by sub-extraction:
#            the reading order of a rationale from its parts (plan first, role
#            sections, detail, Key Terminology last; a run without a plan keeps
#            its order); one presentation record an LPAR from the saved plan,
#            with change, attention, evidence and state kept apart; the status
#            shown composed from all of them; counts made from the same
#            records as the rows; the shared-capacity sentence; and the refresh
#            of a finalised frame's rationale, twice with the same result.
# USAGE    : perl plan_layout.t      (from test/; or via dev/run-tests)
# ==============================================================================
use strict;
use warnings;
use Test::More;

my $SRC = $ENV{NFIT_PROFILE} // '../nfit-profile';
open my $fh, '<', $SRC or die "cannot open $SRC: $!";
my $src = do { local $/; <$fh> };
close $fh;
my $code = '';
for my $name (qw(_rationale_assemble _plan_lpar_records _plan_lpar_status_text _plan_counts _plan_capacity_text _plan_summary_lines _plan_lpar_table_lines
                 _lpar_present _days_before_end _safe_dig _structural_shown_value _rationale_wrap _pool_reduction_parts _cycle_action_lines _unallocated_text _table_with_label _rationale_present _rationale_contents_wrap _rationale_working _rationale_title_table _rationale_group_table _rationale_phrase_table _rationale_purpose_table _rationale_detail_purpose _cycle_frame_attention _cycle_attention_lines
                 _rationale_lpar_split _rationale_lpar_context _rationale_lpar_derived _rationale_lpar_layout _rationale_profiles_path _rationale_align_labels _rationale_table _rationale_table_rows _rationale_layout _rationale_layout_file _rationale_fit_prose
                 _mgsys_name _mgsys_configured_name _plan_lpar_summary_blocks _cut_population_note _cycle_guarantee_check _assert_budget_invariant _pool_units_text _plan_frame_action_lines _plan_place_frame_action))
{
    $src =~ /^(sub \Q$name\E\s*\{.*?^\})/ms or die "could not extract $name from $SRC\n";
    $code .= "$1\n\n";
}
my ($grace) = $src =~ /^my \$PRESENCE_GRACE_DAYS\s*=\s*(\d+);/m or die "PRESENCE_GRACE_DAYS not found\n";
my ($plan_parts) = $src =~ /^my \@RATIONALE_PLAN_PARTS = qw\(([^)]*)\);/m or die "RATIONALE_PLAN_PARTS not found\n";
my ($context_labels) = $src =~ /^my \@LPAR_CONTEXT_LABELS = \(([^;]*)\);/m or die "LPAR_CONTEXT_LABELS not found\n";
my ($role_parts) = $src =~ /^my \@RATIONALE_ROLE_PARTS = qw\(([^)]*)\);/m or die "RATIONALE_ROLE_PARTS not found\n";
eval qq{
package UUT;
use Scalar::Util qw(looks_like_number);
use List::Util qw(sum sum0 min max uniq);
use Time::Piece;
our \$FLOAT_EPSILON = 1e-9;
our \$vms_config;
our \$MIN_ENT_PER_VP = 0.05;
our \$RATIONALE_LINE_WIDTH = 118;
our \$RATIONALE_UNBREAKABLE = 60;
our \$MANDATORY_PEAK_PROFILE_FOR_HINT = 'Peak_P';
our \$RATIONALE_LPAR_MARK = "\\x01nfit-lpar:";
our \@LPAR_CONTEXT_LABELS = ($context_labels);
our \$STRUCTURAL_ENT_TOLERANCE = 0.005;
our \$PRESENCE_GRACE_DAYS = $grace;
our \$RATIONALE_PART_MARK = "\\x01nfit-part:";
our \@RATIONALE_PLAN_PARTS = qw($plan_parts);
our \@RATIONALE_ROLE_PARTS = qw($role_parts);
} . $code . "\n1;\n" or die "harness eval failed: $@\n";

sub flat { my $t = join(' ', @_); $t =~ s/\s+/ /g; return $t; }
my $M = "\x01nfit-part:";

# --- The reading order ------------------------------------------------------------------
my $written = "HEAD\n${M}terms\nTERMS\n${M}detail\nDETAIL 1\n${M}checks\nCHECKS\n${M}vios\nVIOS\n${M}ha\n${M}totals\nTOTALS\n${M}exposure\nEXPOSURE\n"
            . "${M}cutprot\nCUTPROT\n${M}width\nWIDTH\n${M}actions\nACTIONS\n${M}frame\nFRAME\n"
            . "${M}plan-summary\nSUMMARY\n${M}plan-pools\nPOOLS\n${M}plan-lpars\nTABLE\n${M}after\nAFTER\n${M}detail\nDETAIL 2\n${M}tail\nTAIL\n";
my $read = UUT::_rationale_assemble($written);
unlike($read, qr/\x01/, 'no marker is left in the rationale');
my @order = grep { /^[A-Z]+( \d)?$/ } split /\n/, $read;
is_deeply(\@order, [ 'HEAD', qw(SUMMARY ACTIONS FRAME TOTALS POOLS TABLE CHECKS EXPOSURE CUTPROT WIDTH VIOS), 'DETAIL 1', 'DETAIL 2', qw(AFTER TERMS TAIL) ],
          'the plan first in its order, the role sections, the detail, Key Terminology last');
like(flat($read), qr/HEAD In this file: CPU and Pool Plan \(summary, actions, shared capacity, Shared Processor Pools, LPARs\); VIOS Pairs and PowerHA Roles; the detail of each LPAR; Key Terminology \(definitions and methodology\), at the end of this file\. SUMMARY/,
     'what the file holds is stated after the report identity');
is(UUT::_rationale_assemble("no parts at all\n"), "no parts at all\n", 'a text without parts is left as it is');
my $seasonal = UUT::_rationale_assemble("HEAD\n${M}terms\nTERMS\n${M}detail\nDETAIL\n${M}checks\nCHECKS\n${M}tail\nTAIL\n");
is_deeply([ grep { /^[A-Z]+$/ } split /\n/, $seasonal ], [qw(HEAD DETAIL CHECKS TERMS TAIL)], 'a run without a plan keeps its order, Key Terminology last');
unlike($seasonal, qr/CPU and Pool Plan/, 'and announces no plan');

# --- The detail of each LPAR in its reading order (v10 B9b) ----------------------------------
{
    my $L = "\x01nfit-lpar:";
    my ($B, $R, $D) = ('#' x 70, '=' x 70, '-' x 70);
    my $block = sub
    {
        my ($vm, $profile, $tier, $budget, $body, $measure) = @_;
        return "\n$R\nVM Name            : $vm\nVM Tier            : $tier\nVM Planning Profile  : G3\nProfile Processed  : $profile (described)\n"
             . ($measure ? "VP Calculation : measurement only (MEASUREMENT_ONLY)\n" : "Dispatch Budget    : $budget\nPool Spare Capacity : not measured\n")
             . "$D\n$body\n$R\n\n";
    };
    my $detail = "PREFIX\n\n$B\n# Rationale for VM: one\n$B\n\nHINT one\n"
               . $block->('one', 'Peak_P', 'G3', '', 'PEAK one', 1) . $block->('one', 'G1', 'G3', '15%', 'BODY one G1') . $block->('one', 'G3', 'G3', '60%', 'BODY one G3')
               . "\n$B\n# Rationale for VM: two\n# CPU Forecasting Model: X\n$B\n\nHINT two\n"
               . $block->('two', 'G3', 'G3', '60%', 'BODY two G3') . $block->('two', 'G1', 'G1', '15%', 'BODY two G1')
               . "\n$B\n# Rationale for VM: three\n$B\n\nHINT three\n\n$R\nVM Name   : three\nVM Planning Profile : G9\nProfile Processed : G1 (x)\n$D\nBODY three G1\n$R\n";
    my $derived = "${L}summary\tone\nSummary (planning profile G3)\n  Entitlement 1.00\n${L}profiles\tone\nOther profiles: table one\n${L}summary\ttwo\nSummary (planning profile G3)\n  Entitlement 2.00\n";
    my $split = UUT::_rationale_lpar_split($detail);
    is($split->{prefix}, "PREFIX\n\n", 'split: the text before the first LPAR');
    is_deeply([ map { [ $_->{name}, $_->{planning}, [ map { $_->{profile} } @{ $_->{blocks} } ] ] } @{ $split->{lpars} } ],
              [ [ 'one', 'G3', [qw(Peak_P G1 G3)] ], [ 'two', 'G3', [qw(G3 G1)] ], [ 'three', 'G9', ['G1'] ] ], 'split: each LPAR, its planning profile and its blocks in the order written');
    ok($split->{lpars}[0]{blocks}[0]{measurement} && !$split->{lpars}[0]{blocks}[1]{measurement}, 'split: a measurement-only block is known as one');
    is(join('', $split->{prefix}, map { ($_->{banner}, $_->{pre}, map { $_->{text} } @{ $_->{blocks} }) } @{ $split->{lpars} }), $detail, 'split: no text is changed or dropped');

    my ($main, $profiles) = UUT::_rationale_lpar_layout($detail, $derived);
    # The layout pass is made over every part when the file is assembled (v10 step 2a).
    ($main, $profiles) = map { UUT::_rationale_layout($_) } ($main, $profiles);
    my @seen = grep { /^(?:PREFIX|# Rationale|Summary|LPAR context|HINT|BODY|PEAK|Other profiles)/ } split /\n/, $main;
    is_deeply(\@seen, [ 'PREFIX', '# Rationale for VM: one', 'Summary (planning profile G3)', 'LPAR context (the same for every profile of this LPAR)', 'BODY one G3', 'HINT one',
                        'Other profiles: table one',
                        '# Rationale for VM: two', 'Summary (planning profile G3)', 'LPAR context (the same for every profile of this LPAR)', 'BODY two G3', 'HINT two',
                        '# Rationale for VM: three', 'LPAR context (the same for every profile of this LPAR)', 'HINT three', 'BODY three G1' ],
              'layout: summary, context, the planning profile, the hint and the table; an LPAR whose planning profile has no block keeps its order');
    my @moved = grep { /^(?:# Rationale|LPAR context|BODY|PEAK|HINT|Summary)/ } split /\n/, $profiles;
    is_deeply(\@moved, [ '# Rationale for VM: one', 'LPAR context (the same for every profile of this LPAR)', 'PEAK one', 'BODY one G1',
                         '# Rationale for VM: two', 'LPAR context (the same for every profile of this LPAR)', 'BODY two G1' ],
              'layout: the other profiles, whole and in the order written, under the same banner and context, in the profiles file');
    like($profiles, qr/# Rationale for VM: two\n# CPU Forecasting Model: X\n/, 'layout: a banner of more than one line is kept whole');
    like(flat($main), qr/Other profiles: table one Reference profiles, not in the CSV or the saved plan \(csv_output = false\): Peak_P, G1; their derivation is in the profiles file\./, 'layout: a profile the table does not list is named after it');
    unlike($main, qr/# Rationale for VM: two.*Reference profiles, not in the CSV/s, 'layout: and nothing is added where no table was derived');
    # Every body line is in exactly one of the two files.
    foreach my $body ('PEAK one', 'BODY one G1', 'BODY one G3', 'BODY two G3', 'BODY two G1', 'BODY three G1')
    {
        is(scalar(() = "$main$profiles" =~ /^\Q$body\E$/mg), 1, "layout: '$body' is written once");
    }
    # The context: a fact of the LPAR is stated once where every profile agrees, and stays in each header where they differ.
    my ($context_one) = $main =~ /(LPAR context[^\n]*\n(?:  [^\n]*\n)+)\n(?:.*?)BODY one G3/s;
    like($context_one, qr/^  VM Tier\s+: G3$/m, 'context: the tier all profiles of the LPAR state');
    like($context_one, qr/^  Pool Spare Capacity\s+: not measured$/m, 'context: a setting only some blocks state, where those agree');
    unlike($context_one, qr/Dispatch Budget/, 'context: a setting of the profile is never taken into it');
    like($main, qr/Profile Processed : G3 \(described\)\nDispatch Budget   : 60%\n$D\nBODY one G3/, 'context: the header keeps what belongs to the profile');
    my ($context_two) = $main =~ /# Rationale for VM: two.*?(LPAR context[^\n]*\n(?:  [^\n]*\n)+)/s;
    unlike($context_two, qr/VM Tier/, 'context: a label the profiles state differently is not taken into it');
    like($main, qr/VM Tier           : G3\nProfile Processed : G3 \(described\)\nDispatch Budget   : 60%\n$D\nBODY two G3/, 'and stays in each header');
    unlike("$main$profiles", qr/^VM Name\s/m, 'the name is on the banner, not in each header');
    unlike("$main$profiles", qr/\x01/, 'no marker is left in either file');
    # One label width a block (v10 B9b): only the spaces before a colon and the indent of a value's continuation change.
    my $ragged = "Head line\n  - Short                    : 1\n    A much longer label here : 2\n    Mid          : a value that is\n                   continued here\n"
               . "      Deeper : x\n      Deeper still   : y\n\n  Next block                         : 3\n  Note: prose with a colon after a word is not a label\n"
               . "  One : two : three\n" . ('=' x 70) . "\n  After a rule       : 4\n  X : 5\n  1 VPs and 11 VPs and 1 VP\n";
    my $aligned = UUT::_rationale_align_labels($ragged);
    is($aligned, "Head line\n  - Short                    : 1\n    A much longer label here : 2\n    Mid                      : a value that is\n                               continued here\n"
               . "      Deeper       : x\n      Deeper still : y\n\n  Next block : 3\n  Note: prose with a colon after a word is not a label\n"
               . "  One        : two : three\n" . ('=' x 70) . "\n  After a rule : 4\n  X            : 5\n  1 VPs and 11 VPs and 1 VP\n",
       'labels: one width a block, a bulleted label with its sub-labels, a continued value moved with its label; prose and other lines untouched');
    is(UUT::_rationale_align_labels($aligned), $aligned, 'labels: aligning twice changes nothing');
    (my $words = $ragged) =~ s/\s+/ /g;
    (my $words_after = $aligned) =~ s/\s+/ /g;
    is($words_after, $words, 'labels: no word is added, dropped or moved');
    my ($tidied, $tidied_beside) = UUT::_rationale_assemble("HEAD 1 VPs\n${M}plan-summary\nPLAN of 1 VPs\n${M}detail\n$B\n# Rationale for VM: v\n$B\n\n  needs 1 VPs, not 11 VPs or 0.1 VPs or 2,1 VPs\n${M}tail\nTAIL\n");
    like($tidied, qr/needs 1 VP, not 11 VPs or 0\.1 VPs or 2,1 VPs/, 'one VP is written "1 VP" in the detail');
    like($tidied, qr/HEAD 1 VP\n.*PLAN of 1 VP\n/s, 'and in every other part of the file');
    my ($none, $no_file) = UUT::_rationale_lpar_layout("PREFIX\n\n$B\n# Rationale for VM: solo\n$B\n\nHINT\n" . $block->('solo', 'G3', 'G3', '60%', 'BODY'), '');
    is($no_file, undef, 'layout: no profiles file where no block was moved');

    # The whole file: the detail laid out, the profiles file with the same identity, each naming the other.
    my ($file, $beside) = UUT::_rationale_assemble("HEAD identity\n${M}terms\nTERMS\n${M}detail\n$detail${M}plan-summary\nSUMMARY\n${M}lpar-summaries\n$derived${M}tail\nTAIL\n",
                                                   { rationale => 'r.log', profiles => 'r.profiles.txt' });
    like(flat($file), qr/the detail of each LPAR \(its summary and its planning profile in full; the full derivation of its other profiles is in r\.profiles\.txt\)/, 'the rationale names the profiles file');
    like($beside, qr/\AHEAD identity\nProfiles file of this analysis/, 'the profiles file opens with the same report identity');
    like(flat($beside), qr/are in the rationale, r\.log, with Key Terminology at its end/, 'and names the rationale');
    unlike($file, qr/\x01|table one.*table one/s, 'the derived part is placed once and leaves no marker');
    ok(index($file, 'SUMMARY') < index($file, '# Rationale for VM: one') && index($file, 'BODY one G3') < index($file, 'TERMS'), 'the plan, then the detail, then Key Terminology');
    is(scalar(UUT::_rationale_assemble("HEAD\n${M}detail\n$detail${M}tail\nTAIL\n")), "HEAD\n$detail" . "TAIL\n", 'a run without a plan keeps its detail as written');
    is(UUT::_rationale_profiles_path('/x/nfit-profile.S.state-based.20261128.log'), '/x/nfit-profile.S.state-based.20261128.profiles.txt', 'the path of the profiles file');
}

# --- The records -------------------------------------------------------------------------
my $member = sub
{
    my (%o) = @_;
    return { lastSampled => ($o{last} // '2026-09-30'), installedEntitlement => $o{ent}, installedVPs => $o{vp}, planningProfile => 'G3',
             profiles => { G3 => { entitlement => ($o{own} // $o{full}), recommendedVPs => ($o{fullvp} // $o{vp}),
                                   currentCycle => { status => ($o{status} // 'APPLY'), reviewVPs => $o{review}, ($o{levelHold} ? (protectedLevelHold => {}) : ()) },
                                   ($o{cp} ? (cutProtection => { cut => 1, status => $o{cp} }) : ()) } },
             poolMember => { pool_id => ($o{pool} // 7), current_ent => $o{ent}, proposed_ent => $o{full}, cycle_ent => $o{cycle} },
             published => { entitlement => sprintf('%.2f', $o{cycle}), VPs => ($o{cyclevp} // $o{vp}), comments => ($o{comments} // '') },
             ($o{role} ? (role => $o{role}) : ()), ($o{pending} ? (pendingRole => {}) : ()), ($o{estate} ? (estateRole => $o{estate}) : ()) };
};
my $doc = { window => { start => '2026-09-01', end => '2026-09-30' }, model => 'hybrid-state-decay', cycle => { id => 'C1', state => 'provisional' },
    jointCheck => { protectedLevel => { down => { cycle => { outcome => 'notKnown' } } } },
    members => {
        mixed => $member->(ent => 2.00, vp => 2, cycle => 1.50, cyclevp => 4, full => 1.20, fullvp => 4, cp => 'noCompetition'),       # less entitlement, more VPs
        down  => $member->(ent => 3.00, vp => 4, cycle => 2.00, cyclevp => 3, full => 2.00, fullvp => 2, cp => 'insufficient'),
        blind => $member->(ent => 1.00, vp => 2, cycle => 0.60, full => 0.60),                                                         # a cut with no reduction protection record
        same  => $member->(ent => 1.00, vp => 1, cycle => 1.00, full => 1.00, comments => '[POOL_SHORTFALL] note', review => 3),
        held  => $member->(ent => 4.00, vp => 4, cycle => 4.00, full => 2.50, fullvp => 3, status => 'HOLD', levelHold => 1, cp => 'bound'),
        vios  => $member->(ent => 1.00, vp => 2, cycle => 1.40, full => 1.40, own => 0.50, estate => 'vios',
                           role => { type => 'viosPair', mode => 'match_larger', partners => ['viosA'], status => 'APPLY', targetEntitlement => 1.40, targetVPs => 2 }),
        stby  => $member->(ent => 2.00, vp => 2, cycle => 2.00, full => 2.00, pending => 1, estate => 'standby',
                           role => { type => 'haStandby', status => 'APPLY', targetEntitlement => 2.00, targetVPs => 2 }),
        gone  => $member->(ent => 1.50, vp => 2, cycle => 1.50, full => 1.50, last => '2026-09-01', comments => '[HISTORIC]'),
    } };
my %r = map { ($_->{lpar} => $_) } @{ UUT::_plan_lpar_records($doc) };
is_deeply($r{mixed}{change}, { entitlement => 'reduce', vps => 'increase' }, 'an LPAR may reduce entitlement and add VPs: both are kept');
is_deeply($r{mixed}{further}, { entitlement => 'reduce', vps => 'none' }, 'what later cycles still change is kept apart from this cycle');
is(UUT::_plan_lpar_status_text($r{mixed}), 'reduce entitlement, add VPs; more in later cycles', 'the status shows both changes');
is_deeply([ $r{mixed}{installed}, $r{mixed}{cycle}, $r{mixed}{full} ], [ [2, 2], [1.5, 4], [1.2, 4] ], 'installed, this cycle (the CSV) and full');
is(UUT::_plan_lpar_status_text($r{down}), 'reduce entitlement and VPs; more in later cycles; not assessed: reduction protection: pool evidence insufficient; not assessed: protected level not known',
   'missing evidence is stated, never counted as clean');
is_deeply($r{blind}{evidence}, ['reduction protection not evaluated for its own target'], 'a reduction without a reduction protection record is not assessed');
is(UUT::_plan_lpar_status_text($r{same}), 'no change; review: its pool is short at its maximum; review: a VP increase is under review', 'an unchanged LPAR can still need review');
is_deeply($r{held}{held}, { reason => 'for its protected level' }, 'a change held, with its reason');
is(UUT::_plan_lpar_status_text($r{held}), 'no change; more in later cycles; held for its protected level', 'held is shown beside the change');
is(UUT::_plan_lpar_status_text($r{vios}), 'raise entitlement; VIOS, match_larger with viosA', 'the resolved recommendation of a VIOS raised to its partner is an increase');
is_deeply($r{vios}{evidence}, [], 'and the evidence of its own lower target is not reported against that increase');
is($r{stby}{state}, 'provisional', 'a standby whose floor is set at finalisation is provisional');
like(UUT::_plan_lpar_status_text($r{stby}), qr/^no change; provisional until the planning cycle is finalised; PowerHA standby, share of its primary$/, 'and says so');
is($r{gone}{state}, 'historic', 'an LPAR that left the frame is historic');
$doc->{cycle}{state} = 'final';
is((grep { $_->{lpar} eq 'stby' } @{ UUT::_plan_lpar_records($doc) })[0]{state}, 'final', 'in a final plan nothing is provisional');
$doc->{cycle}{state} = 'provisional';

# --- Counts from the same records ---------------------------------------------------------
my $records = UUT::_plan_lpar_records($doc);
my $footprint = { groups => { All => { Count => 7, Installed => 14.00, CurrentCycle => 12.50, Full => 10.70 } }, noPool => 0,
                  capacity => { status => 'agreed', processors => 12, reporters => 3 }, uncommitted => { Installed => -2.00, CurrentCycle => -0.50, Full => 1.30 },
                  pools => [ { Pool => 0, Default => 1, Status => 'the default pool' }, { Pool => 7, Default => 0, Status => "holds this cycle's and the target's entitlements",
                               Reduction => { verdict => 'candidate' } }, { Pool => 9, Default => 0, Status => 'below this cycle' },
                             { Pool => 11, Default => 0, Status => 'maximum not reported consistently' } ] };
my $n = UUT::_plan_counts($records, $footprint);
is_deeply([ @{$n}{qw(lpars historic ent_increase ent_reduce ent_none vps_increase vps_reduce vps_none held provisional attention evidence)} ],
          [ 7, 1, 1, 3, 3, 1, 1, 5, 1, 1, 1, 2 ], 'LPAR counts: the historic LPAR apart, each present LPAR once in each tally');
is($n->{ent_increase} + $n->{ent_reduce} + $n->{ent_none} + $n->{ent_unknown}, $n->{lpars}, 'the entitlement tallies add up to the LPARs');
is_deeply([ @{$n}{qw(pools pool_holds pool_short pool_unknown pool_candidates)} ], [ 3, 1, 1, 1, 1 ], 'pool counts: user-defined pools only');
my $summary = flat(UUT::_plan_summary_lines($doc, $footprint, $records));
like($summary, qr/CPU and Pool Plan =+ Period : 2026-09-01 to 2026-09-30; model hybrid-state-decay Planning cycle : C1: provisional until the cycle is finalised \(1 PowerHA standby floor set then\) LPARs : 7 analysed; 1 no longer on the managed system \(not counted\)/,
     'summary: period, model, cycle state and LPARs, each under its label');
like($summary, qr/Allocation balance : SHORTFALL: the allocations exceed the shared processor capacity of 12 by 0\.50 at the cycle allocation Scope of that check : the allocations \(EC\) of the shared-processor LPARs on the managed system against the shared processor capacity it reports;/,
     'summary: the shared-capacity check, with its scope');
unlike($summary, qr/can be configured/, 'the plan never says it can be configured');
like($summary, qr/EC change : raised: 1; reduced: 3; unchanged: 3 \(LPARs; Cycle EC against Current EC\) VP change : added: 1; removed: 1; unchanged: 5 \(LPARs; Cycle VP against Current VP\) For attention : 1 LPAR for review before the change; 2 not assessed \(evidence missing\); 1 reduction held back; 0 checks not applicable \(each named in its row\)/,
     'summary: the counts of the records, each beside its name');
like($summary, qr/Shared Processor Pools : user-defined: 3; within capacity: 1; short: 1; maximum not known: 1; reduction candidates for review: 1 /, 'summary: the pools');
like($summary, qr/Allocation \(EC\) : Current allocation: 14\.00 \| Cycle allocation: 12\.50 \| Target allocation: 10\.70 \(processing units\)/, 'summary: the entitlement of the LPARs analysed');
is(scalar(grep { /^  \S.{0,21} : / } UUT::_plan_summary_lines($doc, $footprint, $records)), 10, 'summary: ten labelled lines, their colons in one column');
my @summary_lines = UUT::_plan_summary_lines($doc, $footprint, $records);
is(scalar(grep { $_ eq '' } @summary_lines[1 .. $#summary_lines - 1]), 0, 'the summary is one block without an empty line');
is($summary_lines[-1], '', 'and ends with one');

is(UUT::_plan_capacity_text({ %$footprint, uncommitted => { CurrentCycle => 1.25, Full => 3.00 }, modeUnknown => { Count => 2 } }),
   'within the shared processor capacity: balance 1.25 of 12 at the cycle allocation, 3.00 at the target allocation; counting 2 LPARs of unknown processor mode as shared',
   'within, with the qualifier beside the balance');
is(UUT::_plan_capacity_text({ %$footprint, uncommitted => { CurrentCycle => 1.25, Full => 3.00 }, poolUnknown => { Count => 2 } }),
   'within the shared processor capacity: balance 1.25 of 12 at the cycle allocation, 3.00 at the target allocation', 'pool membership unknown: counted, so no qualifier');
is(UUT::_plan_capacity_text({ %$footprint, uncommitted => { CurrentCycle => -5.45, Full => -4.84 } }),
   'SHORTFALL: the allocations exceed the shared processor capacity of 12 by 5.45 at the cycle allocation and by 4.84 at the target allocation', 'a shortfall this cycle and in full');
is(UUT::_plan_capacity_text({ assessment => 'not assessed: no LPAR of the default pool reports the shared capacity of the frame' }),
   'not assessed (no LPAR of the default pool reports the shared capacity of the frame)', 'not assessed, with the reason');

# --- The summary that opens each LPAR's detail (v10 B9b) ------------------------------------
{
    $doc->{members}{mixed}{profiles}{G3}{vpGovernor} = 'run-queue dispatch width';
    $doc->{members}{mixed}{profiles}{G3}{currentCycle}{binding} = [ 'PLATFORM_MINIMUM', 'TIER_FLOOR' ];
    $doc->{members}{mixed}{profiles}{G1} = { entitlement => 1.80, recommendedVPs => 3, currentCycle => { entitlement => 1.90, VPs => 4 } };
    $doc->{members}{mixed}{profiles}{Peak_P} = { entitlement => 2.40 };
    $doc->{members}{mixed}{published}{action} = 'Reduce entitlement 2.00 to 1.50.';
    $doc->{members}{mixed}{tier} = 'G3';
    $doc->{members}{same}{poolMember}{pool_id} = 9;
    $doc->{members}{blind}{poolMember}{pool_id} = 0;
    my $blocks = UUT::_plan_lpar_summary_blocks($doc, $footprint);
    is_deeply([ sort keys %$blocks ], [ sort keys %{ $doc->{members} } ], 'a summary for each LPAR of the plan, the historic one too');
    my @mixed = @{ $blocks->{mixed}{summary} };
    is($mixed[0], 'Summary (planning profile G3; tier G3)', 'summary: the planning profile and the tier');
    like($mixed[1], qr/^  Allocation\s+Current\s+Cycle\s+Target$/, 'summary: the three columns, named as allocation');
    like($mixed[2], qr/^  Entitled Capacity \(EC\)\s+2\.00\s+1\.50\s+1\.20$/, 'summary: the entitlement, installed, this cycle (the CSV) and full');
    like($mixed[3], qr/^  Virtual Processors \(VP\)\s+2\s+4\s+4$/, 'summary: the VPs likewise');
    is(length($mixed[1]), length($mixed[2]), 'summary: the figures stand under their headings');
    my $text = join("\n", @mixed);
    like($text, qr/^  Pool         : 7, maximum not known: the maximum holds this cycle's and the target's entitlements$/m, 'summary: the pool and its verdict');
    like($text, qr/^  Status       : reduce entitlement, add VPs; more in later cycles$/m, 'summary: the status of the LPAR table');
    like($text, qr/^  Action       : Reduce entitlement 2\.00 to 1\.50\.$/m, 'summary: the action as published');
    like($text, qr/^  VP target    : 4 VPs; governed by run-queue dispatch width$/m, 'summary: what governs the VP target, as recorded');
    like(flat($text), qr/ This cycle : limited by the PowerVM minimum of 0\.05 entitlement per VP; the tier's pool-borrowing limit Guarantee : not evaluated: the plan records no guarantee demand for the planning profile Detail/, 'summary: what limited this cycle');
    is(scalar(grep { $_ eq '' } @mixed), 0, 'summary: one block without an empty line');
    like(join("\n", @{ $blocks->{down}{summary} }), qr/^  VP target    : 2 VPs; governor not recorded$/m, 'a plan saved before the governor was recorded says so, and invents none');
    like(join("\n", @{ $blocks->{down}{summary} }), qr/^  This cycle   : no limit applied to the pair$/m, 'no limit is stated as none');
    like(join("\n", @{ $blocks->{same}{summary} }), qr/^  Pool         : 9, maximum not known: SHORT: the maximum is below this cycle$/m, 'a pool that is short is stated as short');
    like(join("\n", @{ $blocks->{blind}{summary} }), qr/^  Pool         : 0, the default pool; shared-capacity check of the frame: SHORTFALL$/m,
         'the default pool refers to the shared-capacity check');
    my $vios = join("\n", @{ $blocks->{vios}{summary} });
    like($vios, qr/^  Entitled Capacity \(EC\)\s+1\.00\s+1\.40\s+1\.40$/m, 'a VIOS: the resolved figures, after the pair');
    like($vios, qr/^  Role         : VIOS, match_larger with viosA$/m, 'its role');
    like($vios, qr/^  VP target    : 2 VPs for its own workload, before the role; governor not recorded$/m, 'and its own VP target named as its own');
    unlike($vios, qr/^  This cycle   :/m, 'what limited its own pair is not stated against the role figure');
    like(flat(@{ $blocks->{gone}{summary} }), qr/ Status : historic record: not on the frame at the analysis end, its figures are not an action; /, 'a historic LPAR is a record');
    like(join("\n", @{ $blocks->{stby}{summary} }), qr/provisional until the planning cycle is finalised/, 'a provisional standby says so');
    my @table = @{ $blocks->{mixed}{profiles} };
    like(join(' ', @table), qr/Other profiles: .* own workload, entitlement \/ VPs, before any VIOS pairing, PowerHA role or pool check\. Alternatives for comparison, not recommendations of this plan\./,
         'other profiles: what the figures are');
    like($table[-3], qr/^  Profile\s+Target \(EC \/ VP\)\s+Cycle \(EC \/ VP\)\s*$/, 'other profiles: the columns named for what they are');
    like($table[-2], qr/^  G1\s+1\.80 \/ 3\s+1\.90 \/ 4\s*$/, 'other profiles: a row');
    like($table[-1], qr/^  Peak_P\s+measurement only: the Credible Measured Peak the sizing refers to, not a recommendation$/, 'other profiles: the measurement-only profile is no recommendation');
    is($blocks->{down}{profiles}, undef, 'an LPAR with one profile has no table');
}

# --- B9c: the frame's action, what does not apply, and long values ----------------------------
{
    # A shortfall of the frame is the first of the recommended actions; where there is none, nothing is placed.
    my @frame = UUT::_plan_frame_action_lines($footprint);
    like(flat(@frame), qr/^ ?Frame: SHORTFALL: the allocations exceed the shared processor capacity of 12 by 0\.50 at the cycle allocation\. Resolve before applying the plan: more shared capacity, or fewer or smaller allocations\. No figure has been reduced to fit \(Default Pool and Frame Check\)\.$/,
         'frame action: the shortfall, what to do, and that no figure was reduced');
    is_deeply([ UUT::_plan_frame_action_lines({ %$footprint, uncommitted => { CurrentCycle => 1, Full => 2 } }) ], [], 'frame action: none where the entitlements are within the capacity');
    is_deeply([ UUT::_plan_frame_action_lines({ assessment => 'not assessed: x' }) ], [], 'frame action: none where the capacity is not assessed');
    my $rule = '=' x 70;
    my $actions = "\n$rule\nRecommended Actions (planning profile of each LPAR)\n$rule\n  1. Pool 1: trial.\n  No additional action identified by the pool and VP-count checks.\n";
    my $placed = UUT::_plan_place_frame_action($actions, \@frame);
    like($placed, qr/\n$rule\n  Frame: SHORTFALL.*\n(?:    .*\n)+  1\. Pool 1: trial\.\n/, 'frame action: placed first, under the banner');
    is(UUT::_plan_place_frame_action($placed, \@frame), $placed, 'frame action: placing it again changes nothing');
    is(UUT::_plan_place_frame_action($placed, []), $actions, 'frame action: taken out again where the final plan has no shortfall');
    my ($file) = UUT::_rationale_assemble("HEAD\n${M}actions$actions${M}plan-summary\nSUMMARY\n${M}plan-frame-action\n" . join("\n", @frame) . "\n${M}tail\nTAIL\n");
    like($file, qr/SUMMARY\n$rule\nRecommended Actions[^\n]*\n$rule\n  Frame: SHORTFALL/, 'frame action: in the file, at the head of the actions');
    is(scalar(() = $file =~ /Frame: SHORTFALL/g), 1, 'and stated there once');

    # A capped LPAR: reduction protection does not apply to it. Not a gap in the evidence, and counted apart.
    my $capped_doc = { %$doc, members => { %{ $doc->{members} }, capd => { %{ $member->(ent => 1.00, vp => 2, cycle => 0.60, full => 0.60) }, capped => 1 } } };
    my %c = map { ($_->{lpar} => $_) } @{ UUT::_plan_lpar_records($capped_doc) };
    is_deeply([ $c{capd}{na}, $c{capd}{evidence} ], [ [ 'reduction protection (capped: never uses CPU above its entitlement)' ], [] ], 'capped: not applicable, with its cause; nothing "not assessed"');
    is(UUT::_plan_lpar_status_text($c{capd}), 'reduce entitlement; not applicable: reduction protection (capped: never uses CPU above its entitlement)', 'capped: the status says so');
    is_deeply($c{blind}{evidence}, ['reduction protection not evaluated for its own target'], 'an uncapped LPAR without a record is still not assessed');
    my $cn = UUT::_plan_counts(UUT::_plan_lpar_records($capped_doc), $footprint);
    is_deeply([ @{$cn}{qw(evidence na)} ], [ 2, 1 ], 'capped: counted as not applicable, apart from what was not assessed');
    like(flat(UUT::_plan_summary_lines($capped_doc, $footprint, UUT::_plan_lpar_records($capped_doc))), qr/For attention : 1 LPAR for review before the change; 2 not assessed \(evidence missing\); 1 reduction held back; 1 check not applicable /, 'and the summary states both counts');

    # The LPAR summary: the role once; what the VP count did, in the right direction.
    my $blocks = UUT::_plan_lpar_summary_blocks($doc, $footprint);
    my $vios = join("\n", @{ $blocks->{vios}{summary} });
    is(scalar(() = $vios =~ /match_larger with viosA/g), 1, 'LPAR summary: the role of a VIOS is stated once, on its own line');
    like($vios, qr/^  Status       : raise entitlement$/m, 'and its status is the change alone');
    $doc->{members}{mixed}{profiles}{G3}{currentCycle}{binding} = ['VP_WIDTH'];
    like(join("\n", @{ UUT::_plan_lpar_summary_blocks($doc, $footprint)->{mixed}{summary} }), qr/^  This cycle   : VPs raised to carry the entitlement$/m, 'VPs raised from 2 to 4: said as a raise, not as a limit');
    $doc->{members}{down}{profiles}{G3}{currentCycle}{binding} = [ 'VP_WIDTH', 'POOL_SIZE' ];
    like(join("\n", @{ UUT::_plan_lpar_summary_blocks($doc, $footprint)->{down}{summary} }), qr/^  This cycle   : limited by what its VPs can carry; the pool maximum$/m, 'VPs not raised: the entitlement is limited by what they carry');

    # A long value is continued under its own column; one that is already continued keeps its lines.
    my $long = "  Label one : " . join(' ', ('word') x 40) . "\n  Second    : short\n";
    my $wrapped = UUT::_rationale_align_labels($long);
    my @w = split /\n/, $wrapped;
    ok(@w == 3 && !grep { length($_) > 118 } @w, 'a long value is wrapped within the line width') or diag($wrapped);
    like($w[1], qr/^ {14}word/, 'and continued under the column its value began in');
    (my $one = $wrapped) =~ s/\s+/ /g;
    (my $two = $long) =~ s/\s+/ /g;
    is($one, $two, 'no word is added, dropped or moved by the wrapping');
    is(UUT::_rationale_align_labels($wrapped), $wrapped, 'and a second pass changes nothing');
}

# --- Step 2a: one table function, prose within the line, the pass over a file --------------------
{
    my $words = sub { my ($t) = @_; $t =~ s/\s+/ /g; $t =~ s/^ | $//g; return $t; };
    # Each column as wide as its widest cell, two spaces apart; figures right-aligned; no rule under the header.
    my @t = UUT::_rationale_table([ { title => 'LPAR' }, { title => 'Installed', align => 'right' }, { title => 'Status', wrap => 1 } ],
                                  [ [ 'a', '1.50', 'no change' ], [ 'a-long-lpar-name', '12.00', 'reduce' ] ]);
    is_deeply(\@t, [ '  LPAR              Installed  Status', '  a                      1.50  no change', '  a-long-lpar-name      12.00  reduce' ],
              'table: widths from the content, figures to the right, no trailing space');
    # A long text column gives way and continues under its own column; nothing is cut.
    my $status = join(' ', ('reduce entitlement and VPs;') x 8);
    my @w = UUT::_rationale_table([ { title => 'LPAR' }, { title => 'Status', wrap => 1 } ], [ [ 'vm_0123456789', $status ], [ 'b', 'ok' ] ]);
    ok(@w > 3 && !(grep { length($_) > 118 } @w), 'table: a wide table stays within the line width') or diag(join("\n", @w));
    my $at = index($w[0], 'Status');
    like($w[2], qr/^ {$at}\S/, 'table: the continuation stands under its own column');
    is($words->(join(' ', @w)), $words->("LPAR Status vm_0123456789 $status b ok"), 'table: every word is kept, in order');
    # Where the columns that may wrap cannot make room, the last of them is written under its row, after its title.
    my @wide = map { 'identifier-' . ('x' x 30) . $_ } 1 .. 3;
    my @b = UUT::_rationale_table([ { title => 'One' }, { title => 'Two' }, { title => 'Three' }, { title => 'Note', wrap => 1 } ], [ [ @wide, join(' ', ('word') x 30) ] ]);
    like($b[0], qr/^  One +Two +Three$/, 'table: the column written below leaves the header');
    like($b[1], qr/^  \Q$wide[0]\E  \Q$wide[1]\E  \Q$wide[2]\E$/, 'table: identifiers are never cut, even past the line width');
    like($b[2], qr/^      Note: word word/, 'table: the text continues under its row, after its title');
    ok(!(grep { length($_) > 118 } @b[2 .. $#b]), 'and within the line width');
    # Without titles there is no header row; the rows of a table can be had one group at a time.
    is_deeply([ UUT::_rationale_table([ {}, {}, {} ], [ [ 'viosA', 'P', 'own' ], [ 'vios-b', 'P-99', 'x' ] ], 6) ], [ '      viosA   P     own', '      vios-b  P-99  x' ], 'table: no header without titles; its own indent');
    is(scalar(my @groups = UUT::_rationale_table_rows([ { title => 'A' }, { title => 'B', wrap => 1 } ], [ [ 1, 2 ], [ 3, 4 ] ])), 3, 'table: one group for the header and one a row');
    is_deeply([ UUT::_rationale_table([], []) ], [], 'table: nothing without columns');

    # Prose longer than the line continues under the first character of its text; a table row and a path are left.
    my $long = '      * ' . join(' ', ('constraint') x 20) . "\n";
    my $fit = UUT::_rationale_fit_prose($long);
    ok(!(grep { length($_) > 118 } split /\n/, $fit), 'prose: within the line width');
    like($fit, qr/\n {8}constraint/, 'prose: continued under its text, after the bullet');
    is($words->($fit), $words->($long), 'prose: no word added, dropped or moved');
    my $row = '  name   ' . ('1.00 / 2      ' x 12) . "status\n";
    is(UUT::_rationale_fit_prose($row), $row, 'prose: a table row is left to its table');
    my $path = '  Written to /' . ('directory/' x 12) . 'file.txt and ' . join(' ', ('more') x 20) . "\n";
    is(UUT::_rationale_fit_prose($path), $path, 'prose: a line with a token that cannot be broken is left as it is');
    is(UUT::_rationale_fit_prose("short\n"), "short\n", 'prose: a line that fits is not touched');

    # A value continued past the line width is laid out again under its column; a continuation a column off moves with it.
    my $block = "  Label     : " . join(' ', ('value') x 25) . "\n               continued here\n  Longer label : x\n";
    my $laid = UUT::_rationale_layout($block);
    ok(!(grep { length($_) > 118 } split /\n/, $laid), 'layout: a continued value within the line width');
    like($laid, qr/^  Label        : value.*\n {17}value/m, 'layout: one label width, the value continued under its column');
    is($words->($laid), $words->($block), 'layout: whitespace only');
    is(UUT::_rationale_layout($laid), $laid, 'layout: a second pass changes nothing');
    # In an assembled file the report identity keeps its lines.
    my $head = "Report\nInvocation: " . join(' ', ('--option value') x 12) . "\n";
    my $file = $head . "In this file: the plan.\n\n  A : 1\n  Longer : 2\n";
    is(UUT::_rationale_layout_file($file), $head . "In this file: the plan.\n\n  A      : 1\n  Longer : 2\n", 'layout of a file: the identity above "In this file:" stays as written');
    # acc11: a count and its unit parted by a continued line were no longer set right ("1 VPs").
    my $vp = "HEAD\n${M}plan-summary\nS\n${M}detail\n  * " . ('x' x 54) . ' ' . ('y' x 54) . " -> 1 VPs; Peak is 97% of current reach, 11 VPs; 1 VPs\n${M}tail\nT\n";
    my ($vp_file) = UUT::_rationale_assemble($vp);
    unlike($vp_file, qr/(?<![\d.,])\b1\s+VPs\b/, 'one VP is "1 VP" although the layout continues the line');
    like($vp_file, qr/->\s+1\s+VP;.*11\s+VPs;\s+1\s+VP\n/s, 'and a larger count keeps its plural');
    is(UUT::_rationale_layout_file("no marker\n  A : 1\n  Longer : 2\n"), "no marker\n  A : 1\n  Longer : 2\n", 'and a text without that line is not touched');
}

# --- Step 2b: the published titles, and back ------------------------------------------------------
{
    my $R = '=' x 70;
    my $working = join("\n", $R, 'nFit Profile Rationale Log', $R, 'In this file: CPU and Pool Plan (summary); Key Terminology, at the end.', '',
        $R, 'CPU and Pool Plan', $R, '  Period : x', '  In this plan : Recommended Actions; Pools of the Plan (see Entitlement Totals). See Cut Protection.', '',
        $R, 'Recommended Actions (planning profile of each LPAR)', $R, '  none', '', $R, 'Pools of the Plan', $R, '  Shared Processor Pool 5', '',
        $R, 'LPARs of the Plan (planning profile)', $R, '  table', '', $R, 'Cut Protection', $R, '  x', '', $R, 'PowerHA Roles', $R, '  roles', '',
        '#' x 70, '# Rationale for VM: one', '#' x 70, '', 'Summary (planning profile G3; tier G3)', '  Status : x', '', 'LPAR context (the same for every profile of this LPAR)', '  VM Tier : G3', '',
        $R, 'Profile Processed : G3 (described)', '-' x 70, 'Section A: nfit Raw State Analysis & Base Value Calculation', '  a', 'Section B: Key Inputs & Configuration for Modifier Logic',
        '  Basis : as in Section B, item 3; the build is in Section E.', 'Section F: VCPU Recommendation (Dispatch Capacity)', '  f', 'Overall Summary for Profile: G3', '  s', '',
        'Other profiles: what each would recommend.', '', 'Key Terminology Reference (Sections C, E, F)', '-' x 70, '  PhysC  x', '');
    my $published = UUT::_rationale_present($working, 0);
    my @titles = grep { /^(?:# )?\d+(?:\.\d+)*\.? \S/ } split /\n/, $published;
    is_deeply(\@titles, [ '1. Managed System Plan', '1.1 Plan Summary', '1.2 Sizing Actions', '2. Shared Processor Pool Plan', '2.1 Shared Processor Pool Allocation Summary',
                          '3. LPAR Plan', '3.1 LPAR Sizing Recommendations (planning profile of each LPAR)', '3.4 Reduction Protection Checks', '4. VIOS & PowerHA Role Plan',
                          '4.2 PowerHA Role Recommendations', '5. LPAR Detail', '# 5. LPAR Detail: one', '5.1 LPAR Summary (planning profile G3; tier G3)',
                          '5.2 Configuration Summary (the same for every profile of this LPAR)', '5.3 Planning Profile Derivation', '5.3.1 Base Demand', '5.3.3 Run-Queue Pressure',
                          '5.3.6 Virtual Processors (VP)', '5.4 Planning Profile Summary: G3', '5.7 Other Profile Recommendations: what each would recommend.',
                          '6. Terminology & Abbreviations Reference' ], 'titles: numbered, three levels at most; each plan under its level-1 title');
    is(scalar(grep { /^\d+\. .*Plan$/ } @titles), 4, 'titles: a search for "Plan" at the end of a line finds the four plans');
    ok(!(grep { !/(?:Plan|Summary|Actions|Recommendations|Checks|Evidence|Derivation|Reference|Detail)\b/ && !/^5\.3\.\d|^# 5\./ } map { s/ \(.*| ?:.*//r } @titles), 'titles: every level-2 title ends in one of the agreed words');
    like($published, qr/^Processor & Shared Processor Pool Allocation Plan$/m, 'the title of the document');
    like($published, qr/In this plan : Sizing Actions; Shared Processor Pool Plan \(see LPAR Entitled Capacity Summary\)\. See Reduction Protection Checks\./, 'a title named in a sentence takes its published name');
    like($published, qr/Basis : as in 5\.3\.3, item 3; the build is in 5\.3\.5\./, 'and a step of the derivation its number');
    unlike($published, qr/CPU and Pool Plan|Pools of the Plan|Key Terminology|Rationale for VM|Section [A-F]\b/, 'no working title is left');
    # Each numbered section opens with its purpose; the LPAR detail states it once, before the first LPAR (QA review of 4 December 2026).
    like($published, qr/^1\.1 Plan Summary\n={70}\n  See this managed system's plan at a glance: [^\n]*\n(?:  \S[^\n]*\n)*\n  Period : x$/m, 'the purpose under the title, then the section');
    like($published, qr/^3\.4 Reduction Protection Checks\n={70}\n  See which entitlement reductions were limited /m, 'every numbered section has one');
    like($published, qr/^={100}\n5\. LPAR Detail\n={100}\n  Trace each LPAR's recommendation in sections 1 to 4 back to its workload: [^\n]*\n(?:  \S[^\n]*\n)*\n#{70}\n# 5\. LPAR Detail: one$/m,
         'the LPAR detail: its purpose once, before the first LPAR');
    is(scalar(() = $published =~ /Trace each LPAR's recommendation/g), 1, 'and not for each LPAR');
    like(UUT::_rationale_present($working, 1), qr/^5\. LPAR Detail\n={100}\n  Compare each LPAR's other profiles with its planning profile/m, 'the profiles file: the purpose of its detail');
    ok(!(grep { length($_) > 104 } grep { /^  (?:See|Check|Confirm|Compare|Trace|Look)/ } split /\n/, $published), 'purposes within the width');
    is(UUT::_rationale_working($published), $working, 'the working titles are given back exactly, for a refresh at finalisation');
    is(UUT::_rationale_present(UUT::_rationale_working($published), 0), $published, 'and presenting again gives the same file');
    like(UUT::_rationale_present($working, 1), qr/^5\.3 Profile Derivation\n.*^5\.4 Profile Summary: G3$/ms, 'the profiles file: the same numbers, for a profile that is not the planning profile');
    is(UUT::_rationale_working(UUT::_rationale_present($working, 1)), $working, 'and back');
    # A title wrapped inside a sentence is still given its name.
    like(UUT::_rationale_present("  see the frame (Default Pool and Frame Check, Entitlement\n    Totals); then\n", 0), qr/Managed System Shared Processor Capacity Summary,\n    LPAR Entitled Capacity Summary\); then/, 'a title broken over two lines');
    like(UUT::_rationale_present("  the LPARs (LPARs of\n    the Plan, Cut Protection)\n", 0), qr/the LPARs ?\n    \(LPAR Sizing Recommendations, Reduction Protection Checks\)/, 'the bracket that opens a title goes down with it');
    # The contents paragraph is outside the layout pass: it is wrapped again once its titles have their published length.
    my $contents = join("\n", UUT::_rationale_wrap('In this file: CPU and Pool Plan (summary, actions, the frame, pools, LPARs); VIOS Pairs and PowerHA Roles; the detail of each LPAR (its summary and its planning profile in full); Key Terminology (definitions and methodology), at the end of this file.', '', '  ', 104));
    my $shown = UUT::_rationale_present("$contents\n\nnext\n", 0);
    ok(!(grep { length($_) > 104 || /^\s+\S+(?: \S+){0,2}$/ } grep { /\S/ } (split /\n/, $shown)[0 .. 1]), 'the contents paragraph: within its width, no short line left in the middle');
    is(UUT::_rationale_working($shown), "$contents\n\nnext\n", 'and wrapped back as it was written');
}

# --- The table ----------------------------------------------------------------------------
my @table = UUT::_plan_lpar_table_lines($records);
my @rows = grep { /^  (?:mixed|down|blind|same|held|vios|stby)\s/ } @table;
is(scalar(@rows), $n->{lpars}, 'one row for each LPAR counted');
like($table[-2], qr/^\s+.*gone/, 'the historic LPAR is named after the table') or diag(join("\n", @table));
unlike(join("\n", @rows), qr/^  gone\s/m, 'and has no row');
like((grep { /^  mixed\s/ } @table)[0], qr/^  mixed\s+7\s+2\.00 \/ 2\s+1\.50 \/ 4\s+1\.20 \/ 4\s+reduce entitlement, add VPs; more in later cycles$/, 'a row: pool, the three pairs and the status');
is(scalar(grep { $_ eq '' } @table[1 .. $#table - 1]), 0, 'the table is one block without an empty line');

# --- The attention table of the footprint ---------------------------------------------------
is_deeply([ UUT::_cycle_frame_attention($footprint, 'final') ], [ 'shared-capacity shortfall', '1 pool maximum to raise' ], 'attention: a shortfall and a pool to raise');
is_deeply([ UUT::_cycle_frame_attention({ %$footprint, uncommitted => { CurrentCycle => 2, Full => 2 }, pools => [] }, 'final') ], ['none'], 'attention: none');
is_deeply([ UUT::_cycle_frame_attention({ pools => [] }, 'standbys unresolved') ], [ 'shared capacity not assessed', 'standbys unresolved' ], 'attention: what is incomplete');
is_deeply([ UUT::_cycle_frame_attention(undef, 'not analysed') ], ['not analysed'], 'attention: a frame that was not analysed');
is_deeply([ UUT::_cycle_frame_attention({ %$footprint, uncommitted => { CurrentCycle => 2, Full => 2 }, pools => [], trials => 2 }, 'final') ], ['2 pool trial increases'], 'attention: a trial increase of a pool is named (v10 B9c)');
my @attention = UUT::_cycle_attention_lines([ { frame => 'F1', state => 'final', footprint => $footprint }, { frame => 'F2', state => 'not analysed' } ]);
like($attention[1], qr/^\s+This cycle$/, 'the columns of this cycle are labelled (review of 14 December 2026)');
my $attention_text = join("\n", @attention);
like($attention_text, qr/^  F1\s+12\s+14\.00\s+12\.50\s+10\.70\s+-1\.50\s+short 0\.50  shared-capacity shortfall; 1 pool\s+maximum to raise$/m,
     'the attention table: a frame, its figures, its net change and its shortfall this cycle (no sign carries the meaning)');
like($attention_text, qr/^  F2\s+-\s+-\s+-\s+-\s+-\s+-  not analysed$/m, 'and a frame without a footprint');

# --- The guarantee check of a published pair (v10 B9c) ---------------------------------------
{
    my $check = sub { my (%in) = @_; return UUT::_cycle_guarantee_check({ current_ent => 2.00, current_vp => 4, demand => 1.50, budget => 0.60, %in }); };
    # 1.50 demand, 60% budget: at 2 VPs the floor is (1.50 - 0.6 x 2) / 0.4 = 0.75; at 4 VPs none is needed.
    is($check->(ent => 0.75, vp => 2)->{status}, 'met', 'guarantee check: a cut at the tier floor of its own VPs is met');
    like($check->(ent => 0.75, vp => 2)->{text}, qr/^met by the Cycle pair at published precision \(guarantee demand 1\.50; 0\.75 entitlement, reach 2\.00 cores; tier limit 60%/, 'and states its figures');
    is($check->(ent => 0.70, vp => 2)->{status}, 'notMet', 'a cut below that floor is a finding');
    like($check->(ent => 0.70, vp => 2)->{text}, qr/^NOT MET by the Cycle pair, which reduces the configuration: the demand above the entitlement is beyond the tier limit/, 'stated as one');
    is($check->(ent => 0.70, vp => 2, withheld => 1)->{status}, 'exempt', 'unless the borrowing limit is withheld (no competition observed)');
    is($check->(ent => 0.70, vp => 2, pool_max => 1)->{status}, 'notMet', 'a pool maximum below the VPs is the reach');
    is($check->(ent => 0.70, vp => 2, pool_max => 1, withheld => 1)->{status}, 'notMet', 'and demand beyond the reach is never exempt');
    is($check->(ent => 0.50, vp => 1, current_ent => 0.40, current_vp => 1)->{status}, 'asInstalled', 'a raise that still does not meet it, on the installed VPs: as with the current configuration');
    like($check->(ent => 0.50, vp => 1, current_ent => 0.40, current_vp => 1)->{text}, qr/^not met, as with the current configuration: the guarantee demand exceeds what 1 VP can reach/, 'with the cause');
    is($check->(ent => 1.50, vp => 4, capped => 1)->{status}, 'met', 'a capped LPAR: the entitlement covers the demand');
    is($check->(ent => 1.40, vp => 4, capped => 1)->{status}, 'notMet', 'or the cut is a finding');
    # At the precision of the published figure: 0.23 published for a demand of 0.2316 is met; a hundredth less is not.
    is($check->(ent => 0.23, vp => 1, capped => 1, demand => 0.2316, current_ent => 1.00, current_vp => 1)->{status}, 'met', 'a capped target rounded to the nearest hundredth is met');
    is($check->(ent => 0.22, vp => 1, capped => 1, demand => 0.2316, current_ent => 1.00, current_vp => 1)->{status}, 'notMet', 'a hundredth below it is not');
    is($check->(ent => 1.49, vp => 2, capped => 1, demand => 1.4904, current_ent => 1.00, current_vp => 1)->{status}, 'met', 'nor is a raise to the rounded demand reported as unmet');
    is($check->(ent => 0.10, vp => 1, policy_figure => 'the standby figure is set by policy')->{status}, 'policy', 'a policy figure is not checked against the workload');
    is($check->(ent => 0.75, vp => 2, demand => undef)->{status}, 'notEvaluated', 'no recorded demand: not evaluated');
    is($check->(ent => undef, vp => undef)->{status}, 'notEvaluated', 'no published pair: not evaluated');
    is($check->(ent => 0.10, vp => 4, budget => 1.0)->{status}, 'met', 'tier 4: the whole reach may be relied on');
}

# --- Whose cuts a count speaks of (v10 B9c) --------------------------------------------------
{
    my %map = (a => {}, b => { Presence => { left => 1 } }, c => { CoreResults => { RoleResult => { Source => 'VIOS_PAIR' } } },
               d => { Presence => { left => 1 }, CoreResults => { RoleResult => {} } });
    my $note = join(' ', map { s/^\s+//r } UUT::_cut_population_note(\%map, [qw(a b c d a)]));
    is($note, 'Population: 4 LPARs whose workload target on the planning profile is below the installed entitlement, among them '
            . '2 LPARs no longer on the frame (historic records, not a current change: b, d) and 1 LPAR whose published pair is set by a role (VIOS pair or PowerHA: c). '
            . 'The plan summary counts the reductions published for the LPARs on the frame (Cycle EC against Current EC); the two counts need not agree.',
       'the population of a count of cuts: each LPAR once, the historic records and the role figures named apart');
    like(join(' ', UUT::_cut_population_note(\%map, ['a'])), qr/Population: 1 LPAR whose workload target on the planning profile is below the installed\s+entitlement\. The plan summary/, 'nothing apart: said plainly');
    is_deeply([ UUT::_cut_population_note(\%map, []) ], [], 'no cut: no note');
}

done_testing();
