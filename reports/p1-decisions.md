# P1 decisions — what to add after the P0 slice

Basis: [`command-ranking-2026-12-20.json`](command-ranking-2026-12-20.json)
(75,089 niu shell calls, 524 sessions, 1,194 distinct command names before noise
filtering, 338 after), the locked official WPM index
(`official-2026.12.18-cn`, 291 packages) and the shipped P0 tree.

Score reminder: `score = 0.45*session_pct + 0.30*call_pct + 0.25*gap`, with
`gap = 20` for a command that is installable from the official index (it is
*not* missing, just not installed yet).

## Decision table

| Candidate | Version | Calls | Sessions | Fails | Score | Artifact size | Decision | Why |
|---|---|---:|---:|---:|---:|---:|---|---|
| `zstd` | 1.5.7 | 72 | 54 | 5 | 9.740 | 1.67 MB | **adopt** | Highest-scoring P1 candidate: 54 sessions asked for it and 5 calls failed. The P0 tree has no zstd at all (`bsdtar` reads `.tar.zst`, but nothing produces or tests `.zst`). |
| `openssl` | 4.0.2 | 4 | 2 | 4 | 5.176 | 6.58 MB | **adopt** | Every observed call failed (4/4). Small, self-contained shim layout, Apache-2.0. |
| `zip` | 3.0 | 1 | 1 | 0 | 5.088 | 0.22 MB | **adopt** | The P0 tree ships `unzip` but nothing that *creates* a zip. 0.22 MB and 1 observed call make this a cheap completeness fix. |
| `7zip` | 9.20 | 0 | 0 | 0 | — | 0.37 MB | **adopt** | Not for demand but for the contract: our `unzip` explicitly refuses encrypted / bzip2 / zstd-compressed entries and tells the user to use `7z`. That advice is only honest if `7z` is actually in the tree. 0.37 MB. |
| `curl` | 8.21.0_7 | 3,840 | 282 | 1 | 31.237 | 8.23 MB | **defer** (artifact unavailable) | Highest score of anything installable (282 of 524 sessions), and it only works today because Windows 11 ships `curl.exe` in System32 — the host, not the tree. **However**: the official index pins `curl-8.21.0_7-win64-mingw.zip` at `curl.se/windows/dl-8.21.0_7/...`, which now returns **HTTP 404** (curl.se has moved on to 8.24.0_2). A package whose artifact cannot be fetched cannot be hash-pinned, so it is deferred until the index is refreshed; it must not be installed from an unpinned source. |
| `jq` | 1.8.2 | 0 | 0 | 0 | — | 0.99 MB | **defer** | Zero observed calls in this corpus. Index-ready and tiny, so it is the first thing to add when a user needs it; adding it now would be speculation. |
| `gzip` | 1.3.12 | 0 | 0 | 0 | — | 0.13 MB | **defer** | Zero observed calls. `bsdtar -z` already covers gzip archives; the standalone `gzip` binary adds nothing the corpus asked for. |
| `xz` | 5.8.3 | 0 | 0 | 0 | — | 1.04 MB | **defer** | Zero observed calls. `bsdtar` handles `.tar.xz`. |
| `bzip2` | 1.0.8.0 | 0 | 0 | 0 | — | 0.06 MB | **defer** | Zero observed calls. Same reason as xz. |
| `make` | 4.4.1 | 0 | 0 | 0 | — | 0.37 MB | **defer** | Zero observed calls; a `make` without a compiler toolchain is of limited use, and mingw is 263 MB (non-goal). |
| `goawk` | — | 0 | 0 | 0 | — | — | **reject** | Not in the official index, zero demand, and the tree already has both `awk` (WinuxCmd builtin) and `gawk` (shipped separately). |
| `gh` | 2.97.0 | 4,827 | 189 | 3 | 23.550 | 14.25 MB | **defer** | High usage, but `gh` only does anything with a logged-in GitHub session; it is a host credential dependency, not a hermetic capability. Revisit as an opt-in package. |
| `sqlite3` | 3.53.4 | 2 | 1 | 2 | 5.088 | 6.25 MB | **defer** | Two calls, both failed, but 6.25 MB for one session's demand. |
| `bc` | 7.0.3 | 1 | 1 | 0 | 5.088 | 4.11 MB | **defer** | 4.11 MB for a single call. |
| `imagemagick` | 7.1.2-29 | 5 | 5 | 0 | 5.438 | 11.15 MB | **defer** | Five sessions, no failures; 11 MB for an image domain outside this tree's purpose. |
| `openssh` | 9.5.0.0p1 | 11 | 8 | 0 | 5.702 | 4.63 MB | **defer** | SSH is an interactive, credential-bound tool; the host already has OpenSSH in System32. |
| `uv` | 0.14.0 | 6 | 2 | 0 | 5.177 | 15.08 MB | **defer** | Large runtime, non-goal per spec. |
| `ffmpeg` | 8.1.2 | 2 | 2 | 0 | 5.175 | 104.64 MB | **reject** | 100 MB+ media toolchain, two calls. Non-goal. |
| `mingw` | 16.2.0-r3 | 1 (`gcc`) | 1 | 0 | 5.088 | 263.61 MB | **reject** | Large toolchain, explicitly a non-goal for the base tree. |
| `go` | 1.27.0 | 1 (`gofmt`) | 1 | 0 | 5.088 | 75.27 MB | **reject** | Large runtime, non-goal. |

## What gets installed in this slice

The five `adopt` rows go into `manifest/environment.lock.json` (with version,
artifact SHA-256, size and license) and into the `doctor` command table:

| package | commands probed |
|---|---|
| `zstd` 1.5.7 | `zstd`, `unzstd`, `zstdcat` |
| `openssl` 4.0.2 | `openssl` |
| `zip` 3.0 | `zip` |
| `7zip` 9.20 | `7z`, `7za` |

(`curl` was planned as the fifth adopt; its official artifact URL 404s, so it
was moved to defer — see the table.)

Deferred and rejected rows are **not** installed and not added to the lock's
`packages`, so `doctor` never expects them and `build_dist.py` never fetches
them.

## Cost of the adopted set

Compressed artifact sizes from the index: 1.67 + 6.58 + 0.22 + 0.37 =
**8.84 MB**. `openssl` uses the `shim` layout (unpacked under
`winuxcmd/opt/<name>/`, exposed through `usr/bin`), the rest are flat
executables.

## Notes on the `curl` decision

`curl` scored highest among installable commands because the model uses it in
282 sessions — but it only worked there because Windows 11 ships a system
`curl.exe`. That is exactly the "user machine happens to have it" assumption
R3 forbids, so installing a pinned package was the plan. The official index's
artifact URL for 8.21.0_7 returns 404 today, which makes a hash-pinned install
impossible; `doctor` therefore still reports `curl` as `shadowed` (resolved to
the System32 copy) whenever it is declared. It stays out of the lock's
`packages` until the index is refreshed.

## Verification after installation

`niu-env doctor --json`: **27 ok, 0 missing, 0 shadowed, 0 probe_failed** —
the 20 P0 commands plus the 7 new P1 commands (`zstd`, `unzstd`, `zstdcat`,
`openssl`, `zip`, `7z`, `7za`). Rejected and deferred packages are not in the
lock, so the build never fetches them.
