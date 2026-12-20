#!/usr/bin/env python3
"""End-to-end tests for the shipped ``unzip``.

Fixtures are generated at runtime with Python's ``zipfile`` so the suite has no
binary assets in the repository and can express hostile archives (zip-slip,
absolute paths, drive prefixes) that must be rejected.

Run:  python tests/e2e/test_unzip.py
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DIST = REPO / "dist" / "niu-env"
# The unzip binary is launched from the repository, and this host denies writes
# from it into %TEMP% (Controlled Folder Access / per-app policy). Fixtures may
# live anywhere, but extraction targets must sit inside the workspace.
SCRATCH_ROOT = REPO / ".tmp-tests"
NIU = DIST / "niu.exe"
TREE_UNZIP = DIST / "winuxcmd" / "usr" / "bin" / "unzip.exe"
BUILD_BIN = REPO / "target" / "debug" / "niu-extras.exe"

_STAGED: Path | None = None


def unzip_binary() -> Path:
    """A binary that is *named* unzip.exe (dispatch is by argv[0])."""
    global _STAGED
    if TREE_UNZIP.is_file():
        return TREE_UNZIP
    if _STAGED is not None and _STAGED.is_file():
        return _STAGED
    if not BUILD_BIN.is_file():
        raise unittest.SkipTest(
            "unzip.exe not built: run `cargo build -p niu-extras` or scripts/build_dist.py"
        )
    SCRATCH_ROOT.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix="unzip-bin-", dir=str(SCRATCH_ROOT)))
    target = staging / "unzip.exe"
    shutil.copyfile(BUILD_BIN, target)
    _STAGED = target
    return target


def run(binary: Path, args: list[str], cwd: Path | None = None):
    return subprocess.run(
        [str(binary), *args],
        cwd=str(cwd) if cwd else None,
        capture_output=True,
    )


def make_zip(path: Path, entries: dict[str, bytes], compression=zipfile.ZIP_DEFLATED):
    with zipfile.ZipFile(path, "w", compression) as archive:
        for name, payload in entries.items():
            archive.writestr(name, payload)
    return path


class UnzipFixture(unittest.TestCase):
    """A realistic archive: nesting, spaces, UTF-8 names, several files."""

    @classmethod
    def setUpClass(cls):
        cls.binary = unzip_binary()
        SCRATCH_ROOT.mkdir(parents=True, exist_ok=True)
        cls.tmp = Path(tempfile.mkdtemp(prefix="unzip-", dir=str(SCRATCH_ROOT)))
        cls.entries = {
            "nested/a.txt": b"alpha",
            "b file.txt": b"beta",
            "中文.txt": b"gamma",
            "nested/deeper/c.bin": bytes(range(64)),
        }
        cls.archive = make_zip(cls.tmp / "fixture.zip", cls.entries)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def fresh_dir(self, name: str) -> Path:
        target = self.tmp / name
        shutil.rmtree(target, ignore_errors=True)
        target.mkdir(parents=True)
        return target

    def test_list_shows_every_entry(self):
        result = run(self.binary, ["-l", str(self.archive)])
        self.assertEqual(result.returncode, 0, result.stderr)
        listing = result.stdout.decode("utf-8", "replace")
        for name in self.entries:
            self.assertIn(name, listing)
        self.assertIn("4 files", listing)

    def test_test_mode_passes_on_a_good_archive(self):
        result = run(self.binary, ["-t", str(self.archive)])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.decode().count("OK"), len(self.entries))

    def test_extract_tree_and_contents(self):
        target = self.fresh_dir("out")
        result = run(self.binary, ["-q", "-d", str(target), str(self.archive)])
        self.assertEqual(result.returncode, 0, result.stderr)
        for name, payload in self.entries.items():
            extracted = target / name
            self.assertTrue(extracted.is_file(), f"missing {name}")
            self.assertEqual(extracted.read_bytes(), payload, f"content differs: {name}")

    def test_extract_creates_destination(self):
        target = self.tmp / "brand-new" / "deeper"
        shutil.rmtree(self.tmp / "brand-new", ignore_errors=True)
        result = run(self.binary, ["-q", "-d", str(target), str(self.archive)])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((target / "nested" / "a.txt").is_file())

    def test_pipe_entry_is_binary_safe(self):
        result = run(self.binary, ["-p", str(self.archive), "nested/deeper/c.bin"])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, bytes(range(64)))

    def test_pipe_missing_entry_fails(self):
        result = run(self.binary, ["-p", str(self.archive), "nope.txt"])
        self.assertEqual(result.returncode, 1)
        self.assertIn(b"entry not found", result.stderr)

    def test_select_a_single_entry(self):
        target = self.fresh_dir("one")
        result = run(self.binary, ["-q", "-d", str(target), str(self.archive), "nested/a.txt"])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((target / "nested" / "a.txt").is_file())
        self.assertFalse((target / "b file.txt").exists())

    def test_select_by_directory_prefix(self):
        target = self.fresh_dir("nested-only")
        result = run(self.binary, ["-q", "-d", str(target), str(self.archive), "nested"])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((target / "nested" / "a.txt").is_file())
        self.assertFalse((target / "b file.txt").exists())

    def test_archive_extension_is_optional(self):
        target = self.fresh_dir("ext")
        result = run(self.binary, ["-q", "-d", str(target), str(self.tmp / "fixture")])
        self.assertEqual(result.returncode, 0, result.stderr)


class UnzipOverwrite(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.binary = unzip_binary()
        SCRATCH_ROOT.mkdir(parents=True, exist_ok=True)
        cls.tmp = Path(tempfile.mkdtemp(prefix="unzip-ow-", dir=str(SCRATCH_ROOT)))
        cls.archive = make_zip(cls.tmp / "one.zip", {"hello.txt": b"hello"})

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_refuses_to_overwrite_without_o_and_writes_nothing(self):
        target = self.tmp / "ow1"
        shutil.rmtree(target, ignore_errors=True)
        target.mkdir()
        (target / "hello.txt").write_bytes(b"CHANGED")
        result = run(self.binary, ["-d", str(target), str(self.archive)])
        self.assertEqual(result.returncode, 1)
        self.assertIn(b"already exists", result.stderr)
        # The pre-existing file must be untouched: the run writes nothing.
        self.assertEqual((target / "hello.txt").read_bytes(), b"CHANGED")

    def test_overwrites_with_o(self):
        target = self.tmp / "ow2"
        shutil.rmtree(target, ignore_errors=True)
        target.mkdir()
        (target / "hello.txt").write_bytes(b"CHANGED")
        result = run(self.binary, ["-q", "-o", "-d", str(target), str(self.archive)])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((target / "hello.txt").read_bytes(), b"hello")


class UnzipHostileArchives(unittest.TestCase):
    """A rejected entry aborts the whole run and writes nothing."""

    @classmethod
    def setUpClass(cls):
        cls.binary = unzip_binary()
        SCRATCH_ROOT.mkdir(parents=True, exist_ok=True)
        cls.tmp = Path(tempfile.mkdtemp(prefix="unzip-evil-", dir=str(SCRATCH_ROOT)))
        cls.cases = {
            "slip": {"../evil.txt": b"pwned", "ok.txt": b"fine"},
            "abs": {"/etc/passwd": b"pwned"},
            "drive": {"C:/Windows/evil.txt": b"pwned"},
            "backslash": {"..\\evil.txt": b"pwned"},
        }
        for name, entries in cls.cases.items():
            make_zip(cls.tmp / f"{name}.zip", entries)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_hostile_entries_are_rejected(self):
        for name in self.cases:
            with self.subTest(case=name):
                target = self.tmp / f"out-{name}"
                shutil.rmtree(target, ignore_errors=True)
                target.mkdir()
                result = run(self.binary, ["-d", str(target), str(self.tmp / f"{name}.zip")])
                self.assertEqual(result.returncode, 1, f"{name}: {result.stderr!r}")
                self.assertIn(b"refused", result.stderr)
                written = [p for p in target.rglob("*") if p.is_file()]
                self.assertEqual(written, [], f"{name} wrote {written}")

    def test_sibling_escape_does_not_land_outside(self):
        # The classic zip-slip outcome: a file next to the destination.
        target = self.tmp / "slip-target"
        shutil.rmtree(target, ignore_errors=True)
        target.mkdir()
        marker = target.parent / "evil.txt"
        marker.unlink(missing_ok=True)
        run(self.binary, ["-d", str(target), str(self.tmp / "slip.zip")])
        self.assertFalse(marker.exists(), "zip-slip wrote outside the destination")


class UnzipErrors(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.binary = unzip_binary()
        SCRATCH_ROOT.mkdir(parents=True, exist_ok=True)
        cls.tmp = Path(tempfile.mkdtemp(prefix="unzip-err-", dir=str(SCRATCH_ROOT)))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_missing_archive_exits_one(self):
        result = run(self.binary, [str(self.tmp / "nope.zip")])
        self.assertEqual(result.returncode, 1)
        self.assertIn(b"cannot find or open", result.stderr)

    def test_corrupt_archive_exits_one(self):
        corrupt = self.tmp / "corrupt.zip"
        corrupt.write_bytes(b"PK\x03\x04this is not really a zip archive" * 4)
        result = run(self.binary, ["-l", str(corrupt)])
        self.assertEqual(result.returncode, 1)
        self.assertIn(b"not a readable zip", result.stderr)

    def test_unknown_option_exits_two(self):
        result = run(self.binary, ["-Z", str(self.tmp / "x.zip")])
        self.assertEqual(result.returncode, 2)
        self.assertIn(b"unknown option", result.stderr)

    def test_no_archive_exits_two(self):
        result = run(self.binary, ["-l"])
        self.assertEqual(result.returncode, 2)
        self.assertIn(b"no archive specified", result.stderr)

    def test_help_and_version(self):
        help_result = run(self.binary, ["--help"])
        self.assertEqual(help_result.returncode, 0)
        self.assertIn(b"Usage:", help_result.stdout)
        version_result = run(self.binary, ["--version"])
        self.assertEqual(version_result.returncode, 0)
        self.assertIn(b"niu-env", version_result.stdout)

    def test_stored_archive_also_extracts(self):
        stored = make_zip(
            self.tmp / "stored.zip",
            {"plain.txt": b"plain"},
            compression=zipfile.ZIP_STORED,
        )
        target = self.tmp / "stored-out"
        shutil.rmtree(target, ignore_errors=True)
        result = run(self.binary, ["-q", "-d", str(target), str(stored)])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((target / "plain.txt").read_bytes(), b"plain")


def make_encrypted_flag_zip(path: Path, entry: str, payload: bytes) -> Path:
    """Write a zip whose entries claim the encryption bit (GP flag 0).

    Python cannot emit real ZipCrypto payloads, so the flag is set in both the
    local header and the central directory: a reader must refuse the entry
    instead of emitting garbage.
    """
    import struct

    make_zip(path, {entry: payload})
    data = bytearray(path.read_bytes())
    for signature, flag_offset in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
        index = 0
        while True:
            index = data.find(signature, index)
            if index < 0:
                break
            flags = struct.unpack_from("<H", data, index + flag_offset)[0]
            struct.pack_into("<H", data, index + flag_offset, flags | 0x0001)
            index += 4
    path.write_bytes(bytes(data))
    return path


class UnzipUnsupportedArchives(unittest.TestCase):
    """Encrypted / exotic archives must be refused before anything is written."""

    @classmethod
    def setUpClass(cls):
        cls.binary = unzip_binary()
        SCRATCH_ROOT.mkdir(parents=True, exist_ok=True)
        cls.tmp = Path(tempfile.mkdtemp(prefix="unzip-unsup-", dir=str(SCRATCH_ROOT)))
        cls.encrypted = make_encrypted_flag_zip(
            cls.tmp / "encrypted.zip", "secret.txt", b"top secret payload"
        )

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_encrypted_entry_is_refused_without_writing(self):
        target = self.tmp / "out"
        shutil.rmtree(target, ignore_errors=True)
        result = run(self.binary, ["-d", str(target), str(self.encrypted)])
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn(b"encrypted", result.stderr)
        self.assertIn(b"nothing was extracted", result.stderr)
        written = [p for p in target.rglob("*") if p.is_file()] if target.is_dir() else []
        self.assertEqual(written, [], f"encrypted archive wrote {written}")

    def test_encrypted_pipe_is_refused(self):
        result = run(self.binary, ["-p", str(self.encrypted), "secret.txt"])
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, b"")

    def test_message_names_the_alternative(self):
        target = self.tmp / "out2"
        shutil.rmtree(target, ignore_errors=True)
        result = run(self.binary, ["-d", str(target), str(self.encrypted)])
        self.assertIn(b"not supported", result.stderr)



class UnzipInTree(unittest.TestCase):
    def test_unzip_resolves_in_niu_with_minimal_path(self):
        if not NIU.is_file() or not TREE_UNZIP.is_file():
            self.skipTest("dist/niu-env not built; run scripts/build_dist.py --all")
        env = {k: v for k, v in os.environ.items()}
        for name in ("NIU_ROOT", "WINUXCMD_HOME", "WINUXCMD_PATH"):
            env.pop(name, None)
        env["PATH"] = r"%SystemRoot%\System32;%SystemRoot%"
        result = subprocess.run(
            [str(NIU), "-lc", "command -v unzip && unzip --version"],
            capture_output=True,
            env=env,
            cwd=str(DIST.parent),
            timeout=120,
        )
        stdout = result.stdout.decode(errors="replace")
        self.assertIn("winuxcmd", stdout)
        self.assertIn("unzip (niu-env)", stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
