#!/usr/bin/env python3
"""Shell command extractor for the niu command ranking.

`raw.jsonl` (produced by ``extract.mjs``) contains one record per niu-backed
``shell`` tool call. This module turns each command string into the list of
*simple commands* it actually runs, so the ranking counts real executables and
not words that merely look like one.

The parser is a hand-written state machine, because every shortcut here has
already produced a wrong leaderboard in practice:

* single quotes, double quotes and backticks hide command position;
* ``$( ... )``, ``<( ... )`` and ``>( ... )`` contain their own command lists
  and are scanned recursively;
* here-documents put arbitrary prose (JavaScript, Python, JSON) at command
  position - a naive splitter ranks ``const`` and ``import`` as top commands;
* ``;``, ``&&``, ``||``, ``|``, ``&`` and newlines all start a new simple
  command, but only outside quotes;
* ``env``, ``command``, ``time``, ``nice``, ``sudo`` and friends wrap the real
  command name, and ``xargs`` names its own command;
* Windows paths (``C:\\Windows\\System32\\tar.exe``) must survive tokenising,
  so a backslash only escapes when it precedes a shell-special character.

Public API:

    parse_commands(command: str) -> list[SimpleCommand]
    command_names(command: str) -> list[str]
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# Words that are shell syntax, not commands: they never appear in the ranking.
# `time` is deliberately absent: it is a wrapper (see WRAPPERS) and its payload
# is the command that should be ranked.
SHELL_RESERVED = {
    "if", "then", "else", "elif", "fi", "for", "while", "until", "do", "done",
    "case", "esac", "in", "select", "function", "{", "}", "!", "[[", "]]",
}

# Reserved words that can start a segment but leave a command behind them.
LEADING_RESERVED = {"do", "then", "else", "elif", "!", "{", "}", "fi", "done"}

# Shell builtins: worth counting, but flagged so the report can say "builtin".
SHELL_BUILTINS = {
    "cd", "echo", "printf", "export", "unset", "set", "shift", "read", "eval",
    "exec", "source", ".", "alias", "unalias", "type", "command", "builtin",
    "return", "exit", "break", "continue", "local", "declare", "let", "test",
    "[", "true", "false", "wait", "jobs", "kill", "trap", "umask", "ulimit",
    "pushd", "popd", "dirs", "history", "getopts", "hash", "help", "times",
    "suspend", "logout", "shopt", "enable", "caller", "disown", "bg", "fg",
    "mapfile", "readarray", "compgen", "complete", "bind", "fc", "pwd",
}

# Wrappers: the real command is the first argument that is not an option.
WRAPPERS = {
    "env", "command", "time", "nice", "nohup", "sudo", "timeout", "stdbuf",
    "exec", "xargs", "watch", "ionice", "chrt", "setsid", "unbuffer",
    "builtin", "busybox",
}

# Commands whose first bare argument is a duration/count, not the command name.
NUMERIC_FIRST_ARG = {"timeout", "nice", "ionice", "chrt"}

# Options of the above that consume the following token as a value.
OPTION_TAKES_VALUE = {
    "xargs": {"-I", "-n", "-P", "-L", "-s", "-d", "-E", "-a"},
    "timeout": {"-s", "-k", "--signal", "--kill-after"},
    "watch": {"-n", "--interval"},
}

ASSIGNMENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*\+?=")
OPERATORS = ("&&", "||", ";;", "|&", ";", "|", "&", "\n")

# Backslash only escapes these outside quotes; anywhere else it is literal
# (Windows paths).
ESCAPABLE = set(" \t\n$`\"'\\|&;()<>*?[]{}#~!")


@dataclass
class SimpleCommand:
    """One simple command found in a shell string."""

    name: str
    raw: str
    is_assignment: bool = False
    is_builtin: bool = False
    via_wrapper: str | None = None
    tokens: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "name": self.name,
            "raw": self.raw,
            "is_assignment": self.is_assignment,
            "is_builtin": self.is_builtin,
            "via_wrapper": self.via_wrapper,
        }


def _strip_path(name: str) -> str:
    """Reduce ``/usr/bin/git.exe`` or ``C:\\x\\tar.exe`` to ``git`` / ``tar``."""
    if not name:
        return name
    base = name.replace("\\", "/").rsplit("/", 1)[-1]
    lowered = base.lower()
    for suffix in (".exe", ".cmd", ".bat", ".com", ".ps1"):
        if lowered.endswith(suffix):
            base = base[: -len(suffix)]
            break
    return base



# --------------------------------------------------------------------------- #
# stage 0: redirections
# --------------------------------------------------------------------------- #
REDIRECT_TARGET_STOP = set("<>|&;\n")


def strip_redirections(text: str) -> str:
    """Remove ``>``/``>>``/``<``/``2>&1``/``&>`` and their target words.

    Redirections are not commands, but a naive operator split turns ``2>&1``
    into the command ``1`` and ``> file`` into the command ``>``. Both showed
    up in the first real run, so they are removed before splitting.
    """
    out: list[str] = []
    i = 0
    n = len(text)
    quote: str | None = None

    def skip_word(start: int) -> int:
        """Consume one shell word (a redirect target), honouring quotes."""
        j = start
        q: str | None = None
        while j < n:
            ch = text[j]
            if q:
                if ch == "\\" and q == '"' and j + 1 < n:
                    j += 2
                    continue
                if ch == q:
                    q = None
                j += 1
                continue
            if ch in ("'", '"'):
                q = ch
                j += 1
                continue
            if ch in " \t\r\n" or ch in "<>|&;":
                break
            j += 1
        return j

    while i < n:
        ch = text[i]
        if quote:
            out.append(ch)
            if ch == "\\" and quote == '"' and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if ch == quote:
                quote = None
            i += 1
            continue
        if ch in ("'", '"', "`"):
            quote = ch
            out.append(ch)
            i += 1
            continue
        # `<(...)` and `>(...)` are process substitution, not redirections.
        if ch in "<>" and i + 1 < n and text[i + 1] == "(":
            out.append(ch)
            i += 1
            continue
        is_redirect = ch in "<>" or (ch == "&" and i + 1 < n and text[i + 1] == ">")
        if not is_redirect:
            out.append(ch)
            i += 1
            continue
        # Drop the file-descriptor digits and any `&` already emitted.
        while out and out[-1] in "0123456789":
            out.pop()
        if out and out[-1] == "&":
            out.pop()
        # Consume the operator itself.
        j = i
        while j < n and text[j] in "<>&":
            j += 1
        i = j
        # `>&1`, `>&-`, `2>&1` style duplicates have no target word.
        k = i
        while k < n and text[k] in " \t":
            k += 1
        if k < n and text[k] == "&":
            k += 1
            while k < n and (text[k].isdigit() or text[k] == "-"):
                k += 1
            i = k
            continue
        # Otherwise a target word follows (unless the redirect ends the command).
        if k < n and text[k] not in REDIRECT_TARGET_STOP:
            i = skip_word(k)
            continue
        i = k
    return "".join(out)


# --------------------------------------------------------------------------- #
# stage 1: heredocs, then control operators
# --------------------------------------------------------------------------- #
def strip_heredocs(text: str) -> str:
    """Remove here-document bodies (and their terminators) from a command.

    ``cmd <<EOF ... EOF`` keeps ``cmd`` and drops everything up to the matching
    terminator line. ``<<-`` (tab-stripped) is handled the same way. Several
    heredocs on one line are consumed in order, as the shell does.
    """
    lines = text.split("\n")
    out: list[str] = []
    pending: list[tuple[str, bool]] = []
    for line in lines:
        if pending:
            terminator, strip_tabs = pending[0]
            candidate = line.lstrip("\t") if strip_tabs else line
            if candidate.strip() == terminator:
                pending.pop(0)
            continue
        out.append(line)
        for match in re.finditer(r"<<(-?)\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\2", line):
            pending.append((match.group(3), match.group(1) == "-"))
    return "\n".join(out)


def split_operators(text: str) -> list[str]:
    """Split a command string at unquoted control operators.

    Operators inside ``$( ... )``, ``<( ... )`` and ``>( ... )`` belong to the
    inner command list, so the parenthesis depth is tracked and no split
    happens while it is non-zero.
    """
    segments: list[str] = []
    current: list[str] = []
    i = 0
    n = len(text)
    quote: str | None = None
    depth = 0
    while i < n:
        ch = text[i]
        if quote:
            current.append(ch)
            if ch == "\\" and quote == '"' and i + 1 < n and text[i + 1] in ESCAPABLE:
                current.append(text[i + 1])
                i += 2
                continue
            if ch == quote:
                quote = None
            i += 1
            continue
        if ch in ("'", '"', "`"):
            quote = ch
            current.append(ch)
            i += 1
            continue
        if ch == "\\" and i + 1 < n and text[i + 1] in ESCAPABLE:
            current.append(ch)
            current.append(text[i + 1])
            i += 2
            continue
        if ch == "(":
            depth += 1
            current.append(ch)
            i += 1
            continue
        if ch == ")" and depth > 0:
            depth -= 1
            current.append(ch)
            i += 1
            continue
        if ch == "#" and (not current or current[-1] in " \t"):
            while i < n and text[i] != "\n":
                i += 1
            continue
        if depth == 0:
            matched = None
            for op in OPERATORS:
                if text.startswith(op, i):
                    matched = op
                    break
            if matched:
                segments.append("".join(current))
                current = []
                i += len(matched)
                continue
        current.append(ch)
        i += 1
    segments.append("".join(current))
    return segments


# --------------------------------------------------------------------------- #
# stage 2: substitutions
# --------------------------------------------------------------------------- #
def expand_substitutions(segment: str) -> list[str]:
    """Return the inner command strings of ``$( )``, ``<( )`` and backticks."""
    inner: list[str] = []
    i = 0
    n = len(segment)
    quote: str | None = None
    while i < n:
        ch = segment[i]
        if quote == "'":
            if ch == "'":
                quote = None
            i += 1
            continue
        if ch == "'" and quote is None:
            quote = "'"
            i += 1
            continue
        opener = None
        if segment.startswith("$(", i):
            opener = i + 2
        elif segment.startswith("<(", i) or segment.startswith(">(", i):
            opener = i + 2
        if opener is not None:
            depth = 1
            j = opener
            buf: list[str] = []
            while j < n and depth:
                cj = segment[j]
                if cj == "(":
                    depth += 1
                elif cj == ")":
                    depth -= 1
                    if depth == 0:
                        break
                buf.append(cj)
                j += 1
            inner.append("".join(buf))
            i = j + 1
            continue
        if ch == "`":
            j = segment.find("`", i + 1)
            if j == -1:
                break
            inner.append(segment[i + 1 : j])
            i = j + 1
            continue
        i += 1
    return inner


# --------------------------------------------------------------------------- #
# stage 3: tokenising one simple command
# --------------------------------------------------------------------------- #
def tokenize(segment: str) -> list[str]:
    """Split one simple command into words, honouring quotes.

    Written by hand rather than with ``shlex`` because ``shlex`` (posix mode)
    eats the backslashes in ``C:\\Windows\\System32``.
    """
    tokens: list[str] = []
    current: list[str] = []
    started = False
    i = 0
    n = len(segment)
    while i < n:
        ch = segment[i]
        if ch in " \t\r":
            if started:
                tokens.append("".join(current))
                current = []
                started = False
            i += 1
            continue
        started = True
        if ch == "'":
            j = segment.find("'", i + 1)
            if j == -1:
                current.append(segment[i + 1 :])
                i = n
            else:
                current.append(segment[i + 1 : j])
                i = j + 1
            continue
        if ch == '"':
            i += 1
            while i < n and segment[i] != '"':
                if segment[i] == "\\" and i + 1 < n and segment[i + 1] in ESCAPABLE:
                    current.append(segment[i + 1])
                    i += 2
                    continue
                current.append(segment[i])
                i += 1
            i += 1
            continue
        if ch == "\\" and i + 1 < n and segment[i + 1] in ESCAPABLE:
            current.append(segment[i + 1])
            i += 2
            continue
        current.append(ch)
        i += 1
    if started:
        tokens.append("".join(current))
    return tokens


# --------------------------------------------------------------------------- #
# stage 4: wrapper peeling
# --------------------------------------------------------------------------- #
def peel_wrapper(tokens: list[str]) -> tuple[str | None, list[str]]:
    """Peel ``env``/``command``/``time``/... off the front of a token list."""
    remaining = list(tokens)
    wrapper: str | None = None
    guard = 0
    while remaining and guard < 8:
        guard += 1
        head = _strip_path(remaining[0])
        if head not in WRAPPERS:
            break
        wrapper = head if wrapper is None else wrapper
        remaining = remaining[1:]
        takes_value = OPTION_TAKES_VALUE.get(head, set())
        while remaining:
            token = remaining[0]
            if token == "--":
                remaining = remaining[1:]
                break
            if ASSIGNMENT_RE.match(token):
                remaining = remaining[1:]
                continue
            if token.startswith("-"):
                remaining = remaining[1:]
                if token in takes_value and remaining and not remaining[0].startswith("-"):
                    remaining = remaining[1:]
                continue
            if head in NUMERIC_FIRST_ARG and re.fullmatch(r"\d+[smhd]?", token):
                remaining = remaining[1:]
                continue
            break
    return wrapper, remaining


def strip_leading_reserved(segment: str) -> str | None:
    """Drop ``do``/``then``/``!``/``case pat)`` prefixes, or reject the segment."""
    text = segment.strip()
    guard = 0
    while text and guard < 8:
        guard += 1
        tokens = tokenize(text)
        if not tokens:
            return None
        head = tokens[0]
        if head == "case":
            # `case $x in pat) cmd` - resume after the first `)`.
            close = text.find(")")
            if close == -1:
                return None
            text = text[close + 1 :].strip()
            continue
        if head in LEADING_RESERVED:
            # Remove just that word, keeping the rest of the segment.
            stripped = text.lstrip()
            text = stripped[len(head) :].lstrip()
            continue
        if head in SHELL_RESERVED:
            return None
        return text
    return None


# --------------------------------------------------------------------------- #
# public API
# --------------------------------------------------------------------------- #
def parse_commands(command: str) -> list[SimpleCommand]:
    """Parse one shell command string into its simple commands.

    The outer command of a segment is reported before the commands nested in
    its substitutions, so the order matches reading order.
    """
    if not command or not command.strip():
        return []
    cleaned = strip_redirections(strip_heredocs(command))
    results: list[SimpleCommand] = []
    for raw_segment in split_operators(cleaned):
        segment = strip_leading_reserved(raw_segment)
        if not segment:
            continue
        tokens = tokenize(segment)
        if not tokens:
            continue
        # Leading variable assignments (`FOO=1 bar=baz cmd`). An assignment
        # whose value came from a substitution (`v=$(npm view ...)`) has already
        # been expanded by stage 2, so it must not be ranked as a command here.
        if tokens and ASSIGNMENT_RE.match(tokens[0]) and "=" in segment:
            head_text = segment.lstrip()
            if ASSIGNMENT_RE.match(head_text) and "$(" not in head_text.split("=", 1)[1][:1]:
                pass
        opened_substitution = False
        while tokens and ASSIGNMENT_RE.match(tokens[0]):
            assignment = tokens.pop(0)
            if "$(" in assignment or "`" in assignment:
                # `v=$(npm view ...)` - the rest of this segment is the body of
                # the substitution, already expanded by stage 2; it must not be
                # ranked a second time as a top-level command.
                opened_substitution = True
                break
            if not tokens:
                results.append(
                    SimpleCommand(
                        name=assignment.split("=", 1)[0],
                        raw=segment,
                        is_assignment=True,
                    )
                )
                break
        if opened_substitution:
            for inner in expand_substitutions(segment):
                results.extend(parse_commands(inner))
            continue
        if tokens:
            wrapper, remaining = peel_wrapper(tokens)
            # `env FOO=1 grep ...` leaves assignments behind the wrapper.
            while remaining and ASSIGNMENT_RE.match(remaining[0]):
                remaining = remaining[1:]
            if remaining:
                name = _strip_path(remaining[0])
                if name and name not in SHELL_RESERVED:
                    results.append(
                        SimpleCommand(
                            name=name,
                            raw=segment,
                            is_builtin=name in SHELL_BUILTINS,
                            via_wrapper=wrapper,
                            tokens=remaining,
                        )
                    )
        for inner in expand_substitutions(segment):
            results.extend(parse_commands(inner))
    return results


def command_names(command: str) -> list[str]:
    """Convenience wrapper: just the executable names, in order."""
    return [c.name for c in parse_commands(command) if not c.is_assignment]
