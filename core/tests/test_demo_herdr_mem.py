"""Exercise the fake clock and the same window calls used by the hub."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from demo.herdr_mem import MemoryHerdr, StepClock
from herdr import HerdrError, pass_channels_warning
from launch_args import CHANNELS


class MemoryTests(unittest.TestCase):
    def test_clock(self):
        clock = StepClock(10)
        clock.advance(1.5)
        self.assertEqual(clock.now(), 11.5)
        with self.assertRaises(ValueError):
            clock.advance(-1)

    def test_lifecycle(self):
        opened, closed = [], []
        clock = StepClock()
        window = MemoryHerdr(lambda *args: opened.append(args), closed.append)
        with TemporaryDirectory() as folder:
            first = window.do(
                "space.new",
                {
                    "name": "shop",
                    "tab": "manager",
                    "folder": folder,
                    "argv": ["env", "COS_INITIATIVE=shop", "claude", CHANNELS],
                    "task": "Ready?",
                },
            )["id"]
            space = window.snapshot().space("shop")
            place, argv, env = opened[0]
            self.assertEqual((place.folder, place.tab, place.space), (Path(folder), "manager", "shop"))
            self.assertEqual(argv, ["claude", CHANNELS, "Ready?"])
            self.assertEqual(env, {"COS_INITIATIVE": "shop"})
            address = place.terminal
            self.assertTrue(window.available())
            self.assertEqual(pass_channels_warning(window, address, 30, clock.advance, clock.now), "passed")
            self.assertEqual(clock.now(), 0)
            self.assertNotIn("Loading", window.read(address))
            window.write(address, "\x1b]7501;app=claude-code:state=working\x07\nReady\n")
            self.assertEqual(window.read(address, 1), "Ready")
            self.assertTrue(window.snapshot().working(window.snapshot().tab_by_id(first)))
            window.label(address, {"cos": "1", "role": "manager"})
            self.assertEqual(window.labeled(), {address: window.labels_of(address)})
            window.label(address, {"role": ""})
            self.assertEqual(window.labels_of(address), {"cos": "1"})
            window.send(address, "Shop")
            self.assertEqual(window.sent, [(address, "Shop")])
            second = window.do("tab.new", {"name": "notes", "space": space["id"]})["id"]
            window.do("tab.move", {"id": second, "index": 1})
            self.assertEqual(window.snapshot().space("shop")["tabs"][0]["id"], second)
            for tab in (first, second):
                window.do("tab.close", {"id": tab})
            self.assertEqual(closed[0], address)
            self.assertEqual(window.snapshot().spaces, [])
            self.assertEqual(window.labeled(), {})
            with self.assertRaises(HerdrError):
                window.do("tab.close", {"id": first})
