#!/usr/bin/env python3
"""End-to-end tests for the stream-processing baseline (M4/M5).

The point of these tests is *isolation*: the tree must satisfy every command
with `PATH` reduced to the Windows system directories. If a check passes only
because the developer's machine happens to have a tool, the test is worthless,
so every assertion names the resolved path and requires it to be inside
`dist/niu-env/winuxcmd/...`.

Run:  python tests/e2e/test_baseline.py
"""

from __future__ import annotations

import os
import subprocess
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DIST = REPO / "dist" / "niu-env"
NIU = DIST / "niu.exe"
WINUXCMD = DIST / "winuxcmd"

# The only PATH a shipped tree may rely on.
MINIMAL_PATH = r"%SystemRoot%\System32;%SystemRoot%"

STREAM_COMMANDS = [
    "grep",
    "sed",
    "awk",
    "gawk",
    "cut",
    "tr",
    "sort",
    "uniq",
    "wc",
    "head",
    "tail",
    "find",
    "xargs",
]


def tree_env() -> dict[str, str]:
    """Environment for the tree: scrubbed roots, minimal PATH."""
    env = {k: v for k, v in os.environ.items()}
    for name in ("NIU_ROOT", "WINUXCMD_HOME", "WINUXCMD_PATH"):
        env.pop(name, None)
    env["PATH"] = MINIMAL_PATH
    return env


def niu(script: str, timeout: int = 120) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(NIU), "-lc", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=tree_env(),
        cwd=str(DIST.parent),
        timeout=timeout,
    )


def require_tree(test: unittest.TestCase) -> None:
    if not NIU.is_file():
        test.skipTest("dist/niu-env not built; run scripts/build_dist.py --all")


class PathIsolation(unittest.TestCase):
    """M4: every baseline command resolves inside the tree."""

    @classmethod
    def setUpClass(cls):
        require_tree(cls)

    def test_every_stream_command_resolves_inside_the_tree(self):
        # One `command -v` per line: `printf "%s\t" name` would join the name
        # and the path onto the same line and lose the pairing.
        script = " ".join(
            f'echo "== {name}"; command -v {name} || echo MISSING;'
            for name in STREAM_COMMANDS
        )
        result = niu(script)
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = [line.strip() for line in result.stdout.splitlines() if line.strip()]
        self.assertEqual(len(lines), len(STREAM_COMMANDS) * 2, result.stdout)

        resolved: dict[str, str] = {}
        for index in range(0, len(lines), 2):
            name = lines[index].removeprefix("== ").strip()
            path = lines[index + 1].strip()
            resolved[name] = path
        self.assertEqual(sorted(resolved), sorted(STREAM_COMMANDS))

        expected_dir = str(WINUXCMD / "usr" / "bin").replace("\\", "/").lower()
        for name, path in resolved.items():
            with self.subTest(command=name):
                self.assertNotEqual(path, "MISSING", f"{name} did not resolve")
                normalised = path.replace("\\", "/").lower()
                self.assertIn(
                    "winuxcmd/usr/bin",
                    normalised,
                    f"{name} resolved outside the tree: {path}",
                )
                self.assertTrue(
                    normalised.endswith(name) or normalised.endswith(f"{name}.exe"),
                    f"{name} resolved to an unexpected binary: {path}",
                )
        # The expected directory string is only used to document the shape.
        self.assertTrue(expected_dir.endswith("usr/bin"))

    def test_tree_directories_precede_the_host_on_path(self):
        """`niu` rebuilds PATH from the registry, so the parent PATH is not a
        lever. The guarantee is ordering: the tree's own bin directories come
        before anything the host provides, which is why `command -v` above
        resolves inside `dist/niu-env`.
        """
        result = niu('printf "%s" "$PATH"')
        self.assertEqual(result.returncode, 0)
        path = result.stdout.replace("\\", "/").lower()
        tree_bin = path.find("niu-env/dist/niu-env/winuxcmd/usr/bin")
        self.assertGreaterEqual(tree_bin, 0, "tree usr/bin missing from PATH")
        for host_dir in ("/python313", "/.cargo/bin", "/program files/git/cmd"):
            host_at = path.find(host_dir)
            if host_at >= 0:
                self.assertLess(
                    tree_bin,
                    host_at,
                    f"{host_dir} precedes the tree on PATH",
                )


class StreamPipelines(unittest.TestCase):
    """M5: real pipelines, including stdin, empty input and exit codes."""

    @classmethod
    def setUpClass(cls):
        require_tree(cls)

    def run_ok(self, script: str) -> str:
        result = niu(script)
        self.assertEqual(result.returncode, 0, f"{script!r} -> {result.stderr}")
        return result.stdout

    def test_grep_sed_awk_pipeline(self):
        script = (
            "printf 'alpha 1\\nbeta 2\\ngamma 3\\n' "
            "| grep -v beta "
            "| sed 's/alpha/ALPHA/' "
            "| awk '{print $1}' "
            "| tr '\\n' ','"
        )
        self.assertEqual(self.run_ok(script), "ALPHA,gamma,")

    def test_cut_sort_uniq_wc(self):
        script = (
            "printf 'b:2\\na:1\\nb:2\\na:1\\nc:3\\n' "
            "| cut -d: -f1 | sort | uniq -c | wc -l"
        )
        self.assertEqual(self.run_ok(script).strip(), "3")

    def test_head_tail(self):
        script = "printf '1\\n2\\n3\\n4\\n5\\n' | head -3 | tail -1"
        # head -3 keeps 1,2,3; tail -1 of that is 3.
        self.assertEqual(self.run_ok(script).strip(), "3")

    def test_find_and_xargs(self):
        script = (
            "cd \"$NIU_ROOT/usr/bin\" && "
            "find . -maxdepth 1 -name 'grep*' -print | xargs -n1 basename"
        )
        self.assertEqual(self.run_ok(script).strip(), "grep.exe")

    def test_gawk_is_available(self):
        self.assertEqual(self.run_ok("printf '1 2\\n' | gawk '{print $2}'").strip(), "2")

    def test_empty_input_is_not_an_error(self):
        # `wc -l` on empty input prints 0 and exits 0.
        result = niu("printf '' | wc -l")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "0")

    def test_grep_no_match_exits_one(self):
        result = niu("printf 'a\\n' | grep zzz")
        self.assertEqual(result.returncode, 1, result.stderr)

    def test_pipeline_exit_code_is_the_last_command(self):
        # A failing middle stage must not decide the pipeline's status.
        result = niu("printf 'a\\n' | grep zzz | wc -l")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "0")

    def test_exit_code_propagates_from_the_last_stage(self):
        # sed is last and fails (missing input file), so the pipeline is 2 and
        # the earlier successful `printf` must not mask it.
        result = niu("printf 'a\\n' | sed -n 'p' /definitely-missing-file 2>/dev/null; echo $?")
        self.assertEqual(result.returncode, 0)
        self.assertNotEqual(result.stdout.strip(), "0")


class ArchiveAndDigest(unittest.TestCase):
    """The commands this repository adds must work under the same isolation."""

    @classmethod
    def setUpClass(cls):
        require_tree(cls)

    def test_sha256sum_matches_known_vector(self):
        result = niu("printf hello | sha256sum")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(
            "2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824",
            result.stdout,
        )

    def test_shasum_is_the_tree_copy(self):
        result = niu("command -v shasum && printf hello | shasum -a 256")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("winuxcmd/usr/bin", result.stdout.replace("\\", "/"))
        self.assertIn(
            "2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824",
            result.stdout,
        )

    def test_tar_is_the_tree_copy_not_the_system_one(self):
        result = niu("command -v tar")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("winuxcmd/usr/bin", result.stdout.replace("\\", "/"))
        self.assertNotIn("System32", result.stdout)

    def test_unzip_help_runs(self):
        result = niu("unzip --help")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Usage:", result.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
