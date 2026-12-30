#!/usr/bin/env perl
# ==============================================================================
# NAME     : test/growth_rationale_enrichment.t
# PURPOSE  : The growth rationale written into history (v10 D-050), by sub-extraction of nfit-profile:
#            _enrich_history_with_growth_rationale writes each month's growthRationale and TacticalValues from the
#            analysis of that month alone (its daily series starts and ends in the month), the same choice whatever
#            order the results cache is read in; an analysis spanning months, or without daily dates, is written
#            nowhere; a month without its own analysis is left as it is; a second run on the same inputs writes
#            nothing, and an equal value stored as text is not rewritten. A windowed analysis of a processing window
#            other than the default (one week) is written nowhere (23 December 2026); _history_model_of_result, which
#            the pre-update validation shares, decides which results are the history's.
#            An analysis of the significance test before its correction gives way to one of the current test (25
#            December 2026). One with the pooled estimator gives way to one with the legacy estimator, which history
#            uses (30 December 2026).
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
foreach my $name (qw(DEFAULT_PROCESS_WINDOW_UNIT_FOR_NFIT DEFAULT_PROCESS_WINDOW_SIZE_FOR_NFIT))
{
    $src =~ /^my \$\Q$name\E\s*=\s*([^;]+);/m or die "could not extract \$$name from $SRC\n";
    $code .= "our \$$name = $1;\n";
}
for my $name (qw(_enrich_history_with_growth_rationale _history_model_of_result _safe_dig))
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

# Another processing window: not the history's windowed decay, whatever the order the cache is read in.
$cache{k5} = analysis('vmA', '2026-09-01', '2026-09-30', 0.33, 1.9);
$cache{k5}[0]{metadata} = { binBasis => 'window_days_2' };
$cache{k1}[0]{metadata} = { binBasis => 'window_weeks_1' };
my $h3 = $history->();
run_once([qw(k5 k1 k2 k3 k4)], $h3);
is($h3->{'2026-09'}{MonthlyWorkloadAnalysis}{vmA}{growthRationale}{P}{windowed_decay}{sen_slope}, 0.01,
   'an analysis of two-day windows is written nowhere; the one-week analysis is');
my $h4 = $history->();
is(run_once([qw(k5)], $h4), 0, 'with only the two-day analysis, nothing is written');

# The cache also holds the entry of the significance test before its correction (25 December 2026): not chosen, though
# its data end is as late or its text sorts first.
$cache{k6} = analysis('vmA', '2026-09-02', '2026-09-30', 0.02, 1.4);
$cache{k6}[0]{metrics}{physc}{P}{growthRationale}{significance_test} = 2;
foreach my $order ([qw(k1 k6 k2)], [qw(k6 k2 k1)])
{
    my $h5 = $history->();
    run_once($order, $h5);
    is_deeply($h5->{'2026-09'}{MonthlyWorkloadAnalysis}{vmA}{growthRationale}{P}{windowed_decay}, { sen_slope => 0.02, significance_test => 2 },
              'the analysis of the current significance test is written, whatever the order');
}

# An analysis with the pooled estimator beside one with the legacy estimator, which the cache can hold together: history
# uses the legacy one, also where the pooled one ends later. Shadow values change nothing.
$cache{k7} = analysis('vmA', '2026-09-01', '2026-09-30', 0.04, 2.4);
$cache{k7}[0]{metrics}{physc}{P}{Estimator} = { applied => 1 };
$cache{k8} = analysis('vmA', '2026-09-01', '2026-09-29', 0.03, 1.2);
$cache{k8}[0]{metrics}{physc}{P}{Estimator} = { applied => 0 };
foreach my $order ([qw(k7 k8)], [qw(k8 k7)])
{
    my $h6 = $history->();
    run_once($order, $h6);
    is($h6->{'2026-09'}{MonthlyWorkloadAnalysis}{vmA}{TacticalValues}{P}{windowed_decay}{BaseValue}, 1.2,
       'the legacy estimator is written, whatever the order');
}
my $h7 = $history->();
is(run_once([qw(k7)], $h7), 1, 'with only the pooled analysis, that one is written, as before');

# The results the history uses, shared with the pre-update validation.
is(UUT::_history_model_of_result({ analysisType => 'hybrid_decay_aggregated' }), 'decay_over_states', 'hybrid');
is(UUT::_history_model_of_result({ analysisType => 'windowed_decay_aggregated', metadata => { binBasis => 'window_weeks_1' } }),
   'windowed_decay', 'windowed decay of the standard window');
is(UUT::_history_model_of_result({ analysisType => 'windowed_decay_aggregated' }), 'windowed_decay',
   'windowed decay without binBasis: from before a window could reach the engine, so the standard one');
is(UUT::_history_model_of_result({ analysisType => 'windowed_decay_aggregated', metadata => { binBasis => 'window_days_2' } }), undef,
   'windowed decay of two-day windows: not the history\'s');
is(UUT::_history_model_of_result({ analysisType => 'windowed_decay_aggregated', metadata => { binBasis => 'window_weeks_2' } }), undef,
   'nor of two-week windows');
is(UUT::_history_model_of_result({ analysisType => 'state_based' }), undef, 'a state-based result');
is(UUT::_history_model_of_result(undef), undef, 'nothing');

done_testing();
