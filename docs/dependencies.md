# Dependencies — what is used and why

`niu-env` ships a hash-locked portable tree. Every crate below is pinned to an
**exact** version (`=x.y.z`) so a rebuild produces the same binary behaviour;
`Cargo.lock` is committed and the release build is checked against it.

## `crates/niu-extras`

| Crate | Version | Why this one |
|---|---|---|
| `sha1` | `=0.10.7` | RustCrypto; `shasum` defaults to SHA-1, and the same API family covers the SHA-2 variants |
| `sha2` | `=0.10.9` | RustCrypto; SHA-224/256/384/512 in one crate |
| `zip` | `=2.6.1` | Pure-Rust zip reader; needed for `-l`, `-t`, `-p` and extraction |

### Why `zip` uses `default-features = false, features = ["deflate", "time"]`

The default feature set pulls `bzip2` and `zstd`, whose `*-sys` crates compile C
sources through `cc` and therefore require MSVC `cl.exe` (or a mingw toolchain)
on the build machine. That is an avoidable build dependency for a tool that must
be buildable on a plain Windows box:

- `deflate` covers everything `Info-ZIP` produces by default (method 8) and what
  Windows' "Send to → Compressed folder" writes.
- `time` keeps DOS timestamp conversion.
- Encrypted, bzip2- and zstd-compressed archives are therefore **not** readable
  by this `unzip`; it says so explicitly on stderr and exits non-zero rather
  than producing a corrupt file. Users who need them get `7z` from the P1 list.

### No `clap`

Argument parsing is hand-written. Reasons:

1. The CLI surface is small and fixed (`-l`, `-t`, `-p`, `-d`, `-q`, `-o`,
   `-a`, `-b`, `-t`, `--help`, `--version`), and `unzip`'s option grammar is
   *not* POSIX (bundled single-letter flags, `-d DIR` taking a value, a bare
   archive operand) — modelling that in `clap` costs more code than parsing it.
2. `clap` + `clap_derive` is roughly 300 KB of binary and a `syn`/`proc-macro2`
   build dependency; `niu-extras.exe` is copied twice into the tree and shipped
   to users.
3. Exit-code semantics are part of the contract (`2` for usage errors, `1` for
   partial/failed operations). Hand-written parsing keeps that mapping explicit
   instead of mapping `clap`'s `ErrorKind`s.

## `crates/niu-env-cli`

| Crate | Version | Why |
|---|---|---|
| `serde` | `=1.0.228` | deserialize `environment.lock.json` |
| `serde_json` | `=1.0.145` | the lock and the `doctor --json` output are JSON |
| `sha2` | `=0.10.9` | re-verify file hashes the lock declares |

`niu-env-cli` deliberately has **no** HTTP client: `doctor` is a local,
offline verification tool. Downloading belongs to `scripts/build_dist.py`.
