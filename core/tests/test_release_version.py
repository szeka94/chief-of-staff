"""The version file and stamp use the same stable version numbers."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from release import version


class VersionTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name) / "ann"
        self.stamp = version.Stamp("0.1.0", "", "2030-03-01", "2030-03-01", 2)

    def test_parse_orders_versions_numerically_and_refuses_non_stable_versions(self) -> None:
        self.assertEqual(version.parse("0.1.0"), (0, 1, 0))
        self.assertGreater(version.parse("1.10.0"), version.parse("1.9.9"))
        for bad in ("v1.2.3", "1.2", "01.2.3", "1.2.3-rc1", "1.2.3+acme", "-1.2.3", "\uff11.2.3", "1.2.3\n"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                version.parse(bad)

    def test_current_reads_only_the_given_root(self) -> None:
        path = self.home / "core" / "VERSION"
        path.parent.mkdir(parents=True)
        path.write_text("1.2.3\n", encoding="utf-8")
        self.assertEqual(version.current(self.home), "1.2.3")
        path.write_text("1.2\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "VERSION: expected a version"):
            version.current(self.home)

    def test_absent_stamp_leaves_home_untouched(self) -> None:
        self.assertIsNone(version.read_stamp(self.home))
        self.assertFalse(self.home.exists())

    def test_write_and_replace_flat_stamp(self) -> None:
        version.write_stamp(self.home, self.stamp)
        path = self.home / ".cos" / "version.toml"
        self.assertEqual(
            path.read_text(encoding="utf-8"),
            'version = "0.1.0"\nprevious = ""\ninstalled = "2030-03-01"\nupdated = "2030-03-01"\nlayout = 2\n',
        )
        self.assertEqual(version.read_stamp(self.home), self.stamp)
        updated = version.Stamp("0.2.0", "0.1.0", "2030-03-01", "2030-03-10", 2)
        version.write_stamp(self.home, updated)
        self.assertEqual(version.read_stamp(self.home), updated)
        self.assertEqual(list(path.parent.iterdir()), [path])

    def test_failed_publish_preserves_stamp_and_cleans_up(self) -> None:
        version.write_stamp(self.home, self.stamp)
        updated = version.Stamp("0.2.0", "0.1.0", "2030-03-01", "2030-03-10", 2)
        with patch.object(Path, "replace", side_effect=OSError("cannot replace")), self.assertRaises(OSError):
            version.write_stamp(self.home, updated)
        self.assertEqual(version.read_stamp(self.home), self.stamp)
        self.assertEqual([p.name for p in (self.home / ".cos").iterdir()], ["version.toml"])

    def test_invalid_stamp_is_not_treated_as_missing(self) -> None:
        version.write_stamp(self.home, self.stamp)
        path = self.home / ".cos" / "version.toml"
        text = path.read_text(encoding="utf-8")
        for original, bad in (
            ('previous = ""', ""),
            ('previous = ""', 'previous = "v0.1.0"'),
            ('installed = "2030-03-01"', 'installed = "20300301"'),
            ("layout = 2", 'layout = "2"'),
            ("layout = 2", "layout = true"),
            ("layout = 2", "layout = 3"),
        ):
            with self.subTest(bad=bad):
                path.write_text(text.replace(original, bad), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, r"version\.toml:"):
                    version.read_stamp(self.home)
