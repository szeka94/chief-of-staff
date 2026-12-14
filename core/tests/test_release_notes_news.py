"""News uses the stamped install date only without Git history in the home."""

from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

CORE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CORE / "lib"))

from asks import today
from release.version import Stamp, write_stamp
from watch import load_sources


class NewsStampTests(unittest.TestCase):
    def setUp(self) -> None:
        source = next(source for source in load_sources(CORE / "sources") if source.name == "news")
        self.module = type(source).poll.__globals__
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name)
        source.home = self.home
        source.folder = self.home / "news"
        source.folder.mkdir()
        self.source = source
        write_stamp(self.home, Stamp("1.1.0", "1.0.0", "2030-03-01", "2030-03-10", 2))

    def test_non_git_home_filters_notes_by_install_date_not_update_date(self) -> None:
        for day, ident in (("2030-03-01", "shop"), ("2030-03-05", "blog")):
            (self.source.folder / f"{day}-{ident}.md").write_text(
                f"---\nid: {ident}\nfor: both\ntitle: {ident} is ready\n---\nChanges.\n",
                encoding="utf-8",
            )
        memory = {}
        signals = self.source.poll(memory)
        self.assertEqual([signal.text for signal in signals], ["blog is ready"])
        self.assertEqual(memory["had"], ["blog", "shop"])
        self.assertEqual(self.source.poll(memory), [])

    def test_mission_history_takes_precedence(self) -> None:
        result = subprocess.CompletedProcess([], 0, "2030-03-09\n2030-03-02\n")
        with patch.dict(self.module, {"_git": lambda *args: result}):
            self.assertEqual(self.module["made_on"](self.home), "2030-03-02")

    def test_empty_git_repository_keeps_today_as_its_baseline(self) -> None:
        subprocess.run(["git", "-C", str(self.home), "init", "-q"], check=True)
        (self.home / ".cos" / "version.toml").write_text("invalid stamp\n", encoding="utf-8")
        self.assertEqual(self.module["made_on"](self.home), today())

    def test_stamp_still_works_when_git_is_unavailable(self) -> None:
        with patch.object(subprocess, "run", side_effect=FileNotFoundError):
            self.assertEqual(self.module["made_on"](self.home), "2030-03-01")
