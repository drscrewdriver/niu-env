#!/usr/bin/env python3
"""One-command gate for the niu-env tree.

Runs, in order:

1. ``cargo test --workspace`` and a release build of both crates;
2. lock / index checks (``build_dist.py --check-lock``, ``merge_index.py --check``);
3. the unit suites (``tests/rank/test_parser.py``, ``test_score.py``);
4. the end-to-end suites (baseline, shasum, unzip, perl, dist, failures);
5. license and hash checks on the published tree;
6. ``niu-env doctor --json`` on the published tree.

Writes everything to ``reports/verify.log`` and prints a pass/fail/skip count.
A skip is a failure of the gate: a suite that could not run proves nothing.
Exit code 0 only when every step passed.

Usage:  python scripts/verify.py [--skip-cargo] [--skip-build] [--quick]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DIST = REPO / "dist" / "niu-env"
LOCK = REPO / "manifest" / "environment.lock.json"
LOG = REPO / "reports" / "verify.log"

CARGO = "cargo"
PY = sys.executable


class Gate:
    def __init__(self, log_path: Path):
        self.lines: list[str] = []
        self.passed = 0
        self.failed = 0
        self.skipped = 0
        self.failures: list[str] = []
        self.log_path = log_path
        log_path.parent.mkdir(parents=True, exist_ok=True)

    def say(self, message: str) -> None:
        print(message, flush=True)
        self.lines.append(message)

    def record(self, name: str, ok: bool, detail: str = "") -> bool:
        if ok:
            self.passed += 1
            self.say(f"[PASS] {name}{(' - ' + detail) if detail else ''}")
        else:
            self.failed += 1
            self.failures.append(f"{name}{(' - ' + detail) if detail else ''}")
            self.say(f"[FAIL] {name}{(' - ' + detail) if detail else ''}")
        return ok

    def flush(self) -> None:
        self.log_path.write_text("\n".join(self.lines) + "\n", encoding="utf-8")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def run(cmd: list[str], *, env: dict | None = None, timeout: int = 1800) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd,
        cwd=str(REPO),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        timeout=timeout,
    )


def unittest_counts(output: str) -> tuple[int, int, int]:
    """Parse `Ran N tests` + `OK (skipped=S)` / `FAILED (...)` into (ran, skipped, failed)."""
    ran_match = re.search(r"Ran (\d+) tests?", output)
    ran = int(ran_match.group(1)) if ran_match else 0
    skipped = 0
    skip_match = re.search(r"skipped=(\d+)", output)
    if skip_match:
        skipped = int(skip_match.group(1))
    failed = 0
    fail_match = re.search(r"failures=(\d+)", output)
    if fail_match:
        failed += int(fail_match.group(1))
    error_match = re.search(r"errors=(\d+)", output)
    if error_match:
        failed += int(error_match.group(1))
    return ran, skipped, failed


def run_unittest_suite(gate: Gate, path: Path) -> None:
    name = f"suite {path.relative_to(REPO)}"
    result = run([PY, str(path)])
    gate.lines.append(f"----- {name} (exit {result.returncode}) -----")
    gate.lines.append(result.stdout)
    if result.stderr.strip():
        gate.lines.append(result.stderr)
    ran, skipped, failed = unittest_counts(result.stdout + result.stderr)
    ok = result.returncode == 0 and failed == 0 and skipped == 0 and ran > 0
    detail = f"{ran} ran, {skipped} skipped, {failed} failed"
    gate.record(name, ok, detail)
    if skipped:
        gate.skipped += skipped
        gate.failures.append(f"{name}: {skipped} skipped (a skip is not a pass)")


def run_cargo_tests(gate: Gate) -> None:
    result = run([CARGO, "test", "--workspace"])
    gate.lines.append(f"----- cargo test --workspace (exit {result.returncode}) -----")
    gate.lines.append(result.stdout)
    if result.stderr.strip():
        gate.lines.append(result.stderr)
    passed = sum(int(m.group(1)) for m in re.finditer(r"test result: ok\. (\d+) passed", result.stdout))
    failed = sum(int(m.group(1)) for m in re.finditer(r"; (\d+) failed", result.stdout))
    ok = result.returncode == 0 and failed == 0 and passed > 0
    gate.record("cargo test --workspace", ok, f"{passed} passed, {failed} failed")


def run_build(gate: Gate) -> None:
    result = run([CARGO, "build", "--release", "--workspace"])
    gate.lines.append(f"----- cargo build --release --workspace (exit {result.returncode}) -----")
    gate.lines.append(result.stdout[-4000:])
    if result.stderr.strip():
        gate.lines.append(result.stderr[-4000:])
    gate.record("cargo build --release --workspace", result.returncode == 0)


def check_lock_and_index(gate: Gate) -> None:
    result = run([PY, str(REPO / "scripts" / "build_dist.py"), "--check-lock"])
    gate.lines.append(result.stdout + result.stderr)
    gate.record("build_dist.py --check-lock", result.returncode == 0, result.stdout.strip().splitlines()[0] if result.stdout.strip() else "")

    result = run([PY, str(REPO / "scripts" / "merge_index.py"), "--check"])
    gate.lines.append(result.stdout + result.stderr)
    ok = result.returncode == 0 and "official=291 extras=2 merged=293" in result.stdout
    gate.record("merge_index.py --check", ok, result.stdout.strip().splitlines()[0] if result.stdout.strip() else result.stderr.strip())


def check_licenses(gate: Gate) -> None:
    lock = json.loads(LOCK.read_text(encoding="utf-8"))
    problems: list[str] = []
    # Downloaded packages: license + artifact hash are both mandatory.
    # Self-built ones (niu-extras) have no upstream artifact; vendored ones
    # (perl) carry one and must hash it.
    for package in lock.get("packages", []):
        name = package.get("name", "?")
        license_name = (package.get("license") or "").strip()
        if not license_name or license_name.upper() == "TBD":
            problems.append(f"{name}: license missing")
        sha = (package.get("artifact") or {}).get("sha256") or ""
        if not re.fullmatch(r"[0-9a-f]{64}", sha):
            problems.append(f"{name}: artifact sha256 missing or malformed")
    for package in lock.get("self_packages", []):
        name = package.get("name", "?")
        license_name = (package.get("license") or "").strip()
        if not license_name or license_name.upper() == "TBD":
            problems.append(f"{name}: license missing")
        artifact = package.get("artifact")
        if artifact is not None:
            sha = artifact.get("sha256") or ""
            if not re.fullmatch(r"[0-9a-f]{64}", sha):
                problems.append(f"{name}: artifact sha256 missing or malformed")
    license_dir = REPO / "docs" / "licenses"
    if not license_dir.is_dir() or not any(license_dir.glob("*.txt")):
        problems.append("docs/licenses has no license texts")
    tree_licenses = DIST / "licenses"
    if not tree_licenses.is_dir():
        problems.append("dist tree has no licenses directory")
    gate.record("license metadata complete", not problems, "; ".join(problems))


def check_hashes(gate: Gate) -> None:
    lock = json.loads(LOCK.read_text(encoding="utf-8"))
    problems: list[str] = []
    for entry in lock["upstream"]["binaries"]:
        target = DIST / entry["path"]
        if not target.is_file():
            problems.append(f"{entry['path']} missing")
            continue
        actual = sha256_file(target)
        if actual != entry["sha256"]:
            problems.append(f"{entry['path']} sha256 {actual[:12]} != {entry['sha256'][:12]}")
    shipped_lock = DIST / "environment.lock.json"
    if not shipped_lock.is_file() or shipped_lock.read_bytes() != LOCK.read_bytes():
        problems.append("dist/environment.lock.json differs from manifest/environment.lock.json")
    gate.record("binary hashes match the lock", not problems, "; ".join(problems))


def check_doctor(gate: Gate) -> None:
    result = run([str(DIST / "niu-env.exe"), "doctor", "--json"])
    try:
        report = json.loads(result.stdout)
    except json.JSONDecodeError:
        gate.record("doctor --json", False, f"not JSON: {result.stdout[:200]!r}")
        return
    gate.lines.append(json.dumps(report.get("summary", {})))
    summary = report.get("summary", {})
    ok = result.returncode == 0 and report.get("ok") is True and summary.get("missing") == 0 and summary.get("shadowed") == 0 and summary.get("probe_failed") == 0
    gate.record(
        "doctor --json",
        ok,
        f"{summary.get('ok')}/{summary.get('total')} ok, exit {result.returncode}",
    )
    if not ok:
        for check in report.get("checks", []):
            if check.get("status") != "ok":
                gate.say(f"    doctor: {check['command']} -> {check['status']} ({check.get('detail', '')})")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="verify.py")
    parser.add_argument("--skip-cargo", action="store_true", help="skip cargo test (faster loop)")
    parser.add_argument("--skip-build", action="store_true", help="skip the release build")
    args = parser.parse_args(argv)

    started = time.time()
    gate = Gate(LOG)
    gate.say(f"niu-env verify — {time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}")

    if not args.skip_cargo:
        run_cargo_tests(gate)
    if not args.skip_build:
        run_build(gate)

    check_lock_and_index(gate)

    unit_suites = [
        REPO / "tests" / "rank" / "test_parser.py",
        REPO / "tests" / "rank" / "test_score.py",
    ]
    for suite in unit_suites:
        run_unittest_suite(gate, suite)

    e2e_suites = [
        REPO / "tests" / "e2e" / "test_baseline.py",
        REPO / "tests" / "e2e" / "test_shasum.py",
        REPO / "tests" / "e2e" / "test_unzip.py",
        REPO / "tests" / "e2e" / "test_perl.py",
        REPO / "tests" / "e2e" / "test_dist.py",
        REPO / "tests" / "e2e" / "test_portable.py",
        REPO / "tests" / "e2e" / "test_failures.py",
    ]
    for suite in e2e_suites:
        run_unittest_suite(gate, suite)

    check_licenses(gate)
    check_hashes(gate)
    check_doctor(gate)

    elapsed = time.time() - started
    gate.say("")
    gate.say(
        f"verify: {gate.passed} steps passed, {gate.failed} failed, "
        f"{gate.skipped} skipped test(s); {elapsed:.1f}s"
    )
    if gate.failures:
        gate.say("failures:")
        for failure in gate.failures:
            gate.say(f"  - {failure}")
    gate.flush()
    print(f"verify: log -> {LOG}")
    return 0 if gate.failed == 0 and gate.skipped == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
