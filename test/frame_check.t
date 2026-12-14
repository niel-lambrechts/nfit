#!/usr/bin/env perl
# ==============================================================================
# NAME     : test/frame_check.t
# PURPOSE  : The default pool and the frame check (v10 B8), by sub-extraction:
#            shared capacity with its provenance, guarantees of the user pools
#            and the default pool counted once, the remainder and a shortfall
#            (pool 0 above the residual balance is a guarantee shortfall, never
#            a maximum of pool 0), pool maxima listed and never added, measured
#            use of the shared processors apart from the allocations (one size
#            and a changed size), and the known single-takeover entitlement
#            check with known and unknown requirements and its prerequisites.
#            Frame accounting (QA review of 4 December 2026): each resident LPAR
#            once; a shared-processor LPAR without a pool ID in the balance and
#            under "Pool membership unknown"; unknown processor mode counted as
#            shared and stated beside the balance; dedicated processors apart;
#            historic LPARs not counted; the processor mode from the state.
# USAGE    : perl frame_check.t      (from test/; or via dev/run-tests)
# ==============================================================================
use strict;
use warnings;
use Test::More;

my $SRC = $ENV{NFIT_PROFILE} // '../nfit-profile';
open my $fh, '<', $SRC or die "cannot open $SRC: $!";
my $src = do { local $/; <$fh> };
close $fh;
my $code = '';
for my $name (qw(_frame_use_summary _frame_check _frame_allocation _processor_mode _frame_check_lines _frame_check_csv_cells _lpar_present _days_before_end _safe_dig _ha_target_of_member _fixed_standby_primary
                 _structural_shown_value _pool_units_text _rationale_wrap _pool_reduction_parts _cycle_action_lines _mgsys_name _rationale_present _rationale_contents_wrap _rationale_working _rationale_title_table _rationale_group_table _rationale_phrase_table _rationale_purpose_table _rationale_detail_purpose _rationale_table _rationale_table_rows))
{
    $src =~ /^(sub \Q$name\E\s*\{.*?^\})/ms or die "could not extract $name from $SRC\n";
    $code .= "$1\n\n";
}
my ($grace) = $src =~ /^my \$PRESENCE_GRACE_DAYS\s*=\s*(\d+);/m or die "PRESENCE_GRACE_DAYS not found\n";
eval qq{
package UUT;
our \$vms_config;
use Scalar::Util qw(looks_like_number);
use List::Util qw(max min sum);
use JSON;
use Time::Piece;
our \$RATIONALE_LINE_WIDTH = 118;
our \$FLOAT_EPSILON = 1e-9;
our \$STRUCTURAL_ENT_TOLERANCE = 0.005;
our \$PRESENCE_GRACE_DAYS = $grace;
our %FRAME_USE_RULE = (wholeTolerance => 0.02);
} . $code . "\n1;\n" or die "harness eval failed: $@\n";

sub flat { my $t = join(' ', @_); $t =~ s/\s+/ /g; return $t; }
my $END = '2026-09-30';
my $lpar = sub
{
    my (%o) = @_;
    return { lastSampled => ($o{last} // $END), installedEntitlement => $o{ent}, planningProfile => 'G3', profiles => { G3 => { entitlement => ($o{full} // $o{ent}), recommendedVPs => ($o{vps} // 2) } },
             poolMember => { pool_id => $o{pool}, pool_cpu => $o{max}, current_ent => $o{ent}, proposed_ent => ($o{full} // $o{ent}), cycle_ent => ($o{cycle} // $o{ent}) },
             ($o{role} ? (role => $o{role}) : ()), ($o{pending} ? (pendingRole => { primary => 'x' }) : ()),
             published => { entitlement => sprintf('%.2f', $o{cycle} // $o{ent}), VPs => ($o{vps} // 2) } };
};
my %members = (
    u1 => $lpar->(pool => 5, max => 4, ent => 2.0, full => 1.5, cycle => 1.8),
    u2 => $lpar->(pool => 5, max => 4, ent => 1.0),
    d1 => $lpar->(pool => 0, ent => 10.0, full => 9.0, cycle => 9.5),
    d2 => $lpar->(pool => 0, ent => 8.0),
    gone => $lpar->(pool => 0, ent => 5.0, last => '2026-07-01'),            # left the frame: not counted
    nopool => { lastSampled => $END, installedEntitlement => 1.0 },          # no pool and no processor mode recorded
);
my $agreed = { status => 'agreed', processors => 20, reporters => 2, values => { 20 => 2 }, source => 'phys_cpus_pool' };
my $c = UUT::_frame_check(\%members, $agreed, undef, $END);
is_deeply([ map { $c->{guarantees}{userPools}{$_} } qw(Count Installed Full CurrentCycle) ], [ 2, 3, 2.5, 2.8 ], 'user-pool guarantees, each LPAR once');
is_deeply([ map { $c->{guarantees}{defaultPool}{$_} } qw(Count Installed Full CurrentCycle) ], [ 2, 18, 17, 17.5 ], 'default-pool guarantees; the LPAR that left is not counted');
is_deeply($c->{remaining}, { Installed => -2, Full => -0.5, CurrentCycle => -1.3 }, 'the balance after every resident LPAR, the one of unknown processor mode counted as shared; negative balances kept');
is_deeply([ map { $c->{guarantees}{modeUnknown}{$_} } qw(Count Installed Full CurrentCycle) ], [ 1, 1, 1, 1 ], 'an LPAR with neither a pool nor a processor mode recorded: counted, apart');
is_deeply($c->{names}{modeUnknown}, ['nopool'], 'and named');
is_deeply($c->{poolMaxima}, [ { pool => 5, maximum => 4, guarantees => { Installed => 3, Full => 2.5, CurrentCycle => 2.8 } } ], 'the user-pool maxima listed with their guarantees');
my $text = flat(UUT::_frame_check_lines($c, 'analysis'));
like($text, qr/Shared processor capacity: 20 processing units, as the 2 LPARs of the default pool report it \(phys_cpus_pool\)\./,
     'the shared processor capacity with its provenance');
like($text, qr/Shortfall: the guarantees exceed the shared processor capacity as installed by 2\.00; this cycle by 1\.30; at target by 0\.50\./, 'pool 0 above the residual balance: a guarantee shortfall');
my @lines = UUT::_frame_check_lines($c, 'analysis');
ok(!(grep { /pool 0[^\n]*(?:maximum|exceed)/i } @lines), 'and never a maximum of pool 0 exceeded');
my ($capacity_row, $total_row, $balance_row) = grep { /^  (?:Shared processor capacity|Allocated to shared-processor LPARs|Balance)\b/ } @lines;
like($capacity_row, qr/^  Shared processor capacity\s+20\.00\s+20\.00\s+20\.00$/, 'the capacity first, in each column');
like($total_row, qr/^  Allocated to shared-processor LPARs\s+5\s+22\.00\s+21\.30\s+20\.50$/, 'then the guarantees of every resident shared-processor LPAR, each once');
like($balance_row, qr/^  Balance \(counting 1 LPAR of unknown processor mode as shared\)\s+-2\.00\s+-1\.30\s+-0\.50$/, 'then the balance, qualified beside the number');
ok((grep { $_ eq $capacity_row } @lines) && index(join("\n", @lines), 'Measured utilisation') > index(join("\n", @lines), $balance_row), 'the balance before the measured use');
like($text, qr/User-defined pools \(1\)\s+2\s+3\.00\s+2\.80\s+2\.50 Default pool \(pool 0\)\s+2\s+18\.00\s+17\.50\s+17\.00 Processor mode unknown\s+1\s+1\.00\s+1\.00\s+1\.00/,
     'the compact breakdown by pool, which adds up to the total');
like($text, qr/Processor mode unknown: 1 LPAR with neither shared nor dedicated processors established \(nopool\)\. Counted as shared in the balance; if it uses dedicated processors, the balance is higher by 1\.00 \/ 1\.00 \/ 1\.00\./,
     'and what the balance would be if it is dedicated');
like($text, qr/Detail elsewhere: each user-defined pool against its maximum \(Pools of the Plan\); the guarantees by role \(Entitlement Totals\)\./, 'each pool and the roles left to their own sections');
like(join("\n", UUT::_rationale_present(join("\n", @lines), 0)), qr/\(Shared Processor Pool Plan\);\s+the\s+guarantees\s+by\s+role\s+\(LPAR\s+Entitled\s+Capacity\s+Summary\)\./,
     'and both titles take their published names, wherever the line breaks');
unlike($text, qr/not added up: pool 5 4/, 'no pool maxima repeated here');
like($text, qr/Measured utilisation of the shared processors: not assessed: not gathered\./, 'measured use: not assessed when not gathered');

# Capacity in conflict or absent: no remainder, said so.
my $conflict = UUT::_frame_check(\%members, { status => 'conflict', values => { 20 => 1, 24 => 1 } }, undef, $END);
is($conflict->{remaining}, undef, 'conflicting capacity: no remainder');
like(flat(UUT::_frame_check_lines($conflict, 'analysis')), qr/not assessed: the LPARs of the default pool report different values \(20 by 1, 24 by 1\); no balance is given\./, 'and the disagreement is stated');
like(flat(UUT::_frame_check_lines(UUT::_frame_check(\%members, undef, undef, $END), 'analysis')), qr/Shared processor capacity: not assessed: no LPAR of the default pool reports it; no balance is given\./, 'absent capacity');

# --- Measured use ---------------------------------------------------------------------
my $raw = { sizes => { 64 => [ pack('f<*', 1 .. 100), 3 ] }, windowMinutes => 200 };
my $m = UUT::_frame_use_summary($raw);
is_deeply([ @{$m}{qw(status highest p99 withoutSpare observedMinutes coverage)} ], [ 'observed', 100, 99, 3, 100, 0.5 ], 'one total: highest, P99, minutes without spare capacity, coverage');
my $two = UUT::_frame_use_summary({ sizes => { 64 => [ pack('f<*', 1 .. 10), 0 ], 72 => [ pack('f<*', 50 .. 59), 1 ] }, windowMinutes => 20 });
ok($two->{sizeChanged} && !defined $two->{highest}, 'a changed shared total: no combined highest');
is_deeply([ map { [ $_->{size}, $_->{highest} ] } @{ $two->{sizes} } ], [ [ 64, 10 ], [ 72, 59 ] ], 'the minutes given for each total');
like(flat(UUT::_frame_check_lines(UUT::_frame_check({}, $agreed, $two, $END), 'analysis')), qr/the shared total changed in the period, so each total stands alone/,
     'and said so');
like(flat(UUT::_frame_check_lines(UUT::_frame_check({}, $agreed, $m, $END), 'analysis')),
     qr/Measured utilisation of the shared processors \(one reading a minute\): highest minute 100\.00 cores, P99 99\.00 cores, of 64; 50\.0% of the analysis period observed; 3 minutes without spare capacity\./, 'the measured-use line');
is(UUT::_frame_use_summary(undef)->{status}, 'notObserved', 'no frame-level observation: not observed');
# The readings of the shared total vary in the third decimal: one total of 120, not several.
my $jitter = UUT::_frame_use_summary({ sizes => { '119.995' => [ pack('f<*', 10, 20), 1 ], '120.004' => [ pack('f<*', 30), 0 ], '119.9965' => [ pack('f<*', 40), 0 ] }, windowMinutes => 4 });
is_deeply([ $jitter->{sizeChanged} ? 1 : 0, scalar @{ $jitter->{sizes} }, $jitter->{sizes}[0]{size}, @{$jitter}{qw(highest withoutSpare observedMinutes coverage)} ], [ 0, 1, 120, 40, 1, 4, 1 ],
    'interval variation of the shared total is one total of 120');
# A reading far from a whole number is not rounded: its minutes are counted apart. A real change of the total still separates.
my $odd = UUT::_frame_use_summary({ sizes => { '119.995' => [ pack('f<*', 10, 20), 0 ], '119.5' => [ pack('f<*', 99, 99, 99), 0 ], '128.001' => [ pack('f<*', 70), 0 ] }, windowMinutes => 6 });
is_deeply([ $odd->{inconsistentMinutes}, $odd->{sizeChanged} ? 1 : 0, [ map { [ $_->{size}, $_->{minutes}, $_->{highest} ] } @{ $odd->{sizes} } ] ], [ 3, 1, [ [ 120, 2, 20 ], [ 128, 1, 70 ] ] ],
    'a reading of 119.5 is flagged, not rounded; a change from 120 to 128 is still a change');
is(UUT::_frame_use_summary({ sizes => { '119.5' => [ pack('f<*', 1), 0 ] }, windowMinutes => 1 })->{status}, 'notObserved', 'only inconsistent readings: not observed, with the reason');
like(flat(UUT::_frame_check_lines(UUT::_frame_check({}, $agreed, UUT::_frame_use_summary({ sizes => { '120' => [ pack('f<*', 5), 0 ], '119.5' => [ pack('f<*', 9), 0 ] }, windowMinutes => 2 }), $END), 'analysis')),
     qr/1 minute left out: the shared total read was not near a whole number of processors\./, 'and the rationale says how many minutes were left out');

# --- Known single-takeover entitlement check ---------------------------------------------
my %ha = (
    %members,
    # Resolved: the primary's target is known (5.00); planned 1.00 this cycle, 0.80 full; 2 VPs.
    s1 => $lpar->(pool => 0, ent => 1.0, full => 0.8, cycle => 1.0, vps => 2,
                  role => { type => 'haStandby', primary => 'p1', VPs => 2, targetVPs => 2, primaryTarget => { entitlement => 5.0, source => 'cycle' } }),
    # Only the primary's installed figure: unknown.
    s2 => $lpar->(pool => 0, ent => 1.0, role => { type => 'haStandby', primary => 'p2', primaryTarget => { entitlement => 4.0, source => 'installed' } }),
    # Pending: unknown.
    s3 => $lpar->(pool => 0, ent => 1.0, pending => 1, role => { type => 'haStandby', primary => 'p3', unresolved => 'pending' }),
    # Fixed standby, its primary analysed here: known from the primary's own target. In pool 5, whose maximum it would exceed.
    s4 => $lpar->(pool => 5, max => 4, ent => 0.1, vps => 3, role => { type => 'haStandbyFixed', primary => 'p4', VPs => 3, targetVPs => 3 }),
    p4 => $lpar->(pool => 0, ent => 3.0),
    # Fixed standby whose primary is elsewhere: unknown.
    s5 => $lpar->(pool => 0, ent => 0.1, role => { type => 'haStandbyFixed', primary => 'elsewhere' }),
    # Planned above the requirement: increment 0.
    s6 => $lpar->(pool => 0, ent => 3.0, role => { type => 'haStandby', primary => 'p6', primaryTarget => { entitlement => 2.0, source => 'run' } }),
    # A held active node and an LPAR with no role: not eligible; nothing is invented for them.
    h1 => $lpar->(pool => 0, ent => 1.0, role => { type => 'haHold' }),
);
my $big = { %$agreed, processors => 40 };
my $hc = UUT::_frame_check(\%ha, $big, undef, $END);
my $t = $hc->{takeover};
is_deeply([ @{$t}{qw(eligible known)} ], [ 6, 3 ], 'six standbys sized as one, three with a known requirement');
like((grep { $_->{standby} eq 's5' } @{ $t->{unknown} })[0]{reason}, qr/the finalisation of a planning cycle looks for its plan/, 'a fixed standby with its primary elsewhere: unknown in the analysis, with where it becomes known');
# The cycle's lookup (a reporting dependency): a compatible plan of the primary gives the requirement; an incompatible one the reason.
my $with = UUT::_frame_check(\%ha, $big, undef, $END, { s5 => { requirement => 2.5, source => 'the target of elsewhere in its plan of this planning cycle (frame FB)' } });
my ($s5) = grep { $_->{standby} eq 's5' } @{ $with->{takeover}{cases} };
is_deeply([ $with->{takeover}{known}, $s5->{requirement}, $s5->{increment}{Full}, $s5->{planned}{Full} ], [ 4, 2.5, 2.4, 0.1 ], 'known through the cycle: the increment above the fixed 0.10, which is itself unchanged');
my $without = UUT::_frame_check(\%ha, $big, undef, $END, { s5 => { reason => 'the plan of elsewhere on frame FB is not used: its saved plan was made with other options' } });
like((grep { $_->{standby} eq 's5' } @{ $without->{takeover}{unknown} })[0]{reason}, qr/made with other options/, 'an incompatible plan: unknown, with the reason');
# An already-negative balance: no favourable reading of the takeover.
my $tight = UUT::_frame_check(\%ha, { %$agreed, processors => 20 }, undef, $END);
ok($tight->{remaining}{Full} < 0, 'a frame whose guarantees already exceed its shared capacity');
my $tight_text = flat(UUT::_frame_check_lines($tight, 'cycle'));
like($tight_text, qr/the guarantees already exceed the shared processor capacity by \d+\.\d\d, and the increment adds to that shortfall: \d+\.\d\d/, 'the increment is said to add to the shortfall');
like($tight_text, qr/As planned, these allocations cannot all be configured: the shortfall has to be resolved first .* No figure has been reduced to fit\./, 'the plan is said not to be implementable as it stands; nothing is capped');
unlike($tight_text, qr/balance after it/, 'and no balance is offered after the takeover');
is_deeply([ sort map { $_->{standby} } @{ $t->{unknown} } ], [qw(s2 s3 s5)], 'the unknown ones named');
my %case = map { ($_->{standby} => $_) } @{ $t->{cases} };
is_deeply($case{s1}{increment}, { CurrentCycle => 4, Full => 4.2 }, 'the increment above the planned entitlement, by basis');
is_deeply($case{s6}{increment}, { CurrentCycle => 0, Full => 0 }, 'never negative');
is($case{s4}{requirement}, 3, "a fixed standby's requirement from its primary's own target on this frame");
is_deeply($t->{largest}, { CurrentCycle => 's1', Full => 's1' }, 'the largest known increment, this cycle and full');
is_deeply($t->{after}, { CurrentCycle => $hc->{remaining}{CurrentCycle} - 4, Full => $hc->{remaining}{Full} - 4.2 }, 'the remainder after it, the other allocations kept');
like(join(' ', @{ $case{s1}{prerequisites}{CurrentCycle} }), qr/^VPs: 2 planned, at least 5 needed to carry 5\.00$/, 'a VP prerequisite beside it');
like(join(' ', @{ $case{s4}{prerequisites}{Full} }), qr/pool 5: maximum 4, guarantees 2\.60; the increment of 2\.90 needs a maximum of at least 5\.50/, 'a pool prerequisite');
my $ht = flat(UUT::_frame_check_lines($hc, 'cycle'));
like($ht, qr/Known single-takeover entitlement check \(one takeover at a time; the other allocations stay as they are; nFit does not assume\s+ROHA or capacity on demand\): 6 standbys, requirement known for 3; coverage is incomplete\./,
     'the check is named as a known single-takeover entitlement check, with its coverage');
like($ht, qr/This cycle: the largest known increment is s1 taking over from p1: requirement 5\.00 \(the primary's target\), planned 1\.00, increment 4\.00; balance after it \d+\.\d\d \(counting 1 LPAR of unknown processor mode as shared\)\./,
     'the largest case, with the qualifier of the balance kept beside it after the takeover');
like($ht, qr/Requirement not known: s2 \(only the primary's installed entitlement is known, not its requirement\); s3 \(its primary's plan is not resolved\); s5 \(its primary is not analysed on this frame/,
     'the unknown cases with their reasons');
like($ht, qr/Made on the finalised plans of the planning cycle\./, 'at finalisation, said so');
unlike($ht, qr/failover capacity|can absorb|fits/i, 'no unqualified failover-capacity verdict');
is(scalar(my @cells = UUT::_frame_check_csv_cells($hc)), 16, 'sixteen CSV cells');
is_deeply([ @cells[12 .. 15] ], [ '0.00', 1, '1.00', '0.00' ], 'the classes that complete the shared total: pool membership unknown, processor mode unknown, dedicated');
is_deeply([ @cells[2 .. 4] ], [ 6, 3, '4.00' ], 'standbys, known, largest increment this cycle');
is(UUT::_frame_check({}, $agreed, undef, $END)->{takeover}{eligible}, 0, 'no standby: nothing to check');

# --- Frame accounting (QA review of 4 December 2026) -------------------------------------------------------
# A pool-0 member, a user-pool member and a confirmed shared-processor member whose pool ID is missing.
my $qa = sub
{
    my (%o) = @_;
    my $l = $lpar->(%o);
    $l->{poolMember}{processor_mode} = $o{mode};
    $l->{poolMember}{processor_mode_basis} = $o{basis} // 'test';
    delete $l->{poolMember}{pool_id} if ($o{nopool});
    $l->{membership} = { class => 'moved' } if ($o{moved});
    return $l;
};
my %qa = (
    z0 => $qa->(pool => 0, mode => 'shared', ent => 2.0, cycle => 1.5, full => 1.0),
    u5 => $qa->(pool => 5, max => 4, mode => 'shared', ent => 3.0, cycle => 2.0, full => 2.0),
    nx => $qa->(nopool => 1, mode => 'shared', basis => 'uncapped', ent => 2.7, cycle => 1.2, full => 1.0),
);
my $cap10 = { status => 'agreed', processors => 10, reporters => 1, values => { 10 => 1 } };
my $q = UUT::_frame_check(\%qa, $cap10, undef, $END);
my $parts = sub { my ($b) = @_; return 0 + sprintf('%.2f', List::Util::sum(map { $q->{guarantees}{$_}{$b} } qw(userPools defaultPool poolUnknown modeUnknown))); };
is_deeply([ map { $q->{guarantees}{all}{$_} } qw(Count Installed CurrentCycle Full) ], [ 3, 7.7, 4.7, 4 ], 'each resident shared-processor LPAR counted once, the one with no pool ID included');
is_deeply([ map { $parts->($_) } qw(Installed CurrentCycle Full) ], [ map { $q->{guarantees}{all}{$_} } qw(Installed CurrentCycle Full) ], 'the breakdown adds up to the total');
is_deeply([ map { $q->{guarantees}{$_}{Count} } qw(userPools defaultPool poolUnknown modeUnknown dedicated) ], [ 1, 1, 1, 0, 0 ], 'pool ID 0 is the default pool, never a missing ID');
is_deeply($q->{remaining}, { Installed => 2.3, CurrentCycle => 5.3, Full => 6 }, 'the balance uses its EC: a missing pool ID adds no headroom');
my $qt = flat(UUT::_frame_check_lines($q, 'analysis'));
like($qt, qr/Pool membership unknown\s+1\s+2\.70\s+1\.20\s+1\.00/, 'its EC under Pool membership unknown');
like($qt, qr/Pool membership unknown: 1 shared-processor LPAR with no Shared Processor Pool ID reported \(nx\)\. Its EC is in the balance; the pool, and so its maximum, cannot be checked\./,
     'named, with what cannot be checked');
like($qt, qr/ Balance\s+2\.30\s+5\.30\s+6\.00 /, 'no qualifier where the processor mode of every LPAR is established');
# The change from the current to the cycle allocation: reductions and increases apart, from each LPAR's own pair, then the net.
{
    my %qc = (%qa, up => $qa->(pool => 0, mode => 'shared', ent => 1.0, cycle => 1.4, full => 1.4, vps => 3), same => $qa->(pool => 0, mode => 'shared', ent => 0.5));
    $qc{z0} = { %{ $qc{z0} }, installedVPs => 4 };                    # published 2: two VPs removed
    $qc{up} = { %{ $qc{up} }, installedVPs => 2 };                    # published 3: one VP added
    $qc{same} = { %{ $qc{same} }, installedVPs => 2 };
    my $cc = UUT::_frame_check(\%qc, $cap10, undef, $END);
    is_deeply($cc->{change}{ec}, { reduced => { Count => 3, EC => -3 }, raised => { Count => 1, EC => 0.4 }, net => -2.6 }, 'EC change: gross reductions, gross increases, net');
    is_deeply($cc->{change}{vp}, { reduced => { Count => 1, VP => -2 }, raised => { Count => 1, VP => 1 }, net => -1 }, 'VP change likewise; an LPAR without both VP counts is not counted');
    is(0 + sprintf('%.2f', $cc->{guarantees}{all}{CurrentCycle} - $cc->{guarantees}{all}{Installed}), $cc->{change}{ec}{net}, 'the net is the difference of the totals');
    my $ct = flat(UUT::_frame_check_lines($cc, 'analysis'));
    like($ct, qr/Allocation change, current to cycle LPARs EC LPARs VP Reduced 3 -3\.00 1 -2 Raised 1 \+0\.40 1 \+1 Net -2\.60 -1 /, 'the change block: reduced, raised, net');
    like($ct, qr/An allocation change is a change of guarantee: .* it frees no processor\./, 'and no saving is implied');
    ok(index($ct, 'Allocation change, current to cycle') < index($ct, 'Measured utilisation'), 'allocation before measured utilisation');
    unlike(flat(UUT::_frame_check_lines(UUT::_frame_check({ same => $qc{same} }, $cap10, undef, $END), 'analysis')), qr/Allocation change/, 'no change: no block');
}
# Processor mode unknown, and dedicated processors, apart.
my %qm = (%qa, mu => $qa->(nopool => 1, mode => undef, ent => 1.0), dd => $qa->(nopool => 1, mode => 'dedicated', ent => 4.0));
my $qmc = UUT::_frame_check(\%qm, $cap10, undef, $END);
is_deeply($qmc->{remaining}, { Installed => 1.3, CurrentCycle => 4.3, Full => 5 }, 'unknown processor mode: counted as shared, never raising the balance; dedicated processors outside it');
is_deeply([ $qmc->{guarantees}{dedicated}{Count}, $qmc->{guarantees}{dedicated}{CurrentCycle}, $qmc->{notCounted}{dedicated} ], [ 1, 4, 1 ], 'dedicated processors kept apart');
my $qmt = flat(UUT::_frame_check_lines($qmc, 'analysis'));
like($qmt, qr/Balance \(counting 1 LPAR of unknown processor mode as shared\)\s+1\.30\s+4\.30\s+5\.00/, 'the count of unknown mode beside the balance');
like($qmt, qr/Processor mode unknown\s+1\s+1\.00\s+1\.00\s+1\.00/, 'and its EC in the breakdown');
like($qmt, qr/Dedicated processors: 1 LPAR \(dd\), EC 4\.00 \/ 4\.00 \/ 4\.00: outside the shared processor capacity and not in the balance\./, 'dedicated processors stated, not in the balance');
# Historic membership: an LPAR no longer on the frame, or moved, is counted nowhere, whatever its pool record.
my %qh = (%qa, hx => $qa->(nopool => 1, mode => 'shared', ent => 3.0, last => '2026-07-01'), mv => $qa->(pool => 0, mode => 'shared', ent => 2.0, moved => 1));
my $qhc = UUT::_frame_check(\%qh, $cap10, undef, $END);
is_deeply([ $qhc->{guarantees}{all}{Count}, $qhc->{remaining} ], [ 3, $q->{remaining} ], 'historic LPARs: not resident, not counted, the balance unchanged');
# Processor mode from the configuration state.
is_deeply([ map { [ UUT::_processor_mode($_) ] } ({ shared_enabled => 1 }, { shared_enabled => 0, pool_id => 0 }, { pool_id => 0 }, { is_capped => 0, entitlement => 1.0 },
                                                   { is_capped => 1, entitlement => 0.5 }, { is_capped => 1, entitlement => 2 }, {}) ],
          [ [ 'shared', 'reported' ], [ 'dedicated', 'reported' ], [ 'shared', 'Shared Processor Pool reported' ], [ 'shared', 'uncapped' ],
            [ 'shared', 'entitlement not a whole number of processors' ], [ undef, 'not reported' ], [ undef, 'not reported' ] ],
          'processor mode: reported, or confirmed by a pool, uncapped mode or a fractional entitlement; otherwise unknown');

# --- Standbys whose fixed figure is not applied (D-062b), and the VP width of the standbys ------------------
{
    my %w = (
        # The primary of n1 and k1: 6 VPs this cycle, 5 at target.
        pw => { %{ $lpar->(pool => 0, ent => 1.8, vps => 5) }, published => { entitlement => '1.80', VPs => 6 }, installedVPs => 6 },
        # Fixed figure not applied (a limited VP reduction): no role record; 6 VPs this cycle, 1 at target.
        n1 => { %{ $lpar->(pool => 0, ent => 0.4, full => 0.09, cycle => 0.3, vps => 1) }, published => { entitlement => '0.30', VPs => 6 },
                standbyPolicy => { type => 'fixed', applied => 0, primary => 'pw', notApplied => { kind => 'safety' }, standbyVPs => { policy => 'own' } } },
        # A workload-bearing node the figure was withheld from: not a takeover case.
        n2 => { %{ $lpar->(pool => 0, ent => 0.8) },
                standbyPolicy => { type => 'fixed', applied => 0, primary => 'pw', notApplied => { kind => 'workload' } } },
        # A fixed standby matched to its primary: 6 and 5.
        k1 => { %{ $lpar->(pool => 0, ent => 0.3, full => 0.25, cycle => 0.3, vps => 6) },
                role => { type => 'haStandbyFixed', primary => 'pw', VPs => 6, targetVPs => 5, standbyVPs => { policy => 'match_primary', basis => 'plan' } } },
        # A share standby narrower than its primary this cycle only (2 against 3; 4 against 4 at target).
        k2 => { %{ $lpar->(pool => 0, ent => 1.0, vps => 2) },
                role => { type => 'haStandby', primary => 'px', VPs => 2, targetVPs => 4, primaryTarget => { entitlement => 2.0, VPs => 4, source => 'cycle' },
                          standbyVPs => { policy => 'own', primaryCycleVPs => 3 } } },
    );
    my $fc = UUT::_frame_check(\%w, { %$agreed, processors => 40 }, undef, $END);
    my $t = $fc->{takeover};
    is_deeply([ @{$t}{qw(eligible known)} ], [ 3, 3 ], 'a standby whose fixed figure is not applied is a takeover case; a workload-bearing node is not');
    my %case = map { ($_->{standby} => $_) } @{ $t->{cases} };
    is_deeply([ $case{n1}{requirement}, $case{n1}{type}, $case{n1}{policyApplied}, $case{n1}{increment}{CurrentCycle}, $case{n1}{increment}{Full} ],
              [ 1.8, 'haStandbyFixed', 0, 1.5, 1.71 ], 'its requirement is its primary\'s target on this frame; the increments above its own planned figures');
    is($case{k1}{policyApplied}, undef, 'an applied one is not marked');
    is_deeply($t->{width}, { compared => 3, narrow => [ { standby => 'k2', primary => 'px', policy => 'own', CurrentCycle => [ 2, 3 ] },
                                                        { standby => 'n1', primary => 'pw', policy => 'own', Full => [ 1, 5 ] } ] },
              'VP width: each standby against its primary at the same stage; the narrower ones listed with the stage and the setting');
    my $text = flat(UUT::_frame_check_lines($fc, 'cycle'));
    like($text, qr/Standby VP width: 2 of the 3 standbys whose primary's VPs are known keep fewer VPs than the primary\. Until VPs are added at takeover, the workload cannot run at the width it has on the primary: k2 for px: this cycle 2 against 3 \(standby_vps = own\); n1 for pw: at target 1 against 5 \(standby_vps = own\)\./,
         'the rationale names them');
    # The lookup of a planning cycle carries the primary's VPs for a primary on another frame.
    delete $w{pw};
    my $cross = UUT::_frame_check(\%w, { %$agreed, processors => 40 }, undef, $END,
        { n1 => { requirement => 1.8, VPs => 5, cycleVPs => 6, source => 'the target of pw in its plan of this planning cycle (frame FB)' },
          k1 => { requirement => 1.8, VPs => 5, cycleVPs => 6, source => 'the target of pw in its plan of this planning cycle (frame FB)' } });
    is_deeply([ map { $_->{standby} } @{ $cross->{takeover}{width}{narrow} } ], [qw(k2 n1)], 'the same from the plan of the primary\'s frame in the cycle');
    is_deeply([ (grep { $_->{standby} eq 'n1' } @{ UUT::_frame_check(\%w, { %$agreed, processors => 40 }, undef, $END)->{takeover}{unknown} })[0]{type} ], ['haStandbyFixed'],
              'without the lookup its requirement is unknown, with the reason an applied one has');
    delete $w{n1};
    delete $w{k2};
    like(flat(UUT::_frame_check_lines(UUT::_frame_check(\%w, { %$agreed, processors => 40 }, undef, $END,
        { k1 => { requirement => 1.8, VPs => 5, cycleVPs => 6, source => 'x' } }), 'cycle')),
        qr/Standby VP width: the standby whose primary's VPs are known keeps at least its primary's VPs, this cycle and at target\./, 'none narrower: said so');
    unlike(flat(UUT::_frame_check_lines($hc, 'analysis')), qr/keep fewer VPs/, 'the frame above has no narrower standby');
}

done_testing();
