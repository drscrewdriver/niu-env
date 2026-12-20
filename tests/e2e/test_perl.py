#!/usr/bin/env python3
"""End-to-end tests for the vendored Perl (M10).

The interpreter is Strawberry Perl's portable build, unpacked under
`winuxcmd/opt/perl/`; `winuxcmd/usr/bin/perl.exe` is a forwarder. These tests
drive it through `niu.exe -lc`, with the inherited `NIU_ROOT` scrubbed, so they
prove the *tree's* perl works and not a host installation.

Run:  python tests/e2e/test_perl.py
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DIST = REPO / "dist" / "niu-env"
NIU = DIST / "niu.exe"
PERL_FORWARDER = DIST / "winuxcmd" / "usr" / "bin" / "perl.exe"
REAL_PERL = DIST / "winuxcmd" / "opt" / "perl" / "bin" / "perl.exe"
SCRATCH_ROOT = REPO / ".tmp-tests"


def tree_env() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items()}
    for name in ("NIU_ROOT", "WINUXCMD_HOME", "WINUXCMD_PATH"):
        env.pop(name, None)
    # The minimal PATH a shipped tree may rely on.
    env["PATH"] = r"%SystemRoot%\System32;%SystemRoot%"
    return env


def niu(script: str, cwd: Path, timeout: int = 180) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(NIU), "-lc", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        cwd=str(cwd),
        env=tree_env(),
        timeout=timeout,
    )


def require_perl(test: unittest.TestCase) -> None:
    if not NIU.is_file() or not REAL_PERL.is_file() or not PERL_FORWARDER.is_file():
        test.skipTest("dist/niu-env with Perl not built; run scripts/build_dist.py --all")


class PerlPresence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        require_perl(cls)
        SCRATCH_ROOT.mkdir(parents=True, exist_ok=True)
        cls.scratch = Path(tempfile.mkdtemp(prefix="perl-", dir=str(SCRATCH_ROOT)))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.scratch, ignore_errors=True)

    def test_perl_resolves_inside_the_tree(self):
        result = niu("command -v perl", self.scratch)
        self.assertEqual(result.returncode, 0, result.stderr)
        resolved = result.stdout.strip().replace("\\", "/").lower()
        self.assertIn("winuxcmd/usr/bin/perl", resolved, resolved)

    def test_perl_v_reports_the_vendored_version(self):
        result = niu("perl -v", self.scratch)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("This is perl 5, version 42, subversion 3", result.stdout)
        self.assertIn("MSWin32-x64-multi-thread", result.stdout)

    def test_print_42(self):
        result = niu("perl -e 'print 6*7'", self.scratch)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "42")

    def test_module_load(self):
        result = niu("perl -MJSON::PP -e 'print JSON::PP->new->encode({a => 1})'", self.scratch)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), '{"a":1}')

    def test_exit_code_propagates(self):
        result = niu("perl -e 'exit 3'", self.scratch)
        self.assertEqual(result.returncode, 3)

    def test_in_place_edit(self):
        target = self.scratch / "inplace.txt"
        target.write_text("foo bar foo\n", encoding="utf-8")
        result = niu("perl -pi -e 's/foo/bar/g' inplace.txt", self.scratch)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(target.read_text(encoding="utf-8"), "bar bar bar\n")

    def test_in_place_edit_path_with_spaces(self):
        target = self.scratch / "a file with spaces.txt"
        target.write_text("alpha\nbeta\n", encoding="utf-8")
        result = niu('perl -pi -e "s/alpha/ALPHA/" "a file with spaces.txt"', self.scratch)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(target.read_text(encoding="utf-8"), "ALPHA\nbeta\n")

    def test_in_place_edit_path_with_non_ascii(self):
        target = self.scratch / "中文 文件.txt"
        target.write_text("foo\n", encoding="utf-8")
        result = niu('perl -pi -e "s/foo/bar/g" "中文 文件.txt"', self.scratch)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(target.read_text(encoding="utf-8"), "bar\n")

    def test_forwarder_reports_missing_runtime_clearly(self):
        # Run the forwarder from a location with no opt/perl next to it.
        lonely = self.scratch / "lonely" / "perl.exe"
        lonely.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(PERL_FORWARDER, lonely)
        result = subprocess.run(
            [str(lonely), "-e", "print 1"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("vendored runtime not found", result.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
