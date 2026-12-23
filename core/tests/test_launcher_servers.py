"""The launcher is asked for its servers without starting Claude, and prod never reaches a worker."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import launcher_servers
import toml_lite
from launcher_servers import Listed


class LauncherServers(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name).resolve()
        self.launcher = self.folder / "claude-shop"
        self.env = {"PATH": os.environ["PATH"]}

    def record(self, script: str) -> dict:
        self.launcher.write_text("#!/bin/sh\n" + script)
        self.launcher.chmod(0o755)
        return launcher_servers.record([str(self.launcher), "--local"], self.folder, self.env)

    def test_every_way_a_launcher_names_its_list(self):
        for name in ("a", "b", "c"):
            (self.folder / f"{name}.json").write_text(
                json.dumps({"mcpServers": {name: {"url": f"http://localhost/{name}"}}})
            )
        inline = json.dumps({"mcpServers": {"d": {"command": "d"}}})
        said = self.record(
            f"exec claude --chrome --mcp-config a.json b.json --mcp-config=c.json --mcp-config '{inline}' \"$@\""
        )
        self.assertEqual(sorted(said), ["a", "b", "c", "d"])

    def test_a_launcher_that_adds_none(self):
        self.assertEqual(self.record('exec claude "$@"'), {})

    def test_a_launcher_that_stops_is_an_error_without_its_output(self):
        with self.assertRaisesRegex(ValueError, r"ended \(3\) before it started Claude") as caught:
            self.record("echo KEY-123 >&2; exit 3")
        self.assertNotIn("KEY-123", str(caught.exception))

    def test_production_and_the_internet_are_left_out(self):
        servers = {
            "supabase": {"url": "http://127.0.0.1:1/mcp"},
            "board": {"command": "sh", "args": ["-c", "x"]},
            "host-prod-ro": {"command": "bash", "args": ["host.sh"]},
            "host": {"command": "bash", "args": ["host.sh", "prod"]},
            "logs": {"url": "https://logs.example.com/mcp"},
            "fake": {"url": "http://127.0.0.1.example.com/mcp"},
            "product": {"url": "http://localhost:2/products"},
        }
        kept, out = launcher_servers.split(servers, {name: Listed(["read"], []) for name in servers})
        self.assertEqual(sorted(kept), ["board", "product", "supabase"])
        self.assertEqual(sorted(o.name for o in out), ["fake", "host", "host-prod-ro", "logs"])
        self.assertTrue(all(o.why for o in out))

    def test_a_server_without_a_listed_tool_is_left_out(self):
        servers = {name: {"command": name} for name in ("board", "logs", "new")}
        (self.folder / launcher_servers.LIST).write_text(
            '[servers.board]\ntools = ["read"]\n[servers.logs]\ntools = []\n'
        )
        kept, out = launcher_servers.split(servers, launcher_servers.allowed(self.folder))
        self.assertEqual(list(kept), ["board"])
        self.assertEqual([o.name for o in out], ["logs", "new"])
        self.assertIn("no tool of it is listed", out[0].why)

    def test_the_list_takes_names_only(self):
        self.assertEqual(launcher_servers.allowed(self.folder), {})
        for entry in ('tools = ["*"]', 'tools = "read"', "", 'tools = ["a b"]', 'tools = []\nchecked = ["*"]'):
            (self.folder / launcher_servers.LIST).write_text(f"[servers.board]\n{entry}\n")
            with self.subTest(entry), self.assertRaisesRegex(ValueError, "a list of tool names"):
                launcher_servers.allowed(self.folder)

    def test_a_key_that_does_not_count_is_an_error(self):
        (self.folder / launcher_servers.LIST).write_text('[servers.board]\ntools = []\ncheked = ["a"]\n')
        with self.assertRaisesRegex(ValueError, "cheked: only tools and checked count"):
            launcher_servers.allowed(self.folder)

    def test_the_settings_run_programs_in_the_initiatives_folder_and_only_reads(self):
        servers = {
            "board": {"command": "sh", "args": ["-c", 'cd "$(x)" && y'], "env": {"KEY": "k"}},
            "web.1": {"url": "http://localhost:1/mcp", "headers": {"X-Id": "1"}},
        }
        tools = {"board": Listed(["read_ticket"], []), "web.1": Listed([], ["search"])}
        said = toml_lite.loads(launcher_servers.codex_settings(servers, tools, self.folder))["mcp_servers"]
        reads = {"default_tools_approval_mode": "writes", "enabled_tools": ["read_ticket"]}
        checked = {**reads, "enabled_tools": ["search"], "tools": {"search": {"approval_mode": "approve"}}}
        self.assertEqual(said["board"], {**servers["board"], "cwd": str(self.folder), **reads})
        self.assertEqual(said["web.1"], {"url": "http://localhost:1/mcp", "http_headers": {"X-Id": "1"}, **checked})
        self.assertEqual(launcher_servers.codex_settings({}, {}, self.folder), "")


if __name__ == "__main__":
    unittest.main()
