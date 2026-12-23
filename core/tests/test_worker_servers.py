"""A Claude worker keeps to the tool servers of its initiative, when the initiative says so."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import attention
import hub
import initiative
import test_cos_mcp

DOCS = '[mcp.docs]\ntype = "http"\nurl = "https://docs.example.com/mcp"\n'


class WorkerServers(test_cos_mcp.Base):
    def setUp(self) -> None:
        super().setUp()
        self.note = self.shop / "initiative.toml"
        self.text = self.note.read_text()

    def opened(self, line: str) -> list[str]:
        """The command of a worker opened with this line on top of the initiative's file."""
        self.note.write_text(f"{line}\n{self.text}\n{DOCS}")
        self.hub(self.home, "t1").open_agent("shop", f"tab-{len(self.herdr.calls)}", "Check")
        return [args for command, args in self.herdr.calls if command == "tab.new"][-1]["argv"]

    def test_without_the_line_nothing_changes(self) -> None:
        self.assertNotIn("--strict-mcp-config", self.opened(""))

    def test_a_worker_gets_the_launchers_the_hub_and_the_named_ones(self) -> None:
        argv = self.opened("worker_servers = []")
        self.assertIn("--strict-mcp-config", argv)
        servers = [json.loads(a.partition("=")[2])["mcpServers"] for a in argv if a.startswith("--mcp-config=")]
        self.assertEqual([list(one) for one in servers], [["cos"]])
        argv = self.opened('worker_servers = ["docs"]')
        servers = [json.loads(a.partition("=")[2])["mcpServers"] for a in argv if a.startswith("--mcp-config=")]
        self.assertEqual([list(one) for one in servers], [["docs"], ["cos"]])
        self.assertEqual(servers[0]["docs"]["url"], "https://docs.example.com/mcp")
        said = self.hub(self.home, "t1").open_agent("shop", "other", "Check", preview=True)
        self.assertIn("the hub, docs; no others", said)

    def test_a_resumed_worker_keeps_them_and_a_manager_never_has_them(self) -> None:
        self.note.write_text(f"worker_servers = []\n{self.text}")
        item = {"session": "s", "initiative": "shop", "folder": str(self.home), "hub_home": str(self.home)}
        for role, kept in ((hub.AGENT, True), (hub.INITIATIVE_MANAGER, False)):
            argv, _ = attention.resume_argv(self.home, {**item, "role": role})
            self.assertEqual("--strict-mcp-config" in argv, kept, role)

    def test_a_mistake_is_said(self) -> None:
        board = '[board]\ntools = ["mcp__claude_ai_Board__*"]\nproject = "p"\n'
        for line, more, said in (
            ('worker_servers = ["mail"]', "", "no server 'mail'"),
            ("worker_servers = true", "", "must be a list of names"),
            ("worker_servers = []", board, "would lose the board"),
        ):
            with self.subTest(line):
                self.note.write_text(f"{line}\n{self.text}\n{more}")
                self.assertIn(said, " ".join(initiative.load(self.home, "shop").problems))


if __name__ == "__main__":
    unittest.main()
