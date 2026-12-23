"""A Codex worker writes its reports without asking, and nothing git trusts."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import codex_access


class CodexAccess(unittest.TestCase):
    def test_only_the_reports_folder_is_opened(self):
        with tempfile.TemporaryDirectory() as tmp:
            notes = Path(tmp).resolve() / "notes"
            notes.mkdir()
            self.assertEqual(codex_access.folders(notes), [notes / "reports"])
            self.assertTrue((notes / "reports").is_dir())

    def test_answer_is_not_a_quiet_tool(self):
        self.assertNotIn("answer", codex_access.hub_tools())
        self.assertIn('"send"={approval_mode="approve"}', codex_access.hub_tools())


if __name__ == "__main__":
    unittest.main()
