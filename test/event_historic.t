#!/usr/bin/env perl
# ==============================================================================
# NAME     : test/event_historic.t
# PURPOSE  : The parts of the historic marking in event reports (28 December
#            2026): who has left by the two-day grace, counted to the analysis end
#            and without samples taken after it; the words of the action and the
#            notice; the fingerprint that has a stored result made again; stored
#            event plans of an earlier build that sized a departed LPAR.
# USAGE    : perl test/event_historic.t   (or through dev/run-tests)
# ==============================================================================
use strict;
use warnings;
use Test::More;
use File::Path qw(make_path);
use File::Temp qw(tempdir);
use JSON;

my $SRC = $ENV{NFIT_PROFILE} // '../nfit-profile';
open my $fh, '<', $SRC or die "cannot open $SRC: $!\n";
my $src = do { local $/; <$fh> };
close $fh;
my $code = "package UUT; use Scalar::Util qw(looks_like_number); use JSON; use File::Spec; use Time::Piece; use Time::Seconds;\n"
         . "our \$PRESENCE_GRACE_DAYS = 2;\n";
foreach my $name (qw(_safe_dig _rationale_wrap _plain_day _days_before_end _cycle_read_json _sample_spans _lpar_present _span_has_ended _mark_presence _departed_lpars
                     _sample_spans_outdated _last_sampled_text _historic_event_action _historic_event_notice _event_changes_reason _presence_fingerprint
                     _combined_fingerprint _settle_presence_fingerprint _stored_plan_unmarked_departures))
{
    $src =~ /^(sub \Q$name\E\s*\{.*?^\})/ms or die "could not extract $name\n";
    $code .= "$1\n";
}
eval "$code 1;" or die "harness eval failed: $@\n";

# A sample store: { LPAR => [ sampled days ] }.
my $cache = tempdir(CLEANUP => 1);
make_path("$cache/.nfit.store/samples");
my $store = sub
{
    my (%days) = @_;
    my %vms = map { my $vm = $_; ($vm => { days => { map { my $at = Time::Piece->strptime($_, '%Y-%m-%d')->epoch; ($_ => [ $at, $at + 86399 ]) } @{ $days{$vm} } } }) } keys %days;
    open my $out, '>', "$cache/.nfit.store/samples/store.json" or die $!;
    print {$out} JSON->new->encode({ vms => \%vms });
    close $out;
};
$store->(here => [ '2026-01-01', '2026-03-30', '2026-03-31' ], two => [ '2026-01-01', '2026-03-29' ], three => [ '2026-01-01', '2026-03-28' ],
         back => [ '2026-01-01', '2026-03-10', '2026-04-05' ], later => [ '2026-04-05' ]);

# -- who has left ---------------------------------------------------------------------------
my %map = map { ($_ => {}) } qw(here two three back later unknown);
UUT::_mark_presence(\%map, [ sort keys %map ], $cache, '2026-03-31');
is_deeply({ map { ($_ => $map{$_}{Presence}{left}) } keys %map }, { here => 0, two => 0, three => 1, back => 1, later => 1, unknown => 0 },
          'two days are within the grace, three are not; samples after the end do not count; without a record nobody is said to have left');
is($map{three}{Presence}{daysBefore}, 3, 'counted to the analysis end');
is_deeply(UUT::_departed_lpars($cache, '2026-03-31'), { three => '2026-03-28', back => '2026-03-10' }, 'the departed, with their last sampled days');
is_deeply(UUT::_departed_lpars($cache, '2026-03-30'), { back => '2026-03-10' }, 'by an earlier end one of them was still there');
is_deeply(UUT::_departed_lpars($cache, '2026-04-06'), { map { ($_->[0] => $_->[1]) } [ here => '2026-03-31' ], [ two => '2026-03-29' ], [ three => '2026-03-28' ] },
          'by a later end one is back and others are gone');

# -- the words ------------------------------------------------------------------------------
my $gone = { lastDay => '2026-03-18', daysBefore => 13, left => 1 };
my $base = 'Historic: last sampled on 18 Mar 2026, 13 days before the analysis end. No change is recommended on this managed system. Confirm where the LPAR runs.';
is(UUT::_historic_event_action($gone), $base, 'without an estimate');
is(UUT::_historic_event_action($gone, { profile => 'G3-95W15', entitlement => '3.00', VPs => 1 }),
   "$base The event estimate of 3.00 entitlement on 1 VP (G3-95W15) is kept for reference.", 'the estimate, named as one');
like(UUT::_historic_event_action($gone, { profile => 'P', entitlement => '3.00', VPs => 4 }, [ { kind => 'no evidence', event => 'e' } ]),
     qr/ on 4 VPs \(P\) is kept for reference and is not supported: \S/, 'an estimate without event evidence');
unlike(UUT::_historic_event_action($gone, { profile => 'P', entitlement => '', VPs => '' }), qr/estimate/, 'no figure, no estimate');
like(join(' ', UUT::_historic_event_notice($gone)), qr/^  Historic: last sampled on 18 Mar 2026, 13 days before/, 'the notice of the rationale');
is_deeply([ UUT::_historic_event_notice({ left => 0 }), UUT::_historic_event_notice(undef) ], [], 'none where the LPAR is present');

# -- the stored result ----------------------------------------------------------------------
is(UUT::_presence_fingerprint({}), 'NONE', 'nobody left: records keep the fingerprint they were stored with');
my $one = UUT::_presence_fingerprint({ three => '2026-03-28' });
isnt($one, UUT::_presence_fingerprint({ three => '2026-03-27' }), 'another last day, another fingerprint');
is($one, UUT::_presence_fingerprint({ three => '2026-03-28' }), 'the same, the same');
my $components = { baseline => 'b', event_def => 'e', exec_ctx => 'x', chain => 'NONE', dependencies => 'NONE', engine_version => '1' };
my $fp = { %$components, participants => 'NONE', presence => 'unknown', combined => 'stale' };
UUT::_settle_presence_fingerprint($fp, $cache, '2026-03-30');
is_deeply([ @{$fp}{qw(presence combined)} ],
          [ UUT::_presence_fingerprint({ back => '2026-03-10' }), UUT::_combined_fingerprint({ %$components, presence => $fp->{presence} }) ],
          'departures not known before the pass are settled after it');
my $known = { %$components, participants => 'NONE', presence => 'NONE', combined => 'kept' };
UUT::_settle_presence_fingerprint($known, $cache, '2026-03-30');
is($known->{combined}, 'kept', 'a fingerprint that was known is left alone');

# -- stored event plans of an earlier build ---------------------------------------------------
my $plan = sub { my ($context, @lpars) = @_; return { window => { end => '2026-03-27' }, context => $context, members => { map { ($_ => {}) } @lpars } }; };
like(UUT::_stored_plan_unmarked_departures($cache, $plan->({ capacityPlan => {} }, 'here', 'three')), qr/no longer sampled/, 'it sized an LPAR that had left by the end of its month');
is(UUT::_stored_plan_unmarked_departures($cache, $plan->({ capacityPlan => {} }, 'here', 'two')), undef, 'one without such an LPAR stays in use');
is(UUT::_stored_plan_unmarked_departures($cache, $plan->({ capacityPlan => {}, presenceEnd => '2026-03-31' }, 'three')), undef, 'one that judged presence says so itself');
is(UUT::_stored_plan_unmarked_departures($cache, $plan->({}, 'three')), undef, 'a standard model\'s proposal marks its rows and is not concerned');

done_testing();
