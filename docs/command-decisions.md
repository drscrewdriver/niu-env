# Command decisions — the 14 names the ranking flagged as gaps

The `by_gap` view of `command-ranking-2026-12-20.md` lists every command that is
missing from the tree and was seen failing. Fourteen of those names are **not**
general-purpose Unix tools: they are Windows builtins, project-local scripts of
this workspace, or host toolchains. This document records a verdict for each one
so the same names do not have to be re-litigated every time the ranking is
regenerated.

Evidence column: `calls / sessions / failures` from
`reports/command-ranking-2026-12-20.json` (75,089 niu shell calls, 524 sessions,
2026-12-20 snapshot).

| command | calls / sessions / fails | what it actually is | verdict |
|---|---|---|---|
| `niu` | 20 / 7 / 6 | The tree's own shell. It lived only at the tree root, so `niu -lc …` failed from inside the tree. | **adopted** — `winuxcmd/usr/bin/niu.exe` is now a forwarder (`crates/niu-extras/src/niu.rs`) and `doctor` probes it |
| `ctags` | 4 / 2 / 2 | Universal Ctags 6.1.0, a single self-contained `ctags.exe` (2.9 MB zip) | **adopted** — vendored, pinned by URL + SHA-256, `doctor` probes `ctags --version` |
| `tsc` | 15 / 8 / 2 | TypeScript compiler; ships inside the Node toolchain | **reject** — C3: needs Node, and `spec.md` keeps large runtimes out of the base tree |
| `tree-sitter` | 4 / 2 / 2 | Node/npm CLI (`tree-sitter-cli`), same reason as `tsc` | **reject** — C3, Node toolchain |
| `agent-reach` | 28 / 7 / 8 | CLI of a plugin **in this workspace** (`mine-dsh-plugins/…/agent-reach`) | **reject** — project-local, not a portable-tree command; belongs on the machine that installs that plugin |
| `obscura` | 27 / 2 / 5 | Workspace-local service binary under `%LOCALAPPDATA%` | **reject** — project-local |
| `codegraph` | 2 / 2 / 2 | Workspace-local tool | **reject** — project-local |
| `flash-sh` | 2 / 2 / 2 | Workspace-local launcher script | **reject** — project-local |
| `ego-browser` | 2 / 2 / 2 | Workspace-local browser tool | **reject** — project-local |
| `fixbom.sh` | 31 / 1 / 2 | A shell **script file** in one project; `fixbom.sh` is not a command name at all | **reject** — a file path, one session |
| `rp` | 2 / 1 / 1 | Alias for a local `ripgrep` wrapper (`rg` itself is already in the tree as a separate binary) | **reject** — alias, not a tool; use `rg` |
| `wpm-desktop` | 1 / 1 / 1 | Windows-desktop automation tool of this workspace (`wpm` the *skill*, not `wpm` the package manager) | **reject** — project-local; the name collides with WPM the package manager |
| `start` | 4 / 4 / 4 | `cmd.exe` builtin (`start ""`), Windows-native | **reject** — `cmd` builtin, not an executable the tree can provide |
| `docker` | 1 / 1 / 1 | Needs Docker Desktop / a running daemon; the only observed use was inside `wsl.exe -e sh -c` | **reject** — external service, out of scope (see `backend-coverage-2026-12-21.md`) |

## Rules this table encodes

1. **Project-local names never go into the tree.** The tree is a general
   portable environment; a workspace's own scripts belong to that workspace's
   `PATH`, not to a shared distribution.
2. **A host toolchain is not a gap.** `node`/`npm`/`tsc`/`tree-sitter` are
   tiered `non-goal` by `spec.md`; adding them would triple the tree size to
   serve commands the developer already has.
3. **A Windows builtin is not a gap either.** `start`, `cmd`, `where` are
   provided by the OS; the tree cannot and should not ship them.
4. **A *command the tree itself owns* is a gap.** `niu` was the only name in
   this list that the tree genuinely should satisfy, and it is now a first-class
   command with a probe.
5. **Vendored single-binary tools are cheap and legitimate** (`ctags`): a lock
   entry with URL + SHA-256 + license, one copy step, one probe. The bar is that
   the artifact is self-contained — no interpreter, no runtime dependency.

## How to re-check

```console
$ python tools/rank/analyze.py --raw "$TEMP/niu-env-rank/raw.jsonl" --date 2026-12-20
$ python - <<'EOF'
import json
report = json.load(open("reports/command-ranking-2026-12-20.json", encoding="utf-8"))
for row in report["views"]["by_gap"]:
    print(row["command"], row["calls"], row["sessions"], row["failures"], row["tier"])
EOF
```

A name reappearing in `by_gap` with a rising failure count is a signal to
revisit its row here, not to add it blindly.