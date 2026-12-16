"""The hub's `signals` tool on a temporary bus: list without taking, flush takes."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from bus import service
from hubtools.base import Refused
from test_cos_mcp import Base


class SignalsTool(Base):
    def setUp(self) -> None:
        super().setUp()
        (self.home / "manager.toml").write_text('[signals]\nengine = "bus"\n', encoding="utf-8")
        self.t[0] = 1_900_000_000.0
        self.manager = self.hub(self.home, "t1")
        self.im = self.hub(self.shop, "t2")
        env = service.ServiceEnv(self.home, self.home, self.manager.now, self.clock.sleep, ZoneInfo("UTC"), {})
        self.bus = service.Service(env)

    def emit(self, key: str) -> str:
        tree = self.home / "signals" / "tree.py"
        tree.parent.mkdir(exist_ok=True)
        tree.write_text('from bus.tree import Route\nROOT = Route(("im.shop", "manager"))\n', encoding="utf-8")
        event = self.bus.emit(
            service.EmitRequest(
                "order", "Check order", key=key, level="urgent", action="Review", facts={"initiative": "shop"}
            )
        )
        assert event is not None
        return event.id

    def status(self, **sources: dict[str, object]) -> None:
        self.bus.folder.mkdir(parents=True, exist_ok=True)
        data = {"ts": self.t[0] - 60, "sources": sources, "listeners": ["im.shop"], "tree_problem": ""}
        (self.bus.folder / "status.json").write_text(json.dumps(data), encoding="utf-8")

    def names(self, session) -> set[str]:
        return {tool["name"] for tool in session.tools()}

    def test_only_bus_listeners_have_it(self) -> None:
        self.assertIn("signals", self.names(self.manager))
        self.assertIn("signals", self.names(self.im))
        self.assertNotIn("signals", self.names(self.hub(self.shop, "t3", agent=True, opened_by="t2")))
        (self.home / "manager.toml").write_text("", encoding="utf-8")
        self.assertNotIn("signals", self.names(self.hub(self.home, "t1")))

    def test_list_shows_own_sources_and_waiting_work_without_taking_it(self) -> None:
        self.status(
            **{
                "shop.ci": {"last_run": self.t[0] - 120, "next_run": self.t[0] + 60, "failures": 0},
                "shop.orders": {"down": True, "failures": 3, "unapproved": ["x"]},
                "blog.feed": {"failures": 1},
            }
        )
        ident = self.emit("order_1")
        first = self.im.call("signals", {})
        self.assertIn("bus: last tick", first)
        self.assertIn("sources (yours):", first)
        self.assertIn("shop.ci · ran", first)
        self.assertIn("· ok", first)
        self.assertIn("shop.orders · ran never, next never · DOWN · waiting for approval", first)
        self.assertNotIn("blog.feed", first)
        self.assertIn("listeners up: im.shop", first)
        self.assertIn("waiting for you: 1 signals (1 urgent)", first)
        self.assertIn(ident, first)
        self.assertEqual(self.im.call("signals", {"action": "list"}), first)
        self.assertIn("blog.feed · ran never, next never · 1 failures", self.manager.call("signals", {}))

    def test_flush_takes_what_waits_and_leaves_the_event_open(self) -> None:
        ident = self.emit("order_2")
        taken = self.im.call("signals", {"action": "flush"})
        self.assertIn(ident, taken)
        after = self.im.call("signals", {})
        self.assertIn("waiting for you: 0 signals (0 urgent) · open events you own: 1", after)
        self.assertNotIn(f"URGENT [{ident}", self.im.call("signals", {"action": "flush"}).split("## Open events")[0])

    def test_no_tick_and_a_stale_tick_say_so(self) -> None:
        self.assertIn("no tick yet", self.im.call("signals", {}))
        self.status()
        self.t[0] += 3600
        self.assertIn("looks stopped", self.im.call("signals", {}))
        self.assertIn("sources: none listed yet", self.im.call("signals", {}))

    def test_bad_action(self) -> None:
        with self.assertRaisesRegex(Refused, "action: one of list, flush"):
            self.im.call("signals", {"action": "try"})
