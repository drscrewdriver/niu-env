#!/usr/bin/env python3
"""Parallel ranged downloader for large release assets.

The release CDN used by the build throttles a *single* connection hard enough
that a 300 MB asset takes tens of hours, while several connections in parallel
multiply the throughput. This script splits the file into ranges, fetches them
concurrently, stitches them in order, and then verifies size and SHA-256.

Unlike `fetch.py` (sequential, resumable, one connection), this one is for the
first fetch of a large artifact on a throttled link.

Usage:
    python scripts/fetch_parallel.py URL DEST --size N [--sha256 HEX] \
        [--connections 12] [--chunk 8388608]
"""

from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

DEFAULT_CHUNK = 8 * 1024 * 1024
ATTEMPTS = 12


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def fetch_range(url: str, start: int, end: int, destination: Path) -> int:
    """Fetch one inclusive byte range, retrying on transient failures."""
    expected = end - start + 1
    for attempt in range(1, ATTEMPTS + 1):
        have = destination.stat().st_size if destination.exists() else 0
        if have >= expected:
            return expected
        request = urllib.request.Request(url)
        request.add_header("Range", f"bytes={start + have}-{end}")
        try:
            with urllib.request.urlopen(request, timeout=90) as response:
                mode = "ab" if have and response.status == 206 else "wb"
                if mode == "wb":
                    have = 0
                with destination.open(mode) as handle:
                    while True:
                        block = response.read(1 << 16)
                        if not block:
                            break
                        handle.write(block)
                        have += len(block)
                        if have >= expected:
                            break
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as exc:
            print(f"range {start}-{end}: attempt {attempt} failed: {exc}", flush=True)
            time.sleep(min(2 * attempt, 10))
            continue
        if destination.stat().st_size >= expected:
            return expected
    raise RuntimeError(f"range {start}-{end} did not complete after {ATTEMPTS} attempts")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="fetch_parallel.py")
    parser.add_argument("url")
    parser.add_argument("destination", type=Path)
    parser.add_argument("--size", type=int, required=True)
    parser.add_argument("--sha256", default=None)
    parser.add_argument("--connections", type=int, default=12)
    parser.add_argument("--chunk", type=int, default=DEFAULT_CHUNK)
    args = parser.parse_args(argv)

    args.destination.parent.mkdir(parents=True, exist_ok=True)
    parts_dir = args.destination.with_suffix(args.destination.suffix + ".parts")
    parts_dir.mkdir(parents=True, exist_ok=True)

    ranges = []
    start = 0
    while start < args.size:
        end = min(start + args.chunk, args.size) - 1
        ranges.append((start, end))
        start = end + 1
    print(f"fetch_parallel: {len(ranges)} ranges over {args.connections} connections", flush=True)

    def task(index_range):
        index, (start, end) = index_range
        part = parts_dir / f"{index:05d}.part"
        fetch_range(args.url, start, end, part)
        return part

    started = time.time()
    parts: list[Path] = [None] * len(ranges)  # type: ignore[list-item]
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.connections) as pool:
        futures = {pool.submit(task, item): item[0] for item in enumerate(ranges)}
        done = 0
        for future in concurrent.futures.as_completed(futures):
            index = futures[future]
            parts[index] = future.result()
            done += 1
            elapsed = max(time.time() - started, 1)
            print(f"fetch_parallel: {done}/{len(ranges)} ranges ({elapsed:.0f}s)", flush=True)

    with args.destination.open("wb") as out:
        for part in parts:
            with part.open("rb") as handle:
                for block in iter(lambda: handle.read(1 << 20), b""):
                    out.write(block)

    size = args.destination.stat().st_size
    if size != args.size:
        print(f"fetch_parallel: size mismatch {size} != {args.size}", file=sys.stderr)
        return 1
    if args.sha256:
        actual = sha256_file(args.destination)
        if actual != args.sha256:
            print(f"fetch_parallel: sha256 mismatch {actual}", file=sys.stderr)
            return 1
        print(f"fetch_parallel: sha256 ok {actual}", flush=True)
    for part in parts:
        try:
            part.unlink()
        except OSError:
            pass
    try:
        parts_dir.rmdir()
    except OSError:
        pass
    print(f"fetch_parallel: complete {args.destination} ({size} bytes)", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
