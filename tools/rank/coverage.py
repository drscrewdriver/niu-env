#!/usr/bin/env python3
"""Which commands were used under *other* shell backends, and does the tree cover them?

`extract.mjs --all-backends` writes one record per shell call with a `backend`
field (`niu`, `gitbash`, `msys2`, `wsl`, `powershell`, `cmd`, `other`). This
script answers the question the ranking cannot: "did older sessions use tools
that the portable tree would not have provided?"

It reports, for every command seen under a non-niu backend:

* how many calls / sessions used it there,
* whether it is covered by the tree (`baseline`, including our additions),
  installable from the pinned official index (`official`), or **not covered at
  all** (`exotic` - the interesting column).

`exotic` commands are further split:

* `exotic-missing` - never seen under the niu backend either, so nothing about
  today's baseline hints at it;
* `exotic-known` - also used under niu, i.e. already on the ranking's radar.

Usage:
    python tools/rank/coverage.py --raw "$TEMP/niu-env-rank-all/raw.jsonl" \
        [--date 2026-12-21] [--top 40]
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
BASELINE_PATH = REPO / "manifest" / "baseline-commands.json"
LOCK_PATH = REPO / "manifest" / "environment.lock.json"
REPORTS = REPO / "reports"

sys.path.insert(0, str(Path(__file__).resolve().parent))
from shell_parse import SHELL_BUILTINS, SHELL_RESERVED, parse_commands  # noqa: E402

import re

# A token only counts as a command if it looks like one. Parsing PowerShell with
# a bash parser otherwise yields `$_.Line.Trim()`, `[Console]::OutputEncoding…`
# and similar expressions as "commands".
COMMAND_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9._+-]*$")

# Bash-compatible backends: their command strings are bash, so the bash parser
# is authoritative.
BASH_BACKENDS = {"niu", "gitbash", "msys2", "wsl", "other"}
# PowerShell keywords/cmdlets that are never external tools.
PS_KEYWORDS = {
    "foreach", "if", "else", "elseif", "while", "for", "switch", "try", "catch",
    "finally", "function", "param", "return", "throw", "trap", "begin", "process",
    "end", "filter", "do", "until", "break", "continue", "exit", "in",
}

# Commands that only exist inside a specific host shell and are not "tools" a
# portable bash-compatible tree can provide. Kept separate so the report does
# not pretend `Get-ChildItem` is a missing Unix utility.
POWERSHELL_ONLY_PREFIXES = ("get-", "set-", "new-", "remove-", "invoke-", "select-", "where-", "foreach-", "test-", "start-", "stop-", "out-", "write-", "add-", "clear-", "copy-", "move-", "rename-", "push-", "pop-", "enter-", "exit-")


def load_sets() -> tuple[set[str], set[str]]:
    baseline = set(json.loads(BASELINE_PATH.read_text(encoding="utf-8"))["baseline"])
    lock = json.loads(LOCK_PATH.read_text(encoding="utf-8"))
    index_path = REPO / lock["index"]["snapshot"]
    index = json.loads(index_path.read_text(encoding="utf-8"))
    official = set()
    for package in index.get("packages", []):
        official.update(package.get("commands") or [])
    return baseline, official


CMDlet_RE = re.compile(r"^[A-Z][a-z]+-[A-Z][A-Za-z]+$")
# External executables that PowerShell sessions legitimately invoke; anything
# else in a PowerShell session is treated as shell syntax, not a tool.
KNOWN_EXTERNAL = {
    "git", "npm", "npx", "node", "python", "python3", "pip", "pip3", "uv",
    "curl", "wget", "gh", "code", "dotnet", "java", "cargo", "rustc", "go",
    "docker", "kubectl", "az", "aws", "gcloud", "ffmpeg", "magick", "7z",
    "tar", "unzip", "zip", "jq", "rg", "fd", "make", "cmake", "msbuild",
    "nuget", "dotnet.exe", "where.exe", "robocopy", "robocopy.exe",
}


# `wsl.exe -e sh -c '<payload>'` / `wsl -d X -- bash -c "<payload>"`
# `\b` before `-c` never matches (space and `-` are both non-word); anchor on
# whitespace instead.
WSL_INNER_RE = re.compile(r"""(?<!\S)-c\s+(?:'([^']*)'|"([^"]*)")""")


def is_powershell_cmdlet(name: str) -> bool:
    lowered = name.lower()
    return bool(CMDlet_RE.match(name)) or lowered.startswith(POWERSHELL_ONLY_PREFIXES)


def analyse(raw_path: Path, baseline: set[str], official: set[str]) -> dict:
    per_backend: dict[str, Counter] = defaultdict(Counter)
    sessions: dict[str, set[str]] = defaultdict(set)
    seen_in: dict[str, set[str]] = defaultdict(set)
    noise: dict[str, set[str]] = defaultdict(set)
    wsl_inner: Counter = Counter()
    wsl_calls = 0
    wsl_sessions: set[str] = set()
    calls_by_backend: Counter = Counter()
    session_sets: dict[str, set[str]] = defaultdict(set)

    with raw_path.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            record = json.loads(line)
            backend = record.get("backend") or "unknown"
            session = record.get("session") or "?"
            calls_by_backend[backend] += 1
            session_sets[backend].add(session)
            try:
                parsed = parse_commands(record.get("command") or "")
            except Exception:
                continue
            names_here = [simple.name for simple in parsed if not simple.is_assignment]
            if "wsl" in names_here:
                wsl_calls += 1
                wsl_sessions.add(session)
                for match in WSL_INNER_RE.finditer(record.get("command") or ""):
                    inner = match.group(1) or match.group(2) or ""
                    if not inner.strip():
                        continue
                    try:
                        for simple in parse_commands(inner):
                            if simple.is_assignment:
                                continue
                            # Only external tools: the payload is shell too, so
                            # builtins and reserved words are not "tools inside WSL".
                            if (
                                COMMAND_NAME_RE.match(simple.name)
                                and simple.name not in SHELL_BUILTINS
                                and simple.name not in SHELL_RESERVED
                            ):
                                wsl_inner[simple.name] += 1
                    except Exception:
                        pass

            for simple in parsed:
                if simple.is_assignment:
                    continue
                name = simple.name
                if not COMMAND_NAME_RE.match(name):
                    noise[backend].add(name)
                    continue
                if backend not in BASH_BACKENDS:
                    # PowerShell is a different language: a bash parser turns
                    # `Get-ChildItem`, `$_.Name` and bare arguments into
                    # "commands". Keep only words that are plausible external
                    # tools, and record everything else as shell syntax.
                    lowered = name.lower()
                    if (
                        lowered in PS_KEYWORDS
                        or is_powershell_cmdlet(name)
                        or not (lowered.endswith(".exe") or lowered in KNOWN_EXTERNAL)
                    ):
                        noise[backend].add(name)
                        continue
                per_backend[backend][name] += 1
                sessions[f"{backend}:{name}"].add(session)
                seen_in[name].add(backend)

    rows = []
    for backend, counter in per_backend.items():
        if backend == "niu":
            continue
        for name, calls in counter.items():
            covered = "baseline" if name in baseline else ("official" if name in official else "exotic")
            rows.append(
                {
                    "backend": backend,
                    "family": "bash" if backend in BASH_BACKENDS else "powershell",
                    "command": name,
                    "calls": calls,
                    "sessions": len(sessions[f"{backend}:{name}"]),
                    "coverage": covered,
                    "seen_in_backends": sorted(seen_in[name]),
                    "filesystem_visible_under_niu": "niu" in seen_in[name],
                    "powershell_cmdlet": is_powershell_cmdlet(name),
                }
            )
    rows.sort(key=lambda row: (row["coverage"] != "exotic", -row["calls"], row["command"]))
    return {
        "schema": "niu-env/backend-coverage@1",
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "raw": str(raw_path),
        "calls_total": sum(calls_by_backend.values()),
        "calls_by_backend": dict(calls_by_backend),
        "sessions_by_backend": {k: len(v) for k, v in session_sets.items()},
        "noise_tokens_by_backend": {k: len(v) for k, v in noise.items()},
        "wsl_nested": {
            "calls": wsl_calls,
            "sessions": len(wsl_sessions),
            "inner_commands": dict(wsl_inner.most_common(20)),
        },
        "rows": rows,
    }


def render(report: dict, top: int) -> str:
    rows = report["rows"]
    bash_rows = [row for row in rows if row["family"] == "bash"]
    ps_rows = [row for row in rows if row["family"] == "powershell"]

    bash_exotic = [row for row in bash_rows if row["coverage"] == "exotic"]
    ps_external = sorted(ps_rows, key=lambda row: -row["calls"])
    bash_baseline = sorted(bash_rows, key=lambda row: -row["calls"])

    lines = [
        "# Commands used under non-niu shell backends",
        "",
        f"Generated: {report['generated_at']}",
        "",
        "Source: every `tool/call` whose tool is `shell`, grouped by the backend",
        "declared in that session's `request/header` (`… Default terminal) is <backend>;`).",
        "",
        "| backend | shell calls | sessions |",
        "| --- | --- | --- |",
    ]
    for backend, calls in sorted(report["calls_by_backend"].items(), key=lambda kv: -kv[1]):
        lines.append(f"| `{backend}` | {calls:,} | {report['sessions_by_backend'].get(backend, 0):,} |")

    missing_backends = sorted({"wsl", "msys2", "gitbash"} - set(report["calls_by_backend"]))
    if missing_backends:
        lines += [
            "",
            "Not present in this corpus at all: " + ", ".join(f"`{name}`" for name in missing_backends) + ".",
            "A backend only shows up here if a session's shell tool was configured for it,",
            "so absence means \"never used on this machine\", not \"never used elsewhere\".",
        ]

    lines += [
        "",
        "## Bash-family backends (niu, gitbash, msys2, wsl)",
        "",
        "These sessions run bash, so the same parser the ranking uses is authoritative.",
        "",
    ]
    if not bash_baseline:
        lines.append("No bash-family calls found under a non-niu backend.")
    else:
        lines += [
            "| command | backend | calls | sessions | coverage |",
            "| --- | --- | --- | --- | --- |",
        ]
        for row in bash_baseline[:top]:
            lines.append(
                f"| `{row['command']}` | {row['backend']} | {row['calls']} | {row['sessions']} | {row['coverage']} |"
            )
        lines.append("")
        if bash_exotic:
            lines.append(
                f"**{len(bash_exotic)}** of them are not in the tree and not in the official index:"
            )
            lines.append("")
            lines += [
                "| command | backend | calls | sessions | also seen under niu |",
                "| --- | --- | --- | --- | --- |",
            ]
            for row in bash_exotic[:top]:
                lines.append(
                    f"| `{row['command']}` | {row['backend']} | {row['calls']} | {row['sessions']} | "
                    f"{'yes' if row['filesystem_visible_under_niu'] else 'no'} |"
                )
        else:
            lines.append(
                "**Everything** a bash-family non-niu backend ran is either in the tree or "
                "installable from the pinned index - those backends added no unknown tool."
            )

    lines += [
        "",
        "## PowerShell backends",
        "",
        "PowerShell is a different language: `Get-ChildItem`, `Select-Object`, `$_.Name`",
        "are shell syntax, not executables. Cmdlets are therefore excluded from the",
        "\"tool\" question; what remains is the set of real external programs a PowerShell",
        "session launched.",
        "",
    ]
    if ps_external:
        lines += [
            "| external program | calls | sessions | coverage |",
            "| --- | --- | --- | --- |",
        ]
        for row in ps_external[:top]:
            lines.append(
                f"| `{row['command']}` | {row['calls']} | {row['sessions']} | {row['coverage']} |"
            )
        lines.append("")
        lines.append(
            "Coverage `exotic` here means the program is neither in the tree nor in the "
            "official index - typically a host toolchain (`npm`, `npx`), which `spec.md` "
            "explicitly keeps out of the base tree."
        )
    else:
        lines.append("No external programs were identified in PowerShell sessions.")

    nested = report.get("wsl_nested") or {}
    lines += [
        "",
        "## WSL as a command called from niu",
        "",
        "WSL never appeared as a configured shell backend, but `wsl.exe` was invoked",
        f"**{nested.get('calls', 0)}** times from **{nested.get('sessions', 0)}** niu sessions -",
        "usually as `wsl.exe -e sh -c '…'` to run Linux-side toolchains against",
        "`/mnt/e/…` paths. What those payloads ran is listed below; none of it is a",
        "portable-Windows tool the tree could ship (it needs the WSL distro).",
        "",
    ]
    inner = nested.get("inner_commands") or {}
    if inner:
        lines += ["| tool inside WSL | occurrences |", "| --- | --- |"]
        for name, count in list(inner.items())[:20]:
            lines.append(f"| `{name}` | {count} |")
        lines.append("")
    else:
        lines.append("No inner payload could be parsed (single quotes / nested quoting).")
        lines.append("")

    lines += [
        "",
        "## Method notes",
        "",
        "- A session with no `request/header` (very old or truncated logs) reports `unknown`.",
        "- PowerShell command strings are parsed by the *bash* parser, so only tokens that",
        "  look like an external executable are accepted (a `.exe` suffix or a known",
        "  toolchain name); everything else is counted as shell syntax and dropped.",
        f"- Noise tokens discarded this run: " + ", ".join(
            f"`{k}` {v}" for k, v in sorted(report["noise_tokens_by_backend"].items())
        ),
        "",
        "## Reproducing",
        "",
        "```console",
        ' $ node tools/rank/extract.mjs --all-backends --out "$TEMP/niu-env-rank-all"',
        ' $ python tools/rank/coverage.py --raw "$TEMP/niu-env-rank-all/raw.jsonl"',
        "```",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="coverage.py")
    parser.add_argument("--raw", type=Path, required=True)
    parser.add_argument("--date", default=datetime.now(timezone.utc).strftime("%Y-%m-%d"))
    parser.add_argument("--top", type=int, default=40)
    parser.add_argument("--out-dir", type=Path, default=REPORTS)
    args = parser.parse_args(argv)

    if not args.raw.is_file():
        print(f"coverage: raw file not found: {args.raw}", file=sys.stderr)
        return 2

    baseline, official = load_sets()
    report = analyse(args.raw, baseline, official)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    json_path = args.out_dir / f"backend-coverage-{args.date}.json"
    md_path = args.out_dir / f"backend-coverage-{args.date}.md"
    json_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    md_path.write_text(render(report, args.top), encoding="utf-8")
    exotic = sum(1 for row in report["rows"] if row["coverage"] == "exotic")
    print(f"coverage: {len(report['rows'])} non-niu commands, {exotic} exotic -> {md_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())