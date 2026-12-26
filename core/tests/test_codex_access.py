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
import codex_proxy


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
        self.place = codex_access.Place(self.notes, self.folder, self.home, self.home / "codex")
        machine = {"PATH": str(self.home / "tools/uv-1") + ":/usr/bin", "HOME": str(self.home)}
        return codex_access.settings(self.place, env, machine=machine, proxy=proxy)

    def profile(self, **kw) -> str:
        return next(a for a in self.settings(**kw) if a.startswith("permissions."))

    def test_nothing_asks(self):
        self.assertIn('approval_policy="never"', self.settings())
        self.assertNotIn("answer", codex_access.hub_tools())

    def test_a_report_goes_to_the_manager_who_shows_it(self):
        self.assertNotIn("show", codex_access.HUB_TOOLS)
        self.assertIn("send your initiative manager its path", codex_access.BRIEF)

    def test_without_the_proxy_there_is_no_network(self):
        self.assertIn("network={enabled=false}", self.profile(proxy=False))
        self.assertNotIn("--enable", self.settings(proxy=False))
        self.assertNotIn("pypi.org", " ".join(self.settings(proxy=False)))
        self.assertEqual(self.settings()[:2], ["--enable", "network_proxy"])
        self.assertIn('"pypi.org"="allow"', self.profile())
        self.assertNotIn("github", self.profile())

    def test_it_writes_three_folders_and_reads_what_is_listed(self):
        (self.notes / "briefs").mkdir()
        (self.home / "codex/skills").mkdir(parents=True)
        for name, text in (("pm", "x"), ("cut", "---\ndisable-model-invocation: true\n---\n")):
            (self.home / "dotfiles" / name).mkdir(parents=True)
            (self.home / "dotfiles" / name / "SKILL.md").write_text(text)
        (self.home / ".claude").mkdir()
        (self.home / ".claude/skills").symlink_to(self.home / "dotfiles")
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
                "notes/shop/reports": "read",
                "notes/shop/reports/codex-tree": "write",
                cache: "write",
                "notes/shop/briefs": "read",
                "codex/skills": "read",
                "dotfiles/pm": "read",
                "tools/uv-1": "read",
                "tree/.git": "read",
            },
        )
        self.assertNotIn("/tmp", rules)
        self.assertNotIn(":root", rules)
        said = " ".join(self.settings())
        self.assertIn(f'"UV_CACHE_DIR"="{self.home}/{cache}/uv"', said)
        self.assertIn(f'"TMPDIR"="{self.home}/{cache}/tmp"', said)
        self.assertIn(f'"TMPPREFIX"="{self.home}/{cache}/tmp/zsh"', said)
        self.assertTrue((self.home / cache / "tmp").is_dir())

    def test_a_link_in_reports_opens_nothing(self):
        (self.notes / "reports").mkdir()
        (self.notes / "reports/codex-tree").symlink_to(self.home / ".ssh")
        with self.assertRaisesRegex(ValueError, "is a link"):
            self.settings()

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
    def prepared(self) -> Path:
        home = self.home / codex_home.HOME / "shop/one"
        codex_home.prepare(self.home, home)
        return home

    def test_it_shares_the_sign_in_only(self):
        own = self.home / ".codex"
        (own / "rules").mkdir()
        (own / "rules/default.rules").write_text('prefix_rule(pattern=["./run"], decision="allow")')
        (own / "config.toml").write_text(
            'model = "m-1"\nsandbox_mode = "danger-full-access"\n[mcp_servers.x]\nmodel = "no"\n'
        )
        home = self.prepared()
        self.assertEqual({p.name for p in home.iterdir()}, {"auth.json", "auth.lock", "config.toml", "servers.json"})
        self.assertEqual((home / "auth.json").readlink(), own / "auth.json")
        said = [line for line in (home / "config.toml").read_text().splitlines() if not line.startswith("#")]
        self.assertEqual(said, ['model = "m-1"'])
        self.assertEqual((home / "config.toml").stat().st_mode & 0o777, 0o600)
        codex_home.prepare(self.home, home, {"db": codex_proxy.Server({"command": "x"}, ["read"], [], "/")})
        self.assertIn("mcp_servers", (home / "config.toml").read_text())

    def test_rules_in_it_stop_the_start(self):
        home = self.prepared()
        (home / "rules").mkdir()
        self.prepared()
        (home / "rules/default.rules").write_text("")
        with self.assertRaisesRegex(ValueError, "must be empty"):
            self.prepared()

    def test_the_owners_conversations_stay_out_of_it(self):
        home = self.prepared()
        (self.home / ".codex/sessions").mkdir()
        (home / "sessions").symlink_to(self.home / ".codex/sessions")
        with self.assertRaisesRegex(ValueError, "is a link"):
            self.prepared()

    def test_each_worker_has_its_own(self):
        workers = self.home / codex_home.HOME
        one, two = codex_home.new(self.home, "shop"), codex_home.new(self.home, "shop")
        self.assertNotEqual(one, two)
        old = workers / "shop"  # what an initiative's workers shared at first
        for home in (one, two, old):
            (home / "sessions/2030/01/01").mkdir(parents=True)
            record = home / "sessions/2030/01/01/rollout-x.jsonl"
            self.assertEqual(codex_home.of_record(self.home, "shop", record), home)
            self.assertIsNone(codex_home.of_record(self.home, "blog", record))
        for elsewhere in (workers / "sessions/2030/01/01/x", self.home / ".codex/sessions/2030/01/01/x"):
            self.assertIsNone(codex_home.of_record(self.home, "shop", elsewhere))
        stores = codex_home.stores(self.home)
        self.assertEqual(set(stores[:3]), {home / "sessions" for home in (one, two, old)})
        self.assertEqual(stores[3:], [workers / "sessions", self.home / ".codex/sessions"])

    def test_a_home_long_unused_keeps_only_its_conversations(self):
        home = self.prepared()
        for name in ("skills/project", "sessions"):
            (home / name).mkdir(parents=True)
        other = home.with_name("two")
        codex_home.prepare(self.home, other)
        self.assertTrue((home / "config.toml").is_file())
        os.utime(home / "config.toml", (1, 1))
        codex_home.prepare(self.home, other)
        self.assertEqual(sorted(p.name for p in home.iterdir()), ["auth.json", "auth.lock", "sessions"])

    def test_a_file_in_the_links_place_is_repaired_unless_it_is_newer(self):
        own = self.home / ".codex/auth.json"
        kept = self.prepared() / "auth.json"
        kept.unlink()
        kept.write_text("newer")
        os.utime(own, (1, 1))
        with self.assertRaisesRegex(ValueError, "newer sign-in .* he runs `codex login` once"):
            self.prepared()
        self.assertEqual((kept.read_text(), own.read_text()), ("newer", "{}"))
        os.utime(kept, (2, 2))
        os.utime(own, (3, 3))
        self.prepared()
        self.assertEqual((kept.readlink(), own.read_text()), (own, "{}"))
        self.assertEqual(len(list(kept.parent.iterdir())), 4)

    def test_no_sign_in_stops_the_start(self):
        os.unlink(self.home / ".codex/auth.json")
        with self.assertRaisesRegex(ValueError, "codex login"):
            self.prepared()


if __name__ == "__main__":
    unittest.main()
