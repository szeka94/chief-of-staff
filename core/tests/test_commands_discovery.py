"""Extra commands register in folder order without a command list."""

from __future__ import annotations

import sys
import unittest
from argparse import ArgumentParser
from pathlib import Path
from tempfile import TemporaryDirectory
from types import ModuleType

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from commands import _discovery


class DiscoveryTests(unittest.TestCase):
    def test_registers_only_public_modules(self) -> None:
        ap = ArgumentParser()
        sub = ap.add_subparsers()
        loaded = []

        def load(name):
            loaded.append(name)
            module = ModuleType(name)
            module.NAME = name.rpartition(".")[2]
            module.HELP = "show the initiative"
            module.arguments = lambda parser: parser.add_argument("initiative")
            module.run = lambda args: f"{name}: {args.initiative}"
            return module

        with TemporaryDirectory() as folder:
            path = Path(folder)
            for name in ("shop.py", "blog.py", "_helper.py", "acme.txt"):
                (path / name).touch()
            (path / "other.py").mkdir()
            _discovery.register(path, load, sub.add_parser)

        self.assertEqual(loaded, ["commands.blog", "commands.shop"])
        self.assertIn("show the initiative", ap.format_help())
        args = ap.parse_args(["blog", "acme"])
        self.assertEqual(args.extra_command(args), "commands.blog: acme")
