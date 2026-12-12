#!/usr/bin/env perl
# Exercise the production writer in a disposable three-month history, including
# process death after the first replacement and before the commit point.
use strict;
use warnings;
use Test::More;
use File::Temp qw(tempdir);
use File::Path qw(make_path remove_tree);
use File::Basename qw(basename dirname);
use File::Spec;
use Fcntl qw(:DEFAULT :flock);
use JSON;
use Time::Piece;
use POSIX ();
our $VERSION = 'test';
our $UNIFIED_HISTORY_FILE = '.nfit.history.json';
our $HISTORY_LOCK_FILENAME = '.nfit.history.lock';
my $src = $ENV{NFIT_PROFILE} // '../nfit-profile';
open my $in, '<', $src or die $!;
my $program = do {local $/; <$in>};
my $code = '';
for my $name (qw(read_unified_history _acquire_history_lock _get_history_dir _validate_history_structure
    _history_bytes _history_sha _history_keep _history_remove _history_rename
    _recover_history _history_writer_lock _history_content _write_full_history
    _add_lightweight_metadata)) {
    $program =~ /^(sub \Q$name\E\s*\{.*?^\})/ms or die "Missing $name";
    $code .= "$1\n";
}
eval "$code\n1" or die $@;
my $base = tempdir(CLEANUP => 1);
my $cache = "$base/stage/SYN";
make_path($cache);
my $dir = _get_history_dir($cache);
my $rollback = "$dir/.nfit-rollback";
my ($a, $b, $c) = qw(2026-09 2026-10 2026-11);
sub path { return "$dir/nfit.hist.$_[0].json"; }
sub identity { return join(':', (stat(path($_[0])))[1,7,9], _history_sha(path($_[0]))); }
sub record { return { SeasonalEventSnapshots => { ev => {results => {value => $_[0]}} }, Metadata => {LastUpdated => 'then'} }; }
my $h = {$a => record(1), $b => record(2)};
sub publish {
    my $lock = _history_writer_lock($cache);
    return _write_full_history($cache, $h, {map {$_ => 'test'} @_}, $lock);
}
is(publish($a,$b),2,'initial publication');
my ($first, $second) = (identity($a),identity($b));
my $journal = "$rollback/last/manifest.json";
my $initial = _history_sha($journal);
is(_history_sha("$rollback/last/nfit.hist.$a.json"),_history_sha(path($a)), 'first publication has a verified image');
{
    my $lock = _history_writer_lock($cache);
    is_deeply([keys %{read_unified_history($cache,$lock,$a)}], [$a], 'seasonal save reads one month only');
    _history_bytes(path($c), '{"2026-01":{}}');
    eval { read_unified_history($cache,$lock) };
    like($@,qr/Invalid history partition/,'refuse mismatched envelope before updating');
    unlink path($c) or die $!;
}
$h->{$a}{Metadata}{LastUpdated} = 'later';
is(publish($a,$b),0,'publication stamp alone does not cause a write');
is(publish(),0,'no candidates');
is(identity($a),$first,'unchanged inode, size, timestamp and bytes');
is(_history_sha($journal),$initial,'no-op leaves last rollback unchanged');
my $old = _history_sha(path($a));
$h->{$a} = record(3);
is(publish($a),1,'only one replacement');
is(_history_sha("$rollback/last/nfit.hist.$a.json"),$old,'verified pre-image');
is(identity($b),$second,'unrelated month unaffected');
ok(!-e "$rollback/last/nfit.hist.$b.json" && !-e path($a).'.bak','no backup churn');
my $good = _history_sha(path($a));
my $previous = _history_sha($journal);
$h->{$a} = record(4);
$h->{$b} = record(5);
$h->{$c} = record(6);
{
    no warnings 'redefine';
    local *main::_history_keep = sub { die "no space for checkpoint" };
    eval { publish($a,$b) };
    like($@,qr/no space for checkpoint/,'checkpoint failure aborts');
    is(_history_sha(path($a)),$good,'checkpoint failure leaves live data intact');
}
{
    no warnings 'redefine';
    my $rename = \&_history_rename;
    local *main::_history_rename = sub {
        die "interrupted second rename" if $_[1] eq path($b) && $_[0] =~ /[.]new$/;
        $rename->(@_);
    };
    eval { publish($a,$b) };
    like($@,qr/interrupted second rename/,'failure propagated');
    is(_history_sha(path($a)),$good,'first replacement rolled back');
    is(identity($b),$second,'second live file was never removed');
    is(_history_sha($journal),$previous,'last checkpoint retained');
}
my $pid = fork();
die "fork: $!" unless defined $pid;
if (!$pid) {
    no warnings 'redefine';
    my $rename = \&_history_rename;
    local *main::_history_rename = sub {
        POSIX::_exit(72) if $_[1] eq "$rollback/last";
        $rename->(@_);
    };
    publish($a,$b,$c);
    POSIX::_exit(99);
}
waitpid($pid, 0);
is($? >> 8,72,'child exited before commit');
ok(-d "$rollback/pending" && -f path($c),'journal present after interruption');
{ my $lock = _history_writer_lock($cache); }
is(_history_sha(path($a)),$good,'restart restores previous data');
is(_history_sha(path($b)),(split /:/,$second)[-1],'restart restores the second month byte for byte');
ok(!-e path($c),'restart removes uncommitted new month');
is(_history_sha($journal),$previous,'restart preserves last generation');
is(publish($a,$b,$c),3,'retry succeeds');
is(publish($a,$b,$c),0,'retry is idempotent');
ok(!-e "$rollback/retired" && !-e "$rollback/work" && !-e "$rollback/pending",'no stale generation');
my $before_bad = identity($a);
$h->{$b} = {};
eval { publish($a,$b) };
like($@,qr/validation failed/,'invalid input refused');
is(identity($a),$before_bad,'no write on validation failure');
done_testing();
