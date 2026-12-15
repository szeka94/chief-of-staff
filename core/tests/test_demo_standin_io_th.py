"""Check the process boundary for a scripted native permission prompt."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import action_grants
from bus.proc import ProcResult
from demo.standin_io import _permission


class PermissionProcessTests(unittest.TestCase):
    def test_hook_uses_only_the_validated_plan_and_never_runs_the_command(self):
        with TemporaryDirectory() as folder:
            directory = Path(folder)
            cwd = directory / "work/shop"
            env = {"HOME": str(directory / "os-home"), "HC_TERMINAL_ID": "t1"}
            entry = directory / "core/bin/cos-mcp.py"
            plan = SimpleNamespace(
                command=["python3", str(entry)], demo_dir=directory, env=env, place_info=SimpleNamespace(folder=cwd)
            )
            payload = {"tool_input": {"command": "printf shop"}}
            expected = action_grants.allow_reply()
            replies = [ProcResult(0, json.dumps(expected)), ProcResult(0), ProcResult(1)]
            with patch("demo.standin_io.run_program", side_effect=replies) as run:
                self.assertEqual(_permission(plan, payload), expected)
                self.assertEqual(_permission(plan, payload), {})
                with self.assertRaisesRegex(ValueError, "hook failed"):
                    _permission(plan, payload)
            run.assert_called_with(
                ["python3", str(entry.with_name("attention.py")), "action-grants-hook", str(directory / "home")],
                payload,
                env=env,
                timeout=5,
                cwd=cwd,
            )
