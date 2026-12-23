"""What an unattended Codex worker is started with: closed by default, and nothing from the owner's Codex."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import codex_access
import codex_cli
import codex_home


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.notes, self.folder = self.home / "notes/shop", self.home / "tree"
        for path in (self.notes, self.folder, self.home / ".codex", self.home / ".ssh"):
            path.mkdir(parents=True)
        (self.home / ".codex/auth.json").write_text("{}")


class Access(Base):
    def settings(self, *, proxy: bool = True) -> list[str]:
        return codex_access.settings(self.notes, self.folder, self.home, {"SHOP_DIR": "/x"}, proxy=proxy)

    def profile(self, **kw) -> str:
        return next(a for a in self.settings(**kw) if a.startswith("permissions."))

    def test_nothing_asks(self):
        self.assertIn('approval_policy="never"', self.settings())
        self.assertNotIn("answer", codex_access.hub_tools())

    def test_without_the_proxy_there_is_no_network(self):
        self.assertIn("network={enabled=false}", self.profile(proxy=False))
        self.assertNotIn("--enable", self.settings(proxy=False))
        self.assertNotIn("pypi.org", " ".join(self.settings(proxy=False)))
        self.assertEqual(self.settings()[:2], ["--enable", "network_proxy"])
        self.assertIn('"pypi.org"="allow"', self.profile())
        self.assertNotIn("github", self.profile())

    def test_it_writes_its_reports_and_its_own_cache_and_reads_no_sign_in(self):
        written = [e for e in self.profile().split(",") if e.endswith('="write"')]
        self.assertEqual(len(written), 2, written)
        self.assertIn(f'"{self.home}/.ssh"="deny"', self.profile())
        self.assertIn(f'"{self.home}/.codex/auth.json"="deny"', self.profile())
        self.assertTrue((self.notes / "reports").is_dir())
        self.assertIn(f'"UV_CACHE_DIR"="{self.home}/.cache/cos/codex-worker/shop/tree/uv"', " ".join(self.settings()))

    def test_the_projects_own_codex_settings_are_not_trusted(self):
        self.assertIn(f'projects={{"{self.folder}"={{trust_level="untrusted"}}}}', self.settings())

    def test_account_apps_and_plugins_are_off(self):
        said = self.settings()
        off = {said[i + 1] for i, a in enumerate(said) if a == "--disable"}
        self.assertLessEqual({"apps", "plugins", "browser_use", "computer_use"}, off)


class ProxyFeature(unittest.TestCase):
    def test_only_a_feature_the_cli_still_has(self):
        for rows, has in (
            ("network_proxy  experimental  false\n", True),
            ("network_proxy  removed  false\n", False),
            ("network_proxy_v2  stable  true\n", False),
            ("", False),
        ):
            with self.subTest(rows), patch.object(codex_cli, "_ask", return_value=rows):
                self.assertEqual(codex_cli.has_feature("codex", "network_proxy"), has)


class WorkersHome(Base):
    def test_it_shares_the_sign_in_only(self):
        own = self.home / ".codex"
        (own / "rules").mkdir()
        (own / "rules/default.rules").write_text('prefix_rule(pattern=["./run"], decision="allow")')
        (own / "config.toml").write_text(
            'model = "m-1"\nsandbox_mode = "danger-full-access"\n[mcp_servers.x]\nmodel = "no"\n'
        )
        home = codex_home.prepare(self.home)
        self.assertEqual(sorted(p.name for p in home.iterdir()), ["auth.json", "auth.lock", "config.toml"])
        self.assertEqual((home / "auth.json").readlink(), own / "auth.json")
        said = [line for line in (home / "config.toml").read_text().splitlines() if not line.startswith("#")]
        self.assertEqual(said, ['model = "m-1"'])
        self.assertEqual(codex_home.prepare(self.home), home)

    def test_rules_in_it_stop_the_start(self):
        home = codex_home.prepare(self.home)
        (home / "rules").mkdir()
        codex_home.prepare(self.home)
        (home / "rules/default.rules").write_text("")
        with self.assertRaisesRegex(ValueError, "must be empty"):
            codex_home.prepare(self.home)

    def test_the_owners_conversations_stay_out_of_it(self):
        home = codex_home.prepare(self.home)
        (self.home / ".codex/sessions").mkdir()
        (home / "sessions").symlink_to(self.home / ".codex/sessions")
        with self.assertRaisesRegex(ValueError, "is a link"):
            codex_home.prepare(self.home)

    def test_a_copied_sign_in_or_none_stops_the_start(self):
        home = codex_home.prepare(self.home)
        (home / "auth.json").unlink()
        (home / "auth.json").write_text("{}")
        with self.assertRaisesRegex(ValueError, "should be a link"):
            codex_home.prepare(self.home)
        os.unlink(self.home / ".codex/auth.json")
        with self.assertRaisesRegex(ValueError, "codex login"):
            codex_home.prepare(self.home)


if __name__ == "__main__":
    unittest.main()
