#!/usr/bin/env python3
"""Pin the ranking formula to hand-computed numbers.

The score is `0.45*session_pct + 0.30*call_pct + 0.25*gap`. If anyone changes
the weights, the gap scale or the availability classification, these cases must
be updated deliberately - they exist so the published report stays recomputable.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "rank"))

from analyze import score_rows, tier_of  # noqa: E402


def fixture_agg():
    return {
        "total_calls": 100,
        "total_sessions": 3,
        "parse_failures": 0,
        "calls": {"grep": 50, "unzip": 30, "jq": 20},
        "sessions": {"grep": 3, "unzip": 2, "jq": 1},
        "failures": {"grep": 0, "unzip": 3, "jq": 0},
    }


def fixture_table():
    return {
        "grep": {
            "availability": "builtin-winuxcmd",
            "cost": "C0",
            "package": None,
            "version": None,
            "license": None,
        },
        "jq": {
            "availability": "wpm-official",
            "cost": "C1",
            "package": "jq",
            "version": "1.8.2",
            "license": "MIT",
        },
    }


class ScoreFormula(unittest.TestCase):
    def setUp(self):
        self.rows = {row["command"]: row for row in score_rows(fixture_agg(), fixture_table())}

    def test_available_command_scores_without_gap(self):
        grep = self.rows["grep"]
        self.assertEqual(grep["gap"], 0)
        # session_pct = 100, call_pct = 100 -> 0.45*100 + 0.30*100
        self.assertAlmostEqual(grep["score"], 75.0, places=3)

    def test_missing_with_failure_gets_full_gap(self):
        unzip = self.rows["unzip"]
        self.assertEqual(unzip["availability"], "missing")
        self.assertEqual(unzip["gap"], 100)
        # session_pct = 200/3, call_pct = 60
        expected = 0.45 * (100.0 * 2 / 3) + 0.30 * 60.0 + 0.25 * 100.0
        self.assertAlmostEqual(unzip["score"], round(expected, 3), places=3)

    def test_official_package_gets_partial_gap(self):
        jq = self.rows["jq"]
        self.assertEqual(jq["availability"], "wpm-official")
        self.assertEqual(jq["gap"], 20)
        expected = 0.45 * (100.0 * 1 / 3) + 0.30 * 40.0 + 0.25 * 20.0
        self.assertAlmostEqual(jq["score"], round(expected, 3), places=3)

    def test_rows_are_sorted_by_score_then_sessions_then_calls(self):
        ordered = score_rows(fixture_agg(), fixture_table())
        scores = [row["score"] for row in ordered]
        self.assertEqual(scores, sorted(scores, reverse=True))


class GapScale(unittest.TestCase):
    def test_missing_without_failure_is_sixty(self):
        agg = {
            "total_calls": 1,
            "total_sessions": 1,
            "parse_failures": 0,
            "calls": {"perl": 1},
            "sessions": {"perl": 1},
            "failures": {},
        }
        row = score_rows(agg, {})[0]
        self.assertEqual(row["gap"], 60)
        self.assertEqual(row["availability"], "missing")

    def test_missing_with_failure_is_hundred(self):
        agg = {
            "total_calls": 1,
            "total_sessions": 1,
            "parse_failures": 0,
            "calls": {"perl": 1},
            "sessions": {"perl": 1},
            "failures": {"perl": 1},
        }
        row = score_rows(agg, {})[0]
        self.assertEqual(row["gap"], 100)


class Tiers(unittest.TestCase):
    def test_pinned_p0_wins_over_availability(self):
        self.assertEqual(tier_of("C2", "missing", "unzip", {"unzip": "R2"}), "P0")

    def test_baseline_command_is_baseline(self):
        self.assertEqual(tier_of("C0", "builtin-winuxcmd", "grep", {}), "baseline")

    def test_official_p1_candidate(self):
        self.assertEqual(tier_of("C1", "wpm-official", "jq", {}), "P1")

    def test_official_but_not_a_p1_candidate(self):
        self.assertEqual(tier_of("C1", "wpm-official", "curl", {}), "P1-review")

    def test_large_runtime_is_a_non_goal(self):
        self.assertEqual(tier_of("C3", "wpm-official", "node", {}), "non-goal")

    def test_missing_command_is_p2(self):
        self.assertEqual(tier_of("C2", "missing", "agent-reach", {}), "P2")


if __name__ == "__main__":
    unittest.main(verbosity=2)
