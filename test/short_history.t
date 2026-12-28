#!/usr/bin/env perl
# ==============================================================================
# TEST FILE: test/short_history.t
# PURPOSE:   A short history on this frame (v10 B15; review of 2 December),
#            extracted from nfit-profile: _short_history, _short_history_text,
#            _capacity_plan_history_text and the Seasonal Capacity Plan's row,
#            rationale lines and CSV column.
#              - an LPAR first sampled more than the presence grace after the
#                period began has a short history: its first sampled day and
#                the calendar days from it to the analysis end, both counted;
#              - a gap in sampling does not shorten the span (calendar days);
#              - the sentence claims no move;
#              - the seasonal plan row states the usable occurrences of the
#                event beside the span where the model records them, and the
#                span alone where it does not;
#              - an LPAR sampled from the start has no note.
# USAGE:     perl test/short_history.t   (or through dev/run-tests)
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
         . "our \$FLOAT_EPSILON = 1e-9; our \$MIN_ENT_PER_VP = 0.05; our \$STRUCTURAL_ENT_TOLERANCE = 0.005; our \$PRESENCE_GRACE_DAYS = 2;\n";
foreach my $name (qw(_safe_dig _rationale_wrap _plain_day _days_before_end _short_history _short_history_text _capacity_plan_history_text
                     _capacity_plan_pair _capacity_plan_pools _capacity_plan_step_limit _capacity_plan_member_figures _processor_mode _seasonal_frame_count_lines _capacity_plan_build
                     _capacity_plan_frame_lines _last_sampled_text _event_historic_lines _event_withheld_lines _capacity_plan_lines _write_capacity_plan_csv quote_csv))
{
    $src =~ /^(sub \Q$name\E\s*\{.*?^\})/ms or die "could not extract $name\n";
    $code .= "$1\n";
}
eval "$code 1;" or die "harness eval failed: $@\n";

my $day = sub { Time::Piece->strptime($_[0], '%Y-%m-%d')->epoch + ($_[1] // 0) };
my $start = $day->('2026-11-01');

# -- the record and its sentence --------------------------------------------------------------
is(UUT::_short_history($day->('2026-11-01', 3600), $start, '2026-11-30'), undef, 'sampled from the start: no note');
is(UUT::_short_history($day->('2026-11-03'), $start, '2026-11-30'), undef, 'two days after the start, the grace: no note');
ok(UUT::_short_history($day->('2026-11-03', 3600), $start, '2026-11-30'), 'beyond the grace: a note');
is_deeply(UUT::_short_history($day->('2026-11-17', 600), $start, '2026-11-30'), { since => '2026-11-17', calendarDays => 14 },
          'first sampled on 17 November: 14 calendar days to 30 November, both counted');
is(UUT::_short_history(undef, $start, '2026-11-30'), undef, 'no first sample known: no note');
is(UUT::_short_history_text('2026-11-17', 14), 'First sampled on this frame on 17 Nov 2026; 14 calendar days to the analysis end.',
   'the sentence: first sampled day and calendar days');
is(UUT::_short_history_text('2026-11-30', 1), 'First sampled on this frame on 30 Nov 2026; 1 calendar day to the analysis end.', 'one day');
unlike(UUT::_short_history_text('2026-11-17', 14), qr/mov/i, 'no move is claimed');
is(UUT::_capacity_plan_history_text({ since => '2026-11-17', calendarDays => 14, usableOccurrences => 1 }),
   'First sampled on this frame on 17 Nov 2026; 14 calendar days to the analysis end. The forecast uses 1 usable occurrence of the event.',
   'with the usable occurrences where the model records them');
is(UUT::_capacity_plan_history_text({ since => '2026-11-17', calendarDays => 14, usableOccurrences => 0 }),
   'First sampled on this frame on 17 Nov 2026; 14 calendar days to the analysis end. The forecast uses 0 usable occurrences of the event.',
   'none usable is stated, not left out');

# -- a gap in sampling: the span is calendar days, not days with samples ------------------------
# The LPAR arrives on 17 November and is not sampled from 20 to 24 November: its record is the same.
is_deeply(UUT::_short_history($day->('2026-11-17', 600), $start, '2026-11-30'), { since => '2026-11-17', calendarDays => 14 },
          'a gap after the first sample does not shorten the span');

# -- the Seasonal Capacity Plan ------------------------------------------------------------------
sub member
{
    my ($ient, $ivp, $ent, $vp) = @_;
    return { installedEntitlement => $ient, installedVPs => $ivp, planningProfile => 'G3',
             profiles => { G3 => { entitlement => $ent, recommendedVPs => $vp, currentCycle => { entitlement => $ent, VPs => $vp, binding => [] } } } };
}
my %members = (NEW1 => member(1.00, 2, 1.40, 2), OLD1 => member(2.00, 4, 2.20, 4), NEW2 => member(0.50, 1, 0.50, 1));
my %ctx = (event => 'month-end-strategic', start => '2026-12-24', end => '2026-12-31', timeBasis => { Basis => 'UTC', Verified => 1 },
           vmOrder => [ qw(NEW1 OLD1 NEW2) ], configuration => { map { ($_ => { pool_id => 0, pool_cpu => 32 }) } qw(NEW1 OLD1 NEW2) },
           calendar => { Overlaps => [], Alternatives => [] }, references => {}, normal => {}, normalModel => 'hybrid-state-decay',
           clusters => [], combined => {}, windowPlan => { Members => {} }, roleBinding => {}, evidence => {},
           history => { NEW1 => { since => '2026-11-17', calendarDays => 14, usableOccurrences => 1 },
                        NEW2 => { since => '2026-11-25', calendarDays => 6 } });
my $plan = UUT::_capacity_plan_build(\%members, \%ctx);
my %row = map { ($_->{vm} => $_) } @{ $plan->{Rows} };
is_deeply($row{NEW1}{history}, { since => '2026-11-17', calendarDays => 14, usableOccurrences => 1 }, 'the row carries its short history');
ok(!exists $row{OLD1}{history}, 'an LPAR sampled from the start carries none');
is($row{NEW1}{action}, 'increase', 'the note changes no figure or action');

my $text = join("\n", UUT::_capacity_plan_lines($plan, \%ctx));
like($text, qr/^  Short history on this frame:$/m, 'a section of its own');
(my $flat = $text) =~ s/\s+/ /g;
like($flat, qr/ NEW1: First sampled on this frame on 17 Nov 2026; 14 calendar days to the analysis end\. The forecast uses 1 usable occurrence of the event\. /,
     'the LPAR with its span and usable occurrences');
like($text, qr/^    NEW2: First sampled on this frame on 25 Nov 2026; 6 calendar days to the analysis end\.$/m, 'the span alone where no count is recorded');
unlike($text, qr/OLD1: First sampled/, 'no line for an LPAR sampled from the start');

my $dir = tempdir(CLEANUP => 1);
my $csv = UUT::_write_capacity_plan_csv(File::Spec->catfile($dir, 'plan.csv'), $plan, { %ctx, timeBasis => { Basis => 'UTC' } });
open my $in, '<', $csv or die "cannot read $csv: $!\n";
my @lines = <$in>;
close $in;
chomp(@lines);
my @header = split(/,/, $lines[0]);
is($header[-1], 'History', 'the CSV has a History column, last (additive)');
my ($new1) = grep { /"NEW1"/ } @lines;
my ($old1) = grep { /"OLD1"/ } @lines;
like($new1, qr/,"First sampled on this frame on 17 Nov 2026; 14 calendar days to the analysis end\. The forecast uses 1 usable occurrence of the event\."$/,
     'the row states its short history');
like($old1, qr/,""$/, 'an LPAR sampled from the start: empty');

done_testing();
