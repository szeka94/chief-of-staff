"""Refuse unproved targets before any writes and separate the demo environment."""

from __future__ import annotations

import sys
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from demo.manifest import write_json
from demo.model import MachineContext, Marker, derive_key
from demo.preflight import check_target, resolve_dir, scrubbed_env


class PreflightTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name).resolve()
        self.env = {}
        self.ctx = MachineContext(self.env, self.tmp / "user", self.tmp, 42, self.tmp / "root")
        self.ctx.user_home.mkdir()
        self.ctx.root.mkdir()
        self.demo = self.tmp / "demo"

    def test_dir_precedence_and_fallback(self):
        self.env.update(TMPDIR=str(self.tmp), MANAGER_HOME=str(self.tmp / "shop"))
        self.assertEqual(resolve_dir(None, self.ctx), self.tmp / "cos-demo-42")
        self.env["TMPDIR"] = str(self.ctx.user_home / "tmp")
        self.assertEqual(resolve_dir(None, self.ctx), Path("/tmp").resolve() / "cos-demo-42")
        self.env["COS_DEMO_DIR"] = "demo"
        self.assertEqual(resolve_dir(None, self.ctx), self.demo)
        self.assertEqual(resolve_dir("blog", self.ctx), self.tmp / "blog")
        with self.assertRaises(ValueError):
            resolve_dir("", self.ctx)

    def test_refuses_protected_and_nonempty_targets(self):
        live = self.tmp / "shop"
        im = live / "initiatives" / "shop"
        im.mkdir(parents=True)
        (im / "manager.toml").write_text(f'[instance]\nkind = "initiative"\nparent = "{live}"\n')
        self.env["MANAGER_HOME"] = str(im)
        herdr = self.ctx.user_home / ".config" / "herdr-app"
        (herdr / "mods").mkdir(parents=True)
        blog = self.tmp / "blog"
        (herdr / "mods" / "attention").symlink_to(blog / "core" / "herdr" / "attention")
        acme = self.tmp / "acme"
        (herdr / "cos-home").write_text(f"{acme}\n")
        self.demo.mkdir()
        (self.demo / "manager.toml").touch()
        for path in (
            Path("/"),
            self.ctx.user_home,
            self.ctx.user_home / "demo",
            self.ctx.root,
            self.demo,
            im,
            live,
            live / "demo",
            blog,
            acme,
            self.tmp / "absent" / "demo",
        ):
            with self.subTest(path=path), self.assertRaises(ValueError):
                check_target(path, self.ctx)
        self.assertEqual(list(self.demo.iterdir()), [self.demo / "manager.toml"])

    def test_ancestor_instructions_and_regular_file(self):
        self.demo.mkdir()
        dot = self.demo / ".claude"
        dot.mkdir()
        (dot / "CLAUDE.md").touch()
        with self.assertRaisesRegex(ValueError, "inherit"):
            check_target(self.demo / "shop", self.ctx)
        path = self.tmp / "shop"
        path.touch()
        with self.assertRaisesRegex(ValueError, "directory"):
            check_target(path, self.ctx)

    def test_scrubs_inherited_place_and_preserves_runtime(self):
        self.env.update(
            {
                "HC_SESSION": "default",
                "HC_TERMINAL_ID": "shop",
                "HERDR_ENV": "1",
                "CLAUDE_CODE_SESSION_ID": "blog",
                "COS_HUB_DIR": str(self.tmp / "live-hub"),
                "TMUX": "shop",
                "SSH_AUTH_SOCK": "blog",
                "XDG_RUNTIME_DIR": str(self.tmp / "run"),
            }
        )
        resolved = check_target(self.demo, self.ctx)
        key = resolved.marker.key
        self.assertEqual(
            scrubbed_env(resolved, self.ctx),
            {
                "HC_SESSION": f"cos-{key}",
                "HERDR_APP_HOME": str(self.demo / ".herdr"),
                "COS_HUB_DIR": str(self.tmp / "run" / f"cos-hub-{key}"),
                "XDG_RUNTIME_DIR": str(self.tmp / "run"),
                "MANAGER_HOME": str(self.demo / "home"),
                "COS_DEMO_DIR": str(self.demo),
                "HOME": str(self.demo / "os-home"),
            },
        )
        other = check_target(self.tmp / "other", replace(self.ctx, env={}))
        self.assertNotEqual(other.place.hc_session, resolved.place.hc_session)

    def test_marked_demo_must_name_its_own_place(self):
        self.demo.mkdir()
        home = self.demo / "home"
        home.mkdir()
        marker = Marker(self.demo, derive_key(self.demo))
        write_json(self.demo / ".cos-demo", marker.data())
        conf = home / "manager.toml"
        settings = f'[machine]\nkey = "{marker.key}"\n'
        conf.write_text("")
        with self.assertRaisesRegex(ValueError, "demo place"):
            check_target(self.demo, self.ctx)
        conf.write_text(settings + f'herdr_home = "{self.ctx.user_home}/.config/herdr-app"\n')
        with self.assertRaisesRegex(ValueError, "primary Herdr home"):
            check_target(self.demo, self.ctx)
        conf.write_text(settings + 'herdr_home = "../.herdr"\n')
        self.assertTrue(check_target(self.demo, self.ctx, must_exist=True).owned)
        other = self.tmp / "shop"
        other.mkdir()
        write_json(other / ".cos-demo", marker.data())
        with self.assertRaisesRegex(ValueError, "another folder"):
            check_target(other, self.ctx)
