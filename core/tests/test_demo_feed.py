"""Release only selected scripted feed entries and keep writes in the demo."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from demo.manifest import read_record, write_json
from demo.play import FeedCue


class FeedTest(unittest.TestCase):
    def test_release_and_health(self) -> None:
        with TemporaryDirectory() as temp:
            directory = Path(temp).resolve()
            feed = directory / "feed"
            feed.mkdir()
            cursor = feed / "cursor.json"
            write_json(cursor, {"released": []})
            (feed / "events.jsonl").write_text('{"key":"one"}\n{"key":"two"}\n{"key":"one"}\n')
            player = FeedCue(directory)
            player.apply({"op": "release_feed", "keys": ["two"]})
            self.assertEqual(read_record(cursor), {"released": [1]})
            player.apply({"op": "release_feed", "count": 1})
            player.apply({"op": "release_feed", "keys": ["one"]})
            self.assertEqual(read_record(cursor), {"released": [0, 1, 2]})
            with self.assertRaisesRegex(ValueError, "already released"):
                player.apply({"op": "release_feed", "keys": ["one"]})
            with self.assertRaisesRegex(ValueError, "not enough"):
                player.apply({"op": "release_feed", "count": 1})
            health = {"op": "set_json", "path": "feed/health.json", "data": {"fail": True}}
            player.apply(health)
            self.assertEqual(read_record(feed / "health.json"), {"fail": True})
            (feed / "outside.json").symlink_to(directory / "outside.json")
            with self.assertRaisesRegex(ValueError, "stay in feed/"):
                player.apply({**health, "path": "feed/outside.json"})
            self.assertFalse((directory / "outside.json").exists())
