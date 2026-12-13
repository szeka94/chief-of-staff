"""Exercise the Python demo entry point in a separate temp home."""

from __future__ import annotations

import importlib.util
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch


class DemoEntryTests(unittest.TestCase):
    def test_main(self):
        path = Path(__file__).resolve().parents[1] / "bin" / "demo.py"
        spec = importlib.util.spec_from_file_location("demo_entry", path)
        entry = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(entry)
        with TemporaryDirectory() as folder:
            base = Path(folder)
            for name in ("home", "runtime"):
                (base / name).mkdir()
            target = base / "demo"
            env = {"HOME": str(base / "home"), "XDG_RUNTIME_DIR": str(base / "runtime")}
            out, err = StringIO(), StringIO()
            with patch.dict("os.environ", env, clear=True), redirect_stdout(out), redirect_stderr(err):
                self.assertEqual(entry.main(["init", "--dir", str(target)]), 0, err.getvalue())
                self.assertTrue((target / "manifest.json").exists())
                self.assertEqual(entry.main(["rm", "--dir", str(target)]), 0, err.getvalue())
            self.assertFalse(target.exists())
            self.assertEqual(list((base / "runtime").iterdir()), [])
