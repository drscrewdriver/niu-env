#!/usr/bin/env python3
"""Failure-path tests: every breakage must be loud and must name the culprit.

Covers the failure modes the checklist (M6/M17) requires:

* a damaged or missing ``environment.lock.json`` (exit 2, names the file);
* a missing command (exit 1, status ``missing``);
* a command answered by the host instead of the tree (status ``shadowed``);
* a probe that runs but fails (status ``probe_failed``);
* a hash or size mismatch in the lock (build fails, mentions the artifact);
* not enough disk space (build fails before touching the published tree).

Run:  python tests/e2e/test_failures.py
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DIST = REPO / "dist" / "niu-env"
NIU_ENV = DIST / "niu-env.exe"
LOCK = REPO / "manifest" / "environment.lock.json"
BUILD = REPO / "scripts" / "build_dist.py"
SCRATCH_ROOT = REPO / ".tmp-tests"


def require_tree(test: unittest.TestCase) -> None:
    if not NIU_ENV.is_file():
        test.skipTest("dist/niu-env not built; run scripts/build_dist.py --all")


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


def run_doctor(tree: Path) -> tuple[int, dict | None, str]:
    result = subprocess.run(
        [str(tree / "niu-env.exe"), "doctor", "--json"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        cwd=str(tree),
        timeout=300,
    )
    try:
        report = json.loads(result.stdout)
    except json.JSONDecodeError:
        report = None
    return result.returncode, report, result.stdout + result.stderr


class DoctorFailures(unittest.TestCase):
    """Each case clones the published tree, breaks one thing, and checks the report."""

    @classmethod
    def setUpClass(cls):
        require_tree(cls)
        SCRATCH_ROOT.mkdir(parents=True, exist_ok=True)
        cls.scratch = Path(tempfile.mkdtemp(prefix="failures-", dir=str(SCRATCH_ROOT)))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.scratch, ignore_errors=True)

    def fresh_clone(self, name: str) -> Path:
        tree = self.scratch / name
        if tree.exists():
            shutil.rmtree(tree)
        clone_tree(DIST, tree)
        # The lock is hard-linked by clone_tree; writing to it would truncate the
        # published tree's copy through the shared inode. Give the clone its own.
        lock = tree / "environment.lock.json"
        lock.unlink()
        shutil.copyfile(LOCK, lock)
        return tree

    # -- manifest damage ----------------------------------------------------
    def test_corrupt_manifest_exits_two_and_names_the_file(self):
        tree = self.fresh_clone("corrupt-lock")
        (tree / "environment.lock.json").write_text("{ this is not json", encoding="utf-8")
        code, report, raw = run_doctor(tree)
        self.assertEqual(code, 2, raw[:400])
        self.assertIsNotNone(report, raw[:400])
        self.assertFalse(report["ok"])
        self.assertIn("environment.lock.json", json.dumps(report))
        self.assertEqual(report["checks"], [])

    def test_missing_manifest_exits_two(self):
        tree = self.fresh_clone("no-lock")
        (tree / "environment.lock.json").unlink()
        code, report, raw = run_doctor(tree)
        self.assertEqual(code, 2, raw[:400])
        self.assertIsNotNone(report)
        self.assertFalse(report["ok"])
        self.assertIn("manifest not found", json.dumps(report))

    def test_manifest_with_unknown_schema_exits_two(self):
        tree = self.fresh_clone("bad-schema")
        lock = json.loads((tree / "environment.lock.json").read_text(encoding="utf-8"))
        lock["schema"] = "something-else@9"
        (tree / "environment.lock.json").write_text(json.dumps(lock), encoding="utf-8")
        code, report, raw = run_doctor(tree)
        self.assertEqual(code, 2, raw[:400])
        self.assertIn("unsupported schema", json.dumps(report))

    # -- missing command ----------------------------------------------------
    def test_missing_command_is_reported_and_named(self):
        tree = self.fresh_clone("missing-shasum")
        (tree / "winuxcmd" / "usr" / "bin" / "shasum.exe").unlink()
        code, report, raw = run_doctor(tree)
        self.assertEqual(code, 1, raw[:400])
        by_name = {check["command"]: check for check in report["checks"]}
        self.assertEqual(by_name["shasum"]["status"], "missing")
        self.assertIn("shasum", by_name["shasum"]["expected_path"])
        # and nothing else was disturbed
        self.assertEqual(by_name["unzip"]["status"], "ok")

    # -- shadowed command ---------------------------------------------------
    def test_command_answered_by_the_host_is_shadowed(self):
        tree = self.fresh_clone("shadowed")
        lock = json.loads((tree / "environment.lock.json").read_text(encoding="utf-8"))
        # `curl` is not part of the tree, but Windows ships one in System32.
        # Declaring it in the lock must produce `shadowed`, not `ok`.
        lock["commands"].append(
            {
                "command": "curl",
                "expected_dir": "winuxcmd/usr/bin",
                "probe": "curl --version",
                "kind": "test",
            }
        )
        (tree / "environment.lock.json").write_text(json.dumps(lock), encoding="utf-8")
        code, report, raw = run_doctor(tree)
        self.assertEqual(code, 1, raw[:400])
        by_name = {check["command"]: check for check in report["checks"]}
        self.assertEqual(by_name["curl"]["status"], "shadowed", by_name["curl"])
        self.assertIsNotNone(by_name["curl"]["resolved_path"])
        self.assertNotIn("winuxcmd", by_name["curl"]["resolved_path"].replace("\\", "/").lower())

    # -- probe failure ------------------------------------------------------
    def test_failing_probe_is_reported_as_probe_failed(self):
        tree = self.fresh_clone("probe-failed")
        lock = json.loads((tree / "environment.lock.json").read_text(encoding="utf-8"))
        for entry in lock["commands"]:
            if entry["command"] == "unzip":
                entry["probe"] = "unzip --definitely-not-a-real-option"
        (tree / "environment.lock.json").write_text(json.dumps(lock), encoding="utf-8")
        code, report, raw = run_doctor(tree)
        self.assertEqual(code, 1, raw[:400])
        by_name = {check["command"]: check for check in report["checks"]}
        self.assertEqual(by_name["unzip"]["status"], "probe_failed")
        self.assertNotEqual(by_name["unzip"]["exit_code"], 0)
        self.assertIn("probe exited", by_name["unzip"]["detail"])


class BuildFailures(unittest.TestCase):
    """`build_dist.py` must refuse bad inputs and leave the published tree alone."""

    @classmethod
    def setUpClass(cls):
        require_tree(cls)
        SCRATCH_ROOT.mkdir(parents=True, exist_ok=True)
        cls.scratch = Path(tempfile.mkdtemp(prefix="build-failures-", dir=str(SCRATCH_ROOT)))
        cls.lock = json.loads(LOCK.read_text(encoding="utf-8"))
        # Fingerprint of the published tree before any failing build runs.
        cls.published_before = (DIST / "niu.exe").read_bytes()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.scratch, ignore_errors=True)

    def tampered_lock(self, name: str, mutate) -> Path:
        lock = json.loads(LOCK.read_text(encoding="utf-8"))
        mutate(lock)
        path = self.scratch / name
        path.write_text(json.dumps(lock, indent=2), encoding="utf-8")
        return path

    def run_build(self, lock_path: Path, *args: str, env_extra: dict | None = None):
        env = {k: v for k, v in os.environ.items()}
        if env_extra:
            env.update(env_extra)
        return subprocess.run(
            [sys.executable, str(BUILD), *args, "--lock", str(lock_path)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            cwd=str(REPO),
            env=env,
            timeout=600,
        )

    def test_hash_mismatch_fails_and_names_the_artifact(self):
        def mutate(lock):
            lock["upstream"]["artifact"]["sha256"] = "0" * 64

        lock = self.tampered_lock("bad-sha.json", mutate)
        result = self.run_build(lock, "--stage-core")
        self.assertEqual(result.returncode, 1, result.stdout[-400:])
        combined = result.stdout + result.stderr
        self.assertIn("SHA-256 mismatch", combined)
        self.assertIn("niubash-v1.5.8-win-x64.tar.gz", combined)

    def test_size_mismatch_fails_before_hashing(self):
        def mutate(lock):
            lock["upstream"]["artifact"]["size"] = 12345

        lock = self.tampered_lock("bad-size.json", mutate)
        result = self.run_build(lock, "--stage-core")
        self.assertEqual(result.returncode, 1)
        self.assertIn("size mismatch", result.stderr + result.stdout)

    def test_disk_space_preflight_fails_without_touching_dist(self):
        result = self.run_build(
            LOCK,
            "--stage-core",
            env_extra={"NIU_ENV_REQUIRE_FREE_BYTES": "999999999999999"},
        )
        self.assertEqual(result.returncode, 1, result.stdout[-400:])
        combined = result.stdout + result.stderr
        self.assertIn("not enough free disk space", combined)
        self.assertIn("need", combined)
        # The published tree is untouched by a failed build.
        self.assertEqual((DIST / "niu.exe").read_bytes(), self.published_before)
        # And no staging directory was left behind.
        leftovers = [
            entry.name
            for entry in (REPO / "dist").iterdir()
            if entry.name.startswith("niu-env-core-") or entry.name.startswith("niu-env-unpack-")
        ]
        self.assertEqual(leftovers, [], f"staging left behind: {leftovers}")

    def test_missing_lock_file_exits_one_with_a_clear_message(self):
        result = self.run_build(self.scratch / "does-not-exist.json", "--check-lock")
        self.assertEqual(result.returncode, 1)
        self.assertIn("lock file not found", result.stderr + result.stdout)

    def test_check_lock_reports_the_pinned_versions(self):
        result = self.run_build(LOCK, "--check-lock")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("niubash 1.5.8", result.stdout)
        self.assertIn("official-2026.12.18-cn", result.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
