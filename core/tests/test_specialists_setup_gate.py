"""A specialist setup's write gate: writes land in its interface or are denied."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core" / "lib"))

from specialists import setup_gate

GATE = ROOT / "core" / "bin" / "setup-gate.py"


def call(tool: str, path: str, cwd: str, key: str = "file_path") -> dict[str, object]:
    return {"tool_name": tool, "tool_input": {key: path}, "cwd": cwd}


class Decide(unittest.TestCase):
    def setUp(self) -> None:
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name) / "shop"
        self.interface = self.home / "specialists" / "card" / "interface"
        (self.interface / "brand").mkdir(parents=True)

    def denied(self, tool: str, path: str, key: str = "file_path") -> bool:
        out = setup_gate.decide(self.interface, call(tool, path, str(self.home), key))
        if out is None:
            return False
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")
        return True

    def test_a_write_inside_the_interface_passes(self) -> None:
        self.assertFalse(self.denied("Write", str(self.interface / "brand" / "brand.toml")))
        self.assertFalse(self.denied("Edit", "specialists/card/interface/brand/brand.toml"))
        self.assertFalse(self.denied("MultiEdit", str(self.interface / "docs" / "voice.md")))

    def test_a_write_anywhere_else_is_denied(self) -> None:
        self.assertTrue(self.denied("Write", str(self.home / "README.md")))
        self.assertTrue(self.denied("Edit", "README.md"))
        self.assertTrue(self.denied("Write", str(self.interface) + "-other/x.md"), "a sibling with the same prefix")
        self.assertTrue(self.denied("Write", str(self.interface / ".." / "notes.md")))
        self.assertTrue(self.denied("NotebookEdit", str(self.home / "a.ipynb"), key="notebook_path"))
        self.assertTrue(self.denied("Write", ""))
        self.assertTrue(self.denied("Write", "~/notes.md"), "~ is not expanded")

    def test_a_link_out_of_the_interface_is_followed(self) -> None:
        os.symlink(self.home, self.interface / "out")
        self.assertTrue(self.denied("Write", str(self.interface / "out" / "README.md")))

    def test_other_tools_are_left_to_the_rules(self) -> None:
        self.assertIsNone(setup_gate.decide(self.interface, call("Read", "/etc/hosts", str(self.home))))
        self.assertIsNone(setup_gate.decide(self.interface, {"tool_name": "Bash", "tool_input": {"command": "ls"}}))


class Hook(unittest.TestCase):
    def run_gate(self, interface: Path, stdin: str) -> dict[str, object] | None:
        done = subprocess.run(
            [sys.executable, str(GATE), str(interface)], input=stdin, capture_output=True, text=True, check=True
        )
        return json.loads(done.stdout) if done.stdout.strip() else None

    def test_it_answers_as_claude_code_reads_it_and_fails_closed(self) -> None:
        with TemporaryDirectory() as temp:
            interface = Path(temp) / "interface"
            interface.mkdir()
            self.assertIsNone(self.run_gate(interface, json.dumps(call("Write", str(interface / "a.md"), temp))))
            out = self.run_gate(interface, json.dumps(call("Write", str(Path(temp) / "a.md"), temp)))
            assert out is not None
            self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")
            self.assertIn("writes only its interface", out["hookSpecificOutput"]["permissionDecisionReason"])
            out = self.run_gate(interface, "not json")
            assert out is not None
            self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")


if __name__ == "__main__":
    unittest.main()
