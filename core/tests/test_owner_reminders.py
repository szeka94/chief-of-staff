"""Connect asks go through the same open and closed queue as other install asks."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import asks
from owner.reminders import connect_asks


class ReminderTests(unittest.TestCase):
    """Keep existing answers and reminder metadata on repeated profile edits."""

    def test_seed_into_the_existing_ask_queue(self) -> None:
        """Each tool gets a stable ask and a closed ask stays closed."""
        with TemporaryDirectory() as tmp:
            home = Path(tmp)
            tools = ["Mail", "chat", "shop & blog", "shop-blog"]
            connect_asks(home, tools, "2030-03-10")
            self.assertEqual(len(asks.open_asks(home)), len(tools))
            mail = asks.find(home, "connect-mail")
            self.assertEqual(mail["question"], "Connect Mail?")
            self.assertEqual(mail["origin"], "install")
            self.assertEqual(mail["done_when"], "")
            asks.close(home, mail, "done", on="2030-03-11")
            connect_asks(home, list(reversed(tools)), "2030-03-12")
            self.assertEqual(len(asks.open_asks(home)), 3)
            self.assertEqual({ask["created"] for ask in asks.open_asks(home)}, {"2030-03-10"})
            self.assertEqual(asks.closed_asks(home)[0]["id"], "connect-mail")
