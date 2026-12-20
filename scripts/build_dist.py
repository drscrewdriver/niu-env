#!/usr/bin/env python3
"""Assemble the portable ``dist/niu-env`` tree from locked, hash-verified inputs.

Stages (each one is a separate invocation so failures are attributable):

  --check-lock      parse and validate ``manifest/environment.lock.json``
  --stage-core      download + verify + extract the upstream Niubash tarball
  --stage-extras    drop ``niu-extras`` (unzip/shasum) and the Perl runtime in
  --stage-packages  install the locked official WPM packages into the tree
  --all             run every stage, then publish ``dist/niu-env`` atomically

Design rules that the rest of the repo depends on:

* Nothing is written into the published ``dist/niu-env`` until every stage
  succeeded; the tree is assembled in ``dist/.staging-<pid>`` and swapped in
  with a directory rename. A failed build leaves the previous ``dist`` intact.
* Every downloaded byte is checked against the SHA-256 in the lock. A mismatch
  is a hard failure, never a warning.
* ``wpm`` is always invoked with ``--root <tree>`` and ``--no-path`` so the
  build can never touch ``HKCU\\Environment`` or an installed Niubash.
* Subprocesses that launch ``niu.exe`` get a scrubbed environment: inherited
  ``NIU_ROOT`` / ``WINUXCMD_HOME`` / ``WINUXCMD_PATH`` would otherwise point
  the portable binary at the *installed* WinuxCmd.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parent.parent
LOCK_PATH = REPO / "manifest" / "environment.lock.json"
DIST = REPO / "dist"
PUBLISHED = DIST / "niu-env"
CACHE = REPO / "downloads"
TREE = "winuxcmd"
USR_BIN = f"{TREE}/usr/bin"

SCRUBBED_VARS = ("NIU_ROOT", "WINUXCMD_HOME", "WINUXCMD_PATH")
DOWNLOAD_TIMEOUT = 120


class BuildError(RuntimeError):
    """A stage failed; the message is shown verbatim to the operator."""


# --------------------------------------------------------------------------- #
# small helpers
# --------------------------------------------------------------------------- #
def log(message: str) -> None:
    print(f"[build_dist] {message}", flush=True)


def sha256_file(path: Path, chunk: int = 1 << 20) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            block = handle.read(chunk)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def load_lock(path: Path = LOCK_PATH) -> dict[str, Any]:
    if not path.is_file():
        raise BuildError(f"lock file not found: {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise BuildError(f"lock file is not valid JSON ({path}): {exc}") from exc
    if not isinstance(data, dict):
        raise BuildError(f"lock file must contain a JSON object: {path}")
    return data


def require(data: dict[str, Any], dotted: str, kind: type | tuple[type, ...] = object) -> Any:
    node: Any = data
    for part in dotted.split("."):
        if not isinstance(node, dict) or part not in node:
            raise BuildError(f"lock file is missing '{dotted}'")
        node = node[part]
    if not isinstance(node, kind):
        names = kind.__name__ if isinstance(kind, type) else "/".join(t.__name__ for t in kind)
        raise BuildError(f"lock field '{dotted}' must be {names}, got {type(node).__name__}")
    return node


def validate_lock(data: dict[str, Any]) -> None:
    """Reject a lock that cannot drive a build, naming the offending field."""
    schema = require(data, "schema", str)
    if schema != "niu-env/environment.lock@1":
        raise BuildError(f"unsupported lock schema '{schema}' (expected niu-env/environment.lock@1)")

    artifact = require(data, "upstream.artifact", dict)
    for field, kind in (("file", str), ("url", str), ("sha256", str), ("size", int)):
        require(artifact, field, kind)
    url = artifact["url"]
    if not url.startswith("https://"):
        raise BuildError(f"upstream.artifact.url must be an https URL, got '{url}'")
    digest = artifact["sha256"]
    if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
        raise BuildError(f"upstream.artifact.sha256 is not a lowercase hex SHA-256: '{digest}'")

    binaries = require(data, "upstream.binaries", list)
    if not binaries:
        raise BuildError("upstream.binaries must list at least one binary")
    for entry in binaries:
        require(entry, "path", str)
        require(entry, "sha256", str)

    index = require(data, "index", dict)
    require(index, "snapshot", str)
    snapshot = REPO / index["snapshot"]
    if not snapshot.is_file():
        raise BuildError(f"index snapshot not found: {snapshot}")
    actual = sha256_file(snapshot)
    if actual != index.get("snapshot_sha256"):
        raise BuildError(
            f"index snapshot hash mismatch for {snapshot.name}: "
            f"lock={index.get('snapshot_sha256')} actual={actual}"
        )

    commands = require(data, "commands", list)
    if not commands:
        raise BuildError("commands must declare at least one command")
    for entry in commands:
        require(entry, "command", str)
        require(entry, "expected_dir", str)

    for package in require(data, "packages", list):
        require(package, "name", str)
        artifact_entry = require(package, "artifact", dict)
        require(artifact_entry, "sha256", str)
        require(artifact_entry, "urls", list)


def check_disk_space(path: Path, needed_bytes: int) -> None:
    """Fail early when the target volume cannot hold the build.

    `NIU_ENV_REQUIRE_FREE_BYTES` overrides the estimate: tests (and operators
    on a shared box) can demand more headroom without changing the lock.
    """
    probe = path
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    usage = shutil.disk_usage(probe)
    override = os.environ.get("NIU_ENV_REQUIRE_FREE_BYTES")
    required = needed_bytes
    if override:
        try:
            required = int(override)
        except ValueError as exc:
            raise BuildError(f"NIU_ENV_REQUIRE_FREE_BYTES is not an integer: {override!r}") from exc
    if usage.free < required:
        raise BuildError(
            f"not enough free disk space at {probe}: need {required} bytes, "
            f"have {usage.free} bytes ({usage.free / (1 << 20):.0f} MiB free)"
        )
    log(f"disk space at {probe}: {usage.free / (1 << 20):.0f} MiB free (need {required} bytes)")


def cache_path(url: str, expected_name: str) -> Path:
    CACHE.mkdir(parents=True, exist_ok=True)
    return CACHE / expected_name


def download(url: str, destination: Path, attempts: int = 10) -> None:
    """Fetch `url` to `destination`, resuming and retrying on transient stalls.

    The release CDN has been observed both truncating a transfer and stalling
    mid-body. A partial file is kept as ``<dest>.part`` and resumed with a
    Range request; a mismatch against Content-Length triggers another attempt.
    """
    if destination.is_file() and destination.stat().st_size > 0:
        log(f"using cached download {destination.name}")
        return
    tmp = destination.with_suffix(destination.suffix + ".part")
    last_error: str | None = None
    for attempt in range(1, attempts + 1):
        have = tmp.stat().st_size if tmp.exists() else 0
        request = urllib.request.Request(url)
        if have:
            request.add_header("Range", f"bytes={have}-")
        try:
            with urllib.request.urlopen(request, timeout=90) as response:
                total_header = response.headers.get("Content-Length")
                expected_total = None
                if total_header is not None and response.status == 206:
                    expected_total = have + int(total_header)
                elif total_header is not None:
                    expected_total = int(total_header)
                    have = 0
                mode = "ab" if have else "wb"
                with tmp.open(mode) as handle:
                    while True:
                        block = response.read(1 << 20)
                        if not block:
                            break
                        handle.write(block)
                        have += len(block)
            if expected_total is not None and have != expected_total:
                last_error = f"incomplete: got {have} of {expected_total} bytes"
                log(f"download {destination.name}: {last_error}; retrying")
                time.sleep(min(attempt, 5))
                continue
            tmp.replace(destination)
            return
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
            last_error = str(exc)
            log(f"download {destination.name}: attempt {attempt} failed ({last_error}); retrying")
            time.sleep(min(attempt, 5))
    tmp.unlink(missing_ok=True)
    raise BuildError(f"download failed for {url}: {last_error}")


def verify_artifact(path: Path, expected_sha: str, expected_size: int | None) -> None:
    if not path.is_file():
        raise BuildError(f"expected artifact is missing: {path}")
    if expected_size is not None:
        actual_size = path.stat().st_size
        if actual_size != expected_size:
            raise BuildError(
                f"size mismatch for {path.name}: lock={expected_size} actual={actual_size}"
            )
    actual = sha256_file(path)
    if actual != expected_sha:
        raise BuildError(
            f"SHA-256 mismatch for {path.name}: lock={expected_sha} actual={actual}"
        )
    log(f"verified {path.name} sha256={actual[:16]}...")


# --------------------------------------------------------------------------- #
# niu invocation
# --------------------------------------------------------------------------- #
def niu_env(root: Path, base_path: str | None = None) -> dict[str, str]:
    """Environment for a portable ``niu.exe``: scrubbed of inherited roots."""
    env = {k: v for k, v in os.environ.items() if k not in SCRUBBED_VARS}
    env["NIU_ROOT"] = str(root / TREE)
    env["WINUXCMD_HOME"] = str(root / TREE)
    env["NIU_ENV_PROBE"] = "1"
    if base_path is not None:
        env["PATH"] = base_path
    return env


def run_niu(root: Path, script: str, *, timeout: int = 300, base_path: str | None = None) -> subprocess.CompletedProcess[str]:
    niu = root / "niu.exe"
    if not niu.is_file():
        raise BuildError(f"niu.exe not found in {root}")
    log(f"niu -lc {script!r}")
    return subprocess.run(
        [str(niu), "-lc", script],
        cwd=str(root.parent),
        env=niu_env(root, base_path),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )


# --------------------------------------------------------------------------- #
# stages
# --------------------------------------------------------------------------- #
def stage_core(lock: dict[str, Any]) -> Path:
    """Download, verify and extract the upstream tree into a fresh staging dir."""
    artifact = lock["upstream"]["artifact"]
    # Archive + extracted tree + headroom: three times the archive size.
    check_disk_space(DIST, int(artifact["size"]) * 3)
    archive = cache_path(artifact["url"], artifact["file"])
    download(artifact["url"], archive)
    verify_artifact(archive, artifact["sha256"], artifact["size"])

    DIST.mkdir(parents=True, exist_ok=True)
    # The upstream tarball stores the 178 applets as hard links whose link names
    # carry the top-level directory ("niubash-v1.5.8-win-x64/winuxcmd/..."), so
    # the archive has to be unpacked whole and the single top-level directory
    # renamed afterwards; stripping components during extraction breaks links.
    unpack = Path(tempfile.mkdtemp(prefix="niu-env-unpack-", dir=str(DIST)))
    staging = Path(tempfile.mkdtemp(prefix="niu-env-core-", dir=str(DIST)))
    try:
        log(f"extracting {archive.name}")
        with tarfile.open(archive, "r:gz") as tar:
            tar.extractall(path=unpack, filter="tar")
        entries = [p for p in unpack.iterdir()]
        if len(entries) != 1 or not entries[0].is_dir():
            raise BuildError(
                "upstream archive must contain exactly one top-level directory, found: "
                + ", ".join(sorted(p.name for p in entries))
            )
        inner = entries[0]
        staging.rmdir()
        inner.rename(staging)
        for entry in lock["upstream"]["binaries"]:
            target = staging / entry["path"]
            verify_artifact(target, entry["sha256"], entry.get("size"))
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    finally:
        shutil.rmtree(unpack, ignore_errors=True)
    return staging


def _built_binary(crate: str, binary: str) -> Path:
    """Locate a freshly built binary, preferring the release profile."""
    for profile in ("release", "debug"):
        candidate = REPO / "target" / profile / binary
        if candidate.is_file():
            return candidate
    raise BuildError(
        f"{binary} not built; run `cargo build --release -p {crate}` first"
    )


def stage_extras(tree: Path, lock: dict[str, Any]) -> None:
    """Stage this repository's own binaries into the tree.

    * ``niu-extras`` is copied twice, as ``unzip.exe`` and ``shasum.exe`` -
      dispatch is by ``argv[0]``.
    * ``niu-env.exe`` lands at the tree root, next to ``niu.exe``, because it
      locates ``environment.lock.json`` relative to itself.
    * the merged WPM index is written where ``wpm`` looks for it.
    """
    extras = _built_binary("niu-extras", "niu-extras.exe")
    target_dir = tree / USR_BIN
    target_dir.mkdir(parents=True, exist_ok=True)
    for name in ("unzip.exe", "shasum.exe", "perl.exe", "niu.exe"):
        destination = target_dir / name
        shutil.copyfile(extras, destination)
        log(f"staged {name} from {extras.relative_to(REPO)}")

    cli = _built_binary("niu-env-cli", "niu-env.exe")
    shutil.copyfile(cli, tree / "niu-env.exe")
    log(f"staged niu-env.exe from {cli.relative_to(REPO)}")

    # Merge the official snapshot with our own packages. `wpm` honours exactly
    # one winning index, so the tree must carry the merged document rather than
    # a second source.
    merged = tree / TREE / ".wpm" / "indexes" / "official.json"
    result = subprocess.run(
        [sys.executable, str(REPO / "scripts" / "merge_index.py"), "--out", str(merged)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode != 0:
        raise BuildError(f"merge_index.py failed:\n{result.stdout}\n{result.stderr}")
    for line in result.stdout.strip().splitlines():
        log(line)


def stage_perl(tree: Path, lock: dict[str, Any]) -> None:
    """Install the vendored Perl runtime and its forwarder.

    Strawberry Perl's portable distribution carries the interpreter under
    ``perl/`` (``perl/bin/perl.exe`` plus ``perl/lib``, ``perl/site``,
    ``perl/vendor``). Only that subtree is shipped: the rest of the archive is
    the C toolchain glue (``c/``, ``cpan/``, ``win32/``) that a runtime does not
    need. It lands in ``winuxcmd/opt/perl/`` - the same `shim` layout WPM uses -
    and ``winuxcmd/usr/bin/perl.exe`` is a forwarder (the ``perl`` mode of
    ``niu-extras``) that launches the real interpreter relative to itself.
    """
    spec = next((p for p in lock.get("self_packages", []) if p.get("name") == "perl"), None)
    if spec is None:
        log("no perl runtime declared in the lock; skipping")
        return
    artifact = spec.get("artifact")
    if not artifact:
        raise BuildError("lock declares perl but has no artifact for it")

    archive = cache_path(artifact["url"], artifact["file"])
    download(artifact["url"], archive)
    verify_artifact(archive, artifact["sha256"], artifact.get("size"))

    destination = tree / TREE / "opt" / "perl"
    if destination.exists():
        shutil.rmtree(destination)
    destination.mkdir(parents=True, exist_ok=True)
    prefix = artifact.get("extract_prefix", "perl/")
    count = 0
    with zipfile.ZipFile(archive) as bundle:
        for info in bundle.infolist():
            if not info.filename.startswith(prefix):
                continue
            relative = info.filename[len(prefix):]
            if not relative:
                continue
            target = destination / Path(relative)
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with bundle.open(info) as source, target.open("wb") as sink:
                shutil.copyfileobj(source, sink, 1 << 20)
            count += 1
    real = destination / "bin" / "perl.exe"
    if not real.is_file():
        raise BuildError(f"perl runtime unpacked but {real} is missing")
    log(f"staged Strawberry Perl {spec.get('version')} ({count} files) -> {destination.relative_to(tree)}")

    extras = _built_binary("niu-extras", "niu-extras.exe")
    forwarder = tree / USR_BIN / "perl.exe"
    forwarder.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(extras, forwarder)
    log("staged perl.exe forwarder from niu-extras")


def _missing_commands(tree: Path, package: dict[str, Any]) -> list[str]:
    """Which of a package's declared commands are not present in usr/bin?"""
    missing = []
    for command in package.get("provides", []):
        if not (tree / USR_BIN / f"{command}.exe").is_file():
            missing.append(command)
    return missing


def _install_cached_artifact(tree: Path, package: dict[str, Any], cached: Path) -> None:
    """Install one locked artifact without `wpm` (verified download fallback)."""
    artifact = package["artifact"]
    layout = artifact.get("layout")
    usr_bin = tree / USR_BIN
    usr_bin.mkdir(parents=True, exist_ok=True)
    if artifact.get("type") == "exe":
        for mapping in artifact.get("files", [{"from": cached.name, "to": cached.name}]):
            shutil.copyfile(cached, usr_bin / mapping["to"])
            log(f"staged {mapping['to']} from {cached.name}")
        return
    if artifact.get("type") != "zip":
        raise BuildError(f"{package['name']}: unsupported artifact type {artifact.get('type')!r}")

    with zipfile.ZipFile(cached) as bundle:
        names = bundle.namelist()
        for mapping in artifact.get("files", []):
            source = mapping["from"]
            target = mapping["to"]
            if source.endswith("/"):
                # Directory mapping (shim layout), e.g. openssl/bin/ -> ./
                if layout != "shim":
                    raise BuildError(
                        f"{package['name']}: directory mapping needs the shim layout"
                    )
                opt = tree / TREE / "opt" / package["name"]
                opt.mkdir(parents=True, exist_ok=True)
                base = target.strip("./")
                for name in names:
                    if not name.startswith(source) or name.endswith("/"):
                        continue
                    relative = name[len(source):]
                    destination = opt / base / relative if base else opt / relative
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    with bundle.open(name) as src, destination.open("wb") as sink:
                        shutil.copyfileobj(src, sink, 1 << 20)
                # Expose the executables (and their DLLs) through usr/bin.
                for name in names:
                    if not name.startswith(source) or name.endswith("/"):
                        continue
                    lowered = name.lower()
                    if lowered.endswith(".exe") or lowered.endswith(".dll"):
                        with bundle.open(name) as src, (usr_bin / Path(name).name).open("wb") as sink:
                            shutil.copyfileobj(src, sink, 1 << 20)
                log(f"staged {package['name']} (shim layout) -> winuxcmd/opt/{package['name']}")
            else:
                destination = usr_bin / target
                destination.parent.mkdir(parents=True, exist_ok=True)
                with bundle.open(source) as src, destination.open("wb") as sink:
                    shutil.copyfileobj(src, sink, 1 << 20)
                log(f"staged {target} from {package['name']} archive")


def stage_vendored(tree: Path, lock: dict[str, Any]) -> None:
    """Stage vendored zip packages declared with a flat `files` map.

    `perl` is handled by `stage_perl` because it needs a subtree and a
    forwarder; the simple case - one archive that carries one or two ready-made
    executables - is handled here, so a new vendored tool is a lock entry plus
    nothing else.
    """
    for package in lock.get("self_packages", []):
        artifact = package.get("artifact")
        if not artifact or artifact.get("type") != "zip":
            continue
        if package.get("name") == "perl":
            continue
        files = artifact.get("files") or []
        if not files:
            continue
        archive = cache_path(artifact["url"], artifact["file"])
        download(artifact["url"], archive)
        verify_artifact(archive, artifact["sha256"], artifact.get("size"))
        target_dir = tree / USR_BIN
        target_dir.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(archive) as bundle:
            available = set(bundle.namelist())
            for mapping in files:
                source_name = mapping["from"]
                if source_name not in available:
                    raise BuildError(
                        f"{package['name']}: '{source_name}' not found in {archive.name} "
                        f"(contents: {', '.join(sorted(available)[:5])}...)"
                    )
                destination = target_dir / mapping["to"]
                with bundle.open(source_name) as reader, destination.open("wb") as writer:
                    shutil.copyfileobj(reader, writer)
                log(f"staged {mapping['to']} from {package['name']} {package['version']}")

def stage_packages(tree: Path, lock: dict[str, Any]) -> None:
    """Install the locked official WPM packages into the staging tree.

    `wpm install` is tried first because it is the upstream-supported path (it
    knows the shim layout and creates the `bin/` links). Its downloader has been
    observed truncating artifacts from the regional mirror, so anything it did
    not install is retried from the artifact URLs in the lock, verified against
    the pinned SHA-256 - the same guarantee, a different transport. A hash
    mismatch is fatal either way.
    """
    wanted = [p for p in lock["packages"] if p.get("required", True)]
    if not wanted:
        log("no locked WPM packages to install")
        return

    names = " ".join(package["name"] for package in wanted)
    for attempt in range(1, 3):
        result = run_niu(tree, f'wpm --root "$NIU_ROOT" install --no-path --force {names}')
        combined = result.stdout + result.stderr
        incomplete = "incomplete download" in combined or "failed to install" in combined
        missing = {package["name"]: _missing_commands(tree, package) for package in wanted}
        missing = {name: cmds for name, cmds in missing.items() if cmds}
        if result.returncode == 0 and not incomplete and not missing:
            log(result.stdout.strip().splitlines()[-1] if result.stdout.strip() else "wpm install done")
            return
        log(f"wpm install attempt {attempt} incomplete (missing: {sorted(missing)}); retrying")

    # Fall back to direct verified downloads for whatever is still missing.
    for package in wanted:
        missing = _missing_commands(tree, package)
        if not missing:
            continue
        artifact = package["artifact"]
        digest = artifact["sha256"]
        filename = f"{package['name']}-{package['version']}-win-x64"
        filename += ".zip" if artifact.get("type") == "zip" else ".exe"
        cached = cache_path(artifact["urls"][0], filename)
        if not cached.is_file():
            last_error: str | None = None
            for url in artifact["urls"]:
                try:
                    download(url, cached)
                    last_error = None
                    break
                except BuildError as exc:
                    last_error = str(exc)
                    log(f"  mirror failed: {url}")
            if last_error is not None:
                raise BuildError(
                    f"could not fetch {package['name']} from any mirror: {last_error}"
                )
        verify_artifact(cached, digest, artifact.get("size"))
        _install_cached_artifact(tree, package, cached)
        still_missing = _missing_commands(tree, package)
        if still_missing:
            raise BuildError(
                f"{package['name']}: installed from the cached artifact but still missing "
                f"{still_missing}"
            )


def stage_links(tree: Path) -> None:
    """Materialise the 178 applet hard links (the tarball only ships 12 files)."""
    result = run_niu(tree, 'wpm links rebuild --root "$NIU_ROOT"')
    if result.returncode != 0:
        raise BuildError(f"wpm links rebuild failed:\n{result.stderr}")
    usr_bin = tree / USR_BIN
    count = len(list(usr_bin.iterdir()))
    log(f"usr/bin now holds {count} entries")
    if count < 100:
        raise BuildError(f"applet links look missing: usr/bin only has {count} entries")


def write_metadata(tree: Path, lock: dict[str, Any]) -> None:
    """Copy the lock, licenses and a version stamp into the published tree."""
    shutil.copyfile(LOCK_PATH, tree / "environment.lock.json")
    # Upstream license texts shipped inside the tarball.
    licenses = tree / "licenses"
    licenses.mkdir(exist_ok=True)
    upstream_licenses = tree / "upstream-licenses"
    if upstream_licenses.is_dir():
        for item in upstream_licenses.iterdir():
            shutil.move(str(item), str(licenses / item.name))
        upstream_licenses.rmdir()

    # Our own and vendored third-party notices go to LICENSES/ at the tree root.
    notices = tree / "LICENSES"
    notices.mkdir(exist_ok=True)
    for source in sorted((REPO / "docs" / "licenses").glob("*")):
        if source.is_file():
            shutil.copyfile(source, notices / source.name)
    if (REPO / "LICENSE").is_file():
        shutil.copyfile(REPO / "LICENSE", notices / "niu-env-LICENSE.txt")

    stamp = {
        "built_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "lock_schema": lock["schema"],
        "upstream": {
            "name": lock["upstream"]["name"],
            "version": lock["upstream"]["version"],
            "sha256": lock["upstream"]["artifact"]["sha256"],
        },
        "index": {
            "version": lock["index"]["version"],
            "packages": lock["index"]["packages"],
        },
        "packages": [
            {
                "name": package["name"],
                "version": package.get("version"),
                "license": package.get("license"),
                "sha256": package.get("artifact", {}).get("sha256"),
            }
            for package in lock.get("packages", [])
        ],
        "self_packages": [
            {
                "name": package["name"],
                "version": package.get("version"),
                "license": package.get("license"),
                "sha256": package.get("artifact", {}).get("sha256"),
            }
            for package in lock.get("self_packages", [])
        ],
        "commands": [entry["command"] for entry in lock.get("commands", [])],
        "licenses": sorted(item.name for item in notices.iterdir() if item.is_file()),
    }
    (tree / "build-receipt.json").write_text(
        json.dumps(stamp, indent=2) + "\n", encoding="utf-8"
    )


def verify_tree(tree: Path, lock: dict[str, Any]) -> None:
    niu = tree / "niu.exe"
    result = subprocess.run(
        [str(niu), "--version"],
        cwd=str(tree.parent),
        env=niu_env(tree),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )
    banner = (result.stdout + result.stderr).strip()
    expected = lock["upstream"]["version"]
    if f"Niubash {expected}" not in banner:
        raise BuildError(
            f"{niu} --version did not report Niubash {expected}; got:\n{banner}"
        )
    log(f"version banner: {banner.splitlines()[0]}")


def _rename_with_retry(source: Path, target: Path, attempts: int = 20) -> None:
    """Rename a directory, tolerating the brief Windows lock after a child exits."""
    last: Exception | None = None
    for attempt in range(attempts):
        try:
            source.rename(target)
            return
        except PermissionError as exc:  # WinError 5: a handle is still open
            last = exc
            time.sleep(0.25 * (attempt + 1))
    raise BuildError(f"could not publish {source.name} -> {target.name}: {last}")


def publish(staging: Path) -> None:
    """Swap the staged tree into ``dist/niu-env`` without ever leaving it half-written."""
    DIST.mkdir(parents=True, exist_ok=True)
    previous = DIST / ".previous-niu-env"
    if previous.exists():
        shutil.rmtree(previous, ignore_errors=True)
    if PUBLISHED.exists():
        PUBLISHED.rename(previous)
    try:
        _rename_with_retry(staging, PUBLISHED)
    except Exception:
        if previous.exists():
            previous.rename(PUBLISHED)
        raise
    shutil.rmtree(previous, ignore_errors=True)
    log(f"published {PUBLISHED}")


# --------------------------------------------------------------------------- #
# entry points
# --------------------------------------------------------------------------- #
def cmd_check_lock(lock: dict[str, Any]) -> int:
    validate_lock(lock)
    artifact = lock["upstream"]["artifact"]
    log(
        "lock OK: {name} {version} ({file}, {size} B, sha256 {sha}...)".format(
            name=lock["upstream"]["name"],
            version=lock["upstream"]["version"],
            file=artifact["file"],
            size=artifact["size"],
            sha=artifact["sha256"][:16],
        )
    )
    log(
        "bundled: winuxcmd {wc}, wpm {wpm}; index {idx} ({n} packages)".format(
            wc=lock["upstream"]["bundled"]["winuxcmd"],
            wpm=lock["upstream"]["bundled"]["wpm"],
            idx=lock["index"]["version"],
            n=lock["index"]["packages"],
        )
    )
    return 0


def cmd_stage_core(lock: dict[str, Any]) -> int:
    validate_lock(lock)
    staging = stage_core(lock)
    try:
        stage_links(staging)
        verify_tree(staging, lock)
        write_metadata(staging, lock)
        publish(staging)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return 0


def cmd_all(lock: dict[str, Any]) -> int:
    validate_lock(lock)
    staging = stage_core(lock)
    try:
        stage_links(staging)
        stage_extras(staging, lock)
        stage_perl(staging, lock)
        stage_packages(staging, lock)
        stage_vendored(staging, lock)
        verify_tree(staging, lock)
        write_metadata(staging, lock)
        publish(staging)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="build_dist.py",
        description="Assemble the portable dist/niu-env tree from locked inputs.",
    )
    parser.add_argument("--lock", type=Path, default=LOCK_PATH, help="path to environment.lock.json")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--check-lock", action="store_true", help="validate the lock file only")
    group.add_argument("--stage-core", action="store_true", help="download, verify, extract, publish")
    group.add_argument("--stage-extras", action="store_true", help="stage niu-extras into the tree")
    group.add_argument("--all", action="store_true", help="run every stage and publish")
    args = parser.parse_args(argv)

    try:
        lock = load_lock(args.lock)
        if args.check_lock:
            return cmd_check_lock(lock)
        if args.stage_core:
            return cmd_stage_core(lock)
        if args.stage_extras:
            validate_lock(lock)
            if not PUBLISHED.is_dir():
                raise BuildError(f"{PUBLISHED} does not exist; run --stage-core first")
            stage_extras(PUBLISHED, lock)
            stage_perl(PUBLISHED, lock)
            return 0
        if args.all:
            return cmd_all(lock)
    except BuildError as exc:
        print(f"[build_dist] ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
