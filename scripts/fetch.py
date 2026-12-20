#!/usr/bin/env python3
"""Resumable downloader for large, slow, or flaky release assets.

The regional GitHub mirrors used by the build have been observed truncating a
transfer mid-flight (the connection stays open but stops delivering). `curl`
alone then hangs until its own timeout. This helper loops: request the missing
byte range, append what arrives, and retry with backoff until the file matches
the expected size - or give up after a bounded number of attempts.

Usage:
    python scripts/fetch.py URL DEST [--size N] [--sha256 HEX] [--attempts N]
"""

from __future__ import annotations

import argparse
import hashlib
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

CHUNK = 1 << 20


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(CHUNK), b""):
            digest.update(block)
    return digest.hexdigest()


def fetch_once(url: str, destination: Path, expected_size: int | None) -> bool:
    """Append the remaining bytes; return True when the file is complete."""
    have = destination.stat().st_size if destination.exists() else 0
    if expected_size is not None and have >= expected_size:
        return True

    request = urllib.request.Request(url)
    if have:
        request.add_header("Range", f"bytes={have}-")
    with urllib.request.urlopen(request, timeout=60) as response:
        mode = "ab" if have and response.status == 206 else "wb"
        if mode == "wb":
            have = 0
        written = have
        with destination.open(mode) as handle:
            while True:
                block = response.read(CHUNK)
                if not block:
                    break
                handle.write(block)
                written += len(block)
                if expected_size is not None and written >= expected_size:
                    break
    size = destination.stat().st_size
    print(f"fetch: {destination.name} {size} bytes", flush=True)
    return expected_size is None or size >= expected_size


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="fetch.py")
    parser.add_argument("url")
    parser.add_argument("destination", type=Path)
    parser.add_argument("--size", type=int, default=None)
    parser.add_argument("--sha256", default=None)
    parser.add_argument("--attempts", type=int, default=40)
    args = parser.parse_args(argv)

    args.destination.parent.mkdir(parents=True, exist_ok=True)
    for attempt in range(1, args.attempts + 1):
        try:
            if fetch_once(args.url, args.destination, args.size):
                break
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as exc:
            print(f"fetch: attempt {attempt} failed: {exc}", flush=True)
            time.sleep(min(2 * attempt, 15))
    else:
        print(f"fetch: gave up after {args.attempts} attempts", file=sys.stderr)
        return 1

    size = args.destination.stat().st_size
    if args.size is not None and size != args.size:
        print(f"fetch: size mismatch: got {size}, expected {args.size}", file=sys.stderr)
        return 1
    if args.sha256 is not None:
        actual = sha256_file(args.destination)
        if actual != args.sha256:
            print(f"fetch: sha256 mismatch: got {actual}", file=sys.stderr)
            return 1
        print(f"fetch: sha256 ok {actual}", flush=True)
    print(f"fetch: complete {args.destination} ({size} bytes)", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
