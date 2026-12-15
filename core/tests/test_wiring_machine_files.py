"""Check both platform renders against the shipped templates."""

from __future__ import annotations

import plistlib
import sys
import unittest
from pathlib import Path
from shlex import quote
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core/lib"))

from wiring.machine_files import activation, archive_items, launcher_items
from wiring.prefix import Prefix


class MachineFileTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        self.home = self.base / "Ann & shop"
        self.python = self.base / "shop's python"

    def test_linux_units_and_launcher_use_shims(self):
        prefix = Prefix.under(self.base / "machine", "Linux")
        units = archive_items(ROOT, self.home, prefix, self.python)
        self.assertEqual([item.path.suffix for item in units], [".path", ".service", ".timer"])
        for item in [*units, *launcher_items(ROOT, self.home, prefix)]:
            item.apply()
            self.assertIsNone(item.check())
        job = (prefix.units / "chief-of-staff-archive.service").read_text(encoding="utf-8")
        self.assertIn(f'ExecStart="{self.python}" "{self.home}/core/bin/archive.py" --settle 2', job)
        self.assertIn(f"PathChanged={self.home}/TODO.md", units[0].text)
        entry = (prefix.apps / "chief-of-staff.desktop").read_text(encoding="utf-8")
        self.assertIn(f'Exec="{self.home}/bin/manager"', entry)
        self.assertFalse((prefix.apps / "chief-of-staff-demo.desktop").exists())
        self.assertIn("systemctl --user daemon-reload", activation(prefix))

    def test_macos_units_and_launcher_quote_paths_in_their_own_formats(self):
        prefix = Prefix.under(self.base / "machine", "Darwin")
        (archive,) = archive_items(ROOT, self.home, prefix, self.python)
        archive.apply()
        record = plistlib.loads(archive.path.read_bytes())
        self.assertEqual(
            record["ProgramArguments"], [str(self.python), f"{self.home}/core/bin/archive.py", "--settle", "2"]
        )
        self.assertEqual(record["WatchPaths"], [f"{self.home}/TODO.md"])
        self.assertEqual(record["StandardErrorPath"], f"{self.home}/.cos/chief-of-staff-archive.log")
        info, script = launcher_items(ROOT, self.home, prefix)
        self.assertEqual(plistlib.loads(info.text.encode())["CFBundleExecutable"], "manager")
        self.assertIn(f"exec {quote(str(self.home / 'bin/manager'))}", script.text)
        self.assertTrue(script.executable)
        self.assertEqual(activation(prefix), (f'launchctl bootstrap "gui/$(id -u)" {quote(str(archive.path))}',))
