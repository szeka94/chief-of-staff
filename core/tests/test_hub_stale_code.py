"""A running hub never mixes code versions: once the checkout changes under it, what it had loaded keeps
working and a late import of framework code is refused with a clear message, never an ImportError
(12-21, #117); `cos hub-check` flags it (core/lib/code_stamp.py, hubtools/catalog.py, hub_gone.py)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core" / "lib"))

import code_stamp
import hub
import hub_gone
from herdr import Snapshot

# A home tool, loaded at the hub's start, that imports a framework module only when it is called.
LATE = """
import importlib


def late():
    try:
        importlib.import_module("zz_new_lib")
    except ModuleNotFoundError:
        return "not there yet"
    return "loaded"


def specs(session):
    return {"late": {"name": "late", "description": "d", "inputSchema": {"type": "object"}, "handler": late}}
"""


def checkout(into: Path) -> Path:
    """A copy of the framework's code a hub can run from."""
    code = into / "code"
    for part in ("core/lib", "core/bin", ".claude/skills/feedback"):
        shutil.copytree(ROOT / part, code / part, ignore=shutil.ignore_patterns("__pycache__"))
    return code


class RunningHubTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.code = checkout(self.root)
        (self.root / "home" / "hub-tools").mkdir(parents=True)
        (self.root / "home" / "hub-tools" / "late.py").write_text(LATE, encoding="utf-8")
        env = {
            k: v
            for k, v in os.environ.items()
            if k not in ("MANAGER_HOME", "CLAUDE_CODE_SESSION_ID", "HC_TERMINAL_ID", "COS_HARNESS")
        }
        env.update(XDG_RUNTIME_DIR=str(self.root / "run"), PYTHONDONTWRITEBYTECODE="1")
        self.hub = subprocess.Popen(
            [sys.executable, str(self.code / "core" / "bin" / "cos-mcp.py"), "--home", str(self.root / "home")],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            env=env,
        )
        self.addCleanup(self.stop)
        self.ask(1, "initialize", {})
        self.send({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def stop(self) -> None:
        assert self.hub.stdin is not None
        self.hub.stdin.close()
        try:
            self.hub.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.hub.kill()
            self.hub.wait()
        assert self.hub.stdout is not None
        self.hub.stdout.close()

    def send(self, msg: dict) -> None:
        assert self.hub.stdin is not None
        self.hub.stdin.write(json.dumps(msg) + "\n")
        self.hub.stdin.flush()

    def ask(self, mid: int, method: str, params: dict) -> dict:
        self.send({"jsonrpc": "2.0", "id": mid, "method": method, "params": params})
        assert self.hub.stdout is not None
        while True:
            reply = json.loads(self.hub.stdout.readline())
            if reply.get("id") == mid:
                return reply

    def call(self, mid: int, name: str = "feedback_guide") -> dict:
        return self.ask(mid, "tools/call", {"name": name, "arguments": {}})["result"]

    def update(self, part: str, text: str) -> None:
        """A loaded module gains a name, and a new module `part` that needs it arrives."""
        lib = self.code / "core" / "lib"
        with (lib / "hubtools" / "specialist_launch.py").open("a", encoding="utf-8") as f:
            f.write("\n_ONLY_IN_THE_NEW_ONE = 1\n")
        (lib / part).write_text(
            "from hubtools.specialist_launch import _ONLY_IN_THE_NEW_ONE\n" + text, encoding="utf-8"
        )

    def test_an_update_like_117_leaves_the_loaded_tools_working(self) -> None:
        self.assertFalse(self.call(2)["isError"])
        self.update("hubtools/zz_arrived.py", "\n\ndef specs(session):\n    return {}\n")  # a new tool module
        after = self.call(3)
        self.assertFalse(after["isError"], after)  # vision: ImportError, in every tool call
        listed = self.ask(4, "tools/list", {})["result"]["tools"]
        self.assertIn("feedback_guide", [t["name"] for t in listed])

    def test_a_late_import_of_new_code_is_refused_clearly_never_an_import_error(self) -> None:
        self.assertFalse(self.call(2, "late")["isError"])  # what it imports isn't there yet: found missing
        self.update("zz_new_lib.py", "")
        after = self.call(3, "late")
        text = after["content"][0]["text"]
        self.assertTrue(after["isError"])
        self.assertNotIn("ImportError", text)  # vision: ImportError: cannot import name '_ONLY_IN_THE_NEW_ONE'
        self.assertIn("updated under this hub", text)
        self.assertIn("zz_new_lib", text)
        self.assertIn("/mcp", text)
        self.assertFalse(self.call(4)["isError"])  # the rest still works
        self.assertIsNone(self.hub.poll())


class StampTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.code = Path(tmp.name)
        (self.code / "core" / "lib").mkdir(parents=True)
        (self.code / "core" / "bin").mkdir()
        self.mod = self.code / "core" / "lib" / "a.py"
        self.mod.write_text("A = 1\n")

    def test_added_removed_and_rewritten_files_move_it_other_files_do_not(self) -> None:
        stamp = code_stamp.Stamp.take(self.code)
        (self.code / "core" / "lib" / "notes.md").write_text("x")
        (self.code / "core" / "tests").mkdir()
        (self.code / "core" / "tests" / "test_a.py").write_text("x")
        self.assertFalse(stamp.moved())
        (self.code / "core" / "bin" / "b.py").write_text("")
        self.assertTrue(stamp.moved())
        stamp = code_stamp.Stamp.take(self.code)
        st = self.mod.stat()
        self.mod.write_text("A = 2\n")
        os.utime(self.mod, ns=(st.st_atime_ns, st.st_mtime_ns - 10**9))  # copied in with an older time
        self.assertTrue(stamp.moved())
        stamp = code_stamp.Stamp.take(self.code)
        self.mod.unlink()
        self.assertTrue(stamp.moved())

    def test_no_framework_python_is_an_empty_stamp(self) -> None:
        self.assertEqual(code_stamp.digest(self.code / "nowhere"), "")


class HubCheckTests(unittest.TestCase):
    """The guard compares the stamp a hub published with its checkout's now."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.code = Path(tmp.name)
        (self.code / "core" / "lib").mkdir(parents=True)
        (self.code / "core" / "lib" / "a.py").write_text("A = 1\n")
        self.snap = Snapshot(
            [{"name": "shop", "tabs": [{"name": "manager", "id": "tb1", "terminals": [{"terminal": "t2"}]}]}],
            {"t2": {"agent": "claude-code", "turn": 3}},
        )
        self.labels = {
            "t2": {
                "cos": "1",
                "cos.pid": "202",
                hub.CODE_LABEL: str(self.code),
                hub.CODE_STAMP_LABEL: code_stamp.digest(self.code),
            }
        }

    def hubless(self) -> list:
        return hub_gone.hubless(self.snap, self.labels, "shop", "manager", lambda pid: True)

    def test_a_hub_on_its_own_code_is_fine_one_updated_under_it_is_flagged(self) -> None:
        self.assertEqual(self.hubless(), [])
        (self.code / "core" / "lib" / "b.py").write_text("")
        ((address, why),) = self.hubless()
        self.assertEqual(address, "t2")
        self.assertTrue(why.startswith(hub_gone.UPDATED))
        gone = hub_gone.Gone("shop", "t2", "shop", "manager", why, updated=True)
        self.assertIn("shop: updated under it", gone.line())
        self.assertIn("/mcp → reconnect cos in shop / manager", gone.line())

    def test_a_hub_from_before_the_stamp_is_not_flagged(self) -> None:
        for key in (hub.CODE_LABEL, hub.CODE_STAMP_LABEL):
            del self.labels["t2"][key]
        (self.code / "core" / "lib" / "b.py").write_text("")
        self.assertEqual(self.hubless(), [])


if __name__ == "__main__":
    unittest.main()
