"""The shared launch parser retains the pi wrapper's argv contract."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from launch_args import FLAGS, LISTS, OPTIONAL, VALUES, arguments


class LaunchArgsTests(unittest.TestCase):
    def test_values_lists_and_flags(self):
        for flag in VALUES | LISTS | OPTIONAL:
            with self.subTest(flag=flag):
                self.assertEqual(list(arguments([flag, "shop"])), [(flag, ["shop"])])
                self.assertEqual(list(arguments([f"{flag}=shop", "brief"])), [(flag, ["shop"]), ("", ["brief"])])
        for flag in FLAGS:
            self.assertEqual(list(arguments([flag])), [(flag, [])])
        self.assertEqual(list(arguments(["--tools", "Read", "Write"])), [("--tools", ["Read", "Write"])])
        self.assertEqual(list(arguments(["--", "--unknown"])), [("", ["--", "--unknown"])])
        self.assertEqual(list(arguments(["--teleport"])), [("--teleport", [])])

    def test_errors_are_unchanged(self):
        for flag in ("--resume", "--mcp-config"):
            with self.assertRaisesRegex(ValueError, f"^{flag} needs a value$"):
                list(arguments([flag, "--print"]))
        with self.assertRaisesRegex(
            ValueError, "^unknown argument '--bad'; remove it from the launcher or choose Claude Code$"
        ):
            list(arguments(["--bad"]))
