#!/usr/bin/env python3
"""End-to-end tests for the shipped ``shasum``.

These drive the real executable (not the Rust unit tests) so they also cover
argument parsing, exit codes, stdout formatting and stdin handling as the shell
sees them.

Run:  python tests/e2e/test_shasum.py
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DIST = REPO / "dist" / "niu-env"
NIU = DIST / "niu.exe"
TREE_SHASUM = DIST / "winuxcmd" / "usr" / "bin" / "shasum.exe"
BUILD_SHASUM = REPO / "target" / "debug" / "niu-extras.exe"

ALGORITHMS = {
    "1": "sha1",
    "224": "sha224",
    "256": "sha256",
    "384": "sha384",
    "512": "sha512",
}


_STAGED: Path | None = None


def shasum_binary() -> Path:
    """Resolve a binary that is *named* shasum.exe.

    Dispatch is by `argv[0]`, so the cargo output (`niu-extras.exe`) cannot be
    run directly: it would report an unknown invocation name. The staged tree
    copy is preferred; otherwise the build output is copied under the right name
    into a temp directory.
    """
    global _STAGED
    if TREE_SHASUM.is_file():
        return TREE_SHASUM
    if _STAGED is not None and _STAGED.is_file():
        return _STAGED
    if not BUILD_SHASUM.is_file():
        raise unittest.SkipTest(
            "shasum.exe not built: run `cargo build -p niu-extras` or scripts/build_dist.py"
        )
    staging = Path(tempfile.mkdtemp(prefix="niu-env-shasum-bin-"))
    target = staging / "shasum.exe"
    shutil.copyfile(BUILD_SHASUM, target)
    _STAGED = target
    return target


def run(binary: Path, args: list[str], stdin: bytes | None = None, cwd: Path | None = None):
    return subprocess.run(
        [str(binary), *args],
        input=stdin,
        cwd=str(cwd) if cwd else None,
        capture_output=True,
    )


class ShasumVectors(unittest.TestCase):
    """Every algorithm must agree with Python's hashlib."""

    @classmethod
    def setUpClass(cls):
        cls.binary = shasum_binary()
        cls.tmp = Path(tempfile.mkdtemp(prefix="niu-env-shasum-"))
        cls.payload = b"hello"
        cls.file = cls.tmp / "hello.txt"
        cls.file.write_bytes(cls.payload)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_all_algorithms_match_hashlib(self):
        for flag, hashlib_name in ALGORITHMS.items():
            with self.subTest(algorithm=flag):
                expected = hashlib.new(hashlib_name, self.payload).hexdigest()
                result = run(self.binary, ["-a", flag, str(self.file)])
                self.assertEqual(result.returncode, 0, result.stderr)
                line = result.stdout.decode().strip()
                digest, _, name = line.partition("  ")
                self.assertEqual(digest, expected)
                self.assertEqual(name, str(self.file))

    def test_default_algorithm_is_sha1(self):
        expected = hashlib.sha1(self.payload).hexdigest()
        result = run(self.binary, [str(self.file)])
        self.assertEqual(result.returncode, 0)
        self.assertTrue(result.stdout.decode().startswith(expected + "  "))

    def test_stdin_is_named_dash(self):
        expected = hashlib.sha256(self.payload).hexdigest()
        result = run(self.binary, ["-a", "256"], stdin=self.payload)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout.decode().strip(), f"{expected}  -")

    def test_empty_file(self):
        empty = self.tmp / "empty.bin"
        empty.write_bytes(b"")
        result = run(self.binary, ["-a", "256", str(empty)])
        self.assertEqual(result.returncode, 0)
        self.assertTrue(
            result.stdout.decode().startswith(
                "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
            )
        )

    def test_multiple_files_in_order(self):
        second = self.tmp / "second.txt"
        second.write_bytes(b"world")
        result = run(self.binary, ["-a", "256", str(self.file), str(second)])
        self.assertEqual(result.returncode, 0)
        lines = result.stdout.decode().strip().splitlines()
        self.assertEqual(len(lines), 2)
        self.assertEqual(
            lines[0].split("  ")[0], hashlib.sha256(self.payload).hexdigest()
        )
        self.assertEqual(lines[1].split("  ")[0], hashlib.sha256(b"world").hexdigest())

    def test_binary_payload(self):
        payload = bytes(range(256)) * 4
        binary_file = self.tmp / "binary.bin"
        binary_file.write_bytes(payload)
        result = run(self.binary, ["-a", "256", str(binary_file)])
        self.assertEqual(result.returncode, 0)
        self.assertTrue(
            result.stdout.decode().startswith(hashlib.sha256(payload).hexdigest())
        )

    def test_large_file_streams(self):
        payload = os.urandom(1024 * 1024 * 3 + 7)
        large = self.tmp / "large.bin"
        large.write_bytes(payload)
        result = run(self.binary, ["-a", "256", str(large)])
        self.assertEqual(result.returncode, 0)
        self.assertTrue(
            result.stdout.decode().startswith(hashlib.sha256(payload).hexdigest())
        )


class ShasumCli(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.binary = shasum_binary()
        cls.tmp = Path(tempfile.mkdtemp(prefix="niu-env-shasum-cli-"))
        cls.file = cls.tmp / "x.txt"
        cls.file.write_text("x", encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_help_exits_zero(self):
        result = run(self.binary, ["--help"])
        self.assertEqual(result.returncode, 0)
        self.assertIn(b"Usage:", result.stdout)

    def test_version_exits_zero(self):
        result = run(self.binary, ["--version"])
        self.assertEqual(result.returncode, 0)
        self.assertIn(b"niu-env", result.stdout)

    def test_unknown_option_exits_two(self):
        result = run(self.binary, ["--definitely-not-an-option"])
        self.assertEqual(result.returncode, 2)
        self.assertIn(b"invalid option", result.stderr)

    def test_bad_algorithm_exits_two(self):
        result = run(self.binary, ["-a", "md5", str(self.file)])
        self.assertEqual(result.returncode, 2)
        self.assertIn(b"invalid algorithm", result.stderr)

    def test_missing_file_exits_one(self):
        result = run(self.binary, [str(self.tmp / "does-not-exist.txt")])
        self.assertEqual(result.returncode, 1)
        self.assertIn(b"does-not-exist.txt", result.stderr)

    def test_partial_success_still_hashes_the_good_file(self):
        result = run(self.binary, ["-a", "256", str(self.file), str(self.tmp / "nope")])
        self.assertEqual(result.returncode, 1)
        self.assertTrue(
            result.stdout.decode().startswith(hashlib.sha256(b"x").hexdigest())
        )
        self.assertIn(b"nope", result.stderr)

    def test_binary_flag_marks_output(self):
        result = run(self.binary, ["-b", str(self.file)])
        self.assertEqual(result.returncode, 0)
        self.assertIn(" *", result.stdout.decode())

    def test_text_flag_is_accepted(self):
        result = run(self.binary, ["-t", str(self.file)])
        self.assertEqual(result.returncode, 0)

    def test_bundled_short_flags(self):
        result = run(self.binary, ["-a256", str(self.file)])
        self.assertEqual(result.returncode, 0)
        self.assertTrue(
            result.stdout.decode().startswith(hashlib.sha256(b"x").hexdigest())
        )

    def test_path_with_spaces_and_non_ascii(self):
        spaced = self.tmp / "a file with spaces.txt"
        spaced.write_text("payload", encoding="utf-8")
        result = run(self.binary, ["-a", "256", str(spaced)])
        self.assertEqual(result.returncode, 0)
        self.assertIn("a file with spaces.txt", result.stdout.decode())

        non_ascii = self.tmp / "中文 文件.txt"
        non_ascii.write_text("payload", encoding="utf-8")
        result = run(self.binary, ["-a", "256", str(non_ascii)])
        self.assertEqual(result.returncode, 0)
        self.assertTrue(
            result.stdout.decode().startswith(hashlib.sha256(b"payload").hexdigest())
        )


class ShasumInTree(unittest.TestCase):
    """The command must resolve inside the portable tree under a minimal PATH."""

    def test_shasum_resolves_and_runs_in_niu(self):
        if not NIU.is_file() or not TREE_SHASUM.is_file():
            self.skipTest("dist/niu-env not built; run scripts/build_dist.py --all")
        env = {k: v for k, v in os.environ.items()}
        for name in ("NIU_ROOT", "WINUXCMD_HOME", "WINUXCMD_PATH"):
            env.pop(name, None)
        env["PATH"] = r"%SystemRoot%\System32;%SystemRoot%"
        script = "command -v shasum && printf hello | shasum -a 256"
        result = subprocess.run(
            [str(NIU), "-lc", script],
            capture_output=True,
            env=env,
            cwd=str(DIST.parent),
            timeout=120,
        )
        stdout = result.stdout.decode(errors="replace")
        self.assertIn("winuxcmd", stdout)
        self.assertIn(
            hashlib.sha256(b"hello").hexdigest(),
            stdout,
            f"stdout={stdout!r} stderr={result.stderr!r}",
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
