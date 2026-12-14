"""Test machine destinations with no dependency on ambient settings."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from wiring.prefix import Prefix


class PrefixTests(unittest.TestCase):
    def test_real_linux_with_overrides(self):
        with TemporaryDirectory() as folder:
            user = Path(folder)
            config, herdr = user / "settings", user / "window"
            prefix = Prefix.real({"XDG_CONFIG_HOME": str(config), "HERDR_APP_HOME": str(herdr)}, user, "Linux")
            self.assertEqual(prefix.bin, user / ".local/bin")
            self.assertEqual(prefix.config, config / "chief-of-staff")
            self.assertEqual(prefix.herdr, herdr)
            self.assertEqual(prefix.units, config / "systemd/user")
            self.assertEqual(prefix.apps, user / ".local/share/applications")

    def test_under_on_both_platforms_does_not_create_anything(self):
        with TemporaryDirectory() as folder:
            user = Path(folder)
            for system, units, apps in (
                ("Linux", ".config/systemd/user", ".local/share/applications"),
                ("Darwin", "Library/LaunchAgents", "Applications"),
            ):
                prefix = Prefix.under(user, system)
                self.assertEqual(prefix.config, user / ".config/chief-of-staff")
                self.assertEqual(prefix.herdr, user / ".config/herdr-app")
                self.assertEqual((prefix.units, prefix.apps, prefix.system), (user / units, user / apps, system))
            with self.assertRaisesRegex(ValueError, "not available"):
                Prefix.under(user, "other")
            self.assertEqual(list(user.iterdir()), [])
