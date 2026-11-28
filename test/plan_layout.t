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
                 _lpar_present _days_before_end _safe_dig _structural_shown_value _rationale_wrap _cycle_frame_attention _cycle_attention_lines))
{
    $src =~ /^(sub \Q$name\E\s*\{.*?^\})/ms or die "could not extract $name from $SRC\n";
    $code .= "$1\n\n";
}
my ($grace) = $src =~ /^my \$PRESENCE_GRACE_DAYS\s*=\s*(\d+);/m or die "PRESENCE_GRACE_DAYS not found\n";
my ($plan_parts) = $src =~ /^my \@RATIONALE_PLAN_PARTS = qw\(([^)]*)\);/m or die "RATIONALE_PLAN_PARTS not found\n";
my ($role_parts) = $src =~ /^my \@RATIONALE_ROLE_PARTS = qw\(([^)]*)\);/m or die "RATIONALE_ROLE_PARTS not found\n";
eval qq{
package UUT;
use Scalar::Util qw(looks_like_number);
use Time::Piece;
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
like(flat($read), qr/HEAD In this file: CPU and Pool Plan \(summary, actions, frame, pools, LPARs\); VIOS Pairs and PowerHA Roles; the detail of each LPAR; Key Terminology \(definitions and methodology\), at the end of this file\. SUMMARY/,
     'what the file holds is stated after the report identity');
is(UUT::_rationale_assemble("no parts at all\n"), "no parts at all\n", 'a text without parts is left as it is');
my $seasonal = UUT::_rationale_assemble("HEAD\n${M}terms\nTERMS\n${M}detail\nDETAIL\n${M}checks\nCHECKS\n${M}tail\nTAIL\n");
is_deeply([ grep { /^[A-Z]+$/ } split /\n/, $seasonal ], [qw(HEAD DETAIL CHECKS TERMS TAIL)], 'a run without a plan keeps its order, Key Terminology last');
unlike($seasonal, qr/CPU and Pool Plan/, 'and announces no plan');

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
        blind => $member->(ent => 1.00, vp => 2, cycle => 0.60, full => 0.60),                                                         # a cut with no cut protection record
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
is(UUT::_plan_lpar_status_text($r{down}), 'reduce entitlement and VPs; more in later cycles; not assessed: cut protection: pool evidence insufficient; not assessed: protected level not known',
   'missing evidence is stated, never counted as clean');
is_deeply($r{blind}{evidence}, ['cut protection not evaluated for its own target'], 'a reduction without a cut protection record is not assessed');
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
                  pools => [ { Pool => 0, Default => 1, Status => 'the default pool' }, { Pool => 7, Default => 0, Status => 'holds this cycle and the full requirement',
                               Reduction => { verdict => 'candidate' } }, { Pool => 9, Default => 0, Status => 'below this cycle' },
                             { Pool => 11, Default => 0, Status => 'maximum not reported consistently' } ] };
my $n = UUT::_plan_counts($records, $footprint);
is_deeply([ @{$n}{qw(lpars historic ent_increase ent_reduce ent_none vps_increase vps_reduce vps_none held provisional attention evidence)} ],
          [ 7, 1, 1, 3, 3, 1, 1, 5, 1, 1, 1, 2 ], 'LPAR counts: the historic LPAR apart, each present LPAR once in each tally');
is($n->{ent_increase} + $n->{ent_reduce} + $n->{ent_none} + $n->{ent_unknown}, $n->{lpars}, 'the entitlement tallies add up to the LPARs');
is_deeply([ @{$n}{qw(pools pool_holds pool_short pool_unknown pool_candidates)} ], [ 3, 1, 1, 1, 1 ], 'pool counts: user-defined pools only');
my $summary = flat(UUT::_plan_summary_lines($doc, $footprint, $records));
like($summary, qr/CPU and Pool Plan =+ Period 2026-09-01 to 2026-09-30; model hybrid-state-decay; 7 LPARs analysed \(1 more no longer on the frame, not counted\)\. Planning cycle C1: provisional until the cycle is finalised \(1 PowerHA standby floor set then\)\./,
     'summary: period, model, LPARs, cycle state');
like($summary, qr/Shared-capacity check: SHORTFALL: the guaranteed entitlements exceed the shared capacity of 12 by 0\.50 this cycle\. Scope: the guaranteed entitlements of the LPARs analysed against the shared capacity the frame reports;/,
     'summary: the shared-capacity check, with its scope');
unlike($summary, qr/can be configured/, 'the plan never says it can be configured');
like($summary, qr/entitlement raised on 1, reduced on 3, unchanged on 3; VPs added on 1, removed on 1, unchanged on 5\. Held 1; for review 1; with evidence not assessed 2\./, 'summary: the counts of the records');
like($summary, qr/User-defined pools: 3; maximum holds on 1, short on 1, maximum not known on 1; reduction candidates for review 1\./, 'summary: the pools');
like($summary, qr/installed 14\.00, this cycle 12\.50, full recommendation 10\.70\./, 'summary: the entitlement of the LPARs analysed');
my @summary_lines = UUT::_plan_summary_lines($doc, $footprint, $records);
is(scalar(grep { $_ eq '' } @summary_lines[1 .. $#summary_lines - 1]), 0, 'the summary is one block without an empty line');
is($summary_lines[-1], '', 'and ends with one');

is(UUT::_plan_capacity_text({ %$footprint, uncommitted => { CurrentCycle => 1.25, Full => 3.00 }, noPool => 2 }),
   'within the assessed capacity: 1.25 of 12 remains this cycle, 3.00 at the full recommendation; incomplete: 2 LPARs without a pool record not counted', 'within, and what makes it incomplete');
is(UUT::_plan_capacity_text({ %$footprint, uncommitted => { CurrentCycle => -5.45, Full => -4.84 } }),
   'SHORTFALL: the guaranteed entitlements exceed the shared capacity of 12 by 5.45 this cycle and by 4.84 at the full recommendation', 'a shortfall this cycle and in full');
is(UUT::_plan_capacity_text({ assessment => 'not assessed: no LPAR of the default pool reports the shared capacity of the frame' }),
   'not assessed (no LPAR of the default pool reports the shared capacity of the frame)', 'not assessed, with the reason');

# --- The table ----------------------------------------------------------------------------
my @table = UUT::_plan_lpar_table_lines($records);
my @rows = grep { /^  (?:mixed|down|blind|same|held|vios|stby)\s/ } @table;
is(scalar(@rows), $n->{lpars}, 'one row for each LPAR counted');
like($table[-2], qr/^\s+.*gone/, 'the historic LPAR is named after the table') or diag(join("\n", @table));
unlike(join("\n", @rows), qr/^  gone\s/m, 'and has no row');
like((grep { /^  mixed\s/ } @table)[0], qr/^  mixed\s+7\s+2\.00 \/ 2\s+1\.50 \/ 4\s+1\.20 \/ 4\s+reduce entitlement, add VPs; more in later cycles$/, 'a row: pool, the three pairs and the status');
is(scalar(grep { $_ eq '' } @table[1 .. $#table - 1]), 0, 'the table is one block without an empty line');

# --- The attention table of the footprint ---------------------------------------------------
is_deeply([ UUT::_cycle_frame_attention($footprint, 'final') ], [ 'frame shortfall', '1 pool maximum to raise' ], 'attention: a shortfall and a pool to raise');
is_deeply([ UUT::_cycle_frame_attention({ %$footprint, uncommitted => { CurrentCycle => 2, Full => 2 }, pools => [] }, 'final') ], ['none'], 'attention: none');
is_deeply([ UUT::_cycle_frame_attention({ pools => [] }, 'standbys unresolved') ], [ 'shared capacity not assessed', 'standbys unresolved' ], 'attention: what is incomplete');
is_deeply([ UUT::_cycle_frame_attention(undef, 'not analysed') ], ['not analysed'], 'attention: a frame that was not analysed');
my @attention = UUT::_cycle_attention_lines([ { frame => 'F1', state => 'final', footprint => $footprint }, { frame => 'F2', state => 'not analysed' } ]);
like($attention[2], qr/^  F1\s+12\s+14\.00\s+12\.50\s+10\.70\s+-0\.50  frame shortfall; 1 pool maximum to raise$/, 'the attention table: a frame, its figures and its balance this cycle');
like($attention[3], qr/^  F2\s+-\s+-\s+-\s+-\s+-  not analysed$/, 'and a frame without a footprint');

done_testing();
