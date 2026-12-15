"""Visibility is fixed by role, not by values in the profile."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from owner.model import ROLES, profile_fields, visible_fields


class ModelTests(unittest.TestCase):
    """Check both role partitions and input validation."""

    def test_slices(self) -> None:
        """Only the two manager roles see company and tools."""
        full = profile_fields(
            {"name": "Ann", "language": "English", "timezone": "UTC", "company": "Acme", "tools": ["mail"]}
        )
        common = {"name": "Ann", "language": "English", "timezone": "UTC"}
        for role in (*ROLES, "unknown", None):
            with self.subTest(role=role):
                expected = full if role in ("manager", "initiative-manager") else common
                self.assertEqual(visible_fields(full, role), expected)

    def test_fields(self) -> None:
        """Trim names, deduplicate tools and reject misplaced fields."""
        self.assertEqual(
            profile_fields({"tools": [" mail ", "mail", " "], "name": " Ann "}), {"tools": ["mail"], "name": "Ann"}
        )
        for data in ({"tools": "mail"}, {"language": 1}, {"company": "Acme\nAcme"}, {"role": "manager"}):
            with self.subTest(data=data), self.assertRaises((TypeError, ValueError)):
                profile_fields(data)
