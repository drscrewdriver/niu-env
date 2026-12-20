#!/usr/bin/env python3
"""Merge the repository's own packages into the locked official WPM index.

`wpm` honours exactly one winning index. Pointing it at a small custom source
would therefore *hide* the 291 official packages - the failure mode the spec
calls out explicitly. So instead of a second source, this script produces a
single merged index:

    official snapshot (manifest/index/official-<version>.json)
      + manifest/extras.wpm.json
      = dist/niu-env/.wpm/indexes/official.json

Rules enforced (each one is a hard failure, never a warning):

* the official snapshot is read from the lock and re-hashed before use;
* a name collision between an extra and an official package is refused, so an
  extra can never silently replace an official package;
* the official package count and the set of official names are asserted to be
  unchanged after the merge;
* the merged document keeps the official `schema`, `version` and `updated`
  fields, so `wpm index status` keeps reporting the official snapshot it is
  based on, plus an `extras` block describing the addition.

Usage:
    python scripts/merge_index.py [--check] [--out PATH]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
LOCK_PATH = REPO / "manifest" / "environment.lock.json"
EXTRAS_PATH = REPO / "manifest" / "extras.wpm.json"
DEFAULT_OUT = REPO / "dist" / "niu-env" / "winuxcmd" / ".wpm" / "indexes" / "official.json"


class MergeError(RuntimeError):
    """The merge cannot produce a trustworthy index."""


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def load_json(path: Path) -> dict:
    if not path.is_file():
        raise MergeError(f"missing file: {path}")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise MergeError(f"{path} is not valid JSON: {exc}") from exc


def load_inputs() -> tuple[dict, dict, dict]:
    lock = load_json(LOCK_PATH)
    index_meta = lock.get("index")
    if not isinstance(index_meta, dict):
        raise MergeError("environment.lock.json has no 'index' block")

    snapshot = REPO / index_meta["snapshot"]
    actual = sha256_file(snapshot)
    if actual != index_meta.get("snapshot_sha256"):
        raise MergeError(
            f"official snapshot hash mismatch: lock={index_meta.get('snapshot_sha256')} "
            f"actual={actual} ({snapshot})"
        )
    official = load_json(snapshot)
    extras = load_json(EXTRAS_PATH)
    return lock, official, extras


def merge(official: dict, extras: dict, lock: dict) -> dict:
    official_packages = official.get("packages")
    if not isinstance(official_packages, list) or not official_packages:
        raise MergeError("official index has no packages list")
    extra_packages = extras.get("packages")
    if not isinstance(extra_packages, list):
        raise MergeError("extras.wpm.json has no packages list")

    official_names = {package["name"] for package in official_packages}
    official_count = len(official_packages)

    seen: set[str] = set()
    for package in extra_packages:
        name = package.get("name")
        if not name:
            raise MergeError("an extra package has no name")
        if name in official_names:
            raise MergeError(
                f"extra package '{name}' would shadow an official package; refusing to merge"
            )
        if name in seen:
            raise MergeError(f"duplicate extra package '{name}'")
        seen.add(name)
        commands = package.get("commands") or []
        if not commands:
            raise MergeError(f"extra package '{name}' declares no commands")
        for command in commands:
            for official_package in official_packages:
                if command in (official_package.get("commands") or []):
                    raise MergeError(
                        f"extra package '{name}' provides command '{command}' which the "
                        f"official package '{official_package['name']}' already provides"
                    )

    merged_packages = list(official_packages) + list(extra_packages)

    # Assertions on the result: nothing official may have moved or vanished.
    merged_names = [package["name"] for package in merged_packages]
    if len(merged_names) != len(set(merged_names)):
        raise MergeError("merged index contains duplicate package names")
    for name in official_names:
        if name not in merged_names:
            raise MergeError(f"official package '{name}' disappeared during the merge")
    if len(merged_packages) != official_count + len(extra_packages):
        raise MergeError(
            f"merged package count {len(merged_packages)} != "
            f"{official_count} official + {len(extra_packages)} extras"
        )

    result = dict(official)
    result["packages"] = merged_packages
    result["extras"] = {
        "source": "manifest/extras.wpm.json",
        "merged_at": lock.get("generated_for", "unknown"),
        "package_count": len(extra_packages),
        "official_package_count": official_count,
        "official_version": lock["index"]["version"],
        "names": sorted(seen),
    }
    return result


def report(official: dict, extras: dict, merged: dict) -> None:
    official_count = len(official.get("packages") or [])
    extra_count = len(extras.get("packages") or [])
    merged_count = len(merged.get("packages") or [])
    print(
        f"merge_index: official={official_count} extras={extra_count} merged={merged_count} "
        f"(official version {merged.get('version')})"
    )
    print(f"merge_index: extras = {', '.join(merged['extras']['names'])}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="merge_index.py")
    parser.add_argument("--check", action="store_true", help="validate and report without writing")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="where to write the merged index")
    args = parser.parse_args(argv)

    try:
        lock, official, extras = load_inputs()
        merged = merge(official, extras, lock)
    except MergeError as exc:
        print(f"merge_index: ERROR: {exc}", file=sys.stderr)
        return 1

    report(official, extras, merged)
    if args.check:
        return 0

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(merged, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"merge_index: wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
