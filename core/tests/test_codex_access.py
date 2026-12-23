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
        env = {"SHOP_DIR": "/x"}
        machine = {"PATH": str(self.home / "tools/uv-1") + ":/usr/bin", "HOME": str(self.home)}
        return codex_access.settings(self.notes, self.folder, self.home, env, machine=machine, proxy=proxy)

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

    def test_it_writes_three_folders_and_reads_what_is_listed(self):
        (self.notes / "briefs").mkdir()
        (self.folder / ".git").mkdir()
        uv = self.home / "tools/uv-1/uv"
        uv.parent.mkdir(parents=True)
        uv.write_text("")
        uv.chmod(0o755)
        table = self.profile().split("filesystem={", 1)[1].split("}", 1)[0]
        rules = dict(e.replace('"', "").rsplit("=", 1) for e in table.split(","))
        self.assertNotIn("extends", self.profile())
        mine = {k.removeprefix(f"{self.home}/"): v for k, v in rules.items() if k.startswith(str(self.home))}
        cache = ".cache/cos/codex-worker/shop/tree"
        self.assertEqual(
            mine,
            {
                "tree": "write",
                "notes/shop/reports": "write",
                cache: "write",
                "notes/shop/briefs": "read",
                "tools/uv-1": "read",
                "tree/.git": "read",
            },
        )
        self.assertNotIn("/tmp", rules)
        self.assertNotIn(":root", rules)
        said = " ".join(self.settings())
        self.assertIn(f'"UV_CACHE_DIR"="{self.home}/{cache}/uv"', said)
        self.assertIn(f'"TMPDIR"="{self.home}/{cache}/tmp"', said)
        self.assertTrue((self.home / cache / "tmp").is_dir())

    def test_a_program_directly_in_the_home_folder_opens_nothing(self):
        for place in ("uv", "bin/uv"):
            path = self.home / place
            path.parent.mkdir(exist_ok=True)
            path.write_text("")
            path.chmod(0o755)
            with self.subTest(place):
                self.assertEqual(codex_access._programs(self.home, str(path.parent)), set())

    def test_it_only_downloads(self):
        self.assertIn('mode="limited"', self.profile())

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
        home = codex_home.prepare(self.home, "shop")
        self.assertEqual(sorted(p.name for p in home.iterdir()), ["auth.json", "auth.lock", "config.toml"])
        self.assertEqual((home / "auth.json").readlink(), own / "auth.json")
        said = [line for line in (home / "config.toml").read_text().splitlines() if not line.startswith("#")]
        self.assertEqual(said, ['model = "m-1"'])
        self.assertEqual(codex_home.prepare(self.home, "shop"), home)

    def test_rules_in_it_stop_the_start(self):
        home = codex_home.prepare(self.home, "shop")
        (home / "rules").mkdir()
        codex_home.prepare(self.home, "shop")
        (home / "rules/default.rules").write_text("")
        with self.assertRaisesRegex(ValueError, "must be empty"):
            codex_home.prepare(self.home, "shop")

    def test_the_owners_conversations_stay_out_of_it(self):
        home = codex_home.prepare(self.home, "shop")
        (self.home / ".codex/sessions").mkdir()
        (home / "sessions").symlink_to(self.home / ".codex/sessions")
        with self.assertRaisesRegex(ValueError, "is a link"):
            codex_home.prepare(self.home, "shop")

    def test_each_initiative_has_its_own(self):
        shop, blog = (codex_home.prepare(self.home, name) for name in ("shop", "blog"))
        for home in (shop, blog):
            (home / "sessions").mkdir()
        self.assertNotEqual(shop, blog)
        self.assertEqual(
            codex_home.stores(self.home),
            [blog / "sessions", shop / "sessions", shop.parent / "sessions", self.home / ".codex/sessions"],
        )

    def test_a_file_in_the_links_place_is_repaired_unless_it_is_newer(self):
        own = self.home / ".codex/auth.json"
        kept = codex_home.prepare(self.home, "shop") / "auth.json"
        kept.unlink()
        kept.write_text("newer")
        os.utime(own, (1, 1))
        with self.assertRaisesRegex(ValueError, "newer sign-in .* he runs `codex login` once"):
            codex_home.prepare(self.home, "shop")
        self.assertEqual((kept.read_text(), own.read_text()), ("newer", "{}"))
        os.utime(kept, (2, 2))
        os.utime(own, (3, 3))
        codex_home.prepare(self.home, "shop")
        self.assertEqual((kept.readlink(), own.read_text()), (own, "{}"))
        self.assertEqual(len(list(kept.parent.iterdir())), 3)

    def test_no_sign_in_stops_the_start(self):
        os.unlink(self.home / ".codex/auth.json")
        with self.assertRaisesRegex(ValueError, "codex login"):
            codex_home.prepare(self.home, "shop")


if __name__ == "__main__":
    unittest.main()
