"""The launcher is asked for its servers without starting Claude, and prod never reaches a worker."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import launcher_servers
import toml_lite
from launcher_servers import Listed, where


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

    def test_a_launcher_that_hangs_is_ended_with_what_it_started(self):
        with patch.object(launcher_servers, "TIMEOUT", 0.5), self.assertRaisesRegex(ValueError, "did not start Claude"):
            self.record(f"setsid sh -c 'sleep 2; touch {self.folder}/late' & wait")
        time.sleep(2)
        self.assertFalse((self.folder / "late").exists())

    def test_a_launcher_that_hangs_with_a_cleared_environment_is_ended(self):
        began = time.monotonic()
        with patch.object(launcher_servers, "TIMEOUT", 0.5), self.assertRaisesRegex(ValueError, "did not start Claude"):
            self.record("exec env -i sleep 9")
        self.assertLess(time.monotonic() - began, 4)

    def test_what_a_launcher_leaves_running_does_not_hold_it_up(self):
        began = time.monotonic()
        self.assertEqual(self.record('sleep 5 & exec claude "$@"'), {})
        self.assertLess(time.monotonic() - began, 4)

    def test_a_launcher_that_finds_the_real_claude_starts_it_signed_out(self):
        real = self.folder / "bin/claude"
        real.parent.mkdir()
        real.write_text(f'#!/bin/sh\nls "$CLAUDE_CONFIG_DIR" > {self.folder}/seen\n')
        real.chmod(0o755)
        with self.assertRaisesRegex(ValueError, "before it started Claude"):
            self.record(f'PATH={real.parent}:$PATH; exec claude "$@"')
        self.assertEqual((self.folder / "seen").read_text(), "")

    def test_production_and_the_internet_are_left_out(self):
        servers = {
            "supabase": {"url": "http://127.0.0.1:1/mcp"},
            "board": {"command": "sh", "args": ["-c", "x"]},
            "db": {"command": "db", "args": ["postgresql://me:pw@localhost:5433/shop"]},
            "host-prod-ro": {"command": "bash", "args": ["host.sh"]},
            "host": {"command": "bash", "args": ["host.sh", "prod"]},
            "logs": {"url": "https://logs.example.com/mcp"},
            "fake": {"url": "http://127.0.0.1.example.com/mcp"},
            "remote": {"command": "npx", "args": ["mcp-remote", "https://board.example.com/mcp"]},
            "odd": {"url": "http://evil.example.com#@localhost/"},
            "slash": {"url": "http:\\\\evil.example.com\\@localhost/"},
            "short": {"url": "http:/evil.example.com"},
            "bare": {"url": "http:evil.example.com"},
            "env": {"command": "db", "env": {"DB_URL": "postgresql://db.example.com/shop"}},
            "stage": {"url": "http://localhost:3/", "headers": {"X-Project": "shop-prod"}},
            "far": {"command": "db", "args": ["postgresql://localhost:pw@db.example.com/shop"]},
            "product": {"url": "http://localhost:2/products"},
        }
        kept, out = launcher_servers.split(
            servers, {name: Listed("local", where(server), ["read"], []) for name, server in servers.items()}
        )
        self.assertEqual(sorted(kept), ["board", "db", "product", "supabase"])
        self.assertEqual(
            sorted(o.name for o in out),
            ["bare", "env", "fake", "far", "host", "host-prod-ro", "logs", "odd", "remote", "short", "slash", "stage"],
        )
        self.assertTrue(all(o.why for o in out))

    def test_a_server_not_listed_or_not_where_it_was_is_left_out(self):
        servers = {name: {"command": name} for name in ("board", "logs", "new", "moved")}
        moved = where({"command": "moved", "args": ["elsewhere"]})
        self.assertRegex(moved, r"^program:[0-9a-f]{16}$")
        (self.folder / launcher_servers.LIST).write_text(
            f'[servers.board]\nenvironment = "local"\nat = "{where(servers["board"])}"\ntools = ["read"]\n'
            f'[servers.moved]\nenvironment = "dev"\nat = "{moved}"\ntools = ["read"]\n'
            "[servers.logs]\ntools = []\n"
        )
        kept, out = launcher_servers.split(servers, launcher_servers.allowed(self.folder))
        self.assertEqual(list(kept), ["board"])
        self.assertEqual([o.name for o in out], ["logs", "new", "moved"])
        self.assertIn("no tool of it is listed", out[0].why)
        self.assertIn("not at the address", out[2].why)

    def test_the_mark_covers_variables_and_headers(self):
        plain = {"command": "db", "args": ["a"]}
        self.assertEqual(where(plain), where({**plain, "env": {}}))
        self.assertNotEqual(where(plain), where({**plain, "env": {"PORT": "1"}}))
        web = {"url": "http://localhost:1/", "headers": {"X-Key": "k-1"}}
        self.assertRegex(where(web), r"^http://localhost:1/ [0-9a-f]{16}$")

    def test_a_mistake_in_the_list_is_an_error(self):
        self.assertEqual(launcher_servers.allowed(self.folder), {})
        good = 'environment = "local"\nat = "http://localhost:1"\n'
        for entry, says in (
            (good + 'tools = ["*"]', "a list of tool names"),
            (good + 'tools = "read"', "a list of tool names"),
            (good, "a list of tool names"),
            (good + 'tools = []\nchecked = ["a b"]', "a list of tool names"),
            (good + 'tools = []\ncheked = ["a"]', "has cheked: only at, checked, environment, tools"),
            ('tools = ["a"]', "needs environment"),
            ('at = "x"\nenvironment = "prod"\ntools = ["a"]', "one of local, dev"),
            ('environment = "dev"\ntools = ["a"]', "at, its address"),
        ):
            (self.folder / launcher_servers.LIST).write_text(f"[servers.board]\n{entry}\n")
            with self.subTest(entry), self.assertRaisesRegex(ValueError, says):
                launcher_servers.allowed(self.folder)

    def test_codex_is_told_of_our_proxy_only(self):
        servers = {"web.1": {"url": "http://localhost:1/mcp", "headers": {"X-Key": "k-1"}}}
        behind = launcher_servers.proxied(servers, {"web.1": Listed("local", "x", ["a"], ["b"])}, self.folder)
        text = launcher_servers.codex_settings(behind, self.folder / "home")
        self.assertNotIn("k-1", text)
        said = toml_lite.loads(text)["mcp_servers"]["web.1"]
        self.assertEqual(said["args"][1:], [str(self.folder / "home"), "web.1"])
        self.assertTrue(said["args"][0].endswith("core/bin/codex-tools.py"))
        self.assertEqual(launcher_servers.codex_settings({}, self.folder), "")


if __name__ == "__main__":
    unittest.main()
