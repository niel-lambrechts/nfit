#!/usr/bin/env perl
# ==============================================================================
# NAME     : test/capacity_plan_frame.t
# PURPOSE  : The frame lines of the Seasonal Capacity Plan (review of 2 December), by sub-extraction of nfit-profile:
#            the entitlements the plan keeps or raises against the frame's shared processors from the event-window
#            plan, stated first; "Frame first" where they exceed them, with the event's own guarantees and borrowing
#            beside them and the reminder that a pool maximum adds no processors; borrowing that does not fit is
#            unresolved; an unknown size is said not to be checked. The profile description takes its percentile from
#            the profile's own flags.
# USAGE    : perl capacity_plan_frame.t      (from test/; or via dev/run-tests)
# ==============================================================================
use strict;
use warnings;
use Test::More;

my $SRC = $ENV{NFIT_PROFILE} // '../nfit-profile';
open my $fh, '<', $SRC or die "cannot open $SRC: $!";
my $src = do { local $/; <$fh> };
close $fh;
my $code = "package UUT;\nuse Scalar::Util qw(looks_like_number);\nuse List::Util qw(sum sum0 min max);\n"
         . "our \$STRUCTURAL_ENT_TOLERANCE = 0.005;\nour \@profiles;\n";
for my $name (qw(_capacity_plan_frame_lines _rationale_wrap parse_profile_name_for_log))
{
    $src =~ /^(sub \Q$name\E\s*\{.*?^\})/ms or die "could not extract $name from $SRC\n";
    $code .= "$1\n\n";
}
eval "$code\n1;" or die "harness eval failed: $@\n";
no warnings 'once';

my $text = sub { my ($planned, $frame) = @_; return join(' ', map { s/^\s+//r } UUT::_capacity_plan_frame_lines({ Totals => { Shared => $planned } },
                                                                                                                  { windowPlan => { Frame => $frame } })); };
my $short = $text->(145.42, { Ceiling => 120, Known => 1, Guarantees => 130.39, Relied => 3.82 });
like($short, qr/^Frame first: the planned entitlements of the shared-processor LPARs analysed \(145\.42 processing units, installed allocations kept\) exceed the shared processors \(120\.00\) by 25\.42/,
     'planned entitlements above the shared processors: frame first, by how much');
like($short, qr/the event guarantees alone 130\.39, with the borrowing relied on 134\.21/, '... with the event figures beside them');
like($short, qr/Raising a pool maximum adds no processors/, '... and a pool maximum adds no processors');
like($text->(100, { Ceiling => 120, Known => 1, Guarantees => 118, Relied => 4 }), qr/fit the shared processors \(120\.00\), but the event's borrowing relied on does not if peaks coincide.*unresolved/,
     'entitlements fit, borrowing does not: unresolved');
like($text->(100, { Ceiling => 120, Known => 1, Guarantees => 100, Relied => 2 }), qr/^Frame: the planned entitlements \(100\.00 processing units\) fit the shared processors \(120\.00\)/,
     'everything fits');
like($text->(100, { Ceiling => undef, Known => 1 }), qr/whether the frame has enough processors for them is not checked \(its size is not known\)/,
     'no known size: not checked');

@UUT::profiles = ({ name => 'P-99W1', flags => '-p 99.75 -w 1' });
like(UUT::parse_profile_name_for_log('P-99W1'), qr/99\.75th Percentile/, 'the profile description takes the configured percentile');
like(UUT::parse_profile_name_for_log('G3-95W15'), qr/95th Percentile/, 'and the name where no flags are known');

done_testing();
