"""An unknown key in initiative.toml: a slip, or one that only a newer release than this process knows."""

from __future__ import annotations

import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import initiative
import initiative_keys

GOOD = """folder = "{folder}"
{top}
[parts.web]
run = "true"
{part}
[board]
tools = ["mcp__plane__*"]
project = "p-shop"
{board}
"""


class SkippedTests(TestCase):
    def setUp(self) -> None:
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        (self.home / "initiatives" / "shop").mkdir(parents=True)

    def load(self, top: str = "", part: str = "", board: str = "") -> initiative.Initiative:
        text = GOOD.format(folder=self.home, top=top, part=part, board=board)
        (self.home / "initiatives" / "shop" / "initiative.toml").write_text(text)
        return initiative.load(self.home, "shop")

    def older(self, table: str, key: str) -> None:
        """This process doesn't know the key; the code on disk does."""
        less = tuple(name for name in initiative_keys.KEYS[table] if name != key)
        for change in (
            patch.dict(initiative_keys.KEYS, {table: less}),
            patch.object(initiative, "TOP_KEYS", initiative_keys.KEYS["top"] if table != "top" else less),
            patch.object(initiative, "COMMAND_KEYS", initiative_keys.KEYS["command"] if table != "command" else less),
        ):
            change.start()
            self.addCleanup(change.stop)

    def test_an_older_process_skips_what_the_newer_code_knows(self) -> None:
        self.older("board", "names")
        self.older("command", "health")
        ini = self.load(part='health = "true"', board='names = ["SHOP"]')
        self.assertEqual((ini.problems, ini.skipped), ([], ["parts.web.health", "board.names"]))
        self.assertIsNotNone(ini.board)

    def test_a_slip_is_refused_by_old_and_new_alike(self) -> None:
        for old in (False, True):
            if old:
                self.older("board", "names")
            for lines in ({"top": "worker_server = []"}, {"part": 'helth = "true"'}, {"board": 'name = "SHOP"'}):
                with self.subTest(lines, old=old):
                    ini = self.load(**lines)
                    self.assertIn("unknown key", "\n".join(ini.problems))
                    self.assertEqual(ini.skipped, [])

    def test_a_new_key_that_keeps_something_closed_is_not_skipped(self) -> None:
        self.older("top", "worker_servers")
        ini = self.load(top="worker_servers = []")
        self.assertIn("worker_servers: unknown key", "\n".join(ini.problems))

    def test_code_on_disk_that_cannot_be_read_skips_nothing(self) -> None:
        odd = self.home / "keys.py"
        for text in (
            None,
            "KEYS = {",
            "KEYS = {}",
            "KEYS = None\nPROTECTS = ()",
            'KEYS = {"board": ("team",)}\nPROTECTS = None',
            'KEYS = {"board": ("team",)}',
        ):
            with self.subTest(text):
                if text is not None:
                    odd.write_text(text)
                self.assertEqual(initiative_keys.skipped("board", ["team"], odd), [])
        odd.write_text('KEYS = {"board": ("team",)}\nPROTECTS = ()')
        self.assertEqual(initiative_keys.skipped("board", ["tools", "team", "x"], odd), ["team"])


if __name__ == "__main__":
    main()
