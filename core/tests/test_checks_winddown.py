"""Check wind-down settings in an isolated home."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from checks import winddown
from test_cos import Base


class SettingsCheck(Base):
    def test_check(self):
        self.assertEqual(winddown.problems(self.home), [])
        path = self.home / "manager.toml"
        for text, wanted in [
            ('[cos]\nstop = "wind-down"\nstop_timeout = 3\n', ""),
            ('[cos]\nstop = "later"\n', "[cos] stop must be"),
            ("[cos]\nstop_timeout = false\n", "positive integer"),
            ('cos = "now"\n', "must be a section"),
        ]:
            with self.subTest(text=text):
                path.write_text(text, encoding="utf-8")
                problems = winddown.problems(self.home)
                if wanted:
                    self.assertEqual(len(problems), 1)
                    self.assertIn(wanted, problems[0])
                else:
                    self.assertEqual(problems, [])
