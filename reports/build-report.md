# Build report — clean rebuild verification

Date: 2026-12-21 (local), tree at `dist/niu-env/`.
Command sequence:

```console
$ rm -rf dist
$ python scripts/build_dist.py --all        # build 1
$ python scripts/verify.py                   # 15 steps, 0 failed, 0 skipped
$ python scripts/build_dist.py --all        # build 2 (determinism check)
```

Both builds were run with the download cache (`downloads/`) populated, so no
network was needed except for the `wpm` package install step (which fetched
`bsdtar`, `zstd`, `openssl`, `zip`, `7zip` from the official index).

## Result

| | |
|---|---|
| files in `dist/niu-env` | 8,808 |
| on-disk size (`du -sh`) | 286 MiB |
| logical size (sum of `stat` sizes) | 2,048,231,635 bytes (1,953 MiB) |
| `niu-env doctor --json` | **27 ok, 0 missing, 0 shadowed, 0 probe_failed** (exit 0) |
| `verify.py` | 15 steps passed, 0 failed, 0 skipped tests |

The logical size exceeds the on-disk size because WinuxCmd ships one 9.6 MB
multi-call binary that appears under ~180 hard-linked names; `du` counts the
inode once.

## Key SHA-256 values (identical in both builds)

| path (under `dist/niu-env/`) | sha256 |
|---|---|
| `niu.exe` | `47b2766435918cd6fb20fbe588defdb5bd79f6e319b1512850680614a5a4b8e8` |
| `niu-env.exe` | `86a6ea131418ea20bcb2e9f3990e2da08fb0d71ed03a89218eefbcb59a3a5b42` |
| `environment.lock.json` | `cd186165afbfc072090c7cd8e76b6ff28eab8d29d00be3847f809c8923dcce19` |
| `winuxcmd/usr/bin/winuxcmd.exe` | `4896d68643dc10019fe2dc34f3b80dc3d7ea24ecdfc127c93bf1f09023fb62ce` |
| `winuxcmd/usr/bin/unzip.exe` | `3dd5389d4821306a153381bde6fd366d5e2d4128035acbe69065e0f59c1940af` |
| `winuxcmd/usr/bin/shasum.exe` | `3dd5389d4821306a153381bde6fd366d5e2d4128035acbe69065e0f59c1940af` |
| `winuxcmd/usr/bin/perl.exe` (forwarder) | `3dd5389d4821306a153381bde6fd366d5e2d4128035acbe69065e0f59c1940af` |
| `winuxcmd/opt/perl/bin/perl.exe` | `766e786466234e2186cbe3e40fc68e99ef1f471c6457084b33bf2c64b08c2e98` |
| `winuxcmd/usr/bin/tar.exe` | `550fc86489a24c0774d3cafbe326c1da01f374521154e9f0b9b77332b48e8b46` |
| `winuxcmd/usr/bin/bsdtar.exe` | `550fc86489a24c0774d3cafbe326c1da01f374521154e9f0b9b77332b48e8b46` |
| `winuxcmd/usr/bin/zstd.exe` | `8076aae03feac7c66b319579e82172eed168deed2a3f25e5e2d3c60f55e84111` |
| `winuxcmd/usr/bin/openssl.exe` | `a84398fc220380f7cf712645091499ab657d419ebc1b0bc434c02409938622bd` |
| `winuxcmd/usr/bin/zip.exe` | `a1d04736b57eeff9bedd8d25e5023f5a460ac4ab03307cb75d78adc29e8d4aa8` |
| `winuxcmd/usr/bin/7z.exe` | `c136b1467d669a725478a6110ebaaab3cb88a3d389dfa688e06173c066b76fcf` |

`unzip.exe`, `shasum.exe` and `perl.exe` are the same `niu-extras.exe` binary
under three invocation names (dispatch is by `argv[0]`), hence the same hash.

Upstream bytes are preserved: `niu.exe` and `winuxcmd.exe` hashes equal the
values pinned in `manifest/environment.lock.json` (and come straight from the
Niubash v1.5.8 tarball).

## What differs between two builds

Exactly one file:

| file | build 1 | build 2 | reason |
|---|---|---|---|
| `build-receipt.json` | `d96c9f93…` | `bb6adaca…` | contains `built_at` (UTC timestamp) |

Everything else — 8,807 files including all binaries, the lock copy, the merged
WPM index and the license texts — is byte-identical across the two builds.

## Tree shape

```
dist/niu-env/
  niu.exe                     upstream, unmodified
  niu-env.exe                 doctor / manifest CLI (this repo)
  environment.lock.json       copy of manifest/environment.lock.json
  build-receipt.json          built_at, upstream/index versions, package list
  LICENSE, README.md          upstream docs
  licenses/                   upstream per-package license texts
  LICENSES/                   merged on Windows (case-insensitive) with licenses/:
                              + niu-env-LICENSE.txt, strawberry-perl-LICENSE.txt
  winuxcmd/
    usr/bin/                  170 applet hard links + 12 binaries
                              + unzip.exe, shasum.exe, perl.exe (forwarders/self)
                              + tar.exe, bsdtar.exe, zstd.exe, unzstd.exe,
                                zstdcat.exe, openssl.exe, zip.exe, 7z.exe, 7za.exe
    opt/perl/                 Strawberry Perl 5.42.3.2 (8,399 files)
    opt/openssl/              OpenSSL 4.0.2 (shim layout)
    opt/gawk/, opt/niugit/    shipped by upstream
    .wpm/indexes/official.json  merged index: 291 official + 2 extras = 293
    .wpm/config.json          wpm state (last index source, region)
```

## Notes

- `curl` is **not** in the tree: the official index's artifact URL for
  8.21.0_7 returns 404 (see `reports/p1-decisions.md`). `doctor` does not
  declare it, so it does not fail the gate; if it were declared, it would be
  reported `shadowed` (resolved to the System32 copy).
- The `wpm` installer writes to `HKCU\Environment\Path` unless `--no-path` is
  passed; `build_dist.py` always passes it, and `doctor` runs with a scrubbed
  environment.
- One earlier clean-build attempt failed inside `stage_packages` because the
  fallback downloader timed out mid-transfer; `download()` now resumes with
  Range requests and retries, and the fallback understands zip artifacts too.
  The two builds recorded above both succeeded end-to-end.
