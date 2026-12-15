"""The window wire carries the checked demo place on every call."""

from __future__ import annotations

import subprocess
import sys
import unittest
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import paths
from demo.model import MachineContext
from demo.preflight import check_target
from demo.window_proc import Window, WindowDeps, objects, run_proc


class WireTests(unittest.TestCase):
    def test_wire(self):
        with TemporaryDirectory() as folder:
            base = Path(folder)
            ctx = MachineContext({"HC_SCOPE": "primary"}, base / "user", base, 42, paths.ROOT)
            demo = check_target(base / "demo", ctx)
            calls = []
            now = [0.0]

            def run(argv, env, cwd, *, detach=False):
                calls.append((argv, env.copy(), cwd, detach))
                env.clear()
                output = '{"spaces": [{"name": "shop"}]}' if argv[-1] == "ls" else '{"error": "bad"}'
                return subprocess.CompletedProcess(argv, int(argv == ["herdr-app", "status"]), output, "")

            window = Window(
                demo,
                WindowDeps(
                    ctx, run, lambda: now[0], lambda dt: now.__setitem__(0, now[0] + dt), StringIO(), StringIO()
                ),
            )
            self.assertFalse(window.status())
            self.assertEqual(window.spaces(), [{"name": "shop"}])
            self.assertTrue(window.script("cos.py", "status"))
            with self.assertRaisesRegex(ValueError, "refused"):
                window.do("tab.close", id="tab-shop")
            with self.assertRaisesRegex(ValueError, "failed"):
                window.call("herdr-app", "status")
            with self.assertRaisesRegex(ValueError, "not ready"):
                window.wait(lambda: False, "not ready", timeout=0.3)
            window.wait(lambda: now[0] > 0, "not ready")
            with self.assertRaisesRegex(TypeError, "Herdr list"):
                objects({})
            for _, env, cwd, detach in calls:
                self.assertEqual(env, window.env)
                self.assertEqual(cwd, base / "demo")
                self.assertFalse(detach)
            self.assertNotIn("HC_SCOPE", window.env)

    def test_process_adapter(self):
        with patch("demo.window_proc.subprocess.Popen") as launch, patch("demo.window_proc.subprocess.run") as run:
            argv = ["herdr-app"]
            self.assertEqual(run_proc(argv, {}, Path("/tmp"), detach=True).returncode, 0)
            launch.assert_called_once()
            self.assertTrue(launch.call_args.kwargs["start_new_session"])
            self.assertIs(run_proc(argv, {}, Path("/tmp")), run.return_value)
            self.assertEqual(run.call_args.kwargs["env"], {})
