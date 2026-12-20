# WPM mode — how the portable tree gets its extra commands

Measured on 2026-12-20 against **Niubash v1.5.8** (portable `win-x64` tarball,
`sha256 256bd2f3a3f2ce9c6abfd2fa85f099ec02ac3bc17cfa4bc2ad7a0c50cedbac61`)
carrying **WinuxCmd 1.2.9** and **wpm 0.4.0**.

All probes ran in a throwaway directory (`$TEMP/niu-env-wpm-probe/`) so the
real `%LOCALAPPDATA%\Niubash` install and the user profile were never the
subject of the experiment. Everything below is reproducible from the tarball.

## 1. What the portable tarball actually contains

```
niubash-v1.5.8-win-x64/
  niu.exe                      16,843,264 B   sha256 47b27664…4b8e8
  winuxcmd/usr/bin/winuxcmd.exe 9,651,200 B   sha256 4896d686…3fb62ce
  winuxcmd/usr/bin/wpm.exe      9,651,200 B   (byte-identical to winuxcmd.exe)
  winuxcmd/usr/bin/activate-winuxcmd.sh
  winuxcmd/{bin,opt,usr,etc,dev,tmp,var}
  licenses/                    per-package license texts (8 entries)
```

`winuxcmd/usr/bin` ships **12 real files**, not 178: `awk.exe`, `bash.exe`,
`env.exe`, `fd.exe`, `gawk.exe`, `git.exe`, `niu-shim.exe`, `rg.exe`, `sh.exe`,
`winuxcmd.exe`, `winuxcmd-shim.exe`, `activate-winuxcmd.sh`.
The 178-applet surface is materialised as **hard links** to the multi-call
`winuxcmd.exe` (link count 177 on each applet after activation).

> Consequence for `build_dist.py`: an extraction that only copies the archive
> leaves the tree *without* `grep`, `sed`, `ls`, … The links must be created
> (either by running `activate-winuxcmd.sh`, or by `wpm links rebuild`).

## 2. Root resolution — `NIU_ROOT` is derived, not inherited

`niu.exe` self-locates its WinuxCmd root from its own directory:

| Launch | `NIU_ROOT` inside `-lc` |
|---|---|
| `env -u NIU_ROOT … ./niu.exe -lc` | `<portable>/winuxcmd` ✅ |
| inherited `NIU_ROOT` from the parent process | **the inherited value** ❌ |

So a portable tree is *not* immune to an installed Niubash: if the launching
environment already exports `NIU_ROOT` / `WINUXCMD_HOME` (the DSH shell tool
does), the portable `niu.exe` will use the installed `winuxcmd` instead of its
own sibling. `build_dist.py` and `doctor` therefore **must** launch the tree
with `NIU_ROOT`, `WINUXCMD_HOME` and `WINUXCMD_PATH` unset (or explicitly
pointed at the tree). `niu-env doctor` clears them before every probe.

## 3. `wpm` — measured behaviour

`wpm 0.4.0` is a subcommand of the multi-call `winuxcmd.exe`; it takes a global
`--root <dir>` **before** the subcommand:

```console
$ wpm --root <dir> index status
WPM index
  root: <dir>
  local: <dir>\.wpm\indexes\official.json
  fallback: builtin
  version: official-2026.12.18-cn
  packages: 291
```

| Behaviour | Measured result |
|---|---|
| Index location | `<root>/.wpm/indexes/official.json` (single winning index) |
| Index config | `<root>/.wpm/config.json` — `preferred_source`, `region`, `user_sources[]` |
| Index size / packages | 473.7 KiB, **291 packages** (`official-2026.12.18-cn`) |
| Default source chain | `official-github-raw` → `official-jsdelivr` → `official-cn` (regional mirror), retried automatically |
| Staging | `<root>/.wpm/staging/<package>/` |
| Install target | `<root>/usr/bin/<command>.exe` **plus** hard links in `<root>/bin/<command>.exe` |
| `--dry-run` | prints the planned copies and stops before writing |
| `--no-path` | **required**: without it `wpm` appends `<root>\bin` to `HKCU\Environment\Path` (verified — the experiment polluted the real user PATH and had to be rolled back) |
| `--force` | needed when a destination already exists but is not wpm-managed |
| `wpm links rebuild --root <root>` | recreates the 178 applet links; reports `created / unchanged / stale_removed / failed`; adds `<root>\bin` to PATH **only** when `--path` is passed |
| `wpm source add <name> <url>` | writes a `user_sources[]` entry (`priority`, `region: custom`); `file:///` URLs are accepted |

### Package metadata schema (index `schema: 1`)

```jsonc
{"name": "...", "version": "...", "kind": "external|alias|bundle",
 "category": "...", "commands": ["..."], "description": "...",
 "license": "...", "homepage": "...", "alias_of": "...",
 "update": {"mode": "manual|..."},
 "artifacts": {
   "windows-x64": {
     "type": "exe|zip",
     "layout": "shim",              // optional: unpack under opt/<name>/
     "urls": ["<mirror>", "<origin>"],
     "sha256": "...", "size": 1234,
     "files": [{"from": "zip/inner.exe", "to": "cmd.exe"}]
   }}}
```

`layout: "shim"` packages (e.g. `bzip2`, `xz`, `openssl`) unpack into
`winuxcmd/opt/<name>/` and expose the entry point through a forwarder in
`usr/bin`; flat packages (`bsdtar`, `jq`, `7zip`, `gzip`, `zstd`) drop the
`.exe` straight into `usr/bin`.

## 4. What the official index does **not** have

The three commands R2 requires are absent from all 291 official packages:

```console
$ wpm search unzip     # → only bzip2/… loosely matched, no `unzip` package
$ wpm search shasum    # → no packages matched 'shasum'
$ wpm search perl      # → no perl package (only index-only autoconf/automake
                       #    placeholders that themselves need perl)
```

Present and installable, relevant to P0/P1: `bsdtar 3.8.1` (provides `bsdtar`
+ `tar`), `jq 1.8.2`, `zip 3.0`, `7zip 9.20`, `gzip 1.3.12`, `xz 5.8.3`,
`bzip2 1.0.8.0`, `zstd 1.5.7`, `openssl 4.0.2`.

## 5. Decision for `niu-env`

1. **Use `wpm` as the installer for official packages**, always with
   `--root <dist>/niu-env/winuxcmd` and **`--no-path`**. This keeps the
   portable tree self-contained and never touches `HKCU\Environment`.
2. **Do not rely on `wpm` for the three gap commands.** `shasum` and `unzip`
   are shipped by `niu-extras` (copied into `winuxcmd/usr/bin/` by the build);
   `perl` is a vendored runtime laid out under `winuxcmd/opt/perl/` with a
   forwarder in `usr/bin` — the same `shim` layout `wpm` itself uses, so the
   tree stays consistent.
3. **Merge the index ourselves.** `wpm` honours exactly one winning index, so
   `scripts/merge_index.py` takes the official snapshot as the base and
   appends the `extras.wpm.json` entries; it refuses to shadow an official
   name and asserts the official package count.
4. **Always run `wpm links rebuild --root <root>`** after staging so the
   applet hard links exist; without `--path` it will not modify the user PATH.
5. **`doctor` must neutralise `NIU_ROOT`/`WINUXCMD_HOME`/`WINUXCMD_PATH`** and
   restrict `PATH` to `%SystemRoot%\System32;%SystemRoot%` before probing —
   otherwise an installed Niubash silently satisfies the checks.

## 6. Reproducing the probe

```console
$ mkdir -p "$TEMP/niu-env-wpm-probe" && cd "$TEMP/niu-env-wpm-probe"
$ curl -sSLO https://github.com/unixwin/niubash/releases/download/v1.5.8/niubash-v1.5.8-win-x64.tar.gz
$ sha256sum niubash-v1.5.8-win-x64.tar.gz     # 256bd2f3…d4e7d5
$ tar -xzf niubash-v1.5.8-win-x64.tar.gz && cd niubash-v1.5.8-win-x64
$ env -u NIU_ROOT -u WINUXCMD_HOME -u WINUXCMD_PATH ./niu.exe -lc \
    'wpm --root "$NIU_ROOT" index update && wpm --root "$NIU_ROOT" index status'
$ env -u NIU_ROOT -u WINUXCMD_HOME -u WINUXCMD_PATH ./niu.exe -lc \
    'wpm links rebuild --root "$NIU_ROOT"'
```

No step above writes to `%LOCALAPPDATA%\Niubash`, the user profile, or the
user PATH.
