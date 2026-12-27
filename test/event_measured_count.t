#!/usr/bin/env perl
# ==============================================================================
# NAME     : test/event_measured_count.t
# PURPOSE  : What counts as history of an event when a seasonal run chooses its
#            path (_measured_event_months, determine_seasonal_analysis_path):
#            measured occurrences only, never stored forecasts; nothing after the
#            month of the run; and with too few, the fallback event.
# USAGE    : perl test/event_measured_count.t
# ==============================================================================
use strict;
use warnings;
use Test::More;
use FindBin;

my $source = do { local $/; open(my $fh, '<', $ENV{NFIT_PROFILE} // "$FindBin::Bin/../nfit-profile") or die $!; <$fh> };
my $code = join("\n", map { my $name = $_; $source =~ /^(sub \Q$name\E\s*\{.*?^\})/ms ? $1 : die "sub $name not found" }
                qw(_safe_dig _snapshot_observations_usable _measured_event_months determine_seasonal_analysis_path));
our (%HISTORY, %CHANGES);
eval "package UUT; use strict; use warnings; use Time::Piece; use Time::Seconds; use Scalar::Util qw(looks_like_number);\n"
   . "our \$seasonality_config = {}; sub read_unified_history { return \\%main::HISTORY } sub _event_date_changes { return \\%main::CHANGES }\n$code\n1;" or die $@;

my $forecast = { ModelForecasts => { multiplicative_seasonal => { _meta => { semantics => { version => 2 }, AnalysisContext => { bucket_occurrence_count => 4 } },
                                                                  app1 => { forecast => { 'G3-95W15' => 1 } } } } };
sub measured { return { generatedOn => '2026-02-01T00:00:00', results => { HistoricPeak => { app1 => { 'G3-95W15' => 2 } } }, @_ } }
sub month    { my ($snapshot) = @_; return { SeasonalEventSnapshots => { sale => $snapshot } } }

%HISTORY = ('2026-01' => month(measured()), '2026-02' => month($forecast), '2026-03' => month(measured(%$forecast)), '2026-04' => month(measured()),
            '2026-05' => month({ generatedOn => '2026-06-01T00:00:00', results => { HistoricPeak => { app1 => {} } } }),
            '2026-06' => month({ results => { HistoricPeak => { app1 => { 'G3-95W15' => 2 } } } }));
is_deeply([ UUT::_measured_event_months(\%HISTORY, 'sale') ], [ '2026-01', '2026-03', '2026-04' ],
          'a month counts where the generator measured a value: not a forecast, an empty result or an unstamped one');
is_deeply([ UUT::_measured_event_months(\%HISTORY, 'sale', '2026-03') ], [ '2026-01', '2026-03' ], 'nothing after the month of the run');
is_deeply([ UUT::_measured_event_months(\%HISTORY, 'other') ], [], 'another event has none');

sub path
{
    my ($bucket, %config) = @_;
    my $log = '';
    open(my $saved, '>&', \*STDERR) or die $!;
    close(STDERR);
    open(STDERR, '>', \$log) or die $!;
    my $event = UUT::determine_seasonal_analysis_path({ model => 'multiplicative_seasonal', %config }, 'cache', 'sale', $bucket);
    close(STDERR);
    open(STDERR, '>&', $saved) or die $!;
    return ($event, $log);
}

$UUT::seasonality_config = { base => { model => 'multiplicative_seasonal' } };
my ($event, $log) = path('2026-03', min_historical_periods => 2, fallback_event => 'base');
is($event, 'sale', 'two measured occurrences meet a minimum of two');
like($log, qr/2 measured occurrence\(s\) \(>= min\. 2\)/, 'and the log counts them');
($event, $log) = path('2026-03', min_historical_periods => 3, fallback_event => 'base');
is($event, 'base', 'the forecast stored in February is no third one: the fallback event is chosen');
like($log, qr/found 2 measured occurrence\(s\), min\. 3/, 'and the log says why');
($event, $log) = path('2026-03', min_historical_periods => 3);
is($event, 'sale', 'without a fallback the event goes on');
like($log, qr/proceeding with the 2 measured occurrence\(s\) in history/, 'with what was measured');
%CHANGES = ('2026-01' => { kind => 'removed' }, '2026-03' => { kind => 'moved' });
is((path('2026-03', min_historical_periods => 1))[0], 'sale', 'an occurrence to be measured again was measured; one taken off the calendar does not count');
like((path('2026-03', min_historical_periods => 2))[1], qr/found 1 measured/, 'one of the two is left');
%HISTORY = map { ($_ => month($forecast)) } ('2026-01', '2026-02', '2026-03');
%CHANGES = ();
foreach my $schedule ({ period => 'weekly' }, { period => 'daily' }, { period => 'monthly' }, { dates => '2026-01-28' })
{
    like((path('2026-03', %$schedule))[1], qr/found 0 measured occurrence\(s\).*only the ordinary baseline can be estimated/s,
         'three stored forecasts are no history: ' . join(' ', %$schedule));
}
done_testing();
