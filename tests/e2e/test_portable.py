#!/usr/bin/env python3
"""Portable archive tests: the artifact another Windows machine installs from.

Proves the archive built by `scripts/package_portable.py` carries the complete
tree, records the WinuxCmd applets as hard links instead of duplicating the
9.6 MB binary, unpacks into a working tree that passes `doctor`, and is
byte-for-byte reproducible for the same dist.

Run:  python tests/e2e/test_portable.py
"""

from __future__ import annotations

import os
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DIST = REPO / "dist" / "niu-env"
sys.path.insert(0, str(REPO / "scripts"))

from package_portable import build_portable_archive, sha256_file  # noqa: E402


def require_tree(test: unittest.TestCase) -> None:
    if not (DIST / "niu-env.exe").is_file() or not (DIST / "niu.exe").is_file():
        test.skipTest("dist/niu-env not built; run scripts/build_dist.py --all")


class PortableArchive(unittest.TestCase):
    def test_archive_is_complete_hardlinked_and_reproducible(self) -> None:
        require_tree(self)
        with tempfile.TemporaryDirectory(prefix="niu-portable-") as tmp:
            out_dir = Path(tmp) / "out"
            archive = build_portable_archive("0.0.0-test", out_dir=out_dir)
            self.assertEqual(archive.name, "niu-env-0.0.0-test-portable.tar.gz")
            self.assertEqual(archive.parent, out_dir)

            with tarfile.open(archive, "r:gz") as tar:
                members = tar.getmembers()
                by_name = {member.name: member for member in members}
                self.assertIn("niu-env/niu-env.exe", by_name)
                self.assertIn("niu-env/niu.exe", by_name)
                self.assertIn("niu-env/winuxcmd/opt/perl/bin/perl.exe", by_name)
                self.assertIn("niu-env/environment.lock.json", by_name)

                links = [member for member in members if member.islnk()]
                regular_bytes = sum(member.size for member in members if member.isfile())
                self.assertGreater(len(links), 50, "WinuxCmd applets must be stored as hard links")
                self.assertLess(regular_bytes, 400 * 2**20, "hard links were duplicated into regular files")
                for link in links:
                    self.assertIn(link.linkname, by_name, f"{link.name} -> missing {link.linkname}")

                extract_dir = Path(tmp) / "extract"
                tar.extractall(extract_dir, filter="data")

            tree = extract_dir / "niu-env"
            doctor = subprocess.run(
                [str(tree / "niu-env.exe"), "doctor"], capture_output=True, text=True, errors="replace"
            )
            self.assertEqual(doctor.returncode, 0, doctor.stdout + doctor.stderr)
            self.assertIn("29 ok", doctor.stdout)

            # The extracted applets must still share one inode; a zip-style
            # copy would leave them as independent files.
            grep = tree / "winuxcmd" / "usr" / "bin" / "grep.exe"
            awk = tree / "winuxcmd" / "usr" / "bin" / "awk.exe"
            self.assertGreater(os.stat(grep).st_nlink, 1)
            self.assertEqual(os.stat(grep).st_ino, os.stat(awk).st_ino)

            again = build_portable_archive("0.0.0-test", out_dir=out_dir)
            self.assertEqual(sha256_file(archive), sha256_file(again), "archive is not reproducible for the same dist")


if __name__ == "__main__":
    unittest.main(verbosity=2)
