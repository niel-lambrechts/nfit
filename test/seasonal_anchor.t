#!/usr/bin/env perl
# ==============================================================================
# TEST FILE: test/seasonal_anchor.t
# PURPOSE:   An anchored seasonal run whose date range is empty (22 December
#            2026), extracted from nfit-profile: _anchor_window_is_empty and
#            _anchor_window_skip_text. An occurrence that ends before the
#            analysed data begins is skipped and named; one ending on the first
#            day of the data, or later, is run.
# USAGE:     perl test/seasonal_anchor.t   (or through dev/run-tests)
# ==============================================================================
use strict;
use warnings;
use Test::More;
use Time::Piece;

my $SRC = $ENV{NFIT_PROFILE} // '../nfit-profile';
open my $fh, '<', $SRC or die "cannot read $SRC: $!\n";
my $src = do { local $/; <$fh> };
close $fh;
my $code = '';
foreach my $name (qw(_anchor_window_is_empty _anchor_window_skip_text))
{
    $src =~ /^(sub \Q$name\E\s*\{.*?^\})/ms or die "could not extract $name\n";
    $code .= "$1\n";
}
eval "package UUT; use Time::Piece;\n$code 1;" or die "harness eval failed: $@\n";

my $day = sub { return Time::Piece->strptime($_[0], '%Y-%m-%d %H:%M:%S') };
my $ctx = sub { return { effective_start_date => $day->($_[0]), effective_end_date => $day->($_[1]) } };

ok(UUT::_anchor_window_is_empty($ctx->('2026-01-25 00:00:00', '2025-12-31 00:00:00')), 'an occurrence before the data: empty');
ok(!UUT::_anchor_window_is_empty($ctx->('2026-01-25 00:00:00', '2026-01-31 00:00:00')), 'an occurrence within the data: run');
ok(!UUT::_anchor_window_is_empty($ctx->('2026-01-25 00:00:00', '2026-01-25 00:00:00')), 'ending on the first day of the data: run');
ok(!UUT::_anchor_window_is_empty($ctx->('2026-01-25 13:00:00', '2026-01-25 00:00:00')), 'the same day, whatever the time: run (day granularity)');
ok(UUT::_anchor_window_is_empty($ctx->('2026-02-01 00:00:00', '2026-01-31 23:59:59')), 'the day before the data: empty');
ok(!UUT::_anchor_window_is_empty({}), 'no dates: not judged empty here');
ok(!UUT::_anchor_window_is_empty(undef), 'no context: not judged empty here');

is(UUT::_anchor_window_skip_text('month-end-operational', '2025-12', $ctx->('2026-01-25 00:00:00', '2025-12-31 00:00:00')),
   'month-end-operational, month 2025-12: not assessed: the occurrence ends 2025-12-31, before the analysed data begins (2026-01-25)', 'a month bucket named');
like(UUT::_anchor_window_skip_text('ev', '2025-12-31', $ctx->('2026-01-25 00:00:00', '2025-12-31 00:00:00')), qr/^ev, occurrence ending 2025-12-31: not assessed/,
     'a single occurrence named');
like(UUT::_anchor_window_skip_text('ev', '__single__', $ctx->('2026-01-25 00:00:00', '2025-12-31 00:00:00')), qr/^ev, its reference occurrence: not assessed/,
     'the reference occurrence');

done_testing();
