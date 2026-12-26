#!/usr/bin/env perl
# ==============================================================================
# NAME     : test/event_exclusions.t
# PURPOSE  : exclude_dates of a seasonal event (26 December 2026), extracted from nfit-profile: several lines of one
#            section all count, exactly as the same entries on one line do, and an event's own entries still replace
#            those of [Global]. Any other key keeps its last value.
# USAGE    : perl test/event_exclusions.t   (or through dev/run-tests)
# ==============================================================================
use strict;
use warnings;
use Test::More;
use File::Temp qw(tempfile);

my $SRC = $ENV{NFIT_PROFILE} // '../nfit-profile';
open my $fh, '<', $SRC or die "cannot read $SRC: $!\n";
my $src = do { local $/; <$fh> };
close $fh;
my $code = "package UUT;\nuse Scalar::Util qw(looks_like_number);\nuse Time::Piece; use Time::Seconds;\n";
foreach my $name (qw(parse_seasonality_config _parse_vm_scope_filter _build_vm_scope_filter_from_strings _parse_exclusion_dates _expand_date_range _exclusion_days_for_vm))
{
    $src =~ /^(sub \Q$name\E\s*\{.*?^\})/ms or die "could not extract $name\n";
    $code .= "$1\n";
}
eval "$code\n1;" or die "harness eval failed: $@\n";

my $parse = sub
{
    my ($global, $event) = @_;
    my ($out, $path) = tempfile(UNLINK => 1);
    print {$out} "[Global]\n$global\n[sale]\nmodel = multiplicative_seasonal\ndates = 2026-01-28:2026-01-30\n$event\n";
    close $out;
    return UUT::parse_seasonality_config($path);
};
my ($first, $second) = ('app1:2026-01-29:2026-01-29', '*:2026-02-26');
my $split = $parse->('', "exclude_dates = $first\npriority = 1\nexclude_dates = $second   ; an outage\npriority = 2");
my $line  = $parse->('', "exclude_dates = $first, $second");

is($split->{sale}{exclude_dates}, "$first, $second", 'two lines: both kept, in order');
is($split->{sale}{exclude_dates}, $line->{sale}{exclude_dates}, 'and the same as one line');
is($split->{sale}{priority}, 2, 'another key given twice keeps its last value, as before');
is_deeply(UUT::_parse_exclusion_dates($split->{sale}{exclude_dates}, ['app1', 'app2']),
          { global => ['2026-02-26'], vm_specific => { app1 => ['2026-01-29'] } }, 'both reach the measurement');
is_deeply(UUT::_exclusion_days_for_vm($split->{sale}, 'app1'), { '2026-01-29' => 1, '2026-02-26' => 1 }, 'and the LPAR they name');
is_deeply(UUT::_exclusion_days_for_vm($split->{sale}, 'app2'), { '2026-02-26' => 1 }, 'and only what applies to another');
is($parse->('exclude_dates = *:2026-01-01', "exclude_dates = $first\nexclude_dates = $second")->{sale}{exclude_dates}, "$first, $second",
   "an event's own entries replace those of [Global]");
is($parse->("exclude_dates = *:2026-01-01\nexclude_dates = *:2026-01-02", '')->{sale}{exclude_dates}, '*:2026-01-01, *:2026-01-02',
   'an event without its own inherits every line of [Global]');

done_testing();
