"""Tests for the hub: core/lib/hub.py (registry, rules, spool, delivery), core/bin/cos-mcp.py and
instance.write_entry, with the stand-in Herdr from test_cos (the real one is never touched).
Run: python3 -m unittest discover -s core/tests"""

from __future__ import annotations

import importlib.util
import io
import itertools
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path
from unittest import mock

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
ALIVE = str(os.getpid())    # a pid that is running: this test's


class Base(unittest.TestCase):
    """The manager (t1) and shop's initiative manager (t2) have the hub, on a channel. shop also has a
    ticket agent (t3) without it and its web part (t4, a server); blog has a ticket agent (t5); t6
    runs outside every initiative."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.home = root / "home"
        self.folder = root / "shop"
        self.folder.mkdir()
        self.shop = self.home / "initiatives" / "shop"
        self.shop.mkdir(parents=True)
        (self.home / "initiatives" / "blog").mkdir()
        (self.home / "initiatives" / "blog" / "initiative.toml").write_text('launcher = "sh -l"\n', encoding="utf-8")
        (self.shop / "manager.toml").write_text(
            f'[instance]\nkind = "initiative"\ninitiative = "shop"\nparent = "{self.home}"\n', encoding="utf-8")
        (self.shop / "initiative.toml").write_text(textwrap.dedent(f"""\
            folder = "{self.folder}"
            launcher = "sh -l"
            [parts]
            manager = {{ tab = "im" }}
            web = "npm start"
            """), encoding="utf-8")
        self.herdr = FakeHerdr()
        self.herdr.add_space(hub.MANAGER_SPACE, "manager")
        self.herdr.add_space("shop", "im", "review", "web")
        self.herdr.add_space("blog", "draft")
        self.herdr.add_space("misc", "x")
        for space, tab in ((hub.MANAGER_SPACE, "manager"), ("shop", "im"), ("shop", "review"),
                           ("blog", "draft"), ("misc", "x")):
            self.term(space, tab, app="claude-code")
        self.herdr.labels = {"t1": {"cos": "1", "cos.role": "manager", "cos.hub": "channel", "cos.pid": ALIVE},
                             "t2": {"cos": "1", "cos.role": "initiative-manager", "cos.hub": "channel",
                                    "cos.pid": ALIVE}}
        self.clock = Clock()
        self.t = [time.time() + 100]
        env = mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": str(root / "run")})
        env.start()
        self.addCleanup(env.stop)
        self.spool = hub.Spool(instance.hub_dir())
        self.pushed = {}

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def hub(self, home: Path, me: str, agent: bool = False, channel: bool = True, opened_by: str = ""):
        pushed = self.pushed.setdefault(me, [])
        return cos_mcp.Hub.session(home, agent, herdr=self.herdr, notify=lambda c, m: pushed.append((c, m)),
                                   sleep=self.clock.sleep, clock=self.clock, me=me, channel=channel,
                                   opened_by=opened_by, spool=self.spool, now=lambda: self.t[0])

    def shell(self, me: str):
        """What `cos-mcp.py send|agents` is: a hub with no role of its own, found from Herdr."""
        return cos_mcp.Hub(self.home, herdr=self.herdr, sleep=self.clock.sleep, clock=self.clock, me=me,
                           spool=self.spool, now=lambda: self.t[0])

    def term(self, space: str, tab: str, **fields) -> dict:
        s = next(s for s in self.herdr.spaces if s["name"] == space)
        t = next(t for t in s["tabs"] if t["name"] == tab)["terminals"][0]
        t.update(fields)
        return t

    def tab_id(self, name: str) -> str:
        return next(t["id"] for s in self.herdr.spaces for t in s["tabs"] if t["name"] == name)

    def queued(self, to: str):
        box = self.spool.root / "mail" / to
        return sorted(p for p in box.iterdir() if not p.name.startswith(".")) if box.is_dir() else []


class Registry(Base):
    def test_roles_from_labels_and_from_where_they_run(self) -> None:
        d = hub.discover(self.herdr, self.home)
        roles = {a.id: (a.role, a.initiative) for a in d.agents.values()}
        self.assertEqual(roles, {"t1": ("manager", ""), "t2": ("initiative-manager", "shop"),
                                 "t3": ("ticket-agent", "shop"), "t5": ("ticket-agent", "blog"),
                                 "t6": ("other", "")})
        self.assertTrue(d.get("t1").listens)
        self.assertFalse(d.get("t3").listens)

    def test_an_own_space_whose_name_changed_is_found_by_its_id(self) -> None:
        space = next(s for s in self.herdr.spaces if s["name"] == "shop")
        space.update(id="shop", name="shop-core")
        agent = hub.discover(self.herdr, self.home).get("t2")
        self.assertEqual((agent.role, agent.initiative, agent.space), ("initiative-manager", "shop", "shop-core"))
        owner = next(o for o in hub.space_owners(self.herdr, self.home) if o["id"] == "shop")
        self.assertEqual((owner["initiative"], owner["own"]), ("shop", True))

    def test_only_the_manager_tab_is_the_manager(self) -> None:
        space = self.herdr.spaces[0]
        space["tabs"].append(self.herdr._tab("helper"))
        space["tabs"][-1]["terminals"][0]["app"] = "claude-code"
        d = hub.discover(self.herdr, self.home)
        self.assertEqual(d.get("t7").role, "other")
        self.assertEqual(d.manager().id, "t1")

    def test_the_registry_is_the_terminal_labels(self) -> None:
        hub.register(self.herdr, "t6", hub.AGENT, channel=False, opened_by="t1")
        a = hub.discover(self.herdr, self.home).get("t6")
        self.assertEqual((a.role, a.hub, a.opened_by), ("agent", "tools", "t1"))
        hub.unregister(self.herdr, "t6")
        self.assertEqual(self.herdr.labels["t6"], {})
        self.assertEqual(hub.discover(self.herdr, self.home).get("t6").role, "other")

    def test_the_session_id_is_registered_for_cos_restart(self) -> None:
        hub.register(self.herdr, "t6", hub.AGENT, channel=True, session="s-6")
        self.assertEqual(self.herdr.labels["t6"]["cos.session"], "s-6")
        hub.unregister(self.herdr, "t6")
        self.assertNotIn("cos.session", self.herdr.labels["t6"])

    def test_a_dead_server_does_not_listen(self) -> None:
        self.herdr.labels["t2"]["cos.pid"] = "999999999"
        self.assertFalse(hub.discover(self.herdr, self.home).get("t2").listens)


class WithoutInitiativeToml(Base):
    """An initiative with an initiative manager's home but no initiative.toml yet (most of them,
    before they move to cos): its space is its name, its initiative manager says who it is."""

    def setUp(self) -> None:
        super().setUp()
        (self.shop / "initiative.toml").unlink()
        self.herdr.labels["t2"]["cos.initiative"] = "shop"

    def test_it_is_known_and_its_agents_found(self) -> None:
        d = hub.discover(self.herdr, self.home)
        self.assertEqual((d.get("t2").role, d.get("t2").initiative), ("initiative-manager", "shop"))
        self.assertEqual((d.get("t3").role, d.get("t3").initiative), ("ticket-agent", "shop"))
        self.assertIn("shop", hub.known(self.home))

    def test_the_manager_reaches_it_by_name(self) -> None:
        manager, im = self.hub(self.home, "t1"), self.hub(self.shop, "t2")
        self.assertIn("queued for t2", manager.send("shop", "Details.", "task", "Ship it"))
        self.assertEqual(im.dispatch.run_once(), 1)
        self.assertIn("t3  ticket agent of shop", im.list_agents())

    def test_its_initiative_manager_registers_its_initiative(self) -> None:
        hub.register(self.herdr, "t6", hub.INITIATIVE_MANAGER, channel=True, initiative="shop")
        self.assertEqual(self.herdr.labels["t6"]["cos.initiative"], "shop")
        self.assertEqual(hub.discover(self.herdr, self.home).get("t6").initiative, "shop")


class Rules(Base):
    def test_the_manager_reaches_everyone(self) -> None:
        out = self.hub(self.home, "t1").list_agents()
        for line in ("t2  initiative manager of shop", "t3  ticket agent of shop", "t5  ticket agent of blog",
                     "t6  agent outside the initiatives"):
            self.assertIn(line, out)
        self.assertNotIn("t1  ", out)

    def test_an_initiative_manager_reaches_the_manager_and_its_own(self) -> None:
        im = self.hub(self.shop, "t2")
        out = im.list_agents()
        self.assertIn("t1  manager", out)
        self.assertIn("t3  ticket agent of shop", out)
        self.assertNotIn("t5", out)
        with self.assertRaisesRegex(cos_mcp.Refused, "the manager and shop's agents only"):
            im.send("t5", "hi")
        with self.assertRaisesRegex(cos_mcp.Refused, "the manager and shop's agents only"):
            im.send("blog", "hi")

    def test_a_ticket_agent_reaches_both_managers_but_not_other_workers(self) -> None:
        sh = self.shell("t3")
        out = sh.list_agents()
        self.assertIn("t2  initiative manager of shop", out)
        self.assertIn("t1  manager", out)
        self.assertNotIn("t5", out)
        self.assertIn("queued for t1", sh.send("manager", "hi"))
        self.assertIn("queued for t2", sh.send("shop", "PR #4 is up."))
        with self.assertRaisesRegex(cos_mcp.Refused, "messages the manager and its initiative manager only"):
            sh.send("t5", "hi")

    def test_an_opened_agent_reaches_both_managers_and_its_opener(self) -> None:
        hub.register(self.herdr, "t3", hub.AGENT, channel=False, opened_by="t6")
        a = self.hub(self.shop, "t3", agent=True, channel=False, opened_by="t6")
        self.assertEqual(
            [t["name"] for t in a.tools()],
            ["send", "feedback_guide", "feedback", "list_agents", "raise", "answer", "attention", "progress",
             "review_guide"]
        )
        out = a.list_agents()
        self.assertIn("t1  manager", out)
        self.assertIn("t2  initiative manager of shop", out)
        self.assertIn("t6  agent outside the initiatives", out)
        self.assertIn("queued for t1", a.send("t1", "Done: the draft is in /x."))
        with self.assertRaisesRegex(cos_mcp.Refused, "its initiative manager and whoever opened it"):
            a.send("t5", "hi")

    def test_an_agent_outside_the_initiatives_reaches_the_manager(self) -> None:
        sh = self.shell("t6")
        self.assertEqual(sh.list_agents().count("  t"), 1)
        self.assertIn("queued for t1", sh.send("t1", "PR #15 is up."))
        with self.assertRaisesRegex(cos_mcp.Refused, "outside the initiatives messages the manager"):
            sh.send("t2", "hi")

    def test_nobody_messages_themselves_or_a_ghost(self) -> None:
        with self.assertRaisesRegex(cos_mcp.Refused, "that is you"):
            self.hub(self.home, "t1").send("t1", "hi")
        with self.assertRaisesRegex(cos_mcp.Refused, "no live agent 't99'"):
            self.hub(self.home, "t1").send("t99", "hi")
        with self.assertRaisesRegex(cos_mcp.Refused, "HC_TERMINAL_ID"):
            self.shell("").send("t2", "hi")


class Delivery(Base):
    def test_manager_and_initiative_manager_by_channel_with_a_record(self) -> None:
        manager, im = self.hub(self.home, "t1"), self.hub(self.shop, "t2")
        out = manager.send("shop", "Details.", "task", "Ship the checkout")
        self.assertIn("queued for t2 (initiative manager of shop", out)
        self.assertEqual(manager.dispatch.run_once(), 0)          # t2's own hub pushes it, not t1's
        self.assertEqual(im.dispatch.run_once(), 1)
        content, meta = self.pushed["t2"][-1]
        self.assertTrue(content.startswith("task from t1 (manager): Ship the checkout\n\nDetails."))
        self.assertEqual((meta["sender"], meta["kind"]), ("t1", "task"))
        self.assertTrue(meta["file"].startswith(str(self.shop / "inbox")))
        self.assertIn('send to "t1"', content)
        self.assertEqual(im.dispatch.run_once(), 0)               # once only
        self.assertEqual(self.herdr.sent, [])

        im.send("manager", "Recommend A.", "decision", "Pricing: A or B?")
        manager.dispatch.run_once()
        self.assertEqual(self.pushed["t1"][-1][1]["kind"], "decision")
        self.assertIn("- decision: Pricing: A or B? → ", manager.read_messages())
        self.assertIn("Recommend A.", manager.read_messages(whole=True))

    def test_a_delivered_entry_does_not_wake_its_receiver_again(self) -> None:
        manager, im = self.hub(self.home, "t1"), self.hub(self.shop, "t2")
        manager.send("shop", "A.", "task", "Delivered")
        entry = next((self.shop / "inbox").iterdir())
        os.utime(entry, (OLD, OLD))
        self.assertFalse(instance.delivered(entry))                # queued, not in the session yet
        im.dispatch.run_once()
        self.assertTrue(instance.delivered(entry))
        by_hand = instance.write_entry(self.shop / "inbox", "task", "shop", "Not through the hub", "B.")
        os.utime(by_hand, (OLD + 1, OLD + 1))
        memory = {"seen": []}                                      # a signal source that has read before
        self.assertEqual(instance.unseen(self.shop / "inbox", memory, time.time()), [by_hand])

    def test_only_a_mailbox_kind_is_filed(self) -> None:
        manager, im = self.hub(self.home, "t1"), self.hub(self.shop, "t2")
        out = manager.send("t2", "Is #4 merged?", "question")             # by id, not a mailbox kind
        self.assertIn("queued for t2", out)
        self.assertNotIn("Filed", out)
        self.assertFalse((self.shop / "inbox").exists())
        im.dispatch.run_once()
        content, meta = self.pushed["t2"][-1]
        self.assertTrue(content.startswith("question from t1 (manager)\n\nIs #4 merged?"))
        self.assertNotIn("file", meta)
        self.assertNotIn("Filed", im.send("manager", "Yes, at 14:02.", "fyi"))
        self.assertFalse((self.shop / "outbox").exists())
        self.assertIn("Filed: " + str(self.shop / "inbox"), manager.send("shop", "Ship it.", "Task", "Ship"))

    def test_a_filed_message_needs_a_title_and_a_body(self) -> None:
        im = self.hub(self.shop, "t2")
        with self.assertRaisesRegex(cos_mcp.Refused, "title is empty"):
            im.send("manager", "y", "report", "  ")
        with self.assertRaisesRegex(cos_mcp.Refused, "body is empty"):
            im.send("manager", " ", "report", "x")

    def test_only_a_filed_kind_reaches_one_that_isnt_running(self) -> None:
        self.herdr.dead.add(self.tab_id("im"))
        with self.assertRaisesRegex(cos_mcp.Refused, "only a task or ticket is filed for it \\(and starts it\\)"):
            self.hub(self.home, "t1").send("shop", "Around?", "question")
        self.assertEqual(self.herdr.calls, [])                             # nothing started

    def test_an_agent_without_the_hub_has_it_typed_in(self) -> None:
        out = self.hub(self.home, "t1").send("t3", "Rebase on main.")
        self.assertIn("typed into t3 (ticket agent of shop", out)
        to, text = self.herdr.sent[-1]
        self.assertEqual(to, "t3")
        self.assertTrue(text.startswith("[cos hub] message from t1 (manager)\n\nRebase on main."))
        self.assertIn("cos-mcp.py send t1", text)                # a ticket agent can answer the manager
        self.assertEqual(self.queued("t3"), [])
        self.hub(self.shop, "t2").send("t3", "And then tell me.")
        self.assertIn("cos-mcp.py send t2", self.herdr.sent[-1][1])   # its initiative manager: how, without tools

    def test_a_blocked_agent_gets_it_later_in_order(self) -> None:
        manager = self.hub(self.home, "t1")
        self.herdr.blocked.add("t3")
        self.assertIn("queued for t3", manager.send("t3", "first"))
        self.assertIn("queued for t3", manager.send("t3", "second"))
        self.assertEqual(manager.dispatch.run_once(), 0)          # not due yet
        self.herdr.blocked.clear()
        self.t[0] += hub.RETRY + 1
        self.assertEqual(manager.dispatch.run_once(), 2)
        self.assertEqual([t.split("\n\n")[1] for _, t in self.herdr.sent], ["first", "second"])

    def test_any_hub_delivers_and_only_one(self) -> None:
        self.herdr.blocked.add("t3")
        self.hub(self.home, "t1").send("t3", "once")
        self.herdr.blocked.clear()
        self.t[0] += hub.RETRY + 1
        self.assertEqual(self.hub(self.shop, "t2").dispatch.run_once(), 1)   # the initiative manager's hub typed it
        self.assertEqual(self.hub(self.home, "t1").dispatch.run_once(), 0)
        self.assertEqual(len(self.herdr.sent), 1)

    def test_a_claim_of_a_dead_hub_goes_back(self) -> None:
        path = self.spool.put("t3", hub.message(hub.Agent("t1", hub.MANAGER), "t3", "lost?"))
        path.rename(path.with_name(f".claim-999999999-{path.name}"))
        self.assertEqual(self.hub(self.home, "t1").dispatch.run_once(), 1)
        self.assertIn("lost?", self.herdr.sent[-1][1])

    def test_a_receiver_that_ended_is_reported_back(self) -> None:
        manager = self.hub(self.home, "t1")
        self.herdr.blocked.add("t3")
        manager.send("t3", "Are you done?")
        self.herdr.dead.add(self.tab_id("review"))
        self.t[0] += hub.RETRY + 1
        manager.dispatch.run_once()
        manager.dispatch.run_once()
        content, meta = self.pushed["t1"][-1]
        self.assertEqual(meta["kind"], "undelivered")
        self.assertIn("its agent has ended", content)
        self.assertIn("Are you done?", content)

    def test_an_initiative_manager_that_isnt_running_is_started(self) -> None:
        self.herdr.dead.add(self.tab_id("im"))
        make = self.herdr._tab

        def agent_tab(*a):                                       # the new tab runs an agent
            t = make(*a)
            t["terminals"][0]["app"] = "claude-code"
            return t
        self.herdr._tab = agent_tab
        out = self.hub(self.home, "t1").send("shop", "Look at #12.", "task", "Triage #12")
        self.assertIn("filed: " + str(self.shop / "inbox"), out)
        self.assertIn("wasn't running: started it", out)
        self.assertIn("tab.new", [c for c, _ in self.herdr.calls])
        new = out.split("goes to it as ", 1)[1].split()[0]
        self.assertEqual(len(self.queued(new)), 1)               # and handed to the new session

    def test_a_mailbox_entry_written_by_hand_is_delivered_once(self) -> None:
        old = instance.write_entry(self.shop / "outbox", "escalation", "shop", "Old news", "x")
        os.utime(old, (OLD, OLD))
        manager, im = self.hub(self.home, "t1"), self.hub(self.shop, "t2")   # baseline: Old news is handled
        new = instance.write_entry(self.shop / "outbox", "escalation", "shop", "By hand", "y")
        os.utime(new, (OLD, OLD))
        im.dispatch.run_once()                                    # any hub turns it into a message
        self.assertEqual(manager.dispatch.run_once(), 1)
        content, meta = self.pushed["t1"][-1]
        self.assertTrue(content.startswith("escalation from t2 (initiative manager of shop): By hand"))
        self.assertEqual(meta["file"], str(new))
        self.assertEqual(im.dispatch.run_once() + manager.dispatch.run_once(), 0)
        self.assertEqual(len(self.pushed["t1"]), 1)

    def test_a_lost_ledger_does_not_send_old_entries_again(self) -> None:
        """The system may clear the hub's folder under running hubs: what is there then is old news."""
        manager, im = self.hub(self.home, "t1"), self.hub(self.shop, "t2")
        old = instance.write_entry(self.shop / "outbox", "escalation", "shop", "Old news", "x")
        os.utime(old, (OLD, OLD))
        self.assertEqual(im.dispatch.run_once() + manager.dispatch.run_once(), 1)
        shutil.rmtree(self.spool.root / "seen")
        self.assertEqual(im.dispatch.run_once() + manager.dispatch.run_once(), 0)
        self.assertEqual(self.queued("t1"), [])
        self.assertEqual(len(self.pushed["t1"]), 1)

    def test_the_hub_folder_is_not_in_tmpdir(self) -> None:
        """macOS deletes files in $TMPDIR after three days, the hub's ledger with them."""
        with mock.patch.dict(os.environ, {"XDG_STATE_HOME": str(self.home / "state")}):
            del os.environ["XDG_RUNTIME_DIR"]
            self.assertEqual(instance.hub_dir(), self.home / "state" / "cos-hub")

    def test_a_report_is_queued_not_pushed(self) -> None:
        manager, im = self.hub(self.home, "t1"), self.hub(self.shop, "t2")
        out = im.send("manager", "PR #3 is open.", "report", "Checkout: PR open")
        self.assertTrue(out.startswith("queued: " + str(self.shop / "outbox")))
        entry = next((self.shop / "outbox").iterdir())
        os.utime(entry, (OLD, OLD))
        by_hand = instance.write_entry(self.shop / "outbox", "report", "shop", "By hand", "y")
        os.utime(by_hand, (OLD, OLD))
        self.assertEqual(im.dispatch.run_once() + manager.dispatch.run_once(), 0)
        self.assertEqual(self.pushed.get("t1", []), [])           # the manager's session never sees them
        self.assertFalse(instance.delivered(entry))               # so its signal watch brings them in
        self.assertEqual(instance.unseen(self.shop / "outbox", {"seen": []}, time.time()),
                         sorted([entry, by_hand]))

    def test_a_half_written_entry_waits(self) -> None:
        manager = self.hub(self.home, "t1")
        instance.write_entry(self.shop / "outbox", "escalation", "shop", "Fresh", "x")
        self.t[0] = time.time()                                   # younger than SETTLE
        self.assertEqual(manager.dispatch.run_once(), 0)
        self.t[0] += instance.SETTLE + 1
        self.assertEqual(manager.dispatch.run_once(), 1)


class Agents(Base):
    def test_an_initiative_manager_stays_in_its_initiative(self) -> None:
        im = self.hub(self.shop, "t2")
        with self.assertRaisesRegex(cos_mcp.Refused, "outside shop"):
            im.read_agent("t5")
        with self.assertRaisesRegex(cos_mcp.Refused, "its own initiative only"):
            im.start("blog")
        with self.assertRaisesRegex(cos_mcp.Refused, "doesn't stop itself"):
            im.stop("shop", ["manager"])
        self.herdr.screens["t3"] = "the screen\n\n"
        self.assertEqual(im.read_agent("t3", mode="raw"), "the screen")
        self.assertIn("cleaned screen; session record unavailable\n\nthe screen", im.read_agent("t3"))

    def test_open_an_agent_with_the_hub_and_close_it(self) -> None:
        manager = self.hub(self.home, "t1")
        out = manager.open_agent("shop", "fix-42", "Read /x/brief.md and follow it.")
        self.assertIn("running (tab fix-42)", out)
        new = out.rsplit("its id: ", 1)[1]
        argv = self.herdr.tab_argv("shop", "fix-42")
        self.assertEqual(argv[:2], ["sh", "-l"])
        server = json.loads(argv[2].split("=", 1)[1])["mcpServers"]["cos"]["args"]
        self.assertEqual(server[1:], ["--home", str(self.home), "--channel", "--agent", "--opened-by", "t1",
                                      "--hub-dir", str(self.spool.root)])
        self.assertEqual(argv[3], hub.CHANNELS)
        opened = self.herdr.calls[-1][1]
        self.assertEqual((opened["task"], opened["folder"]), ("Read /x/brief.md and follow it.", str(self.folder)))
        with self.assertRaisesRegex(cos_mcp.Refused, "running already"):
            manager.open_agent("shop", "fix-42", "again")
        with self.assertRaisesRegex(cos_mcp.Refused, "is a part of shop"):
            manager.open_agent("shop", "im", "x")

        self.term("shop", "fix-42", app="claude-code")
        self.herdr.working.add("fix-42")
        with self.assertRaisesRegex(cos_mcp.Refused, "is working"):
            manager.close_agent(new)
        self.assertIn("closed", manager.close_agent(new, force=True))
        with self.assertRaisesRegex(cos_mcp.Refused, "never closed from here"):
            manager.close_agent("t2")

    def test_restart_yourself_is_detached_until_your_turn_ends(self) -> None:
        # With when_idle too: waiting in-process would close the tab under the restart (and end it).
        cases = ((self.shop, "t2", "shop", ["shop"]), (self.home, "t1", None, ["--manager"]))
        for (home, me, name, args), when_idle in itertools.product(cases, (False, True)):
            with self.subTest(me=me, when_idle=when_idle):
                h = self.hub(home, me)
                spawned = []
                h.spawn = lambda cmd, env, log: spawned.append(cmd)
                with mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": f"s-{me}"}):
                    out = (h.cos(lambda c, name=name: c.restart(name, [], when_idle=True)) if when_idle
                           else h.restart())
                self.assertIn("End your turn now", out)
                self.assertEqual(spawned[0][2:],
                                 ["restart", *args, "--session", f"s-{me}", "--when-idle", "--detached"])
        self.assertEqual(self.herdr.calls, [])

    def test_the_manager_restarts_an_initiative_manager_on_its_conversation(self) -> None:
        self.herdr.labels["t2"]["cos.session"] = "s-2"
        out = self.hub(self.home, "t1").restart("shop")
        self.assertIn("resuming conversation s-2", out)
        self.assertEqual(self.herdr.tab_argv("shop", "im")[-1], "--resume=s-2")
        self.assertEqual(self.herdr.tabs("shop")[0], "im")

    def test_a_manager_outside_herdr_restarts_a_codex_initiative_manager_as_before(self) -> None:
        # No [reload] in manager.toml: the plain restart, whatever runs in the tab.
        self.herdr.labels["t2"]["cos.session"] = "s-2"
        snapshot = self.herdr.snapshot

        def codex_im():
            snap = snapshot()
            if "t2" in snap.live:
                snap.live["t2"]["agent"] = "codex"
            return snap

        manager = self.hub(self.home, "t1")
        manager.me = ""
        with mock.patch.object(self.herdr, "snapshot", side_effect=codex_im):
            self.assertIn("resuming conversation s-2", manager.restart("shop"))

    def test_a_managed_reload_needs_the_requesting_terminal(self) -> None:
        (self.home / "manager.toml").write_text("[reload]\nenabled = true\n", encoding="utf-8")
        manager = self.hub(self.home, "t1")
        manager.me = ""
        for new in (False, True):
            with self.subTest(new=new), self.assertRaisesRegex(cos_mcp.Refused, "Herdr terminal"):
                manager.restart("shop", new=new)
        self.assertEqual(self.herdr.calls, [])

    def test_an_initiative_manager_restarts_only_itself(self) -> None:
        with self.assertRaisesRegex(cos_mcp.Refused, "its own initiative only"):
            self.hub(self.shop, "t2").restart("blog")

    def test_no_launcher_no_agent(self) -> None:
        (self.shop / "initiative.toml").write_text(f'folder = "{self.folder}"\n[parts]\nweb = "npm start"\n',
                                                  encoding="utf-8")
        with self.assertRaisesRegex(cos_mcp.Refused, "never starts as a bare claude"):
            self.hub(self.home, "t1").open_agent("shop", "x", "y")


def git(*args: str, cwd: Path) -> None:
    subprocess.run(["git", "-c", "user.name=Ann", "-c", "user.email=ann@example.com", *args],
                   cwd=cwd, check=True, capture_output=True,
                   env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")})


def repo(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    git("init", "-q", cwd=path)
    git("commit", "-q", "--allow-empty", "-m", "start", cwd=path)
    return path


def worktree(of: Path, at: Path, branch: str) -> Path:
    at.parent.mkdir(parents=True, exist_ok=True)
    git("worktree", "add", "-q", "-b", branch, str(at), cwd=of)
    return at


class RunSpaces(Base):
    """A ticket run in a space of its own, named after its ticket, on a git worktree: it belongs to
    the initiative whose folder its worktree is in or branches from. shop's folder is a repository."""

    def setUp(self) -> None:
        super().setUp()
        self.root = Path(self.tmp.name)
        repo(self.folder)

    def run_space(self, name: str, folder: Path, tab: str = "run", by: str = "cwd") -> str:
        """A space holding one agent tab; its place is the terminal's cwd, or only the space's folder."""
        self.herdr.add_space(name, tab, folder=str(folder) if by == "space" else None)
        term = self.herdr.spaces[-1]["tabs"][0]["terminals"][0]
        term["app"] = "claude-code"
        if by == "cwd":
            self.herdr.cwd[term["terminal"]] = str(folder)
        return term["terminal"]

    def placed(self, tid: str, git=None):
        a = hub.discover(self.herdr, self.home, *([git] if git else [])).get(tid)
        return a.role, a.initiative

    def test_a_worktree_inside_the_repository(self) -> None:
        wt = worktree(self.folder, self.folder / ".worktrees" / "shop-12", "shop-12")
        self.assertEqual(self.placed(self.run_space("shop-12", wt)), ("ticket-agent", "shop"))
        self.assertEqual(self.placed(self.run_space("shop-13", wt, by="space")), ("ticket-agent", "shop"))

    def test_a_worktree_elsewhere(self) -> None:
        wt = worktree(self.folder, self.root / "worktrees" / "shop" / "fix-pay", "fix-pay")
        self.assertEqual(self.placed(self.run_space("fix-pay", wt)), ("ticket-agent", "shop"))
        (wt / "src").mkdir()
        self.assertEqual(self.placed(self.run_space("fix-pay-2", wt / "src")), ("ticket-agent", "shop"))

    def test_a_folder_that_holds_the_repository(self) -> None:
        acme = self.root / "acme"
        app = repo(acme / "app")
        notes = self.home / "initiatives" / "acme"
        notes.mkdir()
        (notes / "initiative.toml").write_text(f'folder = "{acme}"\n', encoding="utf-8")
        wt = worktree(app, self.root / "worktrees" / "app" / "acme-7", "acme-7")
        self.assertEqual(self.placed(self.run_space("acme-7", wt)), ("ticket-agent", "acme"))

    def test_a_folder_that_is_a_worktree_itself(self) -> None:
        src = repo(self.root / "kit-src")
        main = worktree(src, self.root / "kit" / "main", "main-wt")
        (self.shop / "initiative.toml").write_text(f'folder = "{main}"\n', encoding="utf-8")
        wt = worktree(src, self.root / "kit" / "fix-1", "fix-1")
        self.assertEqual(self.placed(self.run_space("fix-1", wt)), ("ticket-agent", "shop"))

    def test_a_repository_outside_its_folder_with_repos(self) -> None:
        src = repo(self.root / "blog-src")
        wt = worktree(src, self.root / "worktrees" / "blog-src" / "post-3", "post-3")
        tid = self.run_space("post-3", wt)
        self.assertEqual(self.placed(tid), ("other", ""))
        (self.home / "initiatives" / "blog" / "initiative.toml").write_text(
            f'launcher = "sh -l"\nrepos = ["{src}"]\n', encoding="utf-8")
        self.assertEqual(self.placed(tid), ("ticket-agent", "blog"))

    def test_the_space_name_comes_first_and_elsewhere_is_other(self) -> None:
        self.assertEqual(self.placed("t5"), ("ticket-agent", "blog"))             # blog's space, any folder
        self.herdr.cwd["t5"] = str(self.folder)
        self.assertEqual(self.placed("t5"), ("ticket-agent", "blog"))
        self.assertEqual(self.placed(self.run_space("loose", repo(self.root / "loose"))), ("other", ""))
        self.herdr.cwd["t1"] = str(self.folder)                                   # the manager stays the manager
        self.assertEqual(self.placed("t1"), ("manager", ""))

    def test_a_run_is_never_the_initiative_manager(self) -> None:
        tid = self.run_space("shop-12", self.folder, tab="im")
        self.assertEqual(self.placed(tid), ("ticket-agent", "shop"))
        self.assertEqual(hub.discover(self.herdr, self.home).initiative_manager("shop").id, "t2")
        hub.register(self.herdr, tid, hub.AGENT, channel=True, opened_by="t2")    # its labels say otherwise
        self.assertEqual(self.placed(tid), ("agent", "shop"))

    def test_git_runs_once_per_folder_and_a_failure_is_no_match(self) -> None:
        wt = worktree(self.folder, self.root / "worktrees" / "shop" / "a", "a")
        calls = []

        def counting(path):
            calls.append(path)
            return hub.git_info(path)

        one, two = self.run_space("a-1", wt), self.run_space("a-2", wt)
        d = hub.discover(self.herdr, self.home, counting)
        self.assertEqual((d.get(one).initiative, d.get(two).initiative), ("shop", "shop"))
        self.assertEqual(len(calls), len(set(calls)))
        self.assertEqual(self.placed(one, git=lambda path: None), ("other", ""))
        with mock.patch.object(hub.subprocess, "run", side_effect=subprocess.TimeoutExpired("git", 5)):
            self.assertIsNone(hub.git_info(wt))
        self.assertIsNone(hub.git_info(self.root / "no-such-folder"))

    def test_its_initiative_manager_reads_and_closes_it_and_it_reports_back(self) -> None:
        wt = worktree(self.folder, self.folder / ".worktrees" / "pr-12", "pr-12")
        mine = self.run_space("conflict-pr-12", wt, tab="web")                    # a part's tab name, elsewhere
        theirs = self.run_space("conflict-pr-12", repo(self.root / "other-pr"))
        im = self.hub(self.shop, "t2")
        self.herdr.screens[mine] = "rebasing"
        self.assertEqual(im.read_agent(mine, mode="raw"), "rebasing")
        self.assertIn(f"{mine}  ticket agent of shop · conflict-pr-12 / web", im.list_agents())
        self.assertIn("queued for t2", self.shell(mine).send("shop", "Merged.", "fyi"))
        with self.assertRaisesRegex(cos_mcp.Refused, "outside shop"):
            im.close_agent(theirs)
        self.assertIn("closed", im.close_agent(mine))
        names = [(s["name"], s["tabs"][0]["terminals"][0]["terminal"]) for s in self.herdr.spaces]
        self.assertNotIn(("conflict-pr-12", mine), names)                         # its last tab: the space went too
        self.assertIn(("conflict-pr-12", theirs), names)

    def test_closing_by_id_never_takes_a_namesake(self) -> None:
        first = self.run_space("pr-9", self.folder, tab="run")
        second = self.run_space("pr-9", self.folder, tab="run")
        manager = self.hub(self.home, "t1")
        self.assertIn("closed", manager.close_agent(second))
        live = hub.discover(self.herdr, self.home)
        self.assertIsNotNone(live.get(first))
        self.assertIsNone(live.get(second))


class Protocol(Base):
    def server(self, home: Path, me: str, **kw):
        out = io.StringIO()
        return cos_mcp.Server(self.hub(home, me, **kw), out=out), out

    def replies(self, out: io.StringIO):
        return [json.loads(line) for line in out.getvalue().splitlines()]

    def test_a_session(self) -> None:
        srv, out = self.server(self.shop, "t2")
        srv.serve([
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25"}}),
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
            json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}),
            json.dumps({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                        "params": {"name": "send", "arguments": {"to": "manager", "kind": "report",
                                                                 "title": "Done", "body": "All green."}}}),
            json.dumps({"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                        "params": {"name": "send", "arguments": {"to": "blog", "body": "y"}}}),
            json.dumps({"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "send", "arguments": {"x": 1}}}),
            json.dumps({"jsonrpc": "2.0", "id": 6, "method": "server/discover"}),
            "not json",
        ])
        r = self.replies(out)
        init = r[0]["result"]
        self.assertEqual(init["protocolVersion"], "2025-11-25")
        self.assertEqual(init["capabilities"]["experimental"], {"claude/channel": {}, "claude/channel/permission": {}})
        self.assertIn("initiative_inbox", init["instructions"])
        names = [t["name"] for t in r[1]["result"]["tools"]]
        self.assertIn("list_agents", names)
        self.assertNotIn("new_initiative", names)                # the manager's only
        self.assertFalse(r[2]["result"]["isError"], r[2])
        self.assertTrue(list((self.shop / "outbox").iterdir()))
        self.assertTrue(r[3]["result"]["isError"])
        self.assertIn("bad arguments", r[4]["result"]["content"][0]["text"])
        self.assertEqual(r[5]["error"]["code"], -32601)
        self.assertEqual(r[6]["error"]["code"], -32700)

    def test_tools_by_role(self) -> None:
        def names(srv, out):
            srv.serve([json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})])
            return [t["name"] for t in self.replies(out)[0]["result"]["tools"]]
        self.assertIn("new_initiative", names(*self.server(self.home, "t1")))
        self.assertIn("restart", names(*self.server(self.shop, "t2")))
        self.assertEqual(
            names(*self.server(self.home, "t6", agent=True)),
            ["send", "feedback_guide", "feedback", "list_agents", "raise", "answer", "attention", "progress",
             "review_guide"],
        )

    def test_a_push_is_a_channel_notification(self) -> None:
        srv, out = self.server(self.home, "t1")
        srv.channel("report from t2: Done", {"sender": "t2", "kind": "report"})
        self.assertEqual(self.replies(out), [{"jsonrpc": "2.0", "method": "notifications/claude/channel",
                                              "params": {"content": "report from t2: Done",
                                                         "meta": {"sender": "t2", "kind": "report"}}}])


class Wiring(unittest.TestCase):
    def test_claude_args(self) -> None:
        mcp, channel = hub.claude_args(Path("/h/initiatives/shop"))
        self.assertTrue(mcp.startswith("--mcp-config="))        # `=`: Herdr appends the first message
        server = json.loads(mcp.split("=", 1)[1])["mcpServers"]["cos"]
        self.assertEqual(server["command"], "python3")
        self.assertEqual(server["args"], [str(ROOT / "core" / "bin" / "cos-mcp.py"), "--home",
                                          "/h/initiatives/shop", "--channel"])
        self.assertEqual(channel, "--dangerously-load-development-channels=server:cos")
        opened = json.loads(hub.claude_args(Path("/h"), opened_by="")[0].split("=", 1)[1])
        self.assertEqual(opened["mcpServers"]["cos"]["args"][-1], "--agent")

    def test_write_entry_never_overwrites(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            box = Path(tmp) / "outbox"
            a = instance.write_entry(box, "report", "shop", "Same: title", "1")
            b = instance.write_entry(box, "report", "shop", "Same: title", "2")
            self.assertNotEqual(a, b)
            self.assertTrue(b.name.endswith("-same-title-2.md"))
            self.assertEqual(instance.read_entry(a, "outbox")["title"], "Same: title")


if __name__ == "__main__":
    unittest.main()
