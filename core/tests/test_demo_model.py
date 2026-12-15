"""Exercise demo identities and serialized records."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from demo.model import Manifest, Marker, OutsideEntry, derive_key, parse_marker


class ModelTests(unittest.TestCase):
    def test_identity(self):
        path = Path("/tmp/shop")
        key = derive_key(path)
        self.assertRegex(key, r"^demo-[0-9a-f]{6}$")
        self.assertNotEqual(key, derive_key(path.with_name("blog")))
        marker = Marker(path, key)
        self.assertEqual(parse_marker(marker.data()), marker)
        for invalid in ({"version": True}, {"dir": "shop"}, {"key": "shop"}, {"version": 2}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                parse_marker({**marker.data(), **invalid})

    def test_journal_states(self):
        path = Path("/tmp/shop")
        marker = Marker(path, derive_key(path))
        reserved = OutsideEntry("hub", path.with_name("blog"))
        made = reserved._replace(dev=42, ino=9182)
        records = Manifest(marker, (reserved, made)).data()["outside"]
        self.assertEqual(records[0], {"kind": "hub", "path": "/tmp/blog", "state": "reserved"})
        self.assertEqual(records[1], {**records[0], "state": "made", "dev": 42, "ino": 9182})
