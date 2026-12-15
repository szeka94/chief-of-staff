"""Place values are per install, while a fork keeps the old defaults."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import place


class Places(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.user = self.root / "ann"
        self.shop = self.root / "shop"
        self.blog = self.root / "blog"
        self.run_dir = self.root / "run"
        self.shop.mkdir()
        self.blog.mkdir()
        core = self.root / "core"
        core.mkdir()
        for home in (self.shop, self.blog):
            (home / "core").symlink_to(core, target_is_directory=True)

    def test_primary_keeps_defaults_and_overrides(self):
        local = place.load(self.shop, env={}, user_home=self.user)
        self.assertTrue(local.primary)
        self.assertEqual((local.key, local.unit_suffix, local.hc_session), ("", "", "default"))
        self.assertEqual(local.herdr_home, self.user / ".config/herdr-app")
        self.assertEqual(local.hub_dir, self.user / ".local/state/cos-hub")
        self.assertEqual(local.env(), {})
        local = place.load(
            self.shop,
            env={
                "HC_SESSION": "acme",
                "HERDR_APP_HOME": str(self.root / "window"),
                "XDG_RUNTIME_DIR": str(self.run_dir),
            },
            user_home=self.user,
        )
        self.assertEqual(local.hc_session, "acme")
        self.assertEqual(local.herdr_home, self.root / "window")
        self.assertEqual(local.hub_dir, self.run_dir / "cos-hub")
        argv = ["env", "WORD=shop", "claude", "--resume=shop"]
        self.assertIs(local.argv(argv, self.shop), argv)

    def test_keyed_homes_share_only_code(self):
        (self.shop / "manager.toml").write_text('[machine]\nkey = "shop"\nherdr_home = ".herdr"\n', encoding="utf-8")
        (self.blog / "manager.toml").write_text('[machine]\nkey = "blog"\n', encoding="utf-8")
        env = {
            "HC_SESSION": "acme",
            "HERDR_APP_HOME": str(self.root / "window"),
            "COS_HUB_DIR": str(self.root / "hub"),
            "XDG_RUNTIME_DIR": str(self.run_dir),
            "XDG_STATE_HOME": str(self.root / "state"),
        }
        shop = place.load(self.shop, env=env, user_home=self.user)
        blog = place.load(self.blog, env=env, user_home=self.user)
        self.assertFalse(shop.primary)
        self.assertFalse(blog.primary)
        self.assertEqual(
            shop.env(),
            {
                "HC_SESSION": "cos-shop",
                "HERDR_APP_HOME": str(self.shop / ".herdr"),
                "COS_HUB_DIR": str(self.run_dir / "cos-hub-shop"),
            },
        )
        self.assertEqual(blog.herdr_home, self.root / "state/cos/blog/herdr-app")
        self.assertEqual(blog.unit_suffix, "@blog")
        self.assertEqual((shop.home / "core").resolve(), (blog.home / "core").resolve())
        self.assertTrue(set(shop[:-1]).isdisjoint(blog[:-1]))
        self.assertEqual(shop.terminal("t1", blog.env()), "")
        self.assertEqual(shop.terminal("t1", shop.env()), "t1")

    def test_primary_does_not_target_a_keyed_callers_resources(self):
        (self.blog / "manager.toml").write_text('[machine]\nkey = "blog"\n', encoding="utf-8")
        blog = place.load(self.blog, env={}, user_home=self.user)
        shop = place.load(self.shop, env=blog.env(), user_home=self.user)
        self.assertEqual(shop, place.load(self.shop, env={}, user_home=self.user))

    def test_process_lookup_requires_both_place_and_session_home(self):
        (self.shop / "manager.toml").write_text('[machine]\nkey = "shop"\n', encoding="utf-8")
        shop = place.load(self.shop, env={}, user_home=self.user)
        proc = self.root / "proc"
        for pid, core, args in (
            (1, "cos-blog", ["--home", str(self.shop)]),
            (2, "cos-shop", ["--home", str(self.blog)]),
            (3, "cos-shop", []),
            (4, "cos-shop", ["--home", "shop"]),
            (5, "cos-shop", ["--home", str(self.shop), f"--home={self.blog}"]),
            (6, "cos-shop", [f"--home={self.shop}"]),
        ):
            self.process(proc, pid, args, f"HC_SESSION={core}\0")
        self.assertEqual(place.session_from_proc("t1", proc, self.shop, shop), ("s-6", ""))

    def test_primary_process_lookup_keeps_the_legacy_fallback(self):
        primary = place.load(self.shop, env={"HC_SESSION": "acme"}, user_home=self.user)
        proc = self.root / "proc"
        self.process(proc, 1, ["--home", str(self.blog)], "HC_SESSION=cos-blog\0")
        self.process(proc, 2, [], "")
        self.assertEqual(place.session_from_proc("t1", proc, self.shop, primary), ("s-2", ""))

    def process(self, proc: Path, pid: int, args: list[str], core: str) -> None:
        """Write an older hub's process arguments and environment into the fake proc tree."""
        process = proc / str(pid)
        process.mkdir(parents=True)
        (process / "cmdline").write_bytes("\0".join(["python3", "cos-mcp.py", *args, ""]).encode())
        (process / "environ").write_bytes(f"{core}HC_TERMINAL_ID=t1\0CLAUDE_CODE_SESSION_ID=s-{pid}\0".encode())

    def test_exports_win_over_part_environment(self):
        (self.shop / "manager.toml").write_text('[machine]\nkey = "shop"\n', encoding="utf-8")
        shop = place.load(self.shop, env={}, user_home=self.user)
        self.assertEqual(
            shop.argv(["env", "HC_SESSION=cos-blog", "claude"], self.shop),
            [
                "env",
                "HC_SESSION=cos-blog",
                *(f"{k}={v}" for k, v in shop.env().items()),
                f"MANAGER_HOME={self.shop}",
                "claude",
            ],
        )
