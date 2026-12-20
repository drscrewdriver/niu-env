#!/usr/bin/env python3
"""Fixtures for ``shell_parse`` - each case pins a mistake seen in real data."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "rank"))

from shell_parse import command_names, parse_commands  # noqa: E402


class ParserBasics(unittest.TestCase):
    def test_simple_command(self):
        self.assertEqual(command_names("ls -la"), ["ls"])

    def test_pipeline(self):
        self.assertEqual(command_names("grep foo x | sort | uniq -c"), ["grep", "sort", "uniq"])

    def test_and_or_chain(self):
        self.assertEqual(
            command_names("cd /e/x && git status --short || echo fail"),
            ["cd", "git", "echo"],
        )

    def test_semicolon_and_newline(self):
        self.assertEqual(command_names("pwd; whoami\nhostname"), ["pwd", "whoami", "hostname"])

    def test_background(self):
        self.assertEqual(command_names("sleep 1 & echo done"), ["sleep", "echo"])

    def test_absolute_path_is_stripped(self):
        self.assertEqual(command_names("/usr/bin/git.exe status"), ["git"])
        self.assertEqual(command_names(r"C:\Windows\System32\tar.exe -tf x.tar"), ["tar"])

    def test_assignment_only_is_flagged(self):
        parsed = parse_commands("FOO=1 BAR=2")
        self.assertEqual(len(parsed), 1)
        self.assertTrue(parsed[0].is_assignment)
        self.assertEqual(command_names("FOO=1 BAR=2"), [])

    def test_assignment_prefix_is_not_a_command(self):
        self.assertEqual(command_names("FOO=1 ls -la"), ["ls"])

    def test_builtin_is_flagged(self):
        parsed = parse_commands("echo hi")
        self.assertEqual(parsed[0].name, "echo")
        self.assertTrue(parsed[0].is_builtin)


class Quoting(unittest.TestCase):
    def test_single_quoted_text_is_not_a_command(self):
        self.assertEqual(command_names("grep 'sed awk | xargs' file"), ["grep"])

    def test_double_quoted_text_is_not_a_command(self):
        self.assertEqual(command_names('echo "rm -rf / | cat"'), ["echo"])

    def test_operator_inside_quotes_does_not_split(self):
        self.assertEqual(command_names("printf 'a;b|c&&d'"), ["printf"])

    def test_node_inline_code_is_not_ranked(self):
        # The classic failure: `const`/`import` from inline JS reaching the top.
        names = command_names('node -e "const x = require(\'fs\'); import(\'y\')"')
        self.assertEqual(names, ["node"])

    def test_python_inline_code_is_not_ranked(self):
        names = command_names('python -c "import os; os.system(\'ls\')"')
        self.assertEqual(names, ["python"])

    def test_comment_is_dropped(self):
        self.assertEqual(command_names("ls # grep sed awk"), ["ls"])


class Substitutions(unittest.TestCase):
    def test_dollar_paren_contains_commands(self):
        names = command_names("echo $(git rev-parse HEAD)")
        self.assertEqual(names, ["echo", "git"])

    def test_backtick_contains_commands(self):
        names = command_names("echo `hostname`")
        self.assertEqual(names, ["echo", "hostname"])

    def test_nested_substitution(self):
        names = command_names("x=$(printf '%s' $(date +%s))")
        self.assertIn("printf", names)
        self.assertIn("date", names)


class Heredocs(unittest.TestCase):
    def test_heredoc_body_is_not_ranked(self):
        command = (
            "cat > /tmp/x.mjs <<'EOF'\n"
            "import fs from 'node:fs';\n"
            "const x = 1;\n"
            "EOF\n"
            "node /tmp/x.mjs\n"
        )
        names = command_names(command)
        self.assertEqual(names, ["cat", "node"])
        self.assertNotIn("import", names)
        self.assertNotIn("const", names)

    def test_heredoc_with_dash_terminator(self):
        command = "cat <<-EOF\n\tgrep sed\n\tEOF\nls\n"
        self.assertEqual(command_names(command), ["cat", "ls"])

    def test_two_heredocs_in_one_line(self):
        # `<(...)` here is process substitution, not an input redirect: the
        # inner commands must survive the redirection stripper.
        command = "diff <(echo a) <(echo b) <<A <<B\nA\nB\n"
        self.assertEqual(command_names(command), ["diff", "echo", "echo"])


class Redirections(unittest.TestCase):
    """Redirections are not commands - a naive split ranked `1` and `>`."""

    def test_stderr_dup_does_not_become_a_command(self):
        self.assertEqual(command_names("ls -la 2>&1 | head -20"), ["ls", "head"])

    def test_redirect_to_dev_null(self):
        self.assertEqual(command_names("echo hi > /dev/null 2>&1"), ["echo"])

    def test_append_redirect(self):
        self.assertEqual(command_names("grep x f >> log 2>&1"), ["grep"])

    def test_input_redirect(self):
        self.assertEqual(command_names("sort < in.txt > out.txt"), ["sort"])

    def test_amp_redirect(self):
        self.assertEqual(command_names("cmd &> out.txt"), ["cmd"])

    def test_redirect_inside_quotes_is_untouched(self):
        self.assertEqual(command_names("echo 'a > b' | wc -l"), ["echo", "wc"])

    def test_fd_number_is_not_a_command(self):
        self.assertEqual(command_names("make 2> err.log"), ["make"])


class Wrappers(unittest.TestCase):
    def test_env_wrapper(self):
        self.assertEqual(command_names("env FOO=1 grep x y"), ["grep"])

    def test_command_wrapper(self):
        self.assertEqual(command_names("command -v unzip"), ["unzip"])

    def test_time_wrapper(self):
        self.assertEqual(command_names("time cargo build"), ["cargo"])

    def test_xargs_command(self):
        self.assertEqual(command_names("find . -name '*.py' | xargs grep -l foo"), ["find", "grep"])

    def test_timeout_wrapper(self):
        self.assertEqual(command_names("timeout 30 npm test"), ["npm"])

    def test_sudo_wrapper(self):
        self.assertEqual(command_names("sudo apt-get install -y jq"), ["apt-get"])


class ReservedWords(unittest.TestCase):
    def test_for_loop_body_is_ranked(self):
        names = command_names("for f in a b; do echo $f; done")
        self.assertEqual(names, ["echo"])

    def test_if_body_is_ranked(self):
        names = command_names("if [ -f x ]; then cat x; fi")
        self.assertEqual(names, ["cat"])

    def test_case_arms_are_ranked(self):
        names = command_names("case $1 in a) ls;; esac")
        self.assertIn("ls", names)
        self.assertNotIn("case", names)
        self.assertNotIn("esac", names)


class RealWorldShapes(unittest.TestCase):
    def test_cd_chain_with_pipe(self):
        names = command_names("cd /e/x && ls -la | head -20")
        self.assertEqual(names, ["cd", "ls", "head"])

    def test_path_with_spaces(self):
        self.assertEqual(command_names('ls "/c/Program Files/x"'), ["ls"])

    def test_empty_and_whitespace(self):
        self.assertEqual(command_names(""), [])
        self.assertEqual(command_names("   \n  "), [])

    def test_unbalanced_quote_does_not_crash(self):
        self.assertEqual(command_names('echo "unterminated'), ["echo"])

    def test_dedup_is_not_applied_here(self):
        # The parser reports occurrences; aggregation happens later.
        self.assertEqual(command_names("ls; ls; ls"), ["ls", "ls", "ls"])


class SubstitutionAssignments(unittest.TestCase):
    """`v=$(npm view ...)` produced a phantom `view` command in the first run."""

    def test_assignment_body_is_not_ranked_twice(self):
        command = (
            "cd /e/x && for i in 1 2 3; do sleep 30; "
            'v=$(npm view pkg@1.0.0 version 2>&1 | tail -1); echo "$v"; done'
        )
        names = command_names(command)
        self.assertIn("npm", names)
        self.assertIn("tail", names)
        self.assertNotIn("view", names)

    def test_operators_inside_substitution_do_not_split(self):
        names = command_names("x=$(printf '%s' $(date +%s))")
        self.assertEqual(names, ["printf", "date"])

    def test_plain_assignment_still_skipped(self):
        self.assertEqual(command_names("FOO=1 ls -la"), ["ls"])


class NoiseRejection(unittest.TestCase):
    """Tokens that are not command names must not reach the ranking."""

    def test_unexpanded_variable_is_kept_by_parser_but_filtered_later(self):
        # The parser reports what it sees; analyze.py drops non-identifier names.
        self.assertEqual(command_names("$c --flag"), ["$c"])



if __name__ == "__main__":
    unittest.main(verbosity=2)
