"""The machine boundary uses local dates and offsets."""

from __future__ import annotations

import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from owner import clock


class ClockTests(unittest.TestCase):
    """Stand in for the machine clock and local conversion."""

    def test_local_day_and_offset(self) -> None:
        """Use the local date and offset, not the UTC day."""
        offset = timedelta(hours=3)
        local = datetime(2030, 3, 10, 1, tzinfo=timezone(offset))
        with patch.object(clock, "datetime") as source:
            source.now.return_value.astimezone.return_value = local
            self.assertEqual(clock.local_day(), "2030-03-10")
            self.assertEqual(clock.local_offset(), offset)
