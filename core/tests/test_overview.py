"""The overview assembles and displays only its supplied configuration and states."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from overview import overview


class OverviewTests(unittest.TestCase):
    def test_clean_initiative_counts_only_declared_parts(self) -> None:
        states = {"web": ("running", "tab web"), "worker": ("stopped", "no tab worker"), "aside": ("running", "")}
        result = overview("shop", {"web": "command", "worker": "command"}, [], states)
        states.clear()
        self.assertEqual(result.running, 1)
        self.assertEqual(result.problems, ())
        self.assertEqual(result.lines(detailed=False), ["shop · 1/2 running · ok"])
        self.assertEqual(
            result.lines(detailed=True),
            [
                "shop · 1/2 running · ok",
                "  web: running (command, tab web)",
                "  worker: stopped (command, no tab worker)",
            ],
        )

    def test_two_problems_are_kept_in_order(self) -> None:
        problems = ["parts.web.bogus: unknown key", "parts.web.needs: no part 'worker'"]
        result = overview("shop", {"web": "command"}, problems, {})
        self.assertEqual(result.problems, tuple(problems))
        self.assertEqual(
            result.lines(detailed=True),
            [
                "shop · 0/1 running (1 unknown) · 2 problem(s) in initiative.toml",
                "  web: unknown (command, not checked)",
                "  - parts.web.bogus: unknown key",
                "  - parts.web.needs: no part 'worker'",
            ],
        )

    def test_missing_file_is_not_healthy(self) -> None:
        problem = "no initiatives/shop/initiative.toml (cos new shop makes one)"
        result = overview("shop", {}, [problem], {})
        self.assertEqual(
            result.lines(detailed=True),
            ["shop · 0/0 running · 1 problem(s) in initiative.toml", f"  - {problem}"],
        )
