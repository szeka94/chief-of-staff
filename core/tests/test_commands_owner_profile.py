"""The discovered profile command joins the template, store and ask queue."""

from __future__ import annotations

import json
import os
import sys
import unittest
from argparse import ArgumentParser
from importlib import import_module
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

CORE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CORE / "lib"))

import asks
from commands import _discovery
from release import migrations, version


class ProfileCommandTests(unittest.TestCase):
    """Run the CLI registrations in-process on a temporary home."""

    def setUp(self) -> None:
        """Make a fresh home and load the normal command registry."""
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.path = self.home / "owner.toml"
        self.parser = ArgumentParser()
        _discovery.register(CORE / "lib/commands", import_module, self.parser.add_subparsers().add_parser)

    def invoke(self, *args: str, ok: bool = True) -> str:
        """Call through the registered parser, reporting failures with their stderr."""
        opts = self.parser.parse_args(["profile", "--home", str(self.home), *args])
        out, err = StringIO(), StringIO()
        status = opts.extra_command(opts, CORE.parent, opts.home, out, err=err)
        self.assertEqual(status, 0 if ok else 1, err.getvalue())
        return out.getvalue() if ok else err.getvalue()

    def test_init_set_show_and_slice(self) -> None:
        """Save preferences, create asks and keep private fields out of worker slices."""
        with patch("commands.owner_profile.zones.infer_timezone", return_value=("UTC+03:00", "clock offset")):
            self.assertEqual(json.loads(self.invoke("show"))["timezone"], "UTC+03:00")
        self.assertFalse(self.path.exists())
        self.invoke("init")
        for field, value in (
            ("name", "Ann"),
            ("language", "English"),
            ("company", "Acme"),
            ("tools", '["mail", "chat"]'),
        ):
            self.invoke("set", field, value)
        with patch("commands.owner_profile.zones.known_zone", return_value=True):
            self.invoke("set", "timezone", "Etc/UTC")
        show = json.loads(self.invoke("show"))
        self.assertEqual(show["tools"], ["mail", "chat"])
        self.assertEqual(show["timezone_source"], "owner correction")
        self.assertEqual(
            json.loads(self.invoke("slice", "--role", "agent")),
            {
                "name": "Ann",
                "language": "English",
                "timezone": "Etc/UTC",
            },
        )
        self.assertEqual(asks.find(self.home, "connect-mail")["origin"], "install")
        self.assertEqual({ask["id"] for ask in asks.open_asks(self.home)}, {"connect-mail", "connect-chat"})
        self.invoke("set", "timezone", "")
        self.assertIn('timezone = ""', self.path.read_text(encoding="utf-8"))
        self.assertIn("cos profile:", self.invoke("set", "tools", '"mail"', ok=False))

    def test_shipped_migration_initializes_a_split_home(self) -> None:
        """Apply the real release step twice using the home's linked entry point."""
        (self.home / "core").symlink_to(CORE, target_is_directory=True)
        (self.home / "mission.md").write_text("---\ndescription: Ann's manager\n---\n", encoding="utf-8")
        steps = [step for step in migrations.load(CORE.parent) if step.id == "owner-profile"]
        current = version.current(CORE.parent)
        self.assertEqual(len(steps), 1)
        env = {"PATH": os.environ["PATH"], "HOME": str(self.home), "MANAGER_HOME": str(self.home / "wrong")}
        self.assertEqual(migrations.run(self.home, current, steps=steps, env=env).applied, ("owner-profile",))
        self.assertIn('name = "Ann"', self.path.read_text(encoding="utf-8"))
        self.assertEqual(migrations.run(self.home, current, steps=steps, env=env).applied, ())
