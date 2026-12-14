"""Delivery waits and local auto-pass times, with no machine clock."""

from __future__ import annotations

import sys
import unittest
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from bus.levels import IMPORTANT, INFO, LEVELS, URGENT, BusSettings, load_settings, pass_after, wait_of


class LevelsTest(unittest.TestCase):
    def test_default_waits_and_overrides(self) -> None:
        self.assertEqual(tuple(map(wait_of, LEVELS)), (0, 600, 3600))
        settings = load_settings({"wait_info": 12})
        self.assertEqual(wait_of(INFO, settings=settings), 12)
        self.assertEqual(wait_of(INFO, 0, settings), 0)
        for level, within in (("other", None), (INFO, -1)):
            with self.assertRaises(ValueError):
                wait_of(level, within)

    def test_load_validates_section_values(self) -> None:
        self.assertEqual(load_settings(None), BusSettings())
        self.assertEqual(load_settings({"engine": "bus", "day_ends": "22:15"}).engine, "bus")
        for raw in ({"engine": "other"}, {"day_ends": "24:00"}, {"wait_info": True}, {"pass_info": -1}):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                load_settings(raw)

    def test_pass_after_uses_durations_and_local_day_end(self) -> None:
        tz = ZoneInfo("Europe/London")
        settings = BusSettings()
        self.assertEqual(pass_after(URGENT, 10, tz, settings), 910)
        self.assertEqual(pass_after(IMPORTANT, 10, tz, settings), 7210)
        self.assertEqual(pass_after(INFO, 10, tz, load_settings({"pass_info": 9})), 19)
        since = datetime(2030, 3, 30, 21, tzinfo=tz).timestamp()
        end = datetime(2030, 3, 31, 18, tzinfo=tz).timestamp()
        self.assertEqual(pass_after(INFO, since, tz, settings), end)
        self.assertEqual(pass_after(INFO, end - 1, tz, settings), end)
