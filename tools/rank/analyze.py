#!/usr/bin/env python3
"""Rank the shell commands that the model actually asked for.

Input : ``<raw-dir>/raw.jsonl`` from ``extract.mjs`` (local temp only)
Output: ``reports/command-ranking-<date>.json`` and ``.md`` - aggregate only.

Nothing in the report identifies a session, a path, a project or a token: the
report holds command names, counters, the availability/cost classification and
the score. The raw commands never leave the temp directory.

Scoring (spec.md section 4, kept transparent so anyone can recompute it):

    score = 0.45 * session_pct + 0.30 * call_pct + 0.25 * gap

    session_pct = 100 * sessions(cmd) / sessions(top command)
    call_pct    = 100 * calls(cmd)    / calls(top command)
    gap         = 100  missing, with observed failures
                  60   missing, no observed failure
                  20   only installable from the official WPM index
                  0    already available in the baseline tree

Usage:
    python tools/rank/analyze.py --raw "$TEMP/niu-env-rank/raw.jsonl" \
        --date 2026-12-20 --top 60
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from shell_parse import SHELL_BUILTINS, parse_commands  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
LOCK_PATH = REPO / "manifest" / "environment.lock.json"
APPLETS_PATH = REPO / "manifest" / "winuxcmd-applets.json"
BASELINE_PATH = REPO / "manifest" / "baseline-commands.json"
REPORTS = REPO / "reports"

# Cost tiers from spec.md section 4.
COST_LABELS = {
    "C0": "already configured (baseline tree)",
    "C1": "official WPM package, version-pinned only",
    "C2": "small native tool shipped by this repo",
    "C3": "large third-party runtime",
    "C4": "would need a fork or a rewrite",
}

# Commands that R2 requires regardless of how rarely they appear.
PINNED_P0 = {
    "unzip": "R2 explicit requirement",
    "perl": "R2 explicit requirement",
    "shasum": "R2 explicit requirement",
}

# Large toolchains that spec.md explicitly keeps out of the base tree (non-goal).
NON_GOAL_RUNTIMES = {
    "node", "nodejs", "npm", "npx", "yarn", "pnpm", "bun",
    "python", "python3", "pip", "pip3", "uv", "poetry", "conda",
    "go", "rustc", "cargo", "rustup", "java", "javac", "mvn", "gradle",
    "dotnet", "ruby", "gem", "php", "composer",
}

# The P1 candidate list from spec.md section 5.
P1_CANDIDATES = {
    "jq", "zip", "7z", "7za", "gzip", "gunzip", "xz", "unxz", "bzip2",
    "bunzip2", "zstd", "unzstd", "openssl",
}

# Windows-native administrative tools that appear inside niu sessions when the
# model shells out to PowerShell. They are a real observation but they are not
# Unix commands and must not enter the P1/P2 decision list.
WINDOWS_NATIVE = {
    "powershell", "pwsh", "cmd", "cmd.exe", "tasklist", "taskkill", "netstat",
    "wmic", "reg", "regedit", "sc", "schtasks", "robocopy", "icacls", "takeown",
    "where", "whoami.exe", "systeminfo", "ipconfig", "nslookup", "ping",
    "get-childitem", "get-content", "set-content", "select-object",
    "where-object", "foreach-object", "invoke-webrequest", "start-process",
}

# A token is only a command if it looks like one. This drops parser noise that
# survived the state machine: `$c` (an unexpanded variable), `%%pythonPath%%`
# (an unexpanded template), `:` (the shell no-op builtin).
COMMAND_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9._+-]*$")

# Markers that mean "this command was not found", as opposed to "the command
# ran and returned non-zero". Only these count as a *failure of availability*;
# a generic non-zero exit is usually a wrong path or a real tool error.
MISSING_MARKERS = {"command-not-found", "exit127", "not-recognized"}

# Commands whose absence the ranking must never demote to "low priority" just
# because the local corpus is small.
DOMAIN_BIAS_NOTE = (
    "The corpus is this machine's DSH plugin-development sessions; it "
    "under-represents data science, packaging and build toolchains."
)


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def availability_tables(lock: dict, applets: set[str], baseline: set[str], official: dict[str, dict]) -> dict:
    """Classify every command into baseline / official / missing.

    A command counts as available only if the *shipped tree* provides it: the
    WinuxCmd applets, the binaries the tarball ships separately, and whatever
    the lock installs. "The host happens to have npm" is not availability - R3
    forbids leaning on the machine's own toolchain.
    """
    installed = set(applets) | set(baseline)
    for package in lock.get("packages", []):
        installed.update(package.get("provides", []))

    # Commands this repo builds or vendors itself (niu-extras, perl).
    self_provided: dict[str, dict] = {}
    for package in lock.get("self_packages", []):
        for command in package.get("provides", []):
            self_provided[command] = package

    table = {}
    for command in installed | set(self_provided):
        if command in applets or command in baseline:
            table[command] = {
                "availability": "builtin-winuxcmd" if command in applets else "baseline-package",
                "package": None,
                "version": None,
                "license": None,
                "cost": "C0",
            }
        elif command in self_provided:
            package = self_provided[command]
            table[command] = {
                "availability": "self-provided",
                "package": package.get("name"),
                "version": package.get("version"),
                "license": package.get("license"),
                "cost": "C2",
            }
        else:
            meta = official.get(command, {})
            table[command] = {
                "availability": "wpm-official",
                "package": meta.get("package"),
                "version": meta.get("version"),
                "license": meta.get("license"),
                "cost": "C1",
            }
    for command, meta in official.items():
        table.setdefault(
            command,
            {
                "availability": "wpm-official",
                "package": meta["package"],
                "version": meta["version"],
                "license": meta["license"],
                "cost": "C1",
            },
        )
    return table


def official_command_map(index: dict) -> dict[str, dict]:
    table: dict[str, dict] = {}
    for package in index.get("packages", []):
        for command in package.get("commands") or []:
            table.setdefault(
                command,
                {
                    "package": package["name"],
                    "version": package.get("version"),
                    "license": package.get("license"),
                    "kind": package.get("kind"),
                },
            )
    return table


def aggregate(raw_path: Path) -> dict:
    calls = Counter()
    sessions_per_command: dict[str, set] = defaultdict(set)
    failures = Counter()
    commands_per_session: dict[str, int] = {}
    total_calls = 0
    total_sessions = 0
    parse_failures = 0
    noise: set[str] = set()

    with raw_path.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            record = json.loads(line)
            total_calls += 1
            session = record.get("session") or "?"
            if session not in commands_per_session:
                commands_per_session[session] = 0
                total_sessions += 1
            try:
                parsed = parse_commands(record.get("command") or "")
            except Exception:
                parse_failures += 1
                continue
            markers = set(record.get("failureMarkers") or [])
            failed = bool(markers & MISSING_MARKERS)
            for simple in parsed:
                if simple.is_assignment:
                    continue
                name = simple.name
                if not COMMAND_NAME_RE.match(name):
                    noise.add(name)
                    continue
                calls[name] += 1
                sessions_per_command[name].add(session)
                if failed:
                    failures[name] += 1
                commands_per_session[session] += 1

    return {
        "total_calls": total_calls,
        "total_sessions": total_sessions,
        "parse_failures": parse_failures,
        "noise_tokens": sorted(noise)[:50],
        "noise_count": len(noise),
        "calls": calls,
        "sessions": {name: len(value) for name, value in sessions_per_command.items()},
        "failures": failures,
    }


def score_rows(agg: dict, table: dict, *, pinned: dict = PINNED_P0) -> list[dict]:
    max_calls = max(agg["calls"].values(), default=1) or 1
    max_sessions = max(agg["sessions"].values(), default=1) or 1
    rows = []
    for name, count in agg["calls"].items():
        sessions = agg["sessions"].get(name, 0)
        failures = agg["failures"].get(name, 0)
        meta = table.get(name)
        if meta is None and name in SHELL_BUILTINS:
            meta = {
                "availability": "shell-builtin",
                "cost": "C0",
                "package": None,
                "version": None,
                "license": None,
            }
        if meta is None:
            availability = "missing"
            cost = "C2"
            package = None
            version = None
            license_name = None
        else:
            availability = meta["availability"]
            cost = meta["cost"]
            package = meta["package"]
            version = meta["version"]
            license_name = meta["license"]

        if name in NON_GOAL_RUNTIMES:
            cost = "C3"
        if availability == "missing":
            gap = 100 if failures else 60
        elif availability == "wpm-official":
            gap = 20
        else:
            gap = 0

        session_pct = 100.0 * sessions / max_sessions
        call_pct = 100.0 * count / max_calls
        score = 0.45 * session_pct + 0.30 * call_pct + 0.25 * gap
        rows.append(
            {
                "command": name,
                "calls": count,
                "sessions": sessions,
                "failures": failures,
                "session_pct": round(session_pct, 3),
                "call_pct": round(call_pct, 3),
                "availability": availability,
                "cost": cost,
                "package": package,
                "version": version,
                "license": license_name,
                "gap": gap,
                "score": round(score, 3),
                "tier": tier_of(cost, availability, name, pinned),
            }
        )
    rows.sort(key=lambda row: (-row["score"], -row["sessions"], -row["calls"], row["command"]))
    return rows


def tier_of(cost: str, availability: str, name: str, pinned: dict) -> str:
    """Map one command to the delivery slice it belongs to."""
    if name in pinned:
        return "P0"
    if availability in ("builtin-winuxcmd", "baseline-package", "shell-builtin", "self-provided"):
        return "baseline"
    if name in WINDOWS_NATIVE:
        return "out-of-scope"
    if name in NON_GOAL_RUNTIMES:
        return "non-goal"
    if availability == "wpm-official":
        return "P1" if name in P1_CANDIDATES else "P1-review"
    if availability == "missing":
        return "P2"
    return "P2"


def build_report(agg: dict, rows: list[dict], *, date: str, top: int, sources: dict) -> dict:
    by_calls = sorted(rows, key=lambda r: (-r["calls"], r["command"]))
    by_sessions = sorted(rows, key=lambda r: (-r["sessions"], -r["calls"], r["command"]))
    # Only rows that are an actionable gap for *this* tree: missing or
    # not-yet-installed Unix commands, excluding non-goals and Windows tools.
    actionable = {"P1", "P1-review", "P2", "P0"}
    by_gap = sorted(
        (row for row in rows if row["gap"] > 0 and row["tier"] in actionable),
        key=lambda r: (-r["gap"], -r["score"], r["command"]),
    )

    def trim(items: list[dict]) -> list[dict]:
        return items[:top]

    return {
        "schema": "niu-env/command-ranking@1",
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "date": date,
        "sources": sources,
        "corpus": {
            "shell_calls": agg["total_calls"],
            "sessions": agg["total_sessions"],
            "parse_failures": agg["parse_failures"],
            "distinct_commands": len(rows),
            "noise_tokens_dropped": agg.get("noise_count", 0),
        },
        "formula": "score = 0.45*session_pct + 0.30*call_pct + 0.25*gap",
        "gap_scale": {
            "100": "missing from the tree, observed failures",
            "60": "missing from the tree, no observed failure",
            "20": "installable from the official WPM index",
            "0": "already available in the baseline tree",
        },
        "pinned_p0": PINNED_P0,
        "domain_bias": DOMAIN_BIAS_NOTE,
        "views": {
            "by_calls": trim(by_calls),
            "by_sessions": trim(by_sessions),
            "by_gap": trim(by_gap),
        },
        "all": rows,
    }


def md_table(rows: list[dict], columns: list[str]) -> list[str]:
    header = "| " + " | ".join(columns) + " |"
    divider = "| " + " | ".join("---" for _ in columns) + " |"
    lines = [header, divider]
    for row in rows:
        cells = []
        for column in columns:
            value = row.get(column, "")
            if value is None:
                value = "-"
            cells.append(str(value))
        lines.append("| " + " | ".join(cells) + " |")
    return lines


def render_markdown(report: dict) -> str:
    corpus = report["corpus"]
    lines = [
        f"# niu command ranking - {report['date']}",
        "",
        f"- shell calls analysed: **{corpus['shell_calls']:,}**",
        f"- sessions: **{corpus['sessions']:,}**",
        f"- distinct commands: **{corpus['distinct_commands']:,}**",
        f"- parse failures: **{corpus['parse_failures']}**",
        "",
        f"Score: `{report['formula']}`",
        "",
        "Gap scale:",
    ]
    for value, meaning in report["gap_scale"].items():
        lines.append(f"- `{value}` - {meaning}")
    lines += [
        "",
        f"> Pinned P0 regardless of rank: {', '.join(f'`{c}`' for c in report['pinned_p0'])}",
        f"> Sample bias: {report['domain_bias']}",
        "",
        "## By calls",
        "",
    ]
    lines += md_table(
        report["views"]["by_calls"],
        ["command", "calls", "sessions", "failures", "availability", "cost", "score", "tier"],
    )
    lines += ["", "## By sessions", ""]
    lines += md_table(
        report["views"]["by_sessions"],
        ["command", "sessions", "calls", "failures", "availability", "cost", "score", "tier"],
    )
    lines += ["", "## By gap (missing or not-yet-installed only)", ""]
    lines += md_table(
        report["views"]["by_gap"],
        ["command", "gap", "failures", "sessions", "calls", "availability", "cost", "score", "tier"],
    )
    # Pinned requirements are printed unconditionally: they are P0 by R2, and
    # their rank is low precisely because the model avoids a missing command.
    pinned_rows = [row for row in report["all"] if row["tier"] == "P0"]
    if pinned_rows:
        lines += ["", "## Pinned P0 (required by R2, not by rank)", ""]
        lines += md_table(
            pinned_rows,
            ["command", "calls", "sessions", "failures", "availability", "cost", "score", "tier"],
        )
        lines.append("")
        lines.append(
            "These stay P0 regardless of how rarely they appear: every observed "
            "call failed, and a missing command suppresses its own demand."
        )

    lines += [
        "",
        "## Cost tiers",
        "",
    ]
    for tier, meaning in COST_LABELS.items():
        lines.append(f"- `{tier}` - {meaning}")
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="analyze.py")
    parser.add_argument("--raw", type=Path, required=True, help="raw.jsonl from extract.mjs")
    parser.add_argument("--date", default=datetime.now(timezone.utc).strftime("%Y-%m-%d"))
    parser.add_argument("--top", type=int, default=60)
    parser.add_argument("--out-dir", type=Path, default=REPORTS)
    args = parser.parse_args(argv)

    if not args.raw.is_file():
        print(f"analyze: raw file not found: {args.raw}", file=sys.stderr)
        return 2

    lock = load_json(LOCK_PATH)
    applets = set(load_json(APPLETS_PATH)["applets"])
    baseline = set(load_json(BASELINE_PATH)["baseline"])
    index = load_json(REPO / lock["index"]["snapshot"])
    official = official_command_map(index)

    agg = aggregate(args.raw)
    table = availability_tables(lock, applets, baseline, official)
    rows = score_rows(agg, table)

    stats_path = args.raw.parent / "stats.json"
    stats = load_json(stats_path) if stats_path.is_file() else {}
    sources = {
        "raw": str(args.raw),
        "stats": str(stats_path) if stats_path.is_file() else None,
        "lock_schema": lock["schema"],
        "index_version": lock["index"]["version"],
        "index_packages": lock["index"]["packages"],
        "winuxcmd_applets": len(applets),
        "baseline_commands": len(baseline),
        "official_commands": len(official),
        "extract": {
            key: stats.get(key)
            for key in ("niu_sessions", "niu_shell_calls", "sessions_scanned", "generated_at")
            if key in stats
        },
    }

    report = build_report(agg, rows, date=args.date, top=args.top, sources=sources)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    json_path = args.out_dir / f"command-ranking-{args.date}.json"
    md_path = args.out_dir / f"command-ranking-{args.date}.md"
    json_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    md_path.write_text(render_markdown(report), encoding="utf-8")
    print(f"analyze: {len(rows)} distinct commands -> {json_path}")
    print(f"analyze: {md_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
