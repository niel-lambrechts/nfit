#!/usr/bin/env perl
# ==============================================================================
# TEST FILE: test/hint_pool.t
# PURPOSE:   The pool line of the tier hint evidence (5.6), extracted from
#            nfit-profile: _hint_pool_text. An absent Shared Processor Pool ID
#            is not known, never the default pool; a reported 0 is the default
#            pool; a user-defined pool shows its ID and configured name.
# USAGE:     perl test/hint_pool.t   (or through dev/run-tests)
# ==============================================================================
use strict;
use warnings;
use Test::More;

my $SRC = $ENV{NFIT_PROFILE} // '../nfit-profile';
open my $fh, '<', $SRC or die "cannot read $SRC: $!\n";
my $src = do { local $/; <$fh> };
close $fh;
my ($code) = $src =~ /^(sub _hint_pool_text\s*\{.*?^\})/ms or die "could not extract _hint_pool_text\n";
eval "package UUT; use Scalar::Util qw(looks_like_number);\n$code\n1;" or die "harness eval failed: $@\n";

my $unknown = 'not known (no Shared Processor Pool ID reported)';
is(UUT::_hint_pool_text(undef, undef), $unknown, 'no pool ID: not known');
is(UUT::_hint_pool_text('', 'DefaultPool'), $unknown, 'an empty pool ID: not known, whatever the configured name');
is(UUT::_hint_pool_text(0, undef), '0 (default pool)', 'a reported 0: the default pool');
is(UUT::_hint_pool_text('0', 'DefaultPool'), '0 (default pool)', 'a reported "0" as text: the default pool');
is(UUT::_hint_pool_text(3, 'batchpool'), '3 (batchpool)', 'a user-defined pool with its configured name');
is(UUT::_hint_pool_text(3, ''), '3', 'a user-defined pool without a name');
is(UUT::_hint_pool_text(3, undef), '3', 'a user-defined pool, no configuration');
unlike(UUT::_hint_pool_text(undef, undef), qr/\b0\b/, 'an unknown pool is never shown as 0');

done_testing();
