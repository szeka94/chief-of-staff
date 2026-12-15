"""Call the executable entry point without opening a terminal or child."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import unittest
from io import StringIO
from pathlib import Path
from unittest.mock import patch

ENTRY = Path(__file__).resolve().parents[1] / "demo/bin/claude"
loader = importlib.machinery.SourceFileLoader("demo_claude", str(ENTRY))
spec = importlib.util.spec_from_loader(loader.name, loader)
claude = importlib.util.module_from_spec(spec)
loader.exec_module(claude)


class EntryTests(unittest.TestCase):
    def test_launch_and_error_status(self):
        with patch.object(claude, "launch_process", return_value=0) as launch:
            self.assertEqual(claude.main(["-p", "shop"]), 0)
            self.assertEqual(launch.call_args.args[0], ["-p", "shop"])
        err = StringIO()
        with patch.dict(claude.os.environ, {}, clear=True), patch.object(claude.sys, "stderr", err):
            self.assertEqual(claude.main([]), 1)
        self.assertIn("needs COS_DEMO_DIR and HC_TERMINAL_ID", err.getvalue())
