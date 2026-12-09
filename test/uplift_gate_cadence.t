#!/usr/bin/perl
# Regression cover for the tier's pool-borrowing rule at a coarse cadence (nfit-profile _peak_uplift_gate): with
# pool evidence at a 15-minute cadence, no contested observation does not withhold the rule (short competition is not
# seen); at one minute it does. The end-to-end case in interval_evidence_test.py lost its example when v10 step 3 set
# B entitlements from the batch hours' own credible peak, so the branch is covered here directly.
use strict;
use warnings;
use Test::More;

my $SRC = $ENV{NFIT_PROFILE} // '../nfit-profile';
open my $fh, '<', $SRC or die "cannot open $SRC: $!";
my $src = do { local $/; <$fh> };
close $fh;
my $code = "package UUT;\n";
for my $decl ('%EVIDENCE_INTERVAL', '$PEAK_UPLIFT_GATE_MIN_CLASSIFIED', '$PEAK_UPLIFT_GATE_MIN_DAY_CLASSIFIED')
{
    $src =~ /^(my \Q$decl\E\s*=[^;]*;)/m or die "could not extract $decl\n";
    (my $line = $1) =~ s/^my /our /;
    $code .= "$line\n";
}
$code .= "our (\$research_no_peak_uplift, \$peak_uplift_suspended, \$uplift_exemption_flag, %CUT_PROTECTION_EVIDENCE);\n";
for my $name (qw(_peak_uplift_gate _peak_uplift_gate_of _evidence_cadence_of))
{
    $src =~ /^(sub \Q$name\E\s*\{.*?^\})/ms or die "could not extract $name from $SRC\n";
    $code .= "$1\n\n";
}
eval "$code\n1;" or die "harness eval failed: $@\n";

my $tracker = sub {
    my ($minutes) = @_;
    return { protection => { contested => 0 }, observations => { $minutes => 10 },
             daily => { map { ($_ => { expectedObs => 96, classified => 96 }) } 1 .. 10 } };
};
$UUT::CUT_PROTECTION_EVIDENCE{vm}{p} = $tracker->(15);
is((UUT::_peak_uplift_gate('vm', 'p'))[0], 'applied (legacy: pool evidence at 15-minute resolution)', 'no contested minute at 15 minutes: the rule stays');
$UUT::CUT_PROTECTION_EVIDENCE{vm}{p} = $tracker->(1);
is((UUT::_peak_uplift_gate('vm', 'p'))[0], 'withheld (no contested minute)', 'at one minute, no contested minute withholds the rule');
$UUT::CUT_PROTECTION_EVIDENCE{vm}{p}{protection}{contested} = 2;
is((UUT::_peak_uplift_gate('vm', 'p'))[0], 'applied (contested)', 'a contested minute applies it');
done_testing();
