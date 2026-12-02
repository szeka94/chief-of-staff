"""The mailbox sources know every message kind their box takes. A kind added to
instance.ENTRY_KINDS without an ACTIONS entry would crash the source on the first such message
(docs/GUIDE.md section 14, "Adding a message kind"). Run: python3 -m unittest discover -s core/tests"""

from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core" / "lib"))

import instance  # noqa: E402

# each mailbox source, and the box whose entries it turns into lines
SOURCES = {"initiative_reports": "outbox", "initiative_inbox": "inbox"}


def load(name: str):
    spec = importlib.util.spec_from_file_location(f"kinds_{name}", ROOT / "core" / "sources" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class MessageKindsTest(unittest.TestCase):
    def test_every_kind_of_a_box_has_an_action_in_its_source(self) -> None:
        for name, box in SOURCES.items():
            with self.subTest(source=name):
                self.assertEqual(set(load(name).ACTIONS), set(instance.ENTRY_KINDS[box]))

    def test_every_box_has_a_source(self) -> None:
        self.assertEqual(set(SOURCES.values()), set(instance.ENTRY_KINDS))


if __name__ == "__main__":
    unittest.main()
