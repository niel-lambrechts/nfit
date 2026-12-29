#!/usr/bin/env perl
# ==============================================================================
# NAME     : test/profile_help.t
# PURPOSE  : nfit-profile --help (29 December 2026): history updates, seasonal
#            analysis, advanced controls and exceptional maintenance have a section
#            each, with the options that belong there; --seasonal-scope is
#            documented with its default and the batch runner's choice; the option
#            that was never implemented is not offered. Every option the help offers
#            is one the program knows. The batch runner has no repair option.
# USAGE    : cd test && perl profile_help.t
# ==============================================================================
use strict;
use warnings;
use Test::More;

my $source = $ENV{NFIT_PROFILE} // '../nfit-profile';
open my $in, '<:encoding(utf8)', $source or die "$source: $!";
my $program = do { local $/; <$in> };
my ($help) = $program =~ /return <<END_USAGE;\n(.*?)^END_USAGE$/ms or die 'no usage text';
my ($spec) = $program =~ /^my \@option_spec = \((.*?)^\);/ms or die 'no options';

my @sections = ('ROUTINE HISTORY UPDATES', 'SEASONAL ANALYSIS', 'ADVANCED ANALYTICAL CONTROLS', 'EXCEPTIONAL HISTORY MAINTENANCE AND RECOVERY');
my @found = grep { my $title = $_; grep { $_ eq $title } @sections } ($help =~ /^([A-Z][A-Z ,-]+):$/mg);
is_deeply(\@found, \@sections, 'the four sections, once each and in this order');
my %text = ($help =~ /^([A-Z][A-Z ,-]+):\n(.*?)(?=^[A-Z][A-Z ,-]+:|\z)/msg);
my %options = map { ($_ => { map { ($_ => 1) } ($text{$_} =~ /^  --((?:\[no-\])?[a-z-]+)/mg) }) } keys %text;
my %belongs = (
    $sections[0] => [ qw(update-history force min-history-days [no-]physb-history [no-]pool-history) ],
    $sections[1] => [ qw(apply-seasonality seasonal seasonal-scope analysis-reference-date normal-plan) ],
    $sections[3] => [ qw(remeasure-history remeasure-apply remeasure-undo backfill-ceiling-evidence) ],
);
is_deeply([ sort keys %{ $options{$_} } ], [ sort @{ $belongs{$_} } ], "options of: $_") foreach (sort keys %belongs);
ok($options{ $sections[2] }{$_}, "advanced: $_") foreach (qw([no-]cut-protection guarantee-policy candidate-test research-busy-share));
foreach my $option (map { @$_ } values %belongs)
{
    is(scalar(() = $help =~ /^  --\Q$option\E(?=[ <]).* : /mg), 1, "--$option is described once");
}

my ($scope) = $text{ $sections[1] } =~ /^(  --seasonal-scope <latest\|all>.*?)(?=^  --)/ms;
like($scope, qr/latest \(default\)/, 'the default of --seasonal-scope');
like($program, qr/^my \$seasonal_scope = 'latest';/m, 'is the one the program has');
like($scope, qr/batch runner \(scripts\/run-nfit-cycle-parallel --seasonal\) uses all/, 'the choice of the batch runner');
open my $script, '<', '../scripts/run-nfit-cycle-parallel' or die "runner: $!";
my $runner = do { local $/; <$script> };
like($runner, qr/--seasonal --seasonal-scope all \|\| return 1/, 'is the one it makes');
unlike($runner, qr/remeasure/, 'the batch runner has no repair option');
unlike($help, qr/reset-seasonal-cache/, 'the option that was never implemented is not offered');

# Spellings: the option list of the program against the ones offered at the start of a line.
my %known = map { ($_ => 1) } map { my ($names) = /^([^=:!+]+)/; split /\|/, $names } ($spec =~ /^\s*["']([^"']+)["']\s*=>/mg);
my @offered = map { s/^\[no-\]//r } ($help =~ /^  (?:-\w, )?--((?:\[no-\])?[a-z][a-z0-9-]*)/mg);
is_deeply([ grep { !$known{$_} } @offered ], [], 'every option offered is known to the program');
unlike($help, qr/^  -[a-z]{2,}/m, 'and none is offered with one dash, which the program does not take');

done_testing();
