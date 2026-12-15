"""Step the real service and connector with an isolated demo clock and home."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import instance
from bus.service import EmitRequest
from demo.herdr_mem import StepClock
from demo.standin_io import bus_args, make_connector, run_bus
from demo.tour import make_service


class BusTourTest(unittest.TestCase):
    def test_inspections_and_queue(self) -> None:
        with TemporaryDirectory() as temp:
            directory = Path(temp).resolve()
            home = directory / "home"
            tree = home / "signals/tree.py"
            tree.parent.mkdir(parents=True)
            tree.write_text('from bus.tree import Route\nROOT = Route(("manager",))\n')
            (home / "manager.toml").write_text('[instance]\nkind = "manager"\n')
            env = {"HOME": str(directory), "XDG_RUNTIME_DIR": str(directory), "PATH": "/usr/bin:/bin"}
            clock = StepClock()
            self.assertIsNone(make_service(directory, home, clock, env))
            with (home / "manager.toml").open("a") as stream:
                stream.write('[signals]\nengine = "bus"\nwait_important = 2\n')
            bus = make_service(directory, home, clock, env)
            assert bus is not None
            session = SimpleNamespace(
                inst=instance.load(home),
                manager_home=home,
                role="manager",
                opened_by="",
                session_home=None,
                specialist=None,
                me="shop",
                channel=True,
                pid=1,
                now=clock.now,
            )
            pushes: list[dict[str, str]] = []
            connector = make_connector(session, lambda _text, meta: pushes.append(meta))
            assert connector is not None
            connector.heartbeat()
            bus.emit(EmitRequest("order", "Ann's tray order", key="tray"))
            self.assertEqual(connector.pass_once(), 0)
            clock.advance(2)
            self.assertEqual(connector.pass_once(), 1)
            self.assertEqual(pushes[0]["owned_ids"], "emit:tray")
            connector.close()
            self.assertFalse((bus.folder / "listeners/manager.json").exists())
            session.channel = False
            self.assertIsNone(make_connector(session, lambda _text, _meta: None))
            self.assertFalse(run_bus(bus, ["tree"], directory).is_error)
            self.assertIn("0 fixtures", run_bus(bus, ["fixtures"], directory).text)
            self.assertIn("1970-01-01", run_bus(bus, ["digest"], directory).text)
            self.assertIn('"same": 1', run_bus(bus, ["replay", "--tree", str(tree)], directory).text)
            with self.assertRaisesRegex(ValueError, "leaves the demo"):
                bus_args(["replay", "--tree", "../tree.py"], directory, clock.now)
            with self.assertRaisesRegex(ValueError, "not allowed"):
                run_bus(bus, ["run"], directory)
            with self.assertRaisesRegex(ValueError, "not enabled"):
                run_bus(None, ["tree"], directory)
