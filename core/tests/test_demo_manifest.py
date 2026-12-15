"""Exercise the ownership journal without touching anything outside a temp tree."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from demo.manifest import load_manifest, read_marker, record_made, remove_outside, reserve_outside, write_json
from demo.model import Manifest, Marker, derive_key


class ManifestTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.demo = Path(folder.name) / "shop"
        self.demo.mkdir()
        self.hub = self.demo.with_name("blog")
        self.marker = Marker(self.demo, derive_key(self.demo))
        self.journal = self.demo / "manifest.json"
        write_json(self.journal, Manifest(self.marker).data())

    def test_marker_is_local(self):
        marker = self.demo / ".cos-demo"
        self.assertIsNone(read_marker(self.demo))
        write_json(marker, self.marker.data())
        self.assertEqual(read_marker(self.demo), self.marker)
        marker.unlink()
        marker.symlink_to(self.journal)
        with self.assertRaisesRegex(ValueError, "regular file"):
            read_marker(self.demo)

    def test_reserve_make_and_remove(self):
        reserve_outside(self.demo, "hub", self.hub)
        allowed = {"hub": self.hub}
        self.assertEqual(remove_outside(load_manifest(self.demo), allowed), [])
        self.hub.mkdir()
        with self.assertRaisesRegex(ValueError, "ownership"):
            remove_outside(load_manifest(self.demo), allowed)
        record_made(self.demo, "hub", self.hub)
        self.assertEqual(load_manifest(self.demo).outside[0].ino, self.hub.stat().st_ino)
        self.assertEqual(remove_outside(load_manifest(self.demo), allowed), [self.hub])
        self.assertFalse(self.hub.exists())
        self.assertEqual(sorted(self.demo.iterdir()), [self.journal])

    def test_replaced_or_wrong_place(self):
        reserve_outside(self.demo, "hub", self.hub)
        self.hub.mkdir()
        record_made(self.demo, "hub", self.hub)
        manifest = load_manifest(self.demo)
        self.hub.rename(self.hub.with_name("acme"))
        self.hub.mkdir()
        for allowed in ({}, {"hub": self.hub}):
            with self.subTest(allowed=allowed), self.assertRaises(ValueError):
                remove_outside(manifest, allowed)
            self.assertTrue(self.hub.is_dir())

    def test_untrusted_records(self):
        with self.assertRaisesRegex(ValueError, "not reserved"):
            record_made(self.demo, "hub", self.hub)
        self.hub.mkdir()
        with self.assertRaisesRegex(ValueError, "already exists"):
            reserve_outside(self.demo, "hub", self.hub)
        with self.assertRaisesRegex(ValueError, "not an outside path"):
            reserve_outside(self.demo, "hub", self.demo / "blog")
        for records in (None, [1], [{"kind": "hub", "path": "blog"}], [{"kind": "hub", "path": str(self.hub)}]):
            with self.subTest(records=records), self.assertRaises((TypeError, ValueError)):
                write_json(self.journal, {**self.marker.data(), "outside": records})
                load_manifest(self.demo)
