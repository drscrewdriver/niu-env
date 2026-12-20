#!/usr/bin/env python3
"""Distribution-level tests: the tree as a shipped artifact (M4, M6, M7-M10).

Where `test_baseline.py` proves the *commands* work, this suite proves the
*distribution* works: the layout is what the lock declares, `doctor` is a stable
machine interface with the documented exit codes, and the whole thing runs
without network access.

Run:  python tests/e2e/test_dist.py
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DIST = REPO / "dist" / "niu-env"
NIU = DIST / "niu.exe"
NIU_ENV = DIST / "niu-env.exe"
WINUXCMD = DIST / "winuxcmd"
LOCK = REPO / "manifest" / "environment.lock.json"
SCRATCH_ROOT = REPO / ".tmp-tests"

STATUSES = {"ok", "missing", "shadowed", "probe_failed"}
CHECK_FIELDS = {"command", "expected_path", "resolved_path", "status", "detail", "exit_code"}


def clone_tree(source: Path, destination: Path) -> None:
    """Recreate `source` at `destination`, hard-linking every file."""
    for dirpath, _dirnames, filenames in os.walk(source):
        relative = Path(dirpath).relative_to(source)
        target_dir = destination / relative
        target_dir.mkdir(parents=True, exist_ok=True)
        for filename in filenames:
            src_file = Path(dirpath) / filename
            dst_file = target_dir / filename
            try:
                os.link(src_file, dst_file)
            except OSError:
                shutil.copyfile(src_file, dst_file)


def require_tree(test: unittest.TestCase) -> None:
    if not NIU.is_file() or not NIU_ENV.is_file():
        test.skipTest("dist/niu-env not built; run scripts/build_dist.py --all")


def doctor(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(NIU_ENV), "doctor", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        cwd=str(DIST.parent),
        timeout=300,
    )


class TreeLayout(unittest.TestCase):
    """The published directory must contain exactly what the lock promises."""

    @classmethod
    def setUpClass(cls):
        require_tree(cls)
        cls.lock = json.loads(LOCK.read_text(encoding="utf-8"))

    def test_root_binaries_exist(self):
        for name in ("niu.exe", "niu-env.exe", "environment.lock.json"):
            with self.subTest(file=name):
                self.assertTrue((DIST / name).is_file(), f"missing {name}")

    def test_self_provided_commands_are_staged(self):
        for command in ("unzip", "shasum"):
            with self.subTest(command=command):
                self.assertTrue(
                    (WINUXCMD / "usr" / "bin" / f"{command}.exe").is_file(),
                    f"{command}.exe missing from usr/bin",
                )

    def test_locked_packages_are_installed(self):
        for package in self.lock.get("packages", []):
            for command in package.get("provides", []):
                with self.subTest(package=package["name"], command=command):
                    self.assertTrue(
                        (WINUXCMD / "usr" / "bin" / f"{command}.exe").is_file(),
                        f"{command}.exe missing (from {package['name']})",
                    )

    def test_applet_links_were_materialised(self):
        usr_bin = WINUXCMD / "usr" / "bin"
        entries = [entry for entry in usr_bin.iterdir() if entry.is_file()]
        # The tarball ships 12 files; activation turns them into ~180 applets.
        self.assertGreater(len(entries), 100, f"only {len(entries)} entries in usr/bin")

    def test_copied_lock_matches_the_repository_lock(self):
        shipped = json.loads((DIST / "environment.lock.json").read_text(encoding="utf-8"))
        self.assertEqual(shipped["schema"], self.lock["schema"])
        self.assertEqual(shipped["upstream"]["version"], self.lock["upstream"]["version"])
        self.assertEqual(
            shipped["upstream"]["artifact"]["sha256"],
            self.lock["upstream"]["artifact"]["sha256"],
        )

    def test_build_receipt_is_present_and_consistent(self):
        receipt_path = DIST / "build-receipt.json"
        self.assertTrue(receipt_path.is_file(), "build-receipt.json missing")
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
        self.assertEqual(receipt["upstream"]["version"], self.lock["upstream"]["version"])
        self.assertEqual(receipt["lock_schema"], self.lock["schema"])
        self.assertIn("built_at", receipt)

    def test_merged_index_contains_official_and_extra_packages(self):
        index_path = WINUXCMD / ".wpm" / "indexes" / "official.json"
        self.assertTrue(index_path.is_file(), "merged WPM index missing")
        index = json.loads(index_path.read_text(encoding="utf-8"))
        names = {package["name"] for package in index["packages"]}
        self.assertEqual(len(index["packages"]), self.lock["index"]["packages"] + 2)
        # Official packages survive the merge...
        self.assertIn("jq", names)
        self.assertIn("bsdtar", names)
        # ...and ours are present without shadowing them.
        self.assertIn("niu-extras", names)
        self.assertIn("perl", names)
        self.assertEqual(index["extras"]["official_package_count"], self.lock["index"]["packages"])


class DoctorContract(unittest.TestCase):
    """M6: `doctor --json` is a stable interface with documented exit codes."""

    @classmethod
    def setUpClass(cls):
        require_tree(cls)
        cls.result = doctor("--json")
        try:
            cls.report = json.loads(cls.result.stdout)
        except json.JSONDecodeError:
            cls.report = None

    def test_json_is_parseable(self):
        self.assertIsNotNone(self.report, f"not JSON: {self.result.stdout[:400]!r}")

    def test_report_has_the_documented_shape(self):
        report = self.report
        self.assertEqual(report["schema"], "niu-env/doctor@1")
        self.assertIsInstance(report["ok"], bool)
        for key in ("tree", "niu", "upstream_version", "winuxcmd_version", "index_version"):
            self.assertIn(key, report)
        self.assertIn("summary", report)
        for key in ("total", "ok", "missing", "shadowed", "probe_failed"):
            self.assertIn(key, report["summary"])

    def test_every_check_has_all_fields(self):
        for check in self.report["checks"]:
            with self.subTest(command=check.get("command")):
                self.assertTrue(
                    CHECK_FIELDS.issubset(check),
                    f"missing fields: {CHECK_FIELDS - set(check)}",
                )
                self.assertIn(check["status"], STATUSES)

    def test_summary_matches_the_checks(self):
        checks = self.report["checks"]
        summary = self.report["summary"]
        self.assertEqual(summary["total"], len(checks))
        for status in STATUSES:
            self.assertEqual(
                summary[status],
                sum(1 for check in checks if check["status"] == status),
                f"summary[{status}] disagrees with the checks",
            )

    def test_exit_code_follows_the_report(self):
        self.assertEqual(self.result.returncode, 0 if self.report["ok"] else 1)

    def test_declared_commands_are_all_covered(self):
        lock = json.loads(LOCK.read_text(encoding="utf-8"))
        declared = {entry["command"] for entry in lock["commands"]}
        checked = {check["command"] for check in self.report["checks"]}
        self.assertEqual(declared, checked)

    def test_manifest_subcommand_works_offline(self):
        result = subprocess.run(
            [str(NIU_ENV), "manifest"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            cwd=str(DIST.parent),
            timeout=120,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("upstream:", result.stdout)
        self.assertIn("index:", result.stdout)

    def test_version_and_help(self):
        for args, needle in ((["--version"], "niu-env"), (["--help"], "Usage:")):
            with self.subTest(args=args):
                result = subprocess.run(
                    [str(NIU_ENV), *args],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=60,
                )
                self.assertEqual(result.returncode, 0)
                self.assertIn(needle, result.stdout)

    def test_unknown_subcommand_exits_two(self):
        result = subprocess.run(
            [str(NIU_ENV), "definitely-not-a-command"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )
        self.assertEqual(result.returncode, 2)


class DoctorDetectsBreakage(unittest.TestCase):
    """M6: a removed command must be reported, and only that command."""

    @classmethod
    def setUpClass(cls):
        require_tree(cls)
        SCRATCH_ROOT.mkdir(parents=True, exist_ok=True)
        cls.scratch = Path(tempfile.mkdtemp(prefix="dist-doctor-", dir=str(SCRATCH_ROOT)))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.scratch, ignore_errors=True)

    def test_removing_one_command_marks_exactly_that_command(self):
        # Work on a clone of the tree so the published one stays intact. Files
        # are hard-linked: the WinuxCmd applets are 177 names for one 9.6 MB
        # multi-call binary, so copying would mean 1.7 GB of I/O.
        copy_root = self.scratch / "tree"
        if copy_root.exists():
            shutil.rmtree(copy_root)
        clone_tree(DIST, copy_root)

        def run_doctor():
            return subprocess.run(
                [str(copy_root / "niu-env.exe"), "doctor", "--json"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                cwd=str(copy_root),
                timeout=300,
            )

        # Baseline on the intact clone: whatever is already broken (e.g. an
        # optional package not staged in this build) must stay exactly as it is.
        before = json.loads(run_doctor().stdout)
        broken_before = {
            check["command"] for check in before["checks"] if check["status"] != "ok"
        }
        self.assertNotIn("unzip", broken_before, "unzip is broken before the experiment")

        victim = copy_root / "winuxcmd" / "usr" / "bin" / "unzip.exe"
        self.assertTrue(victim.is_file())
        victim.unlink()

        result = run_doctor()
        self.assertEqual(result.returncode, 1, result.stderr)
        report = json.loads(result.stdout)
        broken = [check for check in report["checks"] if check["status"] != "ok"]
        self.assertEqual(
            {check["command"] for check in broken},
            broken_before | {"unzip"},
            f"removing unzip changed more than it should: {broken}",
        )
        by_name = {check["command"]: check for check in broken}
        self.assertEqual(by_name["unzip"]["status"], "missing")
        self.assertEqual(report["summary"]["missing"], len(broken_before) + 1)


class OfflineRun(unittest.TestCase):
    """The tree must not need the network: `doctor` and the commands are local."""

    @classmethod
    def setUpClass(cls):
        require_tree(cls)

    def test_doctor_runs_twice_identically(self):
        first = doctor("--json")
        second = doctor("--json")
        self.assertEqual(first.returncode, second.returncode)
        a = json.loads(first.stdout)
        b = json.loads(second.stdout)
        self.assertEqual(a["checks"], b["checks"])

    def test_no_network_by_blocking_proxy(self):
        # Point the proxy variables at a dead port: any HTTP attempt would fail
        # loudly instead of silently succeeding, so a clean run proves the tree
        # never reaches out.
        env = {k: v for k, v in os.environ.items()}
        env.update(
            {
                "HTTP_PROXY": "http://127.0.0.1:9",
                "HTTPS_PROXY": "http://127.0.0.1:9",
                "WPM_HTTP_PROXY": "http://127.0.0.1:9",
                "WPM_HTTPS_PROXY": "http://127.0.0.1:9",
                "NO_PROXY": "",
            }
        )
        result = subprocess.run(
            [str(NIU_ENV), "doctor", "--json"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            cwd=str(DIST.parent),
            timeout=300,
        )
        self.assertIn(result.returncode, (0, 1), result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["summary"]["probe_failed"], 0)


class CommandProbes(unittest.TestCase):
    """M7-M10: the shipped commands answer their documented probes."""

    @classmethod
    def setUpClass(cls):
        require_tree(cls)
        SCRATCH_ROOT.mkdir(parents=True, exist_ok=True)
        cls.scratch = Path(tempfile.mkdtemp(prefix="dist-probes-", dir=str(SCRATCH_ROOT)))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.scratch, ignore_errors=True)

    def niu(self, script: str, timeout: int = 180):
        # Same isolation as test_baseline: an inherited NIU_ROOT would point the
        # portable binary at the *installed* Niubash.
        env = {k: v for k, v in os.environ.items()}
        for name in ("NIU_ROOT", "WINUXCMD_HOME", "WINUXCMD_PATH"):
            env.pop(name, None)
        return subprocess.run(
            [str(NIU), "-lc", script],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            cwd=str(self.scratch),
            env=env,
            timeout=timeout,
        )

    def test_unzip_round_trip(self):
        import zipfile

        archive = self.scratch / "roundtrip.zip"
        with zipfile.ZipFile(archive, "w") as handle:
            handle.writestr("a/b.txt", "payload")
        out = self.scratch / "unzipped"
        if out.exists():
            shutil.rmtree(out)
        result = self.niu(f'unzip -q -d "{out}" "{archive}"')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((out / "a" / "b.txt").read_text(), "payload")

    def test_shasum_matches_sha256sum(self):
        shasum = self.niu('printf hello | shasum -a 256')
        builtin = self.niu('printf hello | sha256sum')
        self.assertEqual(shasum.returncode, 0, shasum.stderr)
        self.assertEqual(builtin.returncode, 0, builtin.stderr)
        self.assertEqual(shasum.stdout.split()[0], builtin.stdout.split()[0])

    def test_tar_creates_and_lists(self):
        archive = self.scratch / "probe.tar"
        archive.unlink(missing_ok=True)
        source = WINUXCMD / "usr" / "bin" / "grep.exe"
        create = self.niu(f'tar -cf "{archive}" "{source}"')
        self.assertEqual(create.returncode, 0, create.stderr)
        self.assertTrue(archive.is_file())
        listing = self.niu(f'tar -tf "{archive}"')
        self.assertEqual(listing.returncode, 0, listing.stderr)
        self.assertIn("grep.exe", listing.stdout)

    def test_perl_probe(self):
        result = self.niu("perl -e 'print 6*7'")
        if result.returncode != 0 and "not found" in (result.stderr + result.stdout):
            self.skipTest("perl is not installed in this tree yet")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "42")


if __name__ == "__main__":
    unittest.main(verbosity=2)
