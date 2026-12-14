"""Store and retrieve a closed agent's metadata in its manager home."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from agent_record import AgentRecord, load, save

SESSION = "12345678-1234-1234-1234-123456789abc"


class AgentRecordTests(unittest.TestCase):
    def test_close_record_round_trip_and_replacement(self):
        with TemporaryDirectory() as tmp:
            home = Path(tmp)
            record = AgentRecord(
                session=SESSION,
                harness="pi",
                initiative="shop",
                role="agent",
                tab="review",
                space="shop",
                folder=str(home / "shop"),
                opened_by="t2",
                tab_id="tab2",
                position=2,
                closed_at=100.0,
            )
            save(home, record)
            self.assertEqual(load(home, SESSION), record)
            record["position"] = 1
            save(home, record)
            self.assertEqual(load(home, SESSION), record)
            self.assertEqual([p.name for p in (home / ".signals" / "bus" / "agents").iterdir()], [f"{SESSION}.json"])

    def test_missing_invalid_and_mismatched_records_are_refused(self):
        with TemporaryDirectory() as tmp:
            home = Path(tmp)
            with self.assertRaisesRegex(ValueError, "UUID"):
                load(home, "../shop")
            with self.assertRaisesRegex(ValueError, "no closed agent record"):
                load(home, SESSION)
            folder = home / ".signals" / "bus" / "agents"
            folder.mkdir(parents=True)
            for text in ("{", "[]", '{"session": "another"}'):
                (folder / f"{SESSION}.json").write_text(text, encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "invalid closed agent record"):
                    load(home, SESSION)
