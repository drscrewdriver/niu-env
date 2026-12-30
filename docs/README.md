# niu-env — a portable Niubash tree with the missing Unix commands filled in

`niu-env` takes the upstream **Niubash** release byte-for-byte, adds a small
set of commands it does not ship, and verifies that everything resolves inside
one self-contained directory. Nothing is installed globally: no system PATH
changes, no registry writes, no user-profile files.

```
dist/niu-env/
  niu.exe                  upstream Niubash 1.5.8 (unmodified)
  niu-env.exe              doctor / manifest CLI
  environment.lock.json    the exact versions, URLs, SHA-256s and licenses
  winuxcmd/                WinuxCmd 1.2.9 + added commands
```

## Quick start

```console
$ dist/niu-env/niu.exe -lc 'grep foo file | sort | uniq -c'   # use the tree's shell
$ dist/niu-env/niu-env.exe doctor                              # verify the tree
$ dist/niu-env/niu-env.exe doctor --json                       # machine-readable
$ dist/niu-env/niu-env.exe manifest                            # what is pinned
```

`niu.exe` automatically puts its own `winuxcmd/usr/bin` on the shell's `PATH`,
so every command below works inside `niu -lc` without further setup.

**Important:** `niu.exe` derives its WinuxCmd root from its own location, but it
honours an inherited `NIU_ROOT` / `WINUXCMD_HOME`. If you launch it from a
shell that already exports those (an installed Niubash does), clear them first:

```console
$ env -u NIU_ROOT -u WINUXCMD_HOME -u WINUXCMD_PATH dist/niu-env/niu.exe -lc '...'
```

`niu-env doctor` always clears them for its probes, so it reports what *this*
tree provides, not what an installed Niubash provides.

## Use it on another Windows machine

Every release publishes the complete, ready-to-run tree as
`niu-env-<version>-portable.tar.gz` (about 95 MB, the 286 MiB tree with the
WinuxCmd hard links preserved). The other machine needs no Rust, no Python and
no build step — only the `tar.exe` that ships with Windows 10 1803+.

One command, default location `%LOCALAPPDATA%\Programs\niu-env`:

```powershell
irm https://github.com/drscrewdriver/niu-env/releases/latest/download/install.ps1 | iex
```

To put the tree's `niu.exe` / `niu-env.exe` on the user PATH as well (new
terminals only; nothing machine-wide is touched):

```powershell
irm https://github.com/drscrewdriver/niu-env/releases/latest/download/install.ps1 -OutFile install.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1 -AddToPath
```

If GitHub release downloads are blocked or slow on your network, fetch the
assets through a GitHub proxy first. For example:

```powershell
$base = 'https://gh-proxy.org/https://github.com/drscrewdriver/niu-env/releases/download/v0.1.0'
curl.exe -fsSL "$base/install.ps1" -o install.ps1
curl.exe -fsSL "$base/SHA256SUMS" -o SHA256SUMS
curl.exe -fsSL "$base/niu-env-0.1.0-portable.tar.gz" -o niu-env-0.1.0-portable.tar.gz
powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1 -ArchivePath .\niu-env-0.1.0-portable.tar.gz -AddToPath
```

The installer still verifies the archive's SHA-256 against the downloaded
`SHA256SUMS`, runs `niu-env doctor` on the extracted tree, and swaps it into
place. The mirror is only a transport; use any release-asset proxy you trust.

The installer downloads the archive and `SHA256SUMS`, verifies the SHA-256,
extracts into a staging directory beside the target, runs `niu-env doctor`
there, and only then swaps the tree into place (the previous install is kept as
a `.bak-*` directory until the swap succeeds and restored on failure). Other
switches: `-Version 0.1.0`, `-InstallDir D:\tools\niu-env`,
`-ArchivePath .\niu-env-0.1.0-portable.tar.gz` (offline; `SHA256SUMS` is read
from the same directory).

Manual equivalent:

```console
$ tar -xzf niu-env-0.1.0-portable.tar.gz -C D:\tools
$ D:\tools\niu-env\niu-env.exe doctor
```

Then point a shell at `D:\tools\niu-env\niu.exe` (or put the directory on
PATH) and `niu -lc 'unzip --help; perl -v; shasum -a 256 README.md'` works with no
other tools installed. `tar`/`bsdtar` is the way to unpack: zip stores no hard
links, so a zip of the tree would blow up from 95 MB to over 1 GiB.

## What is in the tree

| Group | Commands | Source |
|---|---|---|
| Stream processing | `grep` `sed` `awk` `gawk` `cut` `tr` `sort` `uniq` `wc` `head` `tail` `find` `xargs` | WinuxCmd 1.2.9 applets (hard links to `winuxcmd.exe`) |
| Digests | `sha1sum` `sha256sum` `b2sum` `base64` … | WinuxCmd applets |
| Shells / dev | `bash` `sh` `git` `rg` `fd` | shipped in the upstream tarball |
| **Added: `shasum`** | SHA-1/224/256/384/512 of files or stdin | `niu-extras` (this repo, MIT) |
| **Added: `unzip`** | list / test / extract / pipe zip archives | `niu-extras` (this repo, MIT) |
| **Added: `perl`** | Strawberry Perl 5.42.3.2 | `winuxcmd/opt/perl/` + forwarder |
| **Added: `tar`/`bsdtar`** | bsdtar 3.8.1 | official WPM index (P0) |
| P1 (installed) | `zstd` `unzstd` `zstdcat` · `openssl` · `zip` · `7z` `7za` | official WPM index |

`niu-env doctor` checks all 27 of these: resolve inside the tree → run →
pass a probe.

## `shasum` semantics

```
shasum [-a 1|224|256|384|512] [-b|-t] [--tag] [FILE]...
```

- Default algorithm is **SHA-1** (like Perl's `shasum`); `-a` selects
  `1`, `224`, `256`, `384`, `512`. `sha1sum` / `sha256sum` / `sha512sum`
  invocation names pick a default when the same binary is linked under them.
- Output: `<hex>  <name>` (two spaces); with `-b` the marker becomes `*`
  (`<hex> *<name>`). `--tag` prints `SHA256 (name) = <hex>`.
- No operands, or `-`, reads stdin and prints `-` as the name.
- Files are streamed in 64 KiB blocks; binary-safe (no encoding conversion).
- A missing or unreadable file prints `<stem>: <name>: <error>` on stderr,
  the remaining operands are still hashed, and the exit code is **1**.
- Exit codes: `0` all hashed, `1` some file failed, `2` usage error.
- `-b`/`-t` are accepted for compatibility; Windows has no text mode, so both
  read the same bytes (only the output marker differs).

## `unzip` semantics

```
unzip [-l] [-t] [-q] [-o] [-d DIR] archive[.zip] [entry ...]
unzip -p archive entry ...
unzip --help | --version
```

Supported:

- `-l` list (length, date, time, name; totals)
- `-t` test every entry (CRC verified by reading it through)
- `-d DIR` extract into `DIR` (created if missing); default is `.`
- `-q` quiet; `-o` overwrite existing files
- `-p` write named entries to stdout, binary-safe
- entry selection: exact name, directory prefix (`nested`), or `*.ext`
- archive operand without `.zip` is tried as `<name>.zip` too
- stored and deflate entries, zip64, UTF-8 names, nested directories

Safety rules (not optional):

- **No silent overwrite.** Without `-o`, the whole run is planned first; if
  *any* target already exists the command exits 1 and writes **nothing**.
- **No path escape.** An entry that is absolute, has a drive prefix (`C:`), a
  UNC path, a NUL, or `..` components (either slash) is rejected; the run
  fails before anything is written.
- **No unsupported decode.** Encrypted entries and bzip2/zstd-compressed
  entries are detected during the same preflight and refused with a clear
  message pointing at `7z`.
- Unknown options exit **2** with the list of supported ones.

Not supported (by design, see `docs/dependencies.md`): password-protected
archives, bzip2/zstd compression inside a zip, split archives. Use `7z` from
the tree for those.

Exit codes: `0` success, `1` failure (bad archive, conflict, rejected entry,
CRC error), `2` usage error.

## `perl`

- Distribution: **Strawberry Perl 5.42.3.2 portable** (official GitHub release
  `SP_54232_64bit`, artifact `strawberry-perl-5.42.3.2-64bit-portable.zip`,
  304,799,903 bytes, SHA-256 `102f1c85d0b12e3e03931e07bf755a12d556726fac2f1a5f18f64f09f74f1cca`).
- Only the `perl/` subtree of the archive is shipped (the interpreter, `lib`,
  `site`, `vendor` — 8,399 files) under `winuxcmd/opt/perl/`.
- `winuxcmd/usr/bin/perl.exe` is a forwarder (the `perl` mode of
  `niu-extras.exe`) that starts `winuxcmd/opt/perl/bin/perl.exe` with the same
  arguments and exit code. If the runtime is missing it says so and exits 1.
- License: same terms as Perl 5 (`GPL-1.0-or-later OR Artistic-1.0-Perl`); the
  Strawberry Perl license text is in `docs/licenses/strawberry-perl-LICENSE.txt`
  and copied into the tree's `LICENSES/`.
- Works: `perl -v`, `perl -e`, `-M`, `perl -pi -e 's/.../.../g' file` in place,
  paths with spaces and non-ASCII characters.

## Licenses

Every package in `manifest/environment.lock.json` carries its license and
artifact SHA-256. Texts live in `docs/licenses/` and are copied into the tree's
`LICENSES/` at build time. See `docs/licenses/README.md` for the table.

## Verification without a full PATH

`niu-env doctor` launches `dist/niu-env/niu.exe -lc <probe>` with:

- `PATH` reduced to `%SystemRoot%\System32;%SystemRoot%`;
- `NIU_ROOT`, `WINUXCMD_HOME`, `WINUXCMD_PATH`, `HOME`, `USERPROFILE` removed
  and `HOME`/`USERPROFILE` pointed at an empty temporary directory.

The same isolation can be reproduced by hand:

```console
$ env -u NIU_ROOT -u WINUXCMD_HOME -u WINUXCMD_PATH \
    PATH='C:\Windows\System32;C:\Windows' \
    dist/niu-env/niu.exe -lc 'command -v grep; command -v unzip; command -v perl; command -v shasum'
```

Each must print a path under `dist/niu-env/winuxcmd/usr/bin`.

Note: `niu.exe` rebuilds `PATH` from the Windows registry on start, so the
parent's `PATH` is not what isolates the run — what matters is that the tree's
directories are injected first. `doctor` checks the *resolved path* of every
command, which is why a host `tar.exe` or `curl.exe` would be reported as
`shadowed` instead of silently accepted.

## Building from source

Build-time requirements: **Python 3.13**, **Rust stable (MSVC toolchain)**, and
for the ranking pipeline **Node 22**. None of them is needed at run time.

```console
$ cargo build --release --workspace
$ python scripts/build_dist.py --all          # download, verify, assemble, publish
$ python scripts/verify.py                    # cargo test + build + e2e + doctor
```

`build_dist.py` stages: `--check-lock`, `--stage-core` (download + SHA-256 +
extract upstream + `wpm links rebuild`), `--stage-extras` (our binaries, Perl,
merged index), `--all` (everything, then publish). It is atomic: the tree is
assembled in `dist/niu-env-core-*` and swapped in at the end; a failed build
leaves the previous `dist/niu-env` untouched and removes its staging directory.

To cut a release after `cargo build --release --workspace` and a clean
`python scripts/build_dist.py --all`:

```console
$ python scripts/package_release.py --version 0.1.0   # all artifacts -> releases/v0.1.0/
$ gh release create v0.1.0 releases/v0.1.0/* --notes-file releases/v0.1.0/RELEASE-NOTES.md
```

`package_release.py` also runs `scripts/package_portable.py`, which checks the
tree with `doctor`, then writes `niu-env-<version>-portable.tar.gz` with
hard-link entries and a stable gzip mtime (the same tree produces the same
archive). It copies `install.ps1` next to the artifacts, then writes
`SHA256SUMS` last. A tag `v<version>` must exist first.

Downloads are cached in `downloads/`; delete that directory to force a fresh
fetch. `scripts/fetch_parallel.py` exists for large assets on throttled links
(the 304 MB Perl archive took ~10 minutes with 24 parallel ranges).

## Upgrading with Niubash

`niu-env` is a *pinned* derivative, not a fork: the upstream tarball is used
byte-for-byte, so following a new Niubash release is a re-pin plus a rebuild,
not a merge. `scripts/refresh_upstream.py` performs the re-pin:

```console
$ python scripts/refresh_upstream.py --check     # exit 0 = up to date, 1 = newer release exists
$ python scripts/refresh_upstream.py --apply     # re-pin to the latest release (or --version 1.6.0)
$ python scripts/build_dist.py --all             # rebuild the tree from the new pin
$ python scripts/verify.py                       # cargo test + build + e2e + doctor
```

What `--apply` rewrites in `manifest/environment.lock.json` - and nothing else:

| field | source |
|---|---|
| `upstream.version`, `release_url`, `published` | the GitHub release |
| `upstream.artifact.{file,url,size}` | the `win-x64.tar.gz` asset |
| `upstream.artifact.sha256` | the release's own `SHA256SUMS`, then re-checked against the downloaded bytes |
| `upstream.binaries[].{sha256,size}` | hashed from the extracted tarball (`niu.exe`, `winuxcmd.exe`) |
| `upstream.bundled.{winuxcmd,wpm,rubash_git}` | read from the new `niu.exe --version` and `wpm --version` |

It also regenerates `manifest/winuxcmd-applets.json` and
`manifest/baseline-commands.json` from the new tree, because a WinuxCmd update
may add or drop applets. `packages`, `self_packages`, `commands` and
`environment` are left untouched: adding or removing a declared command is a
deliberate edit, not something a refresh decides.

What a refresh does **not** do for you:

- a new WinuxCmd may change the applet surface - `doctor` then reports a
  declared command as `missing` and `tests/e2e/test_baseline.py` names it;
- a new Niubash may change the `niu` contract this tree relies on (`NIU_ROOT`
  self-location, `wpm --root/--no-path`, the `--version` banner shape). The
  refresh script parses the banner and fails loudly when `winuxcmd` is absent
  from it; everything else is caught by `verify.py`;
- the official WPM index snapshot is **not** refreshed automatically - it stays
  the pinned `official-2026-12.18-cn` until someone deliberately replaces
  `manifest/index/official-….json` and its `snapshot_sha256` in the lock.

To roll back an upgrade, restore the previous lock (e.g. `git checkout --
manifest/environment.lock.json manifest/winuxcmd-applets.json`) and rebuild.

## Size

On disk the tree is **≈286 MiB** (Perl is ~300 MB uncompressed; the WinuxCmd
applets are one 9.6 MB binary under ~180 hard links). The logical sum of file
sizes is ≈1.95 GiB because of those hard links. This exceeds the 300 MB mark
only marginally; budget ~300 MiB for a deployment copy (a plain copy that does
not preserve hard links will use the larger logical size).

## Rollback

The build never edits a published tree in place. To go back to a previous
version:

1. keep a copy of the previous `dist/niu-env` (or simply rebuild the previous
   commit: `python scripts/build_dist.py --all`), and
2. replace the directory: rename the current `dist/niu-env` aside and move the
   previous one into place.

If a build fails mid-way, `dist/niu-env` is still the previous good tree (the
staging directory is deleted). `python scripts/verify.py` confirms a tree is
healthy before you switch to it.

## The command ranking (why the P1 packages are what they are)

`tools/rank/extract.mjs` reads local DSH session logs and writes raw commands to
`%TEMP%/niu-env-rank/` (never into the repo); `tools/rank/analyze.py` turns
them into `reports/command-ranking-<date>.{json,md}` with three views and a
transparent score. See `reports/method.md` for the methodology and
`reports/p1-decisions.md` for the adopt/defer/reject table.

## Layout of this repository

```
crates/niu-extras/     unzip, shasum, perl-forwarder (one binary, argv[0] dispatch)
crates/niu-env-cli/    niu-env.exe: doctor, manifest, --version
manifest/              environment.lock.json, extras.wpm.json, index snapshot
scripts/               build_dist.py, merge_index.py, verify.py, fetch*.py,
                       package_release.py, package_portable.py, install.ps1
tools/rank/            extract.mjs, analyze.py, shell_parse.py
tests/e2e/             baseline, shasum, unzip, perl, dist, failures
tests/rank/            test_parser.py, test_score.py
reports/               command-ranking-2026-12-20.{json,md}, method.md,
                       p1-decisions.md, build-report.md, verify.log
docs/                  wpm-mode.md, dependencies.md, licenses/
```
