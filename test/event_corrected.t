#!/usr/bin/env perl
# ==============================================================================
# NAME     : test/event_corrected.t
# PURPOSE  : An occurrence that --remeasure-history withheld for an LPAR
#            (observationsWithheld, 29 December 2026), as the seasonal runs read it:
#            it is a change of its own for that LPAR and no other, comes before any
#            other, and is worded, flagged and asked for by itself and beside the
#            changes of dates, exclusions and profiles.
# USAGE    : cd test && perl event_corrected.t
# ==============================================================================
use strict;
use warnings;
use Test::More;
use Digest::MD5;

my $source = $ENV{NFIT_PROFILE} // '../nfit-profile';
open my $in, '<:encoding(utf8)', $source or die "$source: $!";
my $program = do { local $/; <$in> };
my $code = '';
for my $name (qw(_safe_dig _exclusion_change _exclusion_days_for_vm _expand_date_range _exclusion_definitions_fingerprint _occurrence_wholly_measured _lpars_to_measure
    _lpars_with_changed_exclusions _event_date_change_text _event_dates_request _event_changes_reason _event_changes_text _event_changes_marks _event_dates_action_text))
{
    $program =~ /^(sub \Q$name\E\s*\{.*?^\})/ms or die "Missing $name";
    $code .= "$1\n";
}
eval "use Time::Piece; use Time::Seconds; use Scalar::Util qw(looks_like_number);\n$code\n1" or die $@;

my %event = (exclude_dates => '');
my %withheld = (at => 'then', months => [ '2026-02' ], from => '2026-02-28', to => '2026-03-05', reason => 'not staged');
my $snapshot = { periodEndDate => '2026-03-05', definitions => { exclusions => '', exclusion_definitions => 'NONE' }, observationsWithheld => { a => { %withheld } } };
my $change = _exclusion_change($snapshot, \%event, 'a', '2026-03-04', '2026-03-05');
is($change->{kind}, 'corrected', 'a change for the LPAR it is withheld for');
is(_exclusion_change($snapshot, \%event, 'b', '2026-03-04', '2026-03-05'), undef, 'none for another');
is_deeply([ _lpars_with_changed_exclusions($snapshot, { exclude_dates => 'b:2026-03-04' }, [ 'a', 'b' ], '2026-03-04', '2026-03-05') ], [ 'b' ], 'and it is not counted among those with other exclusions');

is(_event_date_change_text('sale', '2026-03', $change), 'sale in 2026-03 was measured from readings that have been corrected since (not staged)', 'in words');
is(_event_date_change_text('sale', '2026-03', { kind => 'corrected', lpars => 2 }), 'sale in 2026-03 was measured from readings that have been corrected since for 2 LPARs', 'for a managed system');

my $c = { %$change, event => 'sale', month => '2026-03', text => 'T' };
my $moved = { kind => 'moved', event => 'sale', month => '2026-01', configured => [ '2026-01-02', '2026-01-03' ], text => 'M' };
my $none = { kind => 'no evidence', text => 'N', request => 'measure an occurrence of sale' };
is_deeply([ map { $_->{tag} } _event_changes_marks($c) ], [ '[EVENT_DATA_CORRECTED]' ], 'its flag');
is_deeply([ map { $_->{unresolved} } _event_changes_marks($moved, $c, $none) ], [ 'event dates changed', 'event data corrected', 'no event evidence' ], 'beside others');
is(_event_changes_reason($c), 'readings the event was measured from were corrected after it was measured', 'the reason');
is(_event_changes_reason($moved, $c), "the event's dates or exclusions changed after it was measured, and readings it was measured from were corrected", 'beside changed dates');
is(_event_changes_reason($moved), "the event's dates or exclusions changed after it was measured", 'which read as before without it');
is(_event_changes_reason($c, $none), 'the event has too few usable measurements to support a forecast, and readings it was measured from were corrected', 'and beside missing evidence');
is(_event_dates_request($c), 'Run --remeasure-history 2026-02 with every reading from 2026-02-28 to 2026-03-05 staged,', 'what is asked for');
is(_event_dates_request($moved, $c), 'Measure 2026-01 again and run --remeasure-history 2026-02 with every reading from 2026-02-28 to 2026-03-05 staged,', 'and with others');
is(_event_dates_action_text({ changes => [ $c ] }), 'Event window: Withheld: readings the event was measured from were corrected after it was measured. T. '
    . 'Run --remeasure-history 2026-02 with every reading from 2026-02-28 to 2026-03-05 staged, before changing the allocation.', 'the action in the CSV');
done_testing();
