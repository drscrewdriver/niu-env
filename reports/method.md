# How the command ranking is produced

The ranking answers one question: **which shell commands does the model
actually ask for, and which of those does the portable tree not provide?**

It exists to drive the P1 package list. It is deliberately recomputable: every
number below can be regenerated from the local session logs with two commands.

## Data source

| | |
|---|---|
| Input | `~/.dsh/sessions/**/session.v4.jsonl.zstd` (read-only) |
| Selection | `tool/call` records whose `data.name == "shell"` **and** whose session's `request/header` describes the `shell` tool as a Niubash backend (`Execute a bash command (Niubash niu -lc ...)`) |
| Join | each call is matched to its `tool/result` by call id (`data.toolCallId`, or `data.message.toolCallId` on newer log revisions) |
| Snapshot | 2026-12-20, this machine |
| Corpus size | 902 session logs scanned, 688 with a `shell` tool, **555 niu sessions**, **75,089 niu shell calls** |

Sessions whose shell tool is PowerShell (133 of them) are excluded: their
commands say nothing about what a bash-compatible tree needs.

The spec's planning snapshot quoted 74,568 calls / 898 sessions. The difference
is simply later sessions being appended between the two runs - the extractor is
re-run, not frozen.

### Why the raw commands never enter the repository

`extract.mjs` writes the literal command strings to `%TEMP%/niu-env-rank/`
(outside the repo). The repository only receives the aggregate report, which
contains command names, counters and classifications. `.gitignore` also ignores
`reports/raw/` as a second line of defence. Verified: `reports/` holds only the
two `command-ranking-*.{json,md}` files and `method.md`.

## Denominator

- **calls** - how many times the command appeared at command position.
- **sessions** - how many distinct sessions used it at least once. This is the
  more honest denominator: one session running `grep` 500 times should not
  outweigh 300 sessions running it twice.
- Both are normalised against the *largest* value in the same column, so the
  top command always scores 100 on that axis.

## Parsing

`tools/rank/shell_parse.py` is a hand-written state machine, not a splitter.
Each of its rules exists because a shortcut produced a wrong leaderboard on this
very corpus:

| Trap | What it did | Rule now |
|---|---|---|
| `2>&1` | ranked `1` as the 5th most used "command" | redirections (and their target words) are stripped first |
| `$(npm view ...)` | ranked `view` as a command | `$( )` bodies are parsed as their own command list, the outer segment is not re-scanned |
| `v=$(...)` | the assignment body was ranked twice | an assignment whose value contains a substitution ends the outer segment |
| here-documents | ranked `const`, `import`, `EOF` from inline JS/Python | heredoc bodies are removed before splitting |
| `for`/`if`/`case` bodies | body commands were lost, `done`/`esac` appeared | reserved words are stripped, bodies are scanned |
| Windows paths | `C:\Windows\System32\tar.exe` became `C:WindowsSystem32tar.exe` | a backslash only escapes shell-special characters |
| `npm.cmd`, `python.exe` | counted as different commands | path and `.exe/.cmd/.bat/.com/.ps1` suffixes are stripped |
| `env FOO=1 grep`, `command -v`, `time`, `timeout 30`, `xargs` | ranked the wrapper, not the payload | wrappers are peeled, including their options and numeric arguments |

Fixtures: `tests/rank/test_parser.py` (46 cases) and
`tests/rank/test_score.py` (12 cases).

## Availability and cost

`availability` is decided by what the **shipped tree** provides, never by what
the host happens to have:

| value | meaning |
|---|---|
| `builtin-winuxcmd` | one of the 170 WinuxCmd applets (hard links to `winuxcmd.exe`) |
| `baseline-package` | a binary the tarball ships separately (`git`, `bash`, `rg`, `fd`, `gawk`, `awk`, …) |
| `shell-builtin` | provided by the shell itself (`cd`, `echo`, …) |
| `wpm-official` | not in the tree, but installable from the locked official index |
| `missing` | not in the tree and not in the index |

`cost` follows the spec's C0–C4 ladder (`C0` configured, `C1` official package,
`C2` small native tool, `C3` large runtime, `C4` fork/rewrite).

## Score

```
score = 0.45 * session_pct + 0.30 * call_pct + 0.25 * gap
```

`gap` is the "how badly does this hurt" term:

| gap | condition |
|---|---|
| 100 | missing, **and** at least one observed `command not found` / exit 127 / "not recognized" |
| 60 | missing, no observed failure |
| 20 | installable from the official index |
| 0 | already available in the tree |

Only `command-not-found`, `exit127` and `not-recognized` count as an availability
failure. A generic non-zero exit means the tool ran and complained - usually a
wrong path or a real error - so it must not inflate the gap term.

The report prints the raw columns next to the score, and the JSON carries every
term, so no one has to trust a black box.

## Filters

- **Noise**: a token is only counted if it matches `^[A-Za-z_][A-Za-z0-9._+-]*$`.
  This drops `$c`, `%%pythonPath%%`, `:`, `=`, … that survived the state machine
  (574 distinct noise tokens in this snapshot).
- **Out of scope**: Windows-native tools (`powershell`, `tasklist`, `netstat`,
  `wmic`, `Get-ChildItem`, …) are counted but tiered `out-of-scope`; they are
  not Unix commands and must not enter a P1/P2 decision.
- **Non-goal**: large runtimes the spec explicitly excludes (`node`, `python`,
  `npm`, `cargo`, `go`, `java`, …) are counted and tiered `non-goal`.
- **`by_gap` view** only lists actionable rows (tiers P0/P1/P1-review/P2).

## Pinned P0

`unzip`, `perl` and `shasum` are P0 **by requirement (R2), not by rank**. Their
observed counts in this corpus are tiny:

| command | calls | sessions | failures |
|---|---|---|---|
| `shasum` | 7 | 7 | 2 |
| `unzip` | 4 | 3 | 3 |
| `perl` | 3 | 3 | 3 |

Every one of those calls failed. Low frequency is not low priority: the model
avoids a command it knows is missing, so absence suppresses its own demand. The
report marks them `tier=P0` regardless of score.

## Sample bias

The corpus is this machine's DSH **plugin-development** sessions: git, npm,
PowerShell interop and file inspection dominate. It under-represents data
science, packaging, media and build toolchains. Two consequences:

1. `node`/`npm`/`python` rank high - they are *host* tools, not tree
   requirements, which is why they are tiered `non-goal` rather than adopted.
2. A command that never appears here may still be important elsewhere. The
   ranking is a *floor* for P1, not a ceiling for what users need.

## Reproducing

```console
$ node tools/rank/extract.mjs --out "$TEMP/niu-env-rank"
$ python tools/rank/analyze.py --raw "$TEMP/niu-env-rank/raw.jsonl" --date 2026-12-20
```

Two consecutive runs of `analyze.py` over the same `raw.jsonl` produce
byte-identical output apart from `generated_at` (verified). `extract.mjs` is
deterministic for a fixed set of session logs; adding sessions changes the
numbers, which is the point.
