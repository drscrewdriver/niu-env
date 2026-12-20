# Commands used under non-niu shell backends

Generated: 2026-12-20T18:05:25Z

Source: every `tool/call` whose tool is `shell`, grouped by the backend
declared in that session's `request/header` (`… Default terminal) is <backend>;`).

| backend | shell calls | sessions |
| --- | --- | --- |
| `niu` | 75,908 | 527 |
| `powershell` | 2,567 | 56 |
| `gitbash` | 3 | 2 |

Not present in this corpus at all: `msys2`, `wsl`.
A backend only shows up here if a session's shell tool was configured for it,
so absence means "never used on this machine", not "never used elsewhere".

## Bash-family backends (niu, gitbash, msys2, wsl)

These sessions run bash, so the same parser the ranking uses is authoritative.

| command | backend | calls | sessions | coverage |
| --- | --- | --- | --- | --- |
| `echo` | gitbash | 8 | 2 | baseline |
| `find` | gitbash | 4 | 1 | baseline |
| `sed` | gitbash | 2 | 1 | baseline |
| `sort` | gitbash | 2 | 1 | baseline |
| `wc` | gitbash | 2 | 1 | baseline |
| `ls` | gitbash | 1 | 1 | baseline |

**Everything** a bash-family non-niu backend ran is either in the tree or installable from the pinned index - those backends added no unknown tool.

## PowerShell backends

PowerShell is a different language: `Get-ChildItem`, `Select-Object`, `$_.Name`
are shell syntax, not executables. Cmdlets are therefore excluded from the
"tool" question; what remains is the set of real external programs a PowerShell
session launched.

| external program | calls | sessions | coverage |
| --- | --- | --- | --- |
| `python` | 636 | 14 | official |
| `git` | 441 | 25 | baseline |
| `npm` | 170 | 16 | exotic |
| `node` | 140 | 15 | official |
| `npx` | 128 | 8 | exotic |
| `curl` | 44 | 4 | official |
| `gh` | 35 | 5 | official |
| `tar` | 15 | 4 | official |
| `ffmpeg` | 9 | 1 | official |
| `rg` | 4 | 3 | baseline |

Coverage `exotic` here means the program is neither in the tree nor in the official index - typically a host toolchain (`npm`, `npx`), which `spec.md` explicitly keeps out of the base tree.

## WSL as a command called from niu

WSL never appeared as a configured shell backend, but `wsl.exe` was invoked
**197** times from **5** niu sessions -
usually as `wsl.exe -e sh -c '…'` to run Linux-side toolchains against
`/mnt/e/…` paths. What those payloads ran is listed below; none of it is a
portable-Windows tool the tree could ship (it needs the WSL distro).

| tool inside WSL | occurrences |
| --- | --- |
| `docker` | 37 |
| `go` | 36 |
| `curl` | 30 |
| `sleep` | 21 |
| `cp` | 20 |
| `head` | 16 |
| `gofmt` | 14 |
| `sed` | 13 |
| `grep` | 11 |
| `center` | 9 |
| `import` | 9 |
| `rm` | 8 |
| `mkdir` | 8 |
| `cat` | 7 |
| `ls` | 6 |
| `bash` | 4 |
| `from` | 4 |
| `tail` | 3 |
| `stat` | 3 |
| `mariadb` | 2 |


## Method notes

- A session with no `request/header` (very old or truncated logs) reports `unknown`.
- PowerShell command strings are parsed by the *bash* parser, so only tokens that
  look like an external executable are accepted (a `.exe` suffix or a known
  toolchain name); everything else is counted as shell syntax and dropped.
- Noise tokens discarded this run: `niu` 577, `powershell` 1619

## Reproducing

```console
 $ node tools/rank/extract.mjs --all-backends --out "$TEMP/niu-env-rank-all"
 $ python tools/rank/coverage.py --raw "$TEMP/niu-env-rank-all/raw.jsonl"
```
