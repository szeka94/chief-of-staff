"""Connect the bus tree and router to a temporary specialist registry."""

from __future__ import annotations

import sys
import unittest
from argparse import Namespace
from contextlib import redirect_stderr, redirect_stdout
from functools import partial
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from bus import bookmarks, listeners, router, tree_loader
from bus.event import Event
from bus.levels import BusSettings
from bus.service import EmitRequest, Service, ServiceEnv, run_cli
from bus.tree import Pick, Route, classify
from specialists import registry, store
from test_specialists_standing import configure


class SpecialistRouteTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name) / "home"
        self.home.mkdir()
        (self.home / "manager.toml").write_text('[signals]\nengine = "bus"\n', encoding="utf-8")
        for initiative in ("shop", "blog"):
            notes = self.home / "initiatives" / initiative
            notes.mkdir(parents=True)
            (notes / "initiative.toml").touch()
        self.tree = self.home / "signals" / "tree.py"
        self.tree.parent.mkdir()
        self.bus = Service(
            ServiceEnv(
                self.home,
                Path(temp.name),
                lambda: 1_900_000_000.0,
                self.fail,
                ZoneInfo("UTC"),
                {"HOME": str(self.home)},
            )
        )
        self.shop = "specialist.shop.card"
        self.blog = "specialist.blog.card"

    def _write_leaf(self, name: str, *, branch: str = "shop") -> None:
        self.tree.write_text(
            "from bus.tree import Pick, Route\n"
            f"ROOT = Pick('initiative', lambda _: {branch!r}, {{{branch!r}: Route(({name!r}, 'manager'))}})\n",
            encoding="utf-8",
        )

    def test_leaves_check_and_route_against_available_standing_instances(self) -> None:
        self._write_leaf(self.shop)
        self.bus.emit(EmitRequest("card", "Before registration", key="before"))
        configure(self.home)
        configure(self.home, store.HomeRef.for_initiative("blog"))
        tail = self.bus.log.tail_seq()
        validator = partial(registry.validate_listener, self.home)
        leaf = Route((self.shop, "manager"))
        self.assertEqual(
            tree_loader.check(Pick("initiative", lambda _: "shop", {"shop": leaf}), specialist_check=validator), []
        )
        self.bus.emit(EmitRequest("card", "A shop card", key="shop"))
        mark = bookmarks.get(self.bus.folder / "bookmarks", self.shop)
        self.assertEqual((mark.signals, mark.messages), (tail, tail))
        self.assertEqual(self.bus.log.read()[-1]["to"], self.shop)

        self._write_leaf(self.blog)
        root, problem = tree_loader.load(self.tree)
        self.assertEqual(problem, "")
        [problem] = tree_loader.check(root, specialist_check=validator)
        self.assertIn(f"shop: {self.blog!r}", problem)
        error = StringIO()
        with redirect_stdout(StringIO()), redirect_stderr(error):
            self.assertEqual(run_cli(Namespace(command="tree", mermaid=False), self.bus.ctx), 0)
        self.assertIn(problem, error.getvalue())
        self.bus.emit(EmitRequest("card", "Not for blog", key="blog"))
        dead, delivery = self.bus.log.read()[-2:]
        self.assertEqual((dead["reason"], delivery["to"]), ("invalid_specialist_leaf", "manager"))
        self.assertIn(self.blog, dead["detail"])

    def test_suspended_instance_and_on_demand_class_are_not_registered(self) -> None:
        self._write_leaf(self.shop)
        configure(self.home, standing_class=False)
        self.bus.emit(EmitRequest("card", "No standing session", key="shop"))
        configure(self.home, store.HomeRef.for_initiative("blog"), state="suspended")
        self._write_leaf(self.blog, branch="blog")
        self.bus.emit(EmitRequest("card", "Suspended session", key="blog"))
        marks = self.bus.folder / "bookmarks"
        self.assertFalse((marks / f"{self.shop}.json").exists())
        self.assertFalse((marks / f"{self.blog}.json").exists())
        dead = [row for row in self.bus.log.read() if row["type"] == "dead"]
        self.assertEqual([row["reason"] for row in dead], ["invalid_specialist_leaf", "invalid_specialist_leaf"])
        self.assertTrue(all("not an available standing specialist" in row["detail"] for row in dead))
        known = set(registry.listeners(self.home))
        session = listeners.SessionIdentity("specialist", "blog", "card", job="2030-03-12-standing")
        self.assertIsNone(listeners.session_listener(session, known))

    def test_registry_checks_only_the_address_named(self) -> None:
        configure(self.home)
        with patch.object(store, "initiative_refs", side_effect=AssertionError("do not scan the portfolio")):
            self.assertIsNone(registry.validate_listener(self.home, self.shop, "shop"))
            self.assertIn("not an available", registry.validate_listener(self.home, f"{self.shop}.other", "shop"))

    def test_invalid_fyi_refuses_the_whole_leaf_at_its_named_path(self) -> None:
        configure(self.home)
        leaf = Route(("im.blog", "manager"), fyi=(self.shop, "im.shop"))
        topic = Pick("topic", lambda _: "orders", {"orders": leaf})
        root = Pick("initiative", lambda _: "blog", {"blog": topic})
        validate = partial(registry.validate_listener, self.home)
        [problem] = tree_loader.check(root, specialist_check=validate)
        self.assertIn(f"blog/orders: {self.shop!r}", problem)
        event = Event("orders:1", "orders", "order", "New order", 10)
        dead, owner = router.route(
            event,
            classify(event, root),
            {self.shop, "manager", "im.blog", "im.shop"},
            settings=BusSettings(),
            specialist_check=validate,
        )
        self.assertEqual(
            (dead["reason"], owner["to"], owner["chain"]), ("invalid_specialist_leaf", "manager", ["manager"])
        )

    def test_runtime_needs_registry_validation_even_for_a_known_name(self) -> None:
        event = Event("orders:1", "orders", "order", "New order", 10)
        root = Pick("initiative", lambda _: "shop", {"shop": Route((self.shop, "manager"))})
        dead, owner = router.route(event, classify(event, root), {self.shop, "manager"}, settings=BusSettings())
        self.assertEqual((dead["reason"], owner["to"]), ("invalid_specialist_leaf", "manager"))

    def test_legacy_agent_role_cannot_subscribe_using_a_standing_name(self) -> None:
        agent = listeners.SessionIdentity("agent", "shop", "card")
        self.assertIsNone(listeners.session_listener(agent, {self.shop}))
