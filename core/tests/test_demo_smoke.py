"""Run the stand-in executable with a real hub process and a fake window."""

from __future__ import annotations

import json
import subprocess
import sys
import unittest
from os import getpid
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import hub
import paths
from demo.manifest import write_json
from demo.model import CueFile, MachineContext
from demo.play import write_cue
from demo.preflight import check_target, scrubbed_env
from demo.seed import SeedPaths, materialize
from demo.tour import guard_leaks, install_path_guard
from support.herdr_shims import hc, install, window


class DemoSmokeTests(unittest.TestCase):
    def test_executable_and_real_mcp_child(self):
        with TemporaryDirectory() as temp:
            base = Path(temp).resolve()
            user, runtime, demo = (base / name for name in ("user", "runtime", "demo"))
            for folder in (user, runtime, demo):
                folder.mkdir()
            ctx = MachineContext({"XDG_RUNTIME_DIR": str(runtime)}, user, base, 42, paths.ROOT)
            selected = check_target(demo, ctx)
            materialize(SeedPaths(paths.ROOT, demo), selected.marker.key)
            write_json(demo / ".cos-demo", selected.marker.data())
            guard = base / "guard"
            path = install_path_guard(guard, skip=("hc", "herdr-app"))
            install(guard)
            state = base / "window.json"
            work = demo / "work/shop"
            write_json(state, self.state(selected.place, work))
            env = {
                **scrubbed_env(selected, ctx),
                "HC_TERMINAL_ID": "t1",
                "COS_DEMO_SHIM_STATE": str(state),
                "PATH": f"{path}:{Path(sys.executable).parent}:/usr/bin:/bin",
                "PYTHONDONTWRITEBYTECODE": "1",
            }
            im = demo / "home/initiatives/shop"
            write_cue(demo, CueFile("0001-read-status", "im.shop", "read-status", "010-status", 0.0))
            launch = [str(demo / "bin/claude"), *hub.claude_args(im, at=selected.place), "-p", "Ready for shop?"]
            process = subprocess.run(
                launch, cwd=work, env=env, input="", text=True, capture_output=True, check=False, timeout=10
            )
            self.assertEqual(guard_leaks(guard), [])
            self.assertEqual(process.returncode, 0, process.stderr)
            self.assertIn("scripted stand-in · no model · im.shop", process.stdout)
            self.assertIn("Loading development channels", process.stdout)
            observations = [json.loads(line) for line in (demo / "log/im.shop.jsonl").read_text().splitlines()]
            self.assertIn("The cos hub", observations[0]["instructions"])
            result = next(row for row in observations if row.get("tool") == "status")
            self.assertFalse(result["is_error"], result)
            self.assertIn("shop · 1/2 running · ok", result["text"])
            self.assertIn("  manager: running (agent, tab manager", result["text"])
            observed = json.loads(state.read_text())
            first = observed["registrations"][0]
            self.assertEqual(first["cos.role"], "initiative-manager")
            self.assertEqual(first["cos.hub"], "channel")
            self.assertEqual(first["cos.session"], observations[0]["session"])
            self.assertNotEqual(first["cos.pid"], str(getpid()))
            self.assertEqual(observed["labels"]["t1"], {})
            self.assertIn(["herdr-app", "ls"], observed["calls"])

    def state(self, place, work):
        term = {"terminal": "t1", "cwd": str(work), "status": "idle"}
        tabs = [{"id": "tb1", "name": "manager", "folder": str(work), "terminals": [term]}]
        return {
            "session": place.hc_session,
            "herdr_home": str(place.herdr_home),
            "spaces": [{"id": "sp1", "name": "shop", "tabs": tabs}],
            "terminals": [{"address": "t1", "cwd": str(work), "state": "live", "agent": "claude-code"}],
            "labels": {},
            "registrations": [],
            "calls": [],
        }

    def test_shim_actions(self):
        from types import SimpleNamespace

        data = self.state(SimpleNamespace(hc_session="cos-demo", herdr_home="/tmp/demo"), Path("/tmp/shop"))
        hc(data, ["label", "t1", "cos=1"])
        self.assertEqual(hc(data, ["get", "t1"]), {"labels": {"cos": "1"}})
        self.assertEqual(len(hc(data, ["ls", "--label", "cos=1"])["terminals"]), 1)
        self.assertEqual(hc(data, ["read", "t1"]), {"text": ""})
        hc(data, ["send", "t1", "Checkout note"])
        self.assertEqual(data["sent"], [["t1", "Checkout note"]])
        window(data, ["do", "tab.close", '{"id":"tb1"}'])
        self.assertEqual(window(data, ["ls"]), {"spaces": []})
        self.assertEqual(hc(data, ["ls"]), {"terminals": []})
