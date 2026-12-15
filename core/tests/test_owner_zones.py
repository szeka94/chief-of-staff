"""Time zone inference takes its files, environment and offset from its caller."""

from __future__ import annotations

import struct
import sys
import unittest
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from owner.zones import infer_timezone, known_zone, timezone


class ZoneTests(unittest.TestCase):
    """Check inference on a fake machine tree."""

    def test_precedence_and_fallback(self) -> None:
        """Skip bad names, prefer environment to files, and use a signed offset last."""
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "etc").mkdir()
            tzif = struct.pack(">4sc15x6IiBB", b"TZif", b"\0", 0, 0, 0, 0, 1, 4, 0, 0, 0) + b"UTC\0"
            for zone in ("Etc/UTC", "Etc/GMT", "UTC"):
                file = root / "usr/share/zoneinfo" / zone
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_bytes(tzif)
            clock = Mock(return_value=timedelta(hours=-3, minutes=-30))
            config, link = root / "etc/timezone", root / "etc/localtime"
            config.write_text("Etc/GMT\n", encoding="utf-8")
            link.symlink_to("../usr/share/zoneinfo/UTC")
            self.assertTrue(known_zone("UTC", root))
            self.assertFalse(known_zone("../UTC", root))
            self.assertEqual(infer_timezone({"TZ": ":Etc/UTC"}, root, clock), ("Etc/UTC", "TZ"))
            self.assertEqual(infer_timezone({"TZ": "Not/AZone"}, root, clock), ("Etc/GMT", "/etc/timezone"))
            config.write_bytes(b"\xff")
            self.assertEqual(infer_timezone({}, root, clock), ("UTC", "/etc/localtime"))
            clock.assert_not_called()
            link.unlink()
            self.assertEqual(infer_timezone({}, root, clock), ("UTC-03:30", "clock offset"))
            self.assertEqual(timezone("Etc/UTC", {}, root, clock), ("Etc/UTC", "owner correction"))
            clock.assert_called_once_with()
