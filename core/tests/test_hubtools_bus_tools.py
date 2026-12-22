"""Connect the real hub tools to a temporary service log, never to a live session."""

from __future__ import annotations

import fcntl
import io
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from threading import Event
from unittest.mock import Mock, patch
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import attention
import hub
from bus import bookmarks, claims, service
from bus.entries import DeliverySpec, MessageSpec, make_delivery, make_message
from bus.levels import BusSettings
from hubtools import bus_tools
from hubtools.base import Refused
from hubtools.specialist_role import Identity
from test_cos_mcp import Base, cos_mcp
from test_specialists_standing import NAME, STEM, configure


class BusToolsTests(Base):
    def setUp(self) -> None:
        super().setUp()
        (self.home / "manager.toml").write_text('[signals]\nengine = "bus"\n', encoding="utf-8")
        self.manager = self.hub(self.home, "t1")
        self.im = self.hub(self.shop, "t2")
        self.t[0] = 1_900_000_000.0
        self.bus = service.Service(
            service.ServiceEnv(
                self.home,
                self.home,
                self.manager.now,
                self.clock.sleep,
                ZoneInfo("UTC"),
                {},
            )
        )
        self.log = self.bus.log
        self.marks = self.bus.folder / "bookmarks"
        self.settings = BusSettings(engine="bus")

    def emit(self, *, chain: str = '("im.shop", "manager")', level: str = "urgent") -> str:
        tree = self.home / "signals" / "tree.py"
        tree.parent.mkdir(exist_ok=True)
        tree.write_text(f"from bus.tree import Route\nROOT = Route({chain})\n", encoding="utf-8")
        event = self.bus.emit(
            service.EmitRequest(
                "order", "Check order", key="order_1", level=level, action="Review order", facts={"initiative": "shop"}
            )
        )
        assert event is not None
        return event.id

    def tool_names(self, session) -> set[str]:
        return {tool["name"] for tool in session.tools()}

    def test_listener_and_tool_gates(self) -> None:
        self.assertEqual(bus_tools.listener_of(self.im), "im.shop")
        self.assertIn("resolve", self.tool_names(self.manager))
        self.assertIn("resolve", self.tool_names(self.hub(self.shop, "t2", channel=False)))
        for session in (self.hub(self.shop, "t3", agent=True), self.hub(self.shop, "t2", opened_by="t1")):
            self.assertNotIn("resolve", self.tool_names(session))
        with patch.dict(os.environ, {"MANAGER_HOME": str(self.home)}):
            other_home = self.hub(self.shop, "t2")
        self.assertIsNone(bus_tools.listener_of(other_home))
        self.assertNotIn("resolve", self.tool_names(other_home))
        with patch.dict(os.environ, Identity(NAME, "shop", STEM).env()):
            specialist = cos_mcp.Hub.session(
                self.home, True, herdr=self.herdr, spool=self.spool, me="t3", initiative="shop", channel=True,
                now=self.manager.now,
            )
        self.assertIsNone(bus_tools.listener_of(specialist))
        configure(self.home)
        self.assertEqual(bus_tools.listener_of(specialist), "specialist.shop.card")
        self.assertIn("resolve", self.tool_names(specialist))
        file = self.shop / "outbox" / "report.md"
        file.parent.mkdir()
        file.write_text("Shop report", encoding="utf-8")
        self.assertEqual(specialist.call("read_messages", {}), "no messages")
        with patch.object(specialist, "opened_by", "t2"):
            self.assertNotIn("resolve", self.tool_names(specialist))
        with patch.object(specialist, "session_home", str(self.shop)):
            self.assertNotIn("resolve", self.tool_names(specialist))

        tree = self.home / "signals" / "tree.py"
        tree.parent.mkdir()
        tree.write_text(
            'from bus.tree import Pick, Route\n'
            'ROOT = Pick("initiative", lambda _: "shop", {"shop": Route(("specialist.shop.card", "manager"))})\n',
            encoding="utf-8",
        )
        event = self.bus.emit(service.EmitRequest("card", "Review the card", key="one", level="urgent"))
        assert event is not None
        stop = Event()
        with patch.object(stop, "wait", return_value=True), patch.object(specialist, "notify") as notify:
            specialist.start_bus_connector(stop)
        notify.assert_called_once()
        self.assertEqual(notify.call_args.args[1]["owned_ids"], event.id)
        self.assertEqual(
            specialist.resolve(event.id, "handled", "reviewed"), f"resolved {event.id} as handled: reviewed"
        )

    def test_read_messages_consumes_bus_queue_but_leaves_mailbox_and_claim(self) -> None:
        ident = self.emit()
        self.log.append(
            make_message(
                MessageSpec(
                    "msg-1", "manager", "manager", "shop", "im.shop", "report", "Shop", "Order report", file="notes.md"
                ),
                self.im.now(),
            )
        )
        file = self.shop / "inbox" / "order.md"
        file.parent.mkdir()
        file.write_text("Order task", encoding="utf-8")
        os.utime(file, (self.im.now(), self.im.now()))
        output = self.im.call("read_messages", {"limit": 1})
        self.assertIn(f"URGENT [{ident} · owner] order: Check order → Review order", output)
        self.assertIn("report from manager: Shop\n\nOrder report\n\n(record: notes.md)", output)
        self.assertIn("Order task", output)
        self.assertEqual(output.count(ident), 1)
        self.assertNotIn("## Open events", output)
        after = self.im.read_messages()
        self.assertIn(f"## Open events\nURGENT [{ident} · owner]", after)
        self.assertIn("Order task", after)
        self.assertNotIn("Order report", after)
        self.assertEqual(self.manager.read_messages(), "no messages")
        self.assertEqual(claims.state(self.log.read())[ident].owner, "im.shop")
        self.im.resolve(ident, "handled", "reviewed")
        self.assertEqual(self.im.read_messages(), f"## {file}\nOrder task")

    def test_status_counts_open_event_after_reading_it(self) -> None:
        self.emit()
        self.assertIn("1 waiting (1 urgent) · 1 open event", self.im.call("status", {}))
        self.im.read_messages()
        self.assertIn("0 waiting (0 urgent) · 1 open event", self.manager.call("status", {"initiative": "shop"}))

    def test_resolve_rules_and_return_values(self) -> None:
        ident = self.emit()
        with self.assertRaisesRegex(Refused, "does not own"):
            self.manager.resolve(ident, "handled", "done")
        for outcome, note in (("other", "done"), ("handled", "   "), ("passed", "")):
            with self.assertRaises(Refused):
                self.im.resolve(ident, outcome, note)
        with self.assertRaisesRegex(Refused, "must be strings"):
            self.im.resolve(ident, "handled", [])
        with self.assertRaisesRegex(Refused, "no signals bus listener"):
            self.hub(self.shop, "t3", agent=True).resolve(ident, "handled", "done")
        self.assertEqual(
            self.im.call("resolve", {"event": ident, "outcome": "delegated"}),
            f"marked {ident} as delegated (you remain owner): delegated",
        )
        self.assertEqual(
            self.im.resolve(ident, "passed", "  needs\n review "), f"passed {ident} to manager: needs review"
        )
        self.assertEqual(self.manager.resolve(ident, "handled", "reviewed"), f"resolved {ident} as handled: reviewed")
        with self.assertRaisesRegex(Refused, "not open"):
            self.manager.resolve(ident, "handled", "again")

    def test_fyi_and_briefing_are_not_claims(self) -> None:
        ident = self.emit()
        for role in ("fyi", "briefing"):
            self.log.append(
                make_delivery(DeliverySpec(ident, "manager", role, "info", self.manager.now()), self.manager.now())
            )
        with self.assertRaisesRegex(Refused, "does not own"):
            self.manager.resolve(ident, "handled", "only saw a copy")

    def test_a_held_batch_keeps_the_heartbeat_and_goes_in_later(self) -> None:
        """The startup hold delays only the signal push: the listener stays live, nothing auto-passes."""
        self.emit()
        pushed, ready = [], [False]
        connector = bus_tools.make_bus_connector(
            self.im, lambda content, meta: pushed.append(content), durable=False, ready=lambda: ready[0])
        assert connector is not None
        heartbeat = self.bus.folder / "listeners" / "im.shop.json"
        for _ in range(2):
            connector.pass_once()
        self.assertTrue(heartbeat.is_file())
        self.assertEqual(pushed, [])
        self.assertIn("im.shop", bookmarks.live_listeners(
            heartbeat.parent, self.im.now(), lambda pid: True))
        ready[0] = True
        connector.pass_once()
        connector.pass_once()
        self.assertEqual(len(pushed), 1)
        self.assertIn("Check order", pushed[0])

    def test_last_pass_raises_once_under_separate_lock(self) -> None:
        ident = self.emit(chain='("im.shop",)')
        real_raise = attention.raise_item

        def raise_locked(*args, **kwargs):
            with (self.marks / "owner.lock").open("ab") as mark, self.assertRaises(BlockingIOError):
                fcntl.flock(mark, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with (self.bus.folder / "claims.lock").open("ab") as claim:
                fcntl.flock(claim, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return real_raise(*args, **kwargs)

        with patch.object(attention, "raise_item", side_effect=raise_locked) as raised:
            reply = self.im.resolve(ident, "passed", "ask Ann")
            stop = Event()
            with patch.object(stop, "wait", return_value=True):
                self.manager.start_bus_connector(stop)
            self.assertEqual(raised.call_count, 1)
        queue = attention.queue_dir(self.home)
        (item,) = attention.items(queue)
        self.assertRegex(item["id"], r"^shop\.bus-emit-order-1-[a-f0-9]{8}$")
        self.assertEqual(reply, f"passed {ident} to owner: raised Attention item {item['id']}")
        self.assertEqual(item["source"], ident)
        self.assertEqual(item["kind"], "decision")
        self.assertEqual(item["role"], "initiative-manager")
        self.assertEqual(item["decide"], "Review order")
        now = datetime.fromtimestamp(self.im.now(), timezone.utc).astimezone().replace(tzinfo=None)
        self.assertEqual(item["created"], now.isoformat(timespec="seconds"))
        self.assertEqual(attention.ago(item["created"], now=now), "now")
        self.assertIn(item["id"], self.manager.attention())
        self.assertIn("im.shop: ask Ann", attention.load(queue, item["id"])[1])

    def test_manager_connector_drains_auto_pass_and_tolerates_failed_raise(self) -> None:
        ident = self.emit(chain='("im.shop",)')
        self.bus._finish(Mock(states=dict), {}, self.settings)
        self.assertEqual(claims.state(self.log.read()), {})
        stop = Event()
        real_raise = bus_tools._raise_bus_attention

        def raise_on_retry(session, delivery, event):
            if attempt.call_count == 1:
                raise OSError("could not raise")
            real_raise(session, delivery, event)

        with (
            patch.object(bus_tools, "_raise_bus_attention", side_effect=raise_on_retry) as attempt,
            patch.object(stop, "wait", side_effect=[False, True]),
            self.assertLogs(bus_tools.__name__, "ERROR"),
        ):
            self.manager.start_bus_connector(stop)
        self.assertEqual(attempt.call_count, 2)
        queue = attention.queue_dir(self.home)
        (item,) = attention.items(queue)
        self.assertEqual(item["source"], ident)
        self.assertIn("im.shop: auto-pass: owner is down", attention.load(queue, item["id"])[1])

    def test_a_held_manager_still_drains_auto_passes(self) -> None:
        ident = self.emit(chain='("im.shop",)')
        self.bus._finish(Mock(states=dict), {}, self.settings)
        stop = Event()
        with patch.object(stop, "wait", return_value=True):
            self.manager.start_bus_connector(stop, ready=lambda: False)
        (item,) = attention.items(attention.queue_dir(self.home))
        self.assertEqual(item["source"], ident)

    def test_auto_pass_cannot_replay_stale_claim_after_handled(self) -> None:
        ident = self.emit()
        service_started, resolve_reached_append = Event(), Event()
        real_lock = service.claim_lock

        @contextmanager
        def service_lock(folder):
            service_started.set()
            with real_lock(folder):
                yield

        def append(log, row):
            if row.get("outcome") == "handled":
                with (self.bus.folder / "claims.lock").open("ab") as claim, self.assertRaises(BlockingIOError):
                    fcntl.flock(claim, fcntl.LOCK_EX | fcntl.LOCK_NB)
                resolve_reached_append.set()
                self.assertTrue(service_started.wait(5))
            return original_append(log, row)

        def service_read():
            with (self.bus.folder / "claims.lock").open("ab") as claim, self.assertRaises(BlockingIOError):
                fcntl.flock(claim, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return original_read()

        original_append, original_read = type(self.log).append, self.log.read
        runner = Mock(states=dict)
        with (
            patch.object(type(self.log), "append", append),
            patch.object(service, "claim_lock", service_lock),
            patch.object(self.log, "read", service_read),
            ThreadPoolExecutor() as pool,
        ):
            resolved = pool.submit(self.im.resolve, ident, "handled", "done")
            self.assertTrue(resolve_reached_append.wait(5))
            finished = pool.submit(self.bus._finish, runner, {}, self.settings)
            self.assertEqual(resolved.result(5), f"resolved {ident} as handled: done")
            finished.result(5)
        self.assertEqual([row["outcome"] for row in self.log.read() if row["type"] == "resolve"], ["handled"])
        self.assertEqual(claims.state(self.log.read()), {})

    def test_codex_bus_retries_a_busy_prompt_before_advancing(self) -> None:
        """A queued batch survives a busy prompt and is acknowledged once."""
        self.emit()
        im = self.hub(self.shop, "t2", channel=False)
        server = cos_mcp.Server(im, out=io.StringIO())
        self.assertTrue(server.bus_signals)
        stop = Event()
        with (
            patch.object(server, "_type_batch", side_effect=[False, True]) as push,
            patch.object(stop, "wait", side_effect=[False, False, True]),
        ):
            im.start_bus_connector(stop, server._bus_push)
        self.assertEqual(push.call_count, 2)
        self.assertEqual(push.call_args_list[0], push.call_args_list[1])

    def test_server_waits_for_pi_ready_then_delivers_over_channel(self) -> None:
        ident = self.emit()
        sent = Event()

        class Output(io.StringIO):
            def write(self, text):
                size = super().write(text)
                if "notifications/claude/channel" in text:
                    sent.set()
                return size

        with patch.dict(os.environ, {"COS_HUB_SIGNALS": "1", "COS_HARNESS": "pi"}):
            im = self.hub(self.shop, "t2")
            native = "a0000000-0000-4000-8000-000000000001"
            hub.save_session(im.spool.root, im.me, native, hub.PI_SESSIONS)
            im.register()
            server = cos_mcp.Server(im, out=Output())
            no_channel = self.hub(self.shop, "t2", channel=False)
            self.assertFalse(cos_mcp.Server(no_channel, out=io.StringIO()).bus_signals)
        self.assertTrue(server.bus_signals)
        self.assertFalse(server.hub_signals)
        self.assertIn("Do not start or re-arm", server.instructions())

        def requests():
            yield '{"jsonrpc":"2.0","method":"tools/list","id":1}'
            self.assertFalse(sent.is_set())
            self.assertFalse((self.bus.folder / "listeners" / "im.shop.json").exists())
            yield json.dumps({"method": "claude/channel/ready", "id": 2, "params": {"session": native}})
            self.assertTrue(sent.wait(5))

        with patch.object(server, "watch"), patch.object(server, "watch_signals") as watch:
            server.serve(requests())
        watch.assert_not_called()
        self.assertIn(f'"owned_ids": "{ident}"', server.out.getvalue())
        self.assertFalse((self.bus.folder / "listeners" / "im.shop.json").exists())
        self.assertIn(f"## Open events\nURGENT [{ident} · owner]", im.read_messages())
        im.resolve(ident, "handled", "reviewed")
        self.assertEqual(im.read_messages(), "no messages")
