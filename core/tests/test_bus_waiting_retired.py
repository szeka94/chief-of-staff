"""An unread owner delivery stops being owed after a pass or completion."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from bus import bookmarks
from bus.entries import DeliverySpec, ResolveSpec, make_delivery, make_resolve
from bus.log import Log
from bus.waiting import waiting


class RetiredDeliveryTest(unittest.TestCase):
    def test_passed_and_handled_are_not_pushed_on_return_but_fyi_and_delegated_are(self) -> None:
        with TemporaryDirectory() as temp:
            folder = Path(temp)
            log = Log(folder / "log", lambda: 1)
            marks = folder / "bookmarks"
            bookmarks.ensure(marks, "im.shop", 0)
            bookmarks.ensure(marks, "manager", 0)
            for outcome in ("passed", "handled", "delegated"):
                ident = f"orders:{outcome}"
                log.append(
                    make_delivery(DeliverySpec(ident, "im.shop", "owner", "urgent", 1, ("im.shop", "manager")), 1)
                )
                log.append(make_delivery(DeliverySpec(ident, "im.blog", "fyi", "urgent", 1), 1))
                next_owner = "manager" if outcome == "passed" else None
                log.append(make_resolve(ResolveSpec(ident, "im.shop", outcome, "Shop note", next_owner), 1))
            log.append(make_delivery(DeliverySpec("orders:passed", "manager", "owner", "urgent", 1, ("manager",)), 1))
            shop = waiting(log, marks, "im.shop", now=1)
            manager = waiting(log, marks, "manager", now=1)
            bookmarks.ensure(marks, "im.blog", 0)
            blog = waiting(log, marks, "im.blog", now=1)
            self.assertEqual([row["event_id"] for row in shop.pushable_signals], ["orders:delegated"])
            self.assertEqual([row["event_id"] for row in manager.pushable_signals], ["orders:passed"])
            self.assertEqual(len(blog.pushable_signals), 3)
