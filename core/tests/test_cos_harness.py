"""Run the harness wrapper up to its exec boundary."""

from __future__ import annotations

import os
import runpy
import unittest
from pathlib import Path
from unittest import mock


class CosHarness(unittest.TestCase):
    def test_specialist_role_reaches_the_launcher(self):
        script = Path(__file__).resolve().parents[1] / "bin" / "cos-harness.py"
        main = runpy.run_path(str(script))["main"]
        with (
            mock.patch.dict(os.environ, {"COS_SPECIALIST": "card", "PATH": os.defpath}, clear=True),
            mock.patch.object(os, "execvpe", side_effect=SystemExit(0)) as launch,
            self.assertRaises(SystemExit),
        ):
            main(["--harness", "pi", "--role", "specialist", "--initiative", "owner", "--", "claude"])
        exe, argv, env = launch.call_args.args
        self.assertEqual((exe, argv), ("claude", ["claude"]))
        self.assertEqual(
            (env["COS_ROLE"], env["COS_INITIATIVE"], env["COS_SPECIALIST"]), ("specialist", "owner", "card")
        )
