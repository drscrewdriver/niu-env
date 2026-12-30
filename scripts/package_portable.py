#!/usr/bin/env python3
"""Package the built `dist/niu-env` tree for use on another machine.

The result is ``releases/v<version>/niu-env-<version>-portable.tar.gz``: the
complete, ready-to-run tree (Niubash, WinuxCmd links, niu-extras, Perl and the
lock). No Rust, Python or network access is needed on the machine that
unpacks it.

Why tar.gz and not zip: the WinuxCmd applets are ~176 hard links to one 9.6 MB
binary. Zip has no hard-link entry type, so archiving the tree with zip would
store the binary once per name (~1.9 GiB). Tar records the links, keeping the
archive at the size of the unique payload.

Usage:
    python scripts/package_portable.py --version 0.1.0
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import os
import subprocess
import sys
import tarfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
TREE = REPO / "dist" / "niu-env"
RELEASES = REPO / "releases"
TOP = "niu-env"


class PackageError(RuntimeError):
    pass


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def iter_tree(tree: Path) -> list[Path]:
    """Every entry under ``tree`` in a stable order (directories first)."""
    entries: list[Path] = []
    for root, dirs, files in os.walk(tree):
        dirs.sort()
        files.sort()
        base = Path(root)
        entries.extend(base / name for name in dirs)
        entries.extend(base / name for name in files)
    return entries


def check_tree(tree: Path) -> None:
    exe = tree / "niu-env.exe"
    if not exe.is_file():
        raise PackageError(f"{exe} is missing (run `python scripts/build_dist.py --all` first)")
    # Doctor scrubs NIU_ROOT / WINUXCMD_HOME itself, so this proves the tree
    # works from its own directory rather than from an installed Niubash.
    result = subprocess.run([str(exe), "doctor"], cwd=str(tree), capture_output=True, text=True, errors="replace")
    if result.returncode != 0:
        raise PackageError("doctor failed for dist/niu-env:\n" + (result.stdout + result.stderr)[-2000:])


def build_portable_archive(
    version: str,
    tree: Path = TREE,
    out_dir: Path | None = None,
    compresslevel: int = 6,
) -> Path:
    version = version.lstrip("v")
    tree = Path(tree)
    out = Path(out_dir) if out_dir is not None else RELEASES / f"v{version}"
    if not tree.is_dir():
        raise PackageError(f"{tree} is not a directory (run `python scripts/build_dist.py --all` first)")
    check_tree(tree)

    out.mkdir(parents=True, exist_ok=True)
    dest = out / f"niu-env-{version}-portable.tar.gz"
    tmp = dest.with_name(dest.name + ".tmp")

    try:
        with tmp.open("wb") as raw:
            # mtime=0 keeps repeated packaging of the same tree byte-identical.
            with gzip.GzipFile(filename="", mode="wb", fileobj=raw, compresslevel=compresslevel, mtime=0) as gz:
                with tarfile.open(fileobj=gz, mode="w", format=tarfile.PAX_FORMAT) as tar:
                    for path in iter_tree(tree):
                        relative = path.relative_to(tree)
                        arcname = f"{TOP}/{relative.as_posix()}"
                        info = tar.gettarinfo(str(path), arcname)
                        # Root-owned, world-readable entries like an upstream tarball.
                        info.uid = 0
                        info.gid = 0
                        info.uname = ""
                        info.gname = ""
                        if info.isreg():
                            with path.open("rb") as handle:
                                tar.addfile(info, handle)
                        else:
                            tar.addfile(info)
        os.replace(tmp, dest)
    finally:
        if tmp.exists():
            tmp.unlink()

    return dest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="package_portable.py")
    parser.add_argument("--version", required=True, help="version to package, e.g. 0.1.0")
    parser.add_argument("--tree", type=Path, default=TREE, help="built tree (default: dist/niu-env)")
    parser.add_argument("--out-dir", type=Path, default=None, help="output directory (default: releases/v<version>)")
    args = parser.parse_args(argv)

    try:
        archive = build_portable_archive(args.version, tree=args.tree, out_dir=args.out_dir)
    except PackageError as exc:
        print(f"package_portable: ERROR: {exc}", file=sys.stderr)
        return 1
    print(f"{sha256_file(archive)}  {archive.name}")
    print(f"package_portable: archive -> {archive}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
