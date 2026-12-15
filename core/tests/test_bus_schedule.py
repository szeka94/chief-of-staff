"""Elapsed and calendar schedules across missed runs and clock changes."""

from __future__ import annotations

import sys
import unittest
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from bus.schedule import missed, next_run, parse

TZ = ZoneInfo("Europe/London")


def stamp(text):
    return datetime.fromisoformat(text).timestamp()


class ScheduleTest(unittest.TestCase):
    def test_forms(self):
        for schedule, after, expected in (
            ("every 5m", "2030-01-01T09:00+00:00", "2030-01-01T09:05+00:00"),
            ("every 1h", "2030-01-01T09:00+00:00", "2030-01-01T10:00+00:00"),
            ("daily 09:00", "2030-01-01T09:00+00:00", "2030-01-02T09:00+00:00"),
            ("weekly mon 09:00", "2030-01-01T09:00+00:00", "2030-01-07T09:00+00:00"),
            ("monthly 31 08:00", "2030-02-01T00:00+00:00", "2030-02-28T08:00+00:00"),
            ("monthly 31 08:00", "2032-02-01T00:00+00:00", "2032-02-29T08:00+00:00"),
            ("monthly last-workday 10:00", "2030-03-01T00:00+00:00", "2030-03-29T10:00+00:00"),
            ("monthly last-workday 10:00", "2030-08-01T00:00+00:00", "2030-08-30T10:00+01:00"),
            ("monthly 1 08:00", "2030-12-01T08:00+00:00", "2031-01-01T08:00+00:00"),
        ):
            with self.subTest(schedule=schedule, after=after):
                self.assertEqual(next_run(parse(schedule), stamp(after), TZ), stamp(expected))

    def test_gap_and_fold(self):
        sched = parse("daily 01:30")
        for after, expected in (
            ("2030-03-30T23:00+00:00", "2030-03-31T02:00+01:00"),
            ("2030-03-31T02:00+01:00", "2030-04-01T01:30+01:00"),
            ("2030-10-26T23:00+01:00", "2030-10-27T01:30+01:00"),
            ("2030-10-27T01:30+01:00", "2030-10-28T01:30+00:00"),
        ):
            self.assertEqual(next_run(sched, stamp(after), TZ), stamp(expected))

    def test_missed(self):
        sched = parse("daily 09:00")
        due = stamp("2030-01-01T09:00+00:00")
        self.assertEqual(missed(sched, due, due - 1, tz=TZ), (False, due))
        self.assertEqual(missed(sched, due, due + 60, tz=TZ, on_missed="skip"), (True, due + 86400))
        self.assertEqual(missed(sched, due, due + 61, tz=TZ, on_missed="skip"), (False, due + 86400))
        self.assertEqual(missed(sched, due, due + 86401, tz=TZ), (True, due + 172800))
        self.assertEqual(missed(parse("every 5s"), due, due + 101, tz=TZ, on_missed="skip"), (True, due + 106))
        with self.assertRaises(ValueError):
            missed(sched, due, due, tz=TZ, on_missed="all")

    def test_closed_grammar(self):
        for bad in ("every 0s", "every 1d", "daily 9:00", "daily 24:00", "weekly monday 09:00", "monthly 32 08:00"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                parse(bad)
