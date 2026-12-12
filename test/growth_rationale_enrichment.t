#!/usr/bin/env perl
# ==============================================================================
# NAME     : test/growth_rationale_enrichment.t
# PURPOSE  : The growth rationale written into history (v10 D-050), by sub-extraction of nfit-profile:
#            _enrich_history_with_growth_rationale writes each month's growthRationale and TacticalValues from the
#            analysis of that month alone (its daily series starts and ends in the month), the same choice whatever
#            order the results cache is read in; an analysis spanning months, or without daily dates, is written
#            nowhere; a month without its own analysis is left as it is; a second run on the same inputs writes
#            nothing, and an equal value stored as text is not rewritten.
# USAGE    : perl growth_rationale_enrichment.t      (from test/; or via dev/run-tests)
# ==============================================================================
use strict;
use warnings;
use Test::More;
use File::Temp qw(tempdir);
use File::Spec;
use JSON::PP;

my $SRC = $ENV{NFIT_PROFILE} // '../nfit-profile';
open my $fh, '<', $SRC or die "cannot open $SRC: $!";
my $src = do { local $/; <$fh> };
close $fh;
my $code = "package UUT;\nuse JSON::PP; BEGIN { *JSON:: = \\%JSON::PP:: unless defined &JSON::true; }\n"
         . "use Scalar::Util qw(looks_like_number);\nuse File::Spec;\nour \$WRITES = 0;\nsub _write_full_history { \$WRITES++ }\n";
for my $name (qw(_enrich_history_with_growth_rationale _safe_dig))
{
    $src =~ /^(sub \Q$name\E\s*\{.*?^\})/ms or die "could not extract $name from $SRC\n";
    $code .= "$1\n\n";
}
eval "$code\n1;" or die "harness eval failed: $@\n";
no warnings 'once';

sub analysis
{
    my ($vm, $from, $to, $slope, $base) = @_;
    my %series = map { (sprintf('%s-%02d', substr($from, 0, 7), $_) => 1.0) } (substr($from, 8, 2) .. substr($to, 8, 2));
    %series = ($from => 1.0, $to => 1.0) if (substr($from, 0, 7) ne substr($to, 0, 7));
    return [ { vmName => $vm, analysisType => 'windowed_decay_aggregated', metrics => { physc => {
        P => { growthRationale => { sen_slope => $slope }, BaseValue => $base, FinalValue => $base + 0.1, DailySeries => \%series } } } } ];
}
my %cache = (
    k1 => analysis('vmA', '2026-09-01', '2026-09-30', 0.01, 1.5),    # September, the whole month
    k2 => analysis('vmA', '2026-09-10', '2026-09-30', 0.09, 1.7),    # September, a later start: not chosen
    k3 => analysis('vmA', '2026-08-01', '2026-09-30', 0.05, 1.6),    # spanning two months: written nowhere
);
$cache{k4} = [ { vmName => 'vmA', analysisType => 'windowed_decay_aggregated',
                 metrics => { physc => { P => { growthRationale => { sen_slope => 0.07 }, BaseValue => 9, FinalValue => 9 } } } } ];

sub run_once
{
    my ($order, $history, $dirty) = @_;
    my $dir = tempdir(CLEANUP => 1);
    my $text = '{' . join(',', map { JSON->new->canonical->encode($_) . ':' . JSON->new->canonical->encode($cache{$_}) } @$order) . '}';
    open my $out, '>', File::Spec->catfile($dir, '.nfit.cache.results') or die $!;
    print {$out} $text;
    close $out;
    local *STDOUT;
    open STDOUT, '>', File::Spec->devnull;
    return UUT::_enrich_history_with_growth_rationale($dir, $history, $dirty);
}
my $history = sub { return { '2026-08' => { MonthlyWorkloadAnalysis => { vmA => { growthRationale => { P => { windowed_decay => { sen_slope => 'old' } } } } } },
                             '2026-09' => { MonthlyWorkloadAnalysis => { vmA => {} } } } };

my %dirty;
my $h1 = $history->();
is(run_once([qw(k1 k2 k3 k4)], $h1, \%dirty), 1, 'September written');
is_deeply(\%dirty, {'2026-09' => 'growth'}, 'only September needs publication');
is($UUT::WRITES, 0, 'enrichment does not publish an intermediate result');
is_deeply($h1->{'2026-09'}{MonthlyWorkloadAnalysis}{vmA}{growthRationale}{P}{windowed_decay}, { sen_slope => 0.01 },
          "September takes the month's own analysis: the latest end, then the earliest start");
is_deeply($h1->{'2026-09'}{MonthlyWorkloadAnalysis}{vmA}{TacticalValues}{P}{windowed_decay}, { BaseValue => 1.5, FinalValue => 1.6 },
          '... and its tactical values');
is($h1->{'2026-08'}{MonthlyWorkloadAnalysis}{vmA}{growthRationale}{P}{windowed_decay}{sen_slope}, 'old',
   'August has no analysis of its own: left as it is (the spanning and the undated analyses are written nowhere)');
my $h2 = $history->();
run_once([qw(k4 k3 k2 k1)], $h2);
is_deeply($h2, $h1, 'the same history whatever order the cache is read in');
is(run_once([qw(k2 k1 k4 k3)], $h1), 0, 'a second run on the same inputs writes nothing');
$h1->{'2026-09'}{MonthlyWorkloadAnalysis}{vmA}{TacticalValues}{P}{windowed_decay}{BaseValue} = '1.50';
is(run_once([qw(k1 k2 k3 k4)], $h1), 0, 'an equal value stored as text is not rewritten');
$h1->{'2026-09'}{MonthlyWorkloadAnalysis}{vmA}{growthRationale}{P}{windowed_decay} = { sen_slope => 0.5 };
is(run_once([qw(k1 k2 k3 k4)], $h1), 1, 'a stored rationale that differs is replaced');
is($h1->{'2026-09'}{MonthlyWorkloadAnalysis}{vmA}{growthRationale}{P}{windowed_decay}{sen_slope}, 0.01, '... by the chosen one');

done_testing();
