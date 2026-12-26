#!/usr/bin/env perl
# ==============================================================================
# NAME     : test/seasonal_marks.t
# PURPOSE  : The provenance mark of a measured event occurrence (26 December 2026), extracted from nfit-profile:
#            - a lookup of a stored fingerprint creates nothing in the history it reads;
#            - _observation_mark_disproved: a mark is disproved only where the snapshot states the definitions it was
#              measured on and holds no model record from before the demand-quantity correction;
#            - a stored forecast that left out occurrences is told how many of them can be read now.
#            The first write, the repair of a stored history and the repeat are in seasonal_first_write_test.py.
# USAGE    : perl test/seasonal_marks.t   (or through dev/run-tests)
# ==============================================================================
use strict;
use warnings;
use Test::More;

my $SRC = $ENV{NFIT_PROFILE} // '../nfit-profile';
open my $fh, '<', $SRC or die "cannot read $SRC: $!\n";
my $src = do { local $/; <$fh> };
close $fh;
my $code = "package UUT;\nuse Scalar::Util qw(looks_like_number);\nour (\$debug, \$HISTORY) = (0, {});\nmy %_fingerprint_history_cache;\n"
         . "sub read_unified_history { return \$HISTORY; }\n";
foreach my $name (qw(_safe_dig _snapshot_observations_usable _observation_mark_disproved _load_stored_bucket_fingerprint _clear_fingerprint_history_cache))
{
    $src =~ /^( *)(sub \Q$name\E\s*\{.*?^\1\})/ms or die "could not extract $name\n";
    $code .= "$2\n";
}
eval "$code\n1;" or die "harness eval failed: $@\n";

my $snapshot = sub
{
    my (%change) = @_;
    return { eventName => 'ev', generatedOn => '2026-12-20T00:00:00', results => { HistoricPeak => {} },
             definitions => { profile_definitions => 'p', exclusion_definitions => 'x' }, observationsUnverified => 'marked', %change };
};
my $record = sub { return { multiplicative_seasonal => { _meta => { semantics => { version => $_[0] } } } } };

# --- Which marks are disproved ---
is(UUT::_observation_mark_disproved($snapshot->()), 1, 'definitions stated, no earlier record: disproved');
is(UUT::_observation_mark_disproved($snapshot->(ModelForecasts => $record->(2))), 1, 'beside a current record: disproved');
is(UUT::_observation_mark_disproved($snapshot->(ModelForecasts => $record->(1))), 0, 'beside an earlier record: kept');
is(UUT::_observation_mark_disproved($snapshot->(ModelForecasts => { recency_decay => { _meta => {} } })), 0, 'beside a record that states no version: kept');
is(UUT::_observation_mark_disproved($snapshot->(definitions => undef)), 0, 'no definitions stated: kept, whatever the date');
is(UUT::_observation_mark_disproved($snapshot->(definitions => {})), 0, 'definitions without the profiles: kept');
is(UUT::_observation_mark_disproved($snapshot->(generatedOn => undef)), 0, 'not written by the generator: kept');
is(UUT::_observation_mark_disproved($snapshot->(observationsUnverified => undef)), 0, 'no mark: nothing to disprove');
is(UUT::_observation_mark_disproved(undef), 0, 'no snapshot');
{
    my $s = $snapshot->();
    UUT::_observation_mark_disproved($s);
    is($s->{observationsUnverified}, 'marked', 'the snapshot itself is not changed');
}

# --- A lookup creates nothing ---
$UUT::HISTORY = { '2026-01' => { SeasonalEventSnapshots => { ev => { results => {} } } } };
is(UUT::_load_stored_bucket_fingerprint('dir', 'ev', 'multiplicative_seasonal', '2026-01'), undef, 'no stored result: none');
is(UUT::_load_stored_bucket_fingerprint('dir', 'other', 'recency_decay', '2026-02'), undef, 'no such month: none');
is_deeply($UUT::HISTORY, { '2026-01' => { SeasonalEventSnapshots => { ev => { results => {} } } } }, 'and the history read is unchanged');

# --- Occurrences a stored result left out ---
my $stored = { fingerprints => { combined => 'c' }, observationsNotUsed => { 'month end 2026-01' => 'marked', 'ev 2026-01' => 'marked', 'ev 2025-12' => 'gone' } };
my $released = sub
{
    my ($mark) = @_;
    UUT::_clear_fingerprint_history_cache();
    $UUT::HISTORY = { '2026-01' => { SeasonalEventSnapshots => { ev => $snapshot->(observationsUnverified => $mark), 'month end' => $snapshot->() } },
                      '2026-02' => { SeasonalEventSnapshots => { ev => { ModelForecasts => { multiplicative_seasonal => { _meta => $stored } } } } } };
    return UUT::_load_stored_bucket_fingerprint('dir', 'ev', 'multiplicative_seasonal', '2026-02')->{observations_released};
};
is($released->('marked'), 0, 'every one still withheld: none released');
is($released->(undef), 1, 'one can be read now (an event name with spaces, and a month no longer stored, do not count)');

done_testing();
