"""Launchers, home checks and live hubs agree on the same keyed place."""

from __future__ import annotations

import json
import os
import runpy
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

CORE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CORE / "lib"))

import instance
from test_cos import Base as CosBase
from test_cos import FakeHerdr, cos
from test_cos_mcp import Base as HubBase
from test_cos_mcp import cos_mcp


class KeyedPlace(CosBase):
    def test_check_collects_a_machine_problem(self):
        (self.home / "manager.toml").write_text('[machine]\nkey = "shop/blog"\n', encoding="utf-8")
        self.assertEqual(self.cos.check(None), 1)
        self.assertIn("[machine] key needs", self.output())
        self.assertEqual(self.herdr.calls, [])

    def test_tab_argv_exports_the_place_without_changing_the_primary_argv(self):
        self.manager_toml()
        self.write('launcher = "claude"\n[parts]\nmanager = { task = "Start." }\n')
        primary_argv = self.cos.argv(self.load(), self.load().parts["manager"])
        self.assertEqual(primary_argv, ["claude", *cos.hub.claude_args(self.home / "initiatives/shop")])
        (self.home / "manager.toml").write_text('[machine]\nkey = "shop"\n', encoding="utf-8")
        keyed = cos.Cos(self.home, herdr=self.herdr, out=self.out, clock=self.clock, sleep=self.clock.sleep)
        with mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": self.tmp.name}):
            self.herdr.screens["t1"] = "Loading development channels"
            self.assertEqual(keyed.run("shop", ["manager"]), 0)
        argv = self.herdr.tab_argv("shop", "manager")
        self.assertEqual(argv[0], "env")
        self.assertIn(f"COS_HUB_DIR={Path(self.tmp.name) / 'cos-hub-shop'}", argv)
        self.assertIn(f"MANAGER_HOME={self.home / 'initiatives/shop'}", argv)
        self.assertIn("HC_SESSION=cos-shop", argv)
        self.assertEqual(argv[-3], "claude")


class KeyedHub(HubBase):
    def test_two_hubs_with_the_same_terminal_id_do_not_share_messages(self):
        (self.home / "manager.toml").write_text('[machine]\nkey = "shop"\n', encoding="utf-8")
        blog = self.home.parent / "blog"
        blog.mkdir()
        (blog / "manager.toml").write_text('[machine]\nkey = "blog"\n', encoding="utf-8")
        with mock.patch.dict(os.environ, {"HC_SESSION": "cos-shop"}):
            shop_hub = cos_mcp.Hub.session(self.shop, False, herdr=self.herdr, me="t2")
            blog_hub = cos_mcp.Hub.session(blog, False, herdr=FakeHerdr(), me="t2")
        self.assertEqual((shop_hub.me, blog_hub.me), ("t2", ""))
        self.assertEqual(shop_hub.spool.root.name, "cos-hub-shop")
        self.assertEqual(blog_hub.spool.root.name, "cos-hub-blog")
        note = shop_hub.spool.put("t2", {"body": "shop"})
        self.assertEqual(blog_hub.dispatch.run_once(), 0)
        self.assertTrue(note.is_file())


class InstanceSpool(unittest.TestCase):
    def test_hub_dir_accepts_a_place_or_an_absolute_child_override(self) -> None:
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ, {"HOME": folder}, clear=True):
            home = Path(folder)
            (home / "manager.toml").write_text('[machine]\nkey = "shop"\n', encoding="utf-8")
            self.assertEqual(instance.hub_dir(), home / ".local/state/cos-hub")
            os.environ["COS_HUB_DIR"] = str(home / "other-hub")
            self.assertEqual(instance.hub_dir(), home / "other-hub")
            self.assertEqual(instance.hub_dir(instance.place_for(home)), home / ".local/state/cos-hub-shop")
            os.environ["COS_HUB_DIR"] = "relative"
            with self.assertRaisesRegex(ValueError, "absolute"):
                instance.hub_dir()


class PiSpool(unittest.TestCase):
    def test_wrapper_uses_the_exported_spool_even_if_settings_name_another(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            script = CORE / "harness/pi/bin/claude"
            adapter = root / "adapter.ts"
            adapter.touch()
            alternate = root / "cos-hub-blog"
            settings = root / "settings.json"
            settings.write_text(
                json.dumps({"env": {"COS_HUB_DIR": str(alternate), "HC_SESSION": "cos-blog"}}), encoding="utf-8"
            )
            selected = root / "cos-hub-shop"
            env = {
                "HOME": folder,
                "XDG_RUNTIME_DIR": folder,
                "COS_HUB_DIR": str(selected),
                "HC_SESSION": "cos-shop",
                "HC_TERMINAL_ID": "t1",
                "COS_HARNESS": "pi",
                "COS_ROLE": "agent",
                "COS_HARNESS_OPTIONS": json.dumps({"model": "acme/shop", "adapter": str(adapter)}),
            }
            namespace = runpy.run_path(str(script))
            with (
                mock.patch.dict(os.environ, env, clear=True),
                mock.patch.object(sys, "argv", [str(script), "--settings", str(settings)]),
                mock.patch.object(os, "execvpe") as launch,
                mock.patch.object(Path, "cwd", return_value=root),
            ):
                namespace["main"]()
            self.assertTrue((selected / "harness/t1.json").is_file())
            self.assertFalse(alternate.exists())
            self.assertEqual(launch.call_args.args[2]["COS_HUB_DIR"], str(selected))
            self.assertEqual(launch.call_args.args[2]["HC_SESSION"], "cos-shop")
