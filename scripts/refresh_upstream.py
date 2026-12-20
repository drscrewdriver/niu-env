#!/usr/bin/env python3
"""Follow Niubash releases: check for a newer upstream, and re-pin the lock.

`niu-env` is a pinned derivative: `manifest/environment.lock.json` records the
exact Niubash tarball (URL, size, SHA-256), the hashes of the binaries inside
it and the WinuxCmd / wpm versions they report.  This script is the "upgrade"
step for that pin - it does for a new Niubash release what was done by hand
for v1.5.8:

    python scripts/refresh_upstream.py --check        # is there a newer release?
    python scripts/refresh_upstream.py --apply        # re-pin to the latest
    python scripts/refresh_upstream.py --apply --version 1.6.0

What `--apply` does:

1. asks the GitHub API for the release (latest, or the given version);
2. reads the release's own `SHA256SUMS` and takes the expected hash from it;
3. downloads the `win-x64.tar.gz` asset into `downloads/` (resuming a partial
   file when one is there), and verifies size + SHA-256;
4. extracts it to a scratch directory, runs the new `niu.exe --version` to read
   the bundled WinuxCmd / wpm / rubash versions, and hashes the binaries that
   the lock pins;
5. rewrites the `upstream` block of the lock - nothing else: packages, probes
   and self_packages stay as they are;
6. regenerates `manifest/winuxcmd-applets.json` and `manifest/baseline-commands.json`
   from the new tree, because a new WinuxCmd may add or drop applets.

After a successful `--apply` the operator rebuilds and re-verifies:

    python scripts/build_dist.py --all && python scripts/verify.py

The script never publishes anything itself and never edits the live tree.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
LOCK_PATH = REPO / "manifest" / "environment.lock.json"
APPLETS_PATH = REPO / "manifest" / "winuxcmd-applets.json"
BASELINE_PATH = REPO / "manifest" / "baseline-commands.json"
DOWNLOADS = REPO / "downloads"

sys.path.insert(0, str(REPO / "scripts"))
import build_dist  # noqa: E402  (shares download / hash / verify helpers)

API_LATEST = "https://api.github.com/repos/unixwin/niubash/releases/latest"
API_TAG = "https://api.github.com/repos/unixwin/niubash/releases/tags/v{version}"
RELEASES = "https://github.com/unixwin/niubash/releases/download/v{version}"

# Binaries whose hashes the lock pins, and how to find them in the tarball.
PINNED_BINARIES = ["niu.exe", "winuxcmd/usr/bin/winuxcmd.exe"]
# Binaries shipped separately from the multi-call winuxcmd.exe.
SEPARATE_BINARIES = {
    "awk", "bash", "env", "fd", "gawk", "git", "niu-shim", "rg", "sh",
    "winuxcmd", "winuxcmd-shim", "wpm",
}


class RefreshError(RuntimeError):
    pass


def http_json(url: str) -> dict:
    request = urllib.request.Request(url, headers={"User-Agent": "niu-env-refresh", "Accept": "application/vnd.github+json"})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return json.loads(response.read().decode("utf-8"))
    except Exception as exc:  # noqa: BLE001 - surface a readable error
        raise RefreshError(f"cannot read {url}: {exc}") from exc


def release_info(version: str | None) -> dict:
    """Return the release JSON plus the asset names we care about."""
    url = API_LATEST if not version else API_TAG.format(version=version)
    data = http_json(url)
    tag = data.get("tag_name", "")
    resolved = tag[1:] if tag.startswith("v") else tag
    assets = {asset["name"]: asset for asset in data.get("assets", [])}
    tarball = f"niubash-v{resolved}-win-x64.tar.gz"
    if tarball not in assets:
        raise RefreshError(
            f"release {tag} has no {tarball}; assets: {', '.join(sorted(assets)[:8])}…"
        )
    sums = f"niubash-v{resolved}-win-x64.tar.gz.sha256"
    sums_name = "SHA256SUMS" if "SHA256SUMS" in assets else (sums if sums in assets else None)
    if sums_name is None:
        raise RefreshError(f"release {tag} has no SHA256SUMS asset to cross-check against")
    return {
        "version": resolved,
        "tag": tag,
        "published": data.get("published_at"),
        "tarball": assets[tarball],
        "sums": assets[sums_name],
    }


def expected_sha_from_sums(sums_url: str, tarball_name: str) -> str:
    request = urllib.request.Request(sums_url, headers={"User-Agent": "niu-env-refresh"})
    with urllib.request.urlopen(request, timeout=60) as response:
        text = response.read().decode("utf-8", "replace")
    for line in text.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1].lstrip("*") == tarball_name:
            digest = parts[0].lower()
            if len(digest) == 64:
                return digest
    raise RefreshError(f"{tarball_name} not listed in the release's checksum file")


def fetch_asset(url: str, destination: Path, expected_sha: str | None = None) -> None:
    """Download with the resumable helper, then verify."""
    if not destination.is_file() or destination.stat().st_size == 0:
        fetch = REPO / "scripts" / "fetch.py"
        result = subprocess.run(
            [sys.executable, str(fetch), url, str(destination)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if result.returncode != 0:
            raise RefreshError(f"download failed for {url}:\n{result.stdout}\n{result.stderr}")
    if expected_sha is not None:
        actual = build_dist.sha256_file(destination)
        if actual != expected_sha:
            raise RefreshError(
                f"SHA-256 mismatch for {destination.name}: expected {expected_sha}, got {actual}"
            )


def extract_scratch(archive: Path) -> Path:
    scratch = Path(tempfile.mkdtemp(prefix="niu-env-refresh-"))
    with tarfile.open(archive, "r:gz") as tar:
        tar.extractall(path=scratch, filter="tar")
    entries = [entry for entry in scratch.iterdir()]
    if len(entries) != 1 or not entries[0].is_dir():
        shutil.rmtree(scratch, ignore_errors=True)
        raise RefreshError("unexpected tarball layout: no single top-level directory")
    return entries[0]


VERSION_RE = re.compile(r"^\d+(\.\d+)+$")


def _clean_env() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if k not in ("NIU_ROOT", "WINUXCMD_HOME", "WINUXCMD_PATH")}


def read_banner(tree: Path) -> dict[str, str]:
    """Run the new niu.exe --version and parse the component lines.

    Observed v1.5.8 banner:

        Niubash 1.5.8 — bash-compatible shell for Windows, Linux, macOS, and Android
          rubash   git 4baeefabb85c
          winuxcmd WinuxCmd 1.2.9

    The WinuxCmd version is the last version-shaped token on the `winuxcmd`
    line (the line also carries the product name "WinuxCmd"). `wpm --version`
    prints `wpm 0.4.0`; the binary is an applet link, so it is read after the
    links are materialised.
    """
    result = subprocess.run(
        [str(tree / "niu.exe"), "--version"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=_clean_env(),
        cwd=str(tree.parent),
        timeout=120,
    )
    banner = (result.stdout + result.stderr).strip()
    found = {"banner": banner}
    for line in banner.splitlines():
        words = line.split()
        if not words:
            continue
        if words[0] == "winuxcmd":
            versions = [word for word in words[1:] if VERSION_RE.match(word)]
            if versions:
                found["winuxcmd"] = versions[-1]
        if words[0] == "rubash":
            found["rubash_git"] = words[-1]
    return found


def read_wpm_version(tree: Path) -> str | None:
    """`wpm --version` -> the version token, after applet links exist."""
    env = _clean_env()
    env["NIU_ROOT"] = str(tree / "winuxcmd")
    env["WINUXCMD_HOME"] = str(tree / "winuxcmd")
    wpm = tree / "winuxcmd" / "usr" / "bin" / "wpm.exe"
    if not wpm.is_file():
        return None
    result = subprocess.run(
        [str(wpm), "--version"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        cwd=str(tree.parent),
        timeout=120,
    )
    for token in (result.stdout + result.stderr).split():
        if VERSION_RE.match(token):
            return token
    return None


def tree_applets(tree: Path) -> list[str]:
    """Materialise the applet links in the scratch tree and list the applets."""
    env = {k: v for k, v in os.environ.items() if k not in ("NIU_ROOT", "WINUXCMD_HOME", "WINUXCMD_PATH")}
    env["NIU_ROOT"] = str(tree / "winuxcmd")
    env["WINUXCMD_HOME"] = str(tree / "winuxcmd")
    subprocess.run(
        [str(tree / "niu.exe"), "-lc", "true"],
        capture_output=True,
        env=env,
        cwd=str(tree.parent),
        timeout=180,
    )
    names = set()
    for path in (tree / "winuxcmd" / "usr" / "bin").iterdir():
        if not path.is_file():
            continue
        name = path.name
        if name.endswith(".exe"):
            names.add(name[:-4].lower())
    return sorted(names)


def refreshed_upstream(lock: dict, info: dict, tree: Path, banner: dict) -> dict:
    upstream = dict(lock["upstream"])
    tarball = info["tarball"]
    upstream["version"] = info["version"]
    upstream["release_url"] = f"https://github.com/unixwin/niubash/releases/tag/{info['tag']}"
    upstream["published"] = info["published"]
    upstream["checksums_source"] = info["sums"]["browser_download_url"]
    upstream["artifact"] = {
        **upstream.get("artifact", {}),
        "file": tarball["name"],
        "url": tarball["browser_download_url"],
        "sha256": build_dist.sha256_file(DOWNLOADS / tarball["name"]),
        "size": tarball["size"],
    }
    previous_notes = {
        entry["path"]: entry.get("note")
        for entry in upstream.get("binaries", [])
        if entry.get("note")
    }
    binaries = []
    for relative in PINNED_BINARIES:
        path = tree / relative
        if not path.is_file():
            raise RefreshError(f"expected binary missing from the new tarball: {relative}")
        entry = {
            "path": relative,
            "sha256": build_dist.sha256_file(path),
            "size": path.stat().st_size,
        }
        if relative in previous_notes:
            entry["note"] = previous_notes[relative]
        binaries.append(entry)
    upstream["binaries"] = binaries
    bundled = dict(upstream.get("bundled", {}))
    for key in ("winuxcmd", "wpm", "rubash_git"):
        if key in banner:
            bundled[key] = banner[key]
    upstream["bundled"] = bundled
    return upstream


def write_applet_manifests(tree: Path, version: str, winuxcmd_version: str) -> tuple[int, int]:
    """Rewrite the two generated command manifests from the new tree.

    Same shape as the hand-generated originals: `source`, `generated_at`,
    `count`, `applets`, `separate_binaries` / `baseline`.
    """
    import datetime

    names = tree_applets(tree)
    applets = [name for name in names if name not in SEPARATE_BINARIES]
    today = datetime.date.today().isoformat()
    APPLETS_PATH.write_text(
        json.dumps(
            {
                "source": f"dist/niu-env/winuxcmd/usr/bin (WinuxCmd {winuxcmd_version}, Niubash v{version})",
                "generated_at": today,
                "count": len(applets),
                "applets": applets,
                "separate_binaries": [name for name in names if name in SEPARATE_BINARIES],
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    BASELINE_PATH.write_text(
        json.dumps(
            {
                "source": "manifest/winuxcmd-applets.json + niu-env additions",
                "generated_at": today,
                "baseline": sorted(set(applets) | SEPARATE_BINARIES),
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return len(applets), len(names)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="refresh_upstream.py")
    parser.add_argument("--check", action="store_true", help="only report whether the lock is behind the latest release")
    parser.add_argument("--apply", action="store_true", help="re-pin the lock to the latest (or --version) release")
    parser.add_argument("--version", default=None, help="specific Niubash version to pin (default: latest)")
    args = parser.parse_args(argv)

    if not args.check and not args.apply:
        parser.error("one of --check or --apply is required")

    lock = json.loads(LOCK_PATH.read_text(encoding="utf-8"))
    current = lock["upstream"]["version"]

    try:
        info = release_info(args.version)
        newest = info["version"]
        print(f"refresh_upstream: lock pins {current}; latest release is {newest}")
        if args.check:
            if newest == current:
                print("refresh_upstream: up to date")
                return 0
            print(f"refresh_upstream: update available: {current} -> {newest}")
            return 1

        if newest == current and not args.version:
            print("refresh_upstream: already at the latest release; nothing to do")
            return 0

        DOWNLOADS.mkdir(parents=True, exist_ok=True)
        tarball = info["tarball"]
        destination = DOWNLOADS / tarball["name"]
        print(f"refresh_upstream: fetching {tarball['name']} ({tarball['size']} bytes)")
        expected = expected_sha_from_sums(info["sums"]["browser_download_url"], tarball["name"])
        fetch_asset(tarball["browser_download_url"], destination, expected)
        if destination.stat().st_size != tarball["size"]:
            raise RefreshError(
                f"size mismatch for {destination.name}: got {destination.stat().st_size}, release says {tarball['size']}"
            )

        tree = extract_scratch(destination)
        try:
            banner = read_banner(tree)
            print(f"refresh_upstream: new banner: {banner.get('banner', '').splitlines()[0]}")
            # Materialise the applet links first: `wpm` only exists as a link
            # once niu has launched in the new tree.
            applet_count, name_count = write_applet_manifests(
                tree, info["version"], banner.get("winuxcmd", "?")
            )
            wpm_version = read_wpm_version(tree)
            if wpm_version:
                banner["wpm"] = wpm_version
            lock["upstream"] = refreshed_upstream(lock, info, tree, banner)
            print(f"refresh_upstream: applets={applet_count} binaries={name_count}")
        finally:
            shutil.rmtree(tree.parent, ignore_errors=True)

        LOCK_PATH.write_text(json.dumps(lock, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"refresh_upstream: lock re-pinned to {newest}")
        print("refresh_upstream: next: python scripts/build_dist.py --all && python scripts/verify.py")
        return 0
    except RefreshError as exc:
        print(f"refresh_upstream: ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
