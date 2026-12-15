"""Only the role's profile slice is rendered."""

from __future__ import annotations

import sys
import unittest
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from owner.prompt import instructions
from owner.store import write


class PromptTests(unittest.TestCase):
    """Check opt-in, visibility and a fresh zone without a real machine."""

    def test_prompt(self) -> None:
        """A missing or malformed profile does not alter instructions."""
        with TemporaryDirectory() as tmp:
            home = Path(tmp)
            clock = Mock(side_effect=[timedelta(hours=1), timedelta(hours=3)])
            self.assertEqual(instructions(home, "manager", {}, root=home, offset=clock), "")
            path = home / "owner.toml"
            path.write_text("[owner]\nname = 2\n", encoding="utf-8")
            self.assertEqual(instructions(home, "manager", {}, root=home, offset=clock), "")
            clock.assert_not_called()
            write(path, {"name": "Ann", "language": "English", "company": "Acme", "tools": ["mail"]})
            manager = instructions(home, "manager", {}, root=home, offset=clock)
            worker = instructions(home, "agent", {}, root=home, offset=clock)
            self.assertIn("Acme", manager)
            self.assertIn("mail", manager)
            self.assertIn("UTC+01:00", manager)
            self.assertIn("UTC+03:00", worker)
            self.assertIn("The owner is Ann. Answer in English.", worker)
            self.assertNotIn("Acme", worker)
            self.assertNotIn("mail", worker)
