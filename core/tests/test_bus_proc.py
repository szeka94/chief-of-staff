"""Clean child environments and bounded polls."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from bus.proc import build_env, run


class ProcTest(unittest.TestCase):
    def test_only_selected_variables_reach_child(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            base = {"HOME": folder, "SHOP_KEY": "shop", "BLOG_KEY": "blog", "HC_SESSION": "cos-shop"}
            env = build_env(base, ["SHOP_KEY", "ACME_KEY"], extra={"MANAGER_HOME": folder})
            result = run(
                [
                    sys.executable,
                    "-S",
                    "-c",
                    "import json, os, sys; print(json.dumps([dict(os.environ), json.load(sys.stdin)]))",
                ],
                {"now": 1},
                env=env,
                timeout=5,
                cwd=home,
            )
            reported, payload = json.loads(result.stdout)
            self.assertEqual(result.returncode, 0)
            self.assertFalse(result.timed_out)
            self.assertEqual(reported["SHOP_KEY"], "shop")
            self.assertEqual(reported["HOME"], folder)
            self.assertEqual(reported["MANAGER_HOME"], folder)
            self.assertEqual(reported["HC_SESSION"], "cos-shop")
            self.assertNotIn("BLOG_KEY", reported)
            self.assertNotIn("ACME_KEY", reported)
            self.assertEqual(payload, {"now": 1})

    def test_timeout_kills_child(self):
        with tempfile.TemporaryDirectory() as folder:
            script = Path(folder) / "shop.py"
            script.write_text("import sys\nsys.stderr.write('started\\n')\nwhile True: pass\n", encoding="utf-8")
            result = run([sys.executable, str(script)], {}, env={}, timeout=0.3, cwd=script.parent)
            self.assertTrue(result.timed_out)
            self.assertLess(result.returncode, 0)
