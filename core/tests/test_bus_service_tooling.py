"""Step the service from approved lookup through logging, queue and daily digest."""

from __future__ import annotations

import sys
import unittest
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from bus import waiting
from bus.proc import ProcResult
from bus.service import EmitRequest, Service, ServiceEnv
from bus.source_spec import approve_program


class ServiceToolingTests(unittest.TestCase):
    def test_lookup_in_tick_and_emit_then_roll_the_digest_once(self) -> None:
        with TemporaryDirectory() as folder:
            home = Path(folder) / "home"
            signals = home / "signals"
            programs = signals / "lookups"
            programs.mkdir(parents=True)
            (programs / "books.py").touch()
            (home / "manager.toml").write_text('[signals]\nengine = "bus"\n', encoding="utf-8")
            (signals / "tree.py").write_text(
                "from bus.tree import Drop, Lookup\n"
                'ROOT = Lookup("books", "books", {"yes": Drop("routine")}, unsure=None)\n',
                encoding="utf-8",
            )
            tz = ZoneInfo("Europe/London")
            now = datetime(2030, 4, 1, 23, 59, tzinfo=tz).timestamp()
            requests = []

            def ask(argv, request, *, env, timeout, cwd):
                self.assertEqual(Path(argv[1]), programs / "books.py")
                requests.append(request)
                return ProcResult(0, '{"answer":"yes"}' if request["facts"] else '{"answer":"unknown"}')

            ctx = ServiceEnv(home, Path(folder) / "root", lambda: now, self.fail, tz, {"HOME": str(home)}, ask)
            service = Service(ctx)
            approve_program(home, service.folder, "lookup:books", now=now)
            inbox = home / ".signals" / "inbox"
            inbox.mkdir(parents=True)
            (inbox / "order.json").write_text('{"kind":"order","text":"Order","facts":{"shop":true}}', encoding="utf-8")
            service.tick()
            service.emit(EmitRequest("order", "Order", key="one"))
            self.assertIsNone(service.emit(EmitRequest("order", "Order", key="one")))
            self.assertEqual(requests, [{"facts": {"shop": True}}, {"facts": {}}])
            self.assertEqual(
                [row["type"] for row in service.log.read()], ["event", "drop", "event", "dead", "delivery"]
            )
            queued = waiting.waiting(service.log, service.folder / "bookmarks", "manager", now=now)
            self.assertTrue(queued.signals[0]["dead_letter"])
            now += 120
            Service(ctx).tick()
            Service(ctx).tick()
            digests = [row for row in service.log.read() if row.get("kind") == "bus_daily_digest"]
            (day,) = digests
            self.assertIn("Bus digest 2030-04-01", day["text"])
            self.assertIn("Drops: 1", day["text"])
            self.assertIn("Duplicates: 1", day["text"])
            self.assertIn("Dead letters: 1", day["text"])
            last = service.log.read()[-1]
            self.assertEqual((last["event_id"], last["to"], last["role"]), (day["id"], "manager", "fyi"))
