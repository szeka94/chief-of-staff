"""The machine check diagnoses invalid settings before anything starts."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from checks.machine import problems


class Machine(unittest.TestCase):
    def test_valid_and_invalid_machine(self):
        with TemporaryDirectory() as folder, patch.dict("os.environ", {"HOME": folder}, clear=True):
            home = Path(folder)
            path = home / "manager.toml"
            self.assertEqual(problems(home), [])
            path.write_text('[machine]\nkey = "shop"\n', encoding="utf-8")
            self.assertEqual(problems(home), [])
            for text, why in (
                ('machine = "shop"', "must be a section"),
                ("[machine]", "key needs"),
                ('[machine]\nkey = "shop/blog"', "key needs"),
                ('[machine]\nkey = "shop"\nherdr_home = true', "nonempty path"),
                ('[machine]\nkey = "shop"\nherdr_home = ".config/herdr-app"', "primary Herdr home"),
                ('[machine]\nkey = "shop"\nfolder = ".herdr"', "unknown setting"),
            ):
                with self.subTest(text=text):
                    path.write_text(text, encoding="utf-8")
                    [problem] = problems(home)
                    self.assertIn(why, problem)
