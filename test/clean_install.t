#!/usr/bin/env perl
# ==============================================================================
# NAME     : test/clean_install.t
# PURPOSE  : A clean installation starts. The programs are copied into an empty
#            directory with no output/, stage/ or etc/ beside them, as a newly
#            unpacked release archive is, and --version and --help must succeed
#            without creating anything. An established checkout with an existing
#            output/ directory hides a start-up failure of this kind (release
#            review of 18 December 2026: the log path was resolved through
#            abs_path before output/ existed). nfit-stage-influxdb is started by its
#            own interpreter line, which must name a python3 present on any host
#            (it named python3.9 until 21 December 2026).
# USAGE    : perl clean_install.t      (from test/; or via dev/run-tests)
# ==============================================================================
use strict;
use warnings;
use Test::More;
use File::Temp qw(tempdir);
use File::Copy qw(copy);
use File::Basename qw(dirname);

my $profile = $ENV{NFIT_PROFILE} // '../nfit-profile';
my $engine  = $ENV{NFIT_ENGINE}  // '../nfit';
my $root    = dirname($profile);
my %src = ('nfit-profile' => $profile, 'nfit' => $engine, 'nfit-stage-nmon' => "$root/nfit-stage-nmon",
           'nfit-stage-influxdb' => "$root/nfit-stage-influxdb");

my $dir = tempdir(CLEANUP => 1);
for my $name (sort keys %src)
{
    copy($src{$name}, "$dir/$name") or die "cannot copy $src{$name}: $!";
    chmod 0755, "$dir/$name";
}

my @cases = (
    ['nfit-profile', '--version'],
    ['nfit-profile', '--help'],
    ['nfit',         '--version'],
    ['nfit',         '--help'],
    ['nfit-stage-nmon', '--help'],
    ['nfit-stage-influxdb', '--help', 'direct'],     # by its own interpreter line (was python3.9 until 21 December 2026)
);
for my $case (@cases)
{
    my ($prog, $arg, $direct) = @$case;
    my $out = $direct ? qx{cd '$dir' && ./$prog $arg 2>&1} : qx{cd '$dir' && '$^X' ./$prog $arg 2>&1};
    my $rc  = $? >> 8;
    is($rc, 0, "$prog $arg exits 0 in an empty installation directory")
        or diag(substr($out, 0, 400));
    unlike($out, qr/need a valid pathname|Can't locate|compilation failed|No such file or directory|bad interpreter/i, "$prog $arg: no start-up error");
}
ok(!-e "$dir/output", 'no output/ directory is created by --version or --help');

done_testing();
