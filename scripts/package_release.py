#!/usr/bin/env python3
"""Produce the release artifacts for this repository.

There is no npm package here: `niu-env` is a *portable tree* built from a pinned
upstream, not a library. A release therefore consists of

    releases/v<version>/
        niu-env-<version>-src.zip      the source tree at the tag (git archive)
        niu-env-<version>-binaries.zip our own built binaries + the lock/index
        SHA256SUMS                     hashes of every artifact above
        RELEASE-NOTES.md               what changed, what is pinned

The 286 MiB `dist/niu-env` tree is deliberately **not** in the archive: it is
reproducible from the lock with `python scripts/build_dist.py --all`, which is
the whole point of the lock. The binaries zip carries only what cannot be
rebuilt from source without a Rust toolchain (`niu-extras.exe`, `niu-env.exe`).

Usage:
    python scripts/package_release.py --version 0.1.0
    python scripts/package_release.py --version 0.1.0 --notes path/to/notes.md
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
RELEASES = REPO / "releases"
LOCK_PATH = REPO / "manifest" / "environment.lock.json"
APPLETS_PATH = REPO / "manifest" / "winuxcmd-applets.json"
BINARIES = [
    ("niu-extras", "target/release/niu-extras.exe"),
    ("niu-env", "target/release/niu-env.exe"),
]


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def git(*args: str) -> str:
    result = subprocess.run(
        ["git", *args], cwd=str(REPO), capture_output=True, text=True, encoding="utf-8", errors="replace"
    )
    if result.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed:\n{result.stderr}")
    return result.stdout


def build_source_archive(version: str, destination: Path) -> None:
    """`git archive` of the tag -> zip, so the source release is reproducible."""
    archive = subprocess.run(
        ["git", "archive", "--format=zip", f"--prefix=niu-env-{version}/", "-o", str(destination), f"v{version}"],
        cwd=str(REPO),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if archive.returncode != 0:
        raise RuntimeError(f"git archive failed:\n{archive.stderr}")


def build_binaries_archive(version: str, destination: Path) -> list[str]:
    """Zip the built binaries plus the pinned metadata they were built from."""
    missing = [relative for _name, relative in BINARIES if not (REPO / relative).is_file()]
    if missing:
        raise RuntimeError(
            "release binaries missing: " + ", ".join(missing) + " (run `cargo build --release --workspace`)"
        )
    names: list[str] = []
    with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as bundle:
        for name, relative in BINARIES:
            source = REPO / relative
            arcname = f"niu-env-{version}/bin/{Path(relative).name}"
            bundle.write(source, arcname)
            names.append(arcname)
        for extra in (LOCK_PATH, APPLETS_PATH, REPO / "LICENSE"):
            arcname = f"niu-env-{version}/meta/{extra.name}"
            bundle.write(extra, arcname)
            names.append(arcname)
    return names


def write_notes(version: str, destination: Path, extra_notes: Path | None) -> None:
    lock = json.loads(LOCK_PATH.read_text(encoding="utf-8"))
    upstream = lock["upstream"]
    commands = [entry["command"] for entry in lock.get("commands", [])]
    lines = [
        f"# niu-env {version}",
        "",
        f"Portable Niubash tree, pinned to **{upstream['name']} {upstream['version']}** "
        f"(WinuxCmd {upstream['bundled']['winuxcmd']}, wpm {upstream['bundled']['wpm']}).",
        "",
        "## What is in this release",
        "",
        f"- {len(commands)} commands verified by `niu-env doctor`",
        f"- official WPM index snapshot `{lock['index']['version']}` ({lock['index']['packages']} packages) "
        "plus 2 in-repo packages (niu-extras, perl) and 1 vendored tool (ctags)",
        "",
        "## Install",
        "",
        "```console",
        "$ unzip niu-env-{v}-binaries.zip -d niu-env",
        "$ python scripts/build_dist.py --all      # inside a checkout, needs Rust + Python",
        "$ dist/niu-env/niu-env.exe doctor         # 29 checks, exit 0 when healthy",
        "```",
        "",
        "## Reproduce the tree",
        "",
        "The 286 MiB tree is not in this archive: `manifest/environment.lock.json` pins every",
        "download by URL and SHA-256, so `python scripts/build_dist.py --all` rebuilds it byte",
        "for byte (the build verifies the hashes).",
        "",
    ]
    if extra_notes and extra_notes.is_file():
        lines += ["## Changes", "", extra_notes.read_text(encoding="utf-8").strip(), ""]
    destination.write_text("\n".join(lines).replace("{v}", version), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="package_release.py")
    parser.add_argument("--version", required=True, help="version to package, e.g. 0.1.0 (tag v0.1.0 must exist)")
    parser.add_argument("--notes", type=Path, default=None, help="optional markdown to embed as Changes")
    args = parser.parse_args(argv)

    version = args.version.lstrip("v")
    tag = f"v{version}"
    try:
        git("rev-parse", "--verify", f"refs/tags/{tag}")
    except RuntimeError:
        print(f"package_release: tag {tag} does not exist; create it first", file=sys.stderr)
        return 1

    out_dir = RELEASES / tag
    out_dir.mkdir(parents=True, exist_ok=True)
    src_zip = out_dir / f"niu-env-{version}-src.zip"
    bin_zip = out_dir / f"niu-env-{version}-binaries.zip"

    try:
        build_source_archive(version, src_zip)
        build_binaries_archive(version, bin_zip)
    except RuntimeError as exc:
        print(f"package_release: ERROR: {exc}", file=sys.stderr)
        return 1

    notes = out_dir / "RELEASE-NOTES.md"
    write_notes(version, notes, args.notes)

    lines = []
    for artifact in sorted(out_dir.iterdir()):
        if artifact.name == "SHA256SUMS":
            continue
        lines.append(f"{sha256_file(artifact)}  {artifact.name}")
    (out_dir / "SHA256SUMS").write_text("\n".join(lines) + "\n", encoding="utf-8")

    for line in lines:
        print(line)
    print(f"package_release: artifacts -> {out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())