"""Tests for the hub: core/bin/cos-mcp.py, core/lib/hub.py and instance.write_entry, with the stand-in
Herdr from test_cos (the real one is never touched). Run: python3 -m unittest discover -s core/tests"""

from __future__ import annotations

import importlib.util
import io
import json
import os
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core" / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import hub  # noqa: E402
import instance  # noqa: E402
from test_cos import Clock, FakeHerdr  # noqa: E402

_spec = importlib.util.spec_from_file_location("cos_mcp", ROOT / "core" / "bin" / "cos-mcp.py")
cos_mcp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cos_mcp)

OLD = 1_000_000_000.0       # an mtime long past SETTLE


class Base(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.home = root / "home"
        self.folder = root / "shop"
        self.folder.mkdir()
        self.shop = self.home / "initiatives" / "shop"
        self.shop.mkdir(parents=True)
        (self.home / "initiatives" / "blog").mkdir()
        (self.shop / "manager.toml").write_text(
            f'[instance]\nkind = "initiative"\ninitiative = "shop"\nparent = "{self.home}"\n', encoding="utf-8")
        (self.shop / "initiative.toml").write_text(textwrap.dedent(f"""\
            folder = "{self.folder}"
            launcher = "sh -l"
            [parts]
            manager = {{ tab = "im" }}
            """), encoding="utf-8")
        self.herdr = FakeHerdr()
        self.clock = Clock()
        self.pushed = []

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def hub(self, home: Path):
        return cos_mcp.Hub(home, herdr=self.herdr, notify=lambda c, m: self.pushed.append((c, m)),
                           sleep=self.clock.sleep, clock=self.clock)

    def age(self, folder: Path) -> None:
        for p in folder.iterdir():
            os.utime(p, (OLD, OLD))

    def term(self, space: str, tab: str, **fields) -> dict:
        s = next(s for s in self.herdr.spaces if s["name"] == space)
        t = next(t for t in s["tabs"] if t["name"] == tab)["terminals"][0]
        t.update(fields)
        return t


class Messages(Base):
    def test_manager_to_initiative_manager_and_back(self) -> None:
        manager, im = self.hub(self.home), self.hub(self.shop)
        self.assertIn("sent:", manager.send("shop", "task", "Ship the checkout", "Details."))
        self.age(self.shop / "inbox")
        self.assertEqual(im.poll_once(), 1)
        content, meta = self.pushed[-1]
        self.assertTrue(content.startswith("task from manager: Ship the checkout\n\nDetails."))
        self.assertEqual((meta["sender"], meta["kind"]), ("manager", "task"))
        self.assertEqual(im.poll_once(), 0)                     # once only

        im.send("manager", "decision", "Pricing: A or B?", "Recommend A.")
        self.age(self.shop / "outbox")
        self.assertEqual(manager.poll_once(), 1)
        self.assertEqual(self.pushed[-1][1]["sender"], "shop")
        self.assertIn("Recommend A.", manager.read_messages())

    def test_what_was_there_at_start_is_not_pushed(self) -> None:
        instance.write_entry(self.shop / "outbox", "report", "shop", "Old news", "x")
        self.age(self.shop / "outbox")
        manager = self.hub(self.home)
        self.assertEqual(manager.poll_once(), 0)
        self.assertIn("Old news", manager.read_messages())

    def test_a_half_written_file_waits(self) -> None:
        manager = self.hub(self.home)
        self.hub(self.shop).send("manager", "report", "Fresh", "x")
        self.assertEqual(manager.poll_once(), 0)                # younger than SETTLE
        self.age(self.shop / "outbox")
        self.assertEqual(manager.poll_once(), 1)

    def test_who_may_send_what(self) -> None:
        manager, im = self.hub(self.home), self.hub(self.shop)
        with self.assertRaisesRegex(cos_mcp.Refused, "has no initiative manager"):
            manager.send("blog", "task", "x", "y")
        with self.assertRaisesRegex(cos_mcp.Refused, "kind must be one of task, ticket"):
            manager.send("shop", "report", "x", "y")
        with self.assertRaisesRegex(cos_mcp.Refused, 'sends only to "manager"'):
            im.send("blog", "report", "x", "y")
        with self.assertRaisesRegex(cos_mcp.Refused, "title is empty"):
            im.send("manager", "report", "  ", "y")

    def test_write_entry_never_overwrites(self) -> None:
        box = self.shop / "outbox"
        a = instance.write_entry(box, "report", "shop", "Same: title", "1")
        b = instance.write_entry(box, "report", "shop", "Same: title", "2")
        self.assertNotEqual(a, b)
        self.assertTrue(b.name.endswith("-same-title-2.md"))
        self.assertEqual(instance.read_entry(a, "outbox")["title"], "Same: title")


class Agents(Base):
    def setUp(self) -> None:
        super().setUp()
        self.herdr.add_space("shop", "im", "review")
        self.herdr.add_space(cos_mcp.MANAGER_SPACE, "manager")
        self.herdr.add_space("blog", "draft")
        for space, tab in (("shop", "im"), ("shop", "review"), (cos_mcp.MANAGER_SPACE, "manager"), ("blog", "draft")):
            self.term(space, tab, app="claude-code")

    def test_tell_reaches_workers_only(self) -> None:
        manager = self.hub(self.home)
        self.assertIn("typed into t2", manager.tell_agent("t2", "Rebase on main."))
        self.assertEqual(self.herdr.sent, [("t2", "Rebase on main.")])
        with self.assertRaisesRegex(cos_mcp.Refused, "initiative manager: send reaches it"):
            manager.tell_agent("t1", "hi")
        with self.assertRaisesRegex(cos_mcp.Refused, "that is the manager"):
            self.hub(self.shop).tell_agent("t3", "hi")
        self.term("shop", "review", app=None)
        with self.assertRaisesRegex(cos_mcp.Refused, "runs no agent"):
            manager.tell_agent("t2", "hi")
        with self.assertRaisesRegex(cos_mcp.Refused, "no live terminal"):
            manager.tell_agent("t99", "hi")

    def test_a_blocked_agent_is_the_owners(self) -> None:
        manager = self.hub(self.home)
        orig = self.herdr.snapshot

        def blocked():
            snap = orig()
            for s in snap.spaces:
                for t in s["tabs"]:
                    if t["name"] == "review":
                        t["terminals"][0]["status"] = "blocked"
            return snap
        self.herdr.snapshot = blocked
        with self.assertRaisesRegex(cos_mcp.Refused, "waits on a dialog"):
            manager.tell_agent("t2", "yes")

    def test_an_initiative_manager_stays_in_its_space(self) -> None:
        im = self.hub(self.shop)
        with self.assertRaisesRegex(cos_mcp.Refused, "outside shop's space"):
            im.read_agent("t4")
        with self.assertRaisesRegex(cos_mcp.Refused, "its own initiative only"):
            im.start("blog")
        with self.assertRaisesRegex(cos_mcp.Refused, "doesn't stop itself"):
            im.stop("shop", ["manager"])
        self.herdr.screens["t2"] = "the screen\n\n"
        self.assertEqual(im.read_agent("t2"), "the screen")

    def test_open_and_close_an_agent(self) -> None:
        manager = self.hub(self.home)
        out = manager.open_agent("shop", "fix-42", "Read /x/brief.md and follow it.")
        self.assertIn("running (tab fix-42)", out)
        self.assertEqual(self.herdr.tab_argv("shop", "fix-42"), ["sh", "-l"])
        opened = self.herdr.calls[-1][1]
        self.assertEqual(opened["task"], "Read /x/brief.md and follow it.")
        self.assertEqual(opened["folder"], str(self.folder))
        with self.assertRaisesRegex(cos_mcp.Refused, "running already"):
            manager.open_agent("shop", "fix-42", "again")
        with self.assertRaisesRegex(cos_mcp.Refused, "is a part of shop"):
            manager.open_agent("shop", "manager", "x")

        self.herdr.working.add("fix-42")
        with self.assertRaisesRegex(cos_mcp.Refused, "is working"):
            manager.close_agent("shop", "fix-42")
        self.assertEqual(manager.close_agent("shop", "fix-42", force=True), "closed shop / fix-42")
        with self.assertRaisesRegex(cos_mcp.Refused, "is a part of shop"):
            manager.close_agent("shop", "im")

    def test_no_launcher_no_agent(self) -> None:
        (self.shop / "initiative.toml").write_text(f'folder = "{self.folder}"\n[parts]\nweb = "npm start"\n',
                                                  encoding="utf-8")
        with self.assertRaisesRegex(cos_mcp.Refused, "never starts as a bare claude"):
            self.hub(self.home).open_agent("shop", "x", "y")

    def test_agents_lists_the_space(self) -> None:
        out = self.hub(self.home).agents("shop")
        self.assertIn("im: t1 · claude-code · idle (initiative manager: send reaches it)", out)
        self.assertIn("review: t2 · claude-code · idle (agent tab)", out)


class Protocol(Base):
    def server(self, home: Path):
        out = io.StringIO()
        return cos_mcp.Server(self.hub(home), out=out), out

    def replies(self, out: io.StringIO):
        return [json.loads(line) for line in out.getvalue().splitlines()]

    def test_a_session(self) -> None:
        srv, out = self.server(self.shop)
        srv.serve([
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25"}}),
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
            json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}),
            json.dumps({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                        "params": {"name": "send", "arguments": {"to": "manager", "kind": "report",
                                                                 "title": "Done", "body": "All green."}}}),
            json.dumps({"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                        "params": {"name": "send", "arguments": {"to": "blog", "kind": "report",
                                                                 "title": "x", "body": "y"}}}),
            json.dumps({"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "send", "arguments": {"to": "x"}}}),
            json.dumps({"jsonrpc": "2.0", "id": 6, "method": "server/discover"}),
            "not json",
        ])
        r = self.replies(out)
        init = r[0]["result"]
        self.assertEqual(init["protocolVersion"], "2025-11-25")
        self.assertEqual(init["capabilities"]["experimental"], {"claude/channel": {}})
        self.assertIn("sender=\"manager\"", init["instructions"])
        names = [t["name"] for t in r[1]["result"]["tools"]]
        self.assertIn("send", names)
        self.assertNotIn("new_initiative", names)                # the manager's only
        self.assertFalse(r[2]["result"]["isError"])
        self.assertTrue(list((self.shop / "outbox").iterdir()))
        self.assertTrue(r[3]["result"]["isError"])
        self.assertTrue(r[4]["result"]["isError"])
        self.assertIn("bad arguments", r[4]["result"]["content"][0]["text"])
        self.assertEqual(r[5]["error"]["code"], -32601)
        self.assertEqual(r[6]["error"]["code"], -32700)

    def test_the_manager_has_new_initiative(self) -> None:
        srv, out = self.server(self.home)
        srv.serve([json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})])
        self.assertIn("new_initiative", [t["name"] for t in self.replies(out)[0]["result"]["tools"]])

    def test_a_push_is_a_channel_notification(self) -> None:
        srv, out = self.server(self.home)
        srv.channel("report from shop: Done", {"sender": "shop", "kind": "report", "file": "/f.md"})
        self.assertEqual(self.replies(out), [{"jsonrpc": "2.0", "method": "notifications/claude/channel",
                                              "params": {"content": "report from shop: Done",
                                                         "meta": {"sender": "shop", "kind": "report", "file": "/f.md"}}}])


class Wiring(unittest.TestCase):
    def test_claude_args(self) -> None:
        mcp, channel = hub.claude_args(Path("/h/initiatives/shop"))
        self.assertTrue(mcp.startswith("--mcp-config="))        # `=`: Herdr appends the first message
        server = json.loads(mcp.split("=", 1)[1])["mcpServers"]["cos"]
        self.assertEqual(server["command"], "python3")
        self.assertEqual(server["args"], [str(ROOT / "core" / "bin" / "cos-mcp.py"), "--home", "/h/initiatives/shop"])
        self.assertEqual(channel, "--dangerously-load-development-channels=server:cos")


if __name__ == "__main__":
    unittest.main()
