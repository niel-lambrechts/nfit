#!/usr/bin/env perl
# ==============================================================================
# NAME     : test/clean_install.t
# PURPOSE  : A clean installation starts. The programs are copied into an empty
#            directory with no output/, stage/ or etc/ beside them, as a newly
#            unpacked release archive is, and --version and --help must succeed
#            without creating anything. An established checkout with an existing
#            output/ directory hides a start-up failure of this kind (release
#            review of 18 December 2026: the log path was resolved through
#            abs_path before output/ existed).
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
my %src = ('nfit-profile' => $profile, 'nfit' => $engine, 'nfit-stage-nmon' => "$root/nfit-stage-nmon");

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
);
for my $case (@cases)
{
    my ($prog, $arg) = @$case;
    my $out = qx{cd '$dir' && '$^X' ./$prog $arg 2>&1};
    my $rc  = $? >> 8;
    is($rc, 0, "$prog $arg exits 0 in an empty installation directory")
        or diag(substr($out, 0, 400));
    unlike($out, qr/need a valid pathname|Can't locate|compilation failed/i, "$prog $arg: no start-up error");
}
ok(!-e "$dir/output", 'no output/ directory is created by --version or --help');

done_testing();
