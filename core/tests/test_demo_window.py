"""Exercise the window lifecycle against a recording Herdr and CLI stand-in."""

from __future__ import annotations

import json
import shutil
import socket
import subprocess
import sys
import unittest
from dataclasses import replace
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import paths
from demo.cli import CliDeps, run_cli
from demo.manifest import load_manifest, write_json
from demo.model import MachineContext, derive_key
from demo.preflight import check_stop_allowed, check_target
from demo.window import active_window, close_tab, open_bus
from demo.window_proc import WindowDeps


class Fake:
    def __init__(self, directory, runtime, state):
        self.directory = directory
        self.session = f"cos-{derive_key(directory)}"
        self.herdr = directory / ".herdr"
        self.socket = runtime / "herdr-core" / f"{self.session}.sock"
        self.state = state / "herdr-core" / self.session
        self.app = self.herdr / "herdr-app.sock"
        self.calls = []
        self.spaces = []
        self.serial = 0
        self.unresponsive = False

    def tab(self, space, name):
        self.serial += 1
        space["tabs"].append({"name": name, "id": f"tab-{self.serial}"})

    def space(self, name, tab):
        space = {"id": f"space-{len(self.spaces)}", "name": name, "tabs": []}
        self.spaces.append(space)
        self.tab(space, tab)

    def action(self, name, data):
        if name == "space.new":
            self.space(data["name"], data["tab"])
        elif name == "tab.new":
            space = next(row for row in self.spaces if row["id"] == data["space"])
            self.tab(space, data["name"])
        elif name == "tab.close":
            for space in self.spaces:
                space["tabs"] = [row for row in space["tabs"] if row["id"] != data["id"]]
            self.spaces = [space for space in self.spaces if space["tabs"]]
        elif name == "window.close":
            self.app.unlink()
        return "{}"

    def tool(self, args):
        if args[0] == "install-mod":
            if not (self.herdr / "mods/attention").is_symlink():
                (self.herdr / "mods/attention").symlink_to(self.directory / "home/core/herdr/attention")
            (self.herdr / "cos-home").write_text(str(self.directory / "home") + "\n")
            (self.herdr / "cos-panel-token").write_text("ann\n")
        if args[0] == "install-layout":
            assert args == ["install-layout", "--switch"]
            tree = json.loads((self.herdr / "layouts/main.json").read_text())
            assert [child["id"] for child in tree["children"][0]["children"]] == ["spaces", "agents"]
            (self.herdr / "layouts/attention.json").write_text("{}")
        if "run" in args:
            name = args[args.index("run") + 1]
            if not any(space["name"] == name for space in self.spaces):
                self.space(name, "notes" if name == "acme" else "manager")
        return "shop · running\n"

    def __call__(self, argv, env, folder, *, detach=False):
        self.calls.append((argv, env, folder, detach))
        output, code = "", 0
        if argv == ["hc", "server", "status"]:
            self.socket.parent.mkdir(exist_ok=True)
            self.state.mkdir(parents=True, exist_ok=True)
            self.socket.touch()
        elif argv == ["hc", "server", "stop"]:
            self.socket.unlink(missing_ok=True)
            self.spaces.clear()
        elif argv[:2] == ["hc", "ls"]:
            output = '{"terminals": []}'
        elif argv == ["herdr-app"]:
            assert detach
            self.app.touch()
        elif argv == ["herdr-app", "status"]:
            code = int(self.unresponsive or not self.app.exists())
        elif argv == ["herdr-app", "ls"]:
            output = json.dumps({"spaces": self.spaces})
        elif argv[:2] == ["herdr-app", "do"]:
            output = self.action(argv[2], json.loads(argv[3]))
        elif argv[0] == "python3":
            output = self.tool(argv[2:])
        elif argv != ["herdr-app", "shot"]:
            raise AssertionError(argv)
        return subprocess.CompletedProcess(argv, code, output, "")


class Setup:
    def setup(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        self.directory = self.base / "demo shop"
        user, runtime, state = (self.base / name for name in ("user", "runtime", "state"))
        for path in (user, runtime, state):
            path.mkdir()
        self.live = self.base / "live"
        self.live.mkdir()
        self.tools = self.base / "tools"  # the owner's Herdr commands, linked into the demo's bin
        self.tools.mkdir()
        for name in ("herdr-app", "hc"):
            (self.tools / name).write_text("#!/bin/sh\nexit 97\n")
            (self.tools / name).chmod(0o700)
        self.env = {
            "HOME": str(user),
            "XDG_RUNTIME_DIR": str(runtime),
            "XDG_STATE_HOME": str(state),
            "PATH": f"{self.tools}:/usr/bin:/bin",
            "HC_SESSION": "default",
            "HC_SCOPE": "shop",
            "HC_TERMINAL_ID": "t1",
            "HERDR_ENV": "1",
            "HERDR_APP_HOME": str(user / ".config/herdr-app"),
            "CLAUDE_CODE_SESSION_ID": "blog",
            "TMUX_PANE": "shop",
            "SSH_AUTH_SOCK": "acme",
            "MANAGER_HOME": str(self.live),
            "COS_HUB_DIR": str(runtime / "cos-hub"),
            "DO_NOT_TRACK": "0",
            "XDG_CONFIG_HOME": str(user / ".config"),
        }
        self.ctx = MachineContext(self.env, user, self.base, 42, paths.ROOT)
        self.out, self.err = StringIO(), StringIO()
        self.fake = Fake(self.directory, runtime, state)
        self.now = 0.0
        self.stdin = StringIO()
        self.deps = WindowDeps(self.ctx, self.fake, lambda: self.now, self.sleep, self.stdin, self.out)
        self.lease = self.directory / "window.json"

    def sleep(self, delay):
        self.now += delay

    def resolved(self):
        return check_target(self.directory, self.ctx, must_exist=True)

    def cli(self, *args, before=False):
        path = ["--dir", str(self.directory)]
        argv = [*path, *args] if before else [*args, *path]
        return run_cli(argv, CliDeps(self.ctx, self.out, self.err, self.deps))


class WindowTests(Setup, unittest.TestCase):
    def setUp(self):
        self.setup()

    def test_lifecycle(self):
        self.assertEqual(self.cli(), 0, self.err.getvalue())
        herdr, session = self.fake.herdr, self.fake.session
        self.assertEqual(
            json.loads(self.lease.read_text()),
            {
                "version": 1,
                "key": session.removeprefix("cos-"),
                "hc_session": session,
                "herdr_home": str(herdr),
            },
        )
        self.assertEqual((herdr / "cos-home").read_text(), f"{self.directory / 'home'}\n")
        self.assertTrue((herdr / "mods/attention").is_dir())
        self.assertTrue((herdr / "mods/tour/main.js").is_file())
        self.assertTrue((herdr / "mods/chat-preview/main.js").is_file())
        self.assertTrue((herdr / "layouts/attention.json").is_file())
        self.assertIn(f'up --dir "{self.directory}"', (self.directory / "chief-of-staff-demo.desktop").read_text())
        # acme has no initiative manager, so startup leaves it stopped
        self.assertEqual({row["name"] for row in self.fake.spaces}, {"👑 manager", "shop", "blog"})
        self.assertEqual(self.cli("status", before=True), 0, self.err.getvalue())
        self.assertIn("shop · running", self.out.getvalue())
        manifest = load_manifest(self.directory)
        self.assertEqual({entry.kind for entry in manifest.outside}, {"hub", "hc_state", "hc_sock"})
        for entry in manifest.outside:
            self.assertEqual((entry.dev, entry.ino), (entry.path.stat().st_dev, entry.path.stat().st_ino))
        ids = {tab["id"] for space in self.fake.spaces for tab in space["tabs"]}
        self.assertEqual(self.cli("down"), 0, self.err.getvalue())
        self.assertFalse(self.lease.exists())
        self.assertFalse(self.fake.app.exists())
        self.assertTrue(self.fake.state.exists())
        calls = [json.loads(argv[3]) for argv, *_ in self.fake.calls if argv[1:3] == ["do", "tab.close"]]
        self.assertEqual({row["id"] for row in calls}, ids)
        self.assertTrue(all(row == {"id": row["id"], "confirmed": True} for row in calls))
        self.assert_envs()
        self.assertEqual(self.cli("rm"), 0, self.err.getvalue())
        self.assertFalse(self.directory.exists())
        self.assertTrue(all(not entry.path.exists() for entry in manifest.outside))
        self.assertFalse(list(self.live.iterdir()))

    def assert_envs(self):
        directory = self.directory
        os_home = directory / "os-home"
        hub = self.resolved().place.hub_dir
        expected = {
            "HOME": str(os_home),
            "MANAGER_HOME": str(directory / "home"),
            "HERDR_APP_HOME": str(self.fake.herdr),
            "HC_SESSION": self.fake.session,
            "COS_HUB_DIR": str(hub),
            "COS_DEMO_DIR": str(directory),
            "XDG_RUNTIME_DIR": self.env["XDG_RUNTIME_DIR"],
            "XDG_STATE_HOME": self.env["XDG_STATE_HOME"],
            "XDG_CONFIG_HOME": str(os_home / ".config"),
            "XDG_DATA_HOME": str(os_home / ".local/share"),
            "PATH": f"{directory}/bin:{self.tools}:/usr/bin:/bin",
            "DO_NOT_TRACK": "1",
            "HERDR_APP_NO_UPDATE": "1",
            "HERDR_APP_NO_SOUND": "1",
            "HERDR_TELEMETRY": "0",
        }
        for argv, env, folder, detach in self.fake.calls:
            self.assertEqual(env, expected, argv)
            self.assertEqual(folder, directory)
            self.assertEqual(detach, argv == ["herdr-app"])

    def test_reset_open_then_closed(self):
        self.assertEqual(self.cli("up"), 0, self.err.getvalue())
        hub = self.resolved().place.hub_dir
        (hub / "sessions").mkdir()
        (hub / "ann").touch()
        (self.directory / "tour.json").touch()
        (self.directory / "work/shop/README.md").write_text("changed")
        tour = self.fake.spaces[0]["tabs"][1].copy()
        self.assertEqual(self.cli("reset"), 0, self.err.getvalue())
        self.assertEqual(self.fake.spaces[0]["tabs"][0], tour)
        self.assertTrue(self.fake.app.exists())
        self.assertEqual(list(hub.iterdir()), [])
        self.assertFalse((self.directory / "tour.json").exists())
        self.assertNotEqual((self.directory / "work/shop/README.md").read_text(), "changed")
        self.fake.app.unlink()
        self.assertEqual(self.cli("reset"), 0, self.err.getvalue())
        self.assertFalse(self.fake.socket.exists())
        self.assertFalse(self.lease.exists())
        self.assertEqual(self.cli("reset"), 0, self.err.getvalue())
        self.assertFalse(self.fake.app.exists())
        self.assert_envs()

    def test_refusal_precedes_any_stop_or_remove(self):
        self.assertEqual(self.cli("up"), 0, self.err.getvalue())
        resolved = self.resolved()
        with self.assertRaisesRegex(ValueError, "non-demo session"):
            check_stop_allowed(replace(resolved, place=resolved.place._replace(hc_session="default")))
        lease = json.loads(self.lease.read_text())
        self.fake.calls.clear()
        for key in ("hc_session", "herdr_home", "version"):
            write_json(self.lease, {**lease, key: "default"})
            self.assertEqual(self.cli("down"), 1)
            self.assertEqual(self.cli("rm"), 1)
            self.assertEqual(self.cli("up"), 1)
        self.lease.unlink()
        self.assertEqual(self.cli("rm"), 1)
        self.assertEqual(self.cli("reset"), 1)
        self.assertEqual(self.fake.calls, [])
        write_json(self.lease, lease)
        self.fake.socket.rename(self.fake.socket.with_suffix(".old"))
        self.fake.socket.touch()
        self.assertEqual(self.cli("rm"), 1)
        self.assertEqual(self.fake.calls, [])
        self.assertTrue(self.directory.exists())

    def test_refuses_foreign_state_and_window_socket(self):
        self.assertEqual(self.cli("init"), 0, self.err.getvalue())
        self.fake.state.mkdir(parents=True)
        self.assertEqual(self.cli("up"), 1)
        self.assertIn("not in its manifest", self.err.getvalue())
        self.fake.state.rmdir()
        self.fake.herdr.mkdir()
        self.fake.app.touch()
        self.assertEqual(self.cli("up"), 1)
        self.assertIn("without its demo lease", self.err.getvalue())
        self.assertFalse(self.fake.calls)

    def test_unresponsive_window_is_not_a_closed_window(self):
        self.assertEqual(self.cli("up"), 0, self.err.getvalue())
        self.fake.calls.clear()
        self.fake.unresponsive = True
        self.assertEqual(self.cli("rm"), 1)
        self.assertEqual([argv for argv, *_ in self.fake.calls], [["herdr-app", "status"]])

    def test_a_closed_window_leaves_a_socket_nobody_listens_on(self):
        self.assertEqual(self.cli("up"), 0, self.err.getvalue())
        self.fake.unresponsive = True
        self.fake.app.unlink()
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as live:
            live.bind(str(self.fake.app))
            live.listen()
            self.assertEqual(self.cli("rm"), 1)  # something still listens: not ours to clear
            self.assertIn("did not answer", self.err.getvalue())
            self.assertTrue(self.fake.app.is_socket())
        self.assertTrue(self.fake.app.is_socket())  # closing the listener leaves its file behind
        self.assertEqual(self.cli("rm"), 0, self.err.getvalue())
        self.assertFalse(self.directory.exists())

    def test_an_unleased_stale_socket_is_kept_and_refused(self):
        self.assertEqual(self.cli("init"), 0, self.err.getvalue())
        self.fake.herdr.mkdir()
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as gone:
            gone.bind(str(self.fake.app))  # nobody listens: stale, but no lease says it is ours
        for command in ("up", "down", "reset"):
            self.assertEqual(self.cli(command), 1, command)
            self.assertIn("without its demo lease", self.err.getvalue())
            self.assertTrue(self.fake.app.is_socket(), command)
        self.assertFalse(self.fake.calls)

    def test_herdr_links_refuse_foreign_entries_and_point_at_resolved_binaries(self):
        self.assertEqual(self.cli("init"), 0, self.err.getvalue())
        bin_dir = self.directory / "bin"
        foreign = bin_dir / "herdr-app"
        foreign.write_text("mine\n")
        self.assertEqual(self.cli("up"), 1)
        self.assertIn("bin/herdr-app exists and is not the demo's link", self.err.getvalue())
        self.assertEqual(foreign.read_text(), "mine\n")
        foreign.unlink()
        foreign.symlink_to(self.live)
        self.assertEqual(self.cli("up"), 1)
        self.assertEqual(foreign.readlink(), self.live)
        foreign.unlink()
        self.assertEqual(self.cli("up"), 0, self.err.getvalue())
        for name in ("herdr-app", "hc"):
            target = (bin_dir / name).readlink()
            self.assertTrue(target.is_absolute())
            self.assertEqual(target, (self.tools / name).resolve())
        self.assertEqual(self.cli("up"), 0, self.err.getvalue())  # its own links are kept

    def test_tab_and_bus_guards(self):
        self.assertEqual(self.cli("up"), 0, self.err.getvalue())
        window = active_window(self.resolved(), self.deps)
        with self.assertRaisesRegex(ValueError, "without an id"):
            close_tab(window, {"id": ""})
        root = self.base / "code-without-bus"
        (root / "core/bin").mkdir(parents=True)
        window.deps = replace(window.deps, ctx=replace(window.deps.ctx, root=root))
        with self.assertRaisesRegex(ValueError, "signals bus is not available"):
            space = self.fake.spaces[0]
            open_bus(window, {**space, "tabs": [tab for tab in space["tabs"] if tab["name"] != "bus"]})

    def test_reopen_and_remove_with_window_still_up(self):
        self.assertEqual(self.cli("up"), 0, self.err.getvalue())
        self.fake.calls.clear()
        self.assertEqual(self.cli("up"), 0, self.err.getvalue())
        self.assertNotIn(["herdr-app"], [argv for argv, *_ in self.fake.calls])
        self.assertEqual(len(self.fake.spaces), 3)  # the manager, shop and blog
        self.assertEqual(self.cli("down"), 0, self.err.getvalue())
        self.assertEqual(self.cli("up"), 0, self.err.getvalue())
        self.assertEqual(self.cli("rm"), 0, self.err.getvalue())
        self.assertFalse(self.fake.socket.exists())
        self.assertFalse(self.fake.state.exists())

    def test_refuses_symlinked_child_home_and_herdr_paths(self):
        self.assertEqual(self.cli("init"), 0)
        original = self.directory / "os-home"
        shutil.rmtree(original)
        original.symlink_to(self.live, target_is_directory=True)
        self.assertEqual(self.cli("up"), 1)
        self.assertIn("must not follow a link", self.err.getvalue())
        self.assertFalse(self.fake.calls)
        original.unlink()
        original.mkdir()
        self.fake.herdr.mkdir()
        (self.fake.herdr / "layouts").symlink_to(self.live, target_is_directory=True)
        self.assertEqual(self.cli("up"), 1)
        self.assertIn("demo Herdr folder must not follow a link", self.err.getvalue())
        self.assertFalse(self.fake.calls)

    def test_refuses_linked_attention_token_and_layout(self):
        self.assertEqual(self.cli("init"), 0)
        (self.fake.herdr / "layouts").mkdir(parents=True)
        outside = self.live / "unchanged"
        outside.write_text("Ann\n")
        for name in ("cos-panel-token", "layouts/attention.json", "layouts/.attention.json.tmp"):
            target = self.fake.herdr / name
            target.symlink_to(outside)
            self.assertEqual(self.cli("up"), 1)
            self.assertIn("demo Attention file must not follow a link", self.err.getvalue())
            target.unlink()
        self.assertFalse(self.fake.calls)
        self.assertEqual(outside.read_text(), "Ann\n")

    def test_closed_leased_window_is_required_for_status_and_tour(self):
        self.assertEqual(self.cli("up"), 0)
        self.fake.app.unlink()
        self.fake.calls.clear()
        self.assertEqual(self.cli("status"), 0)
        with self.assertRaisesRegex(ValueError, "run demo up"):
            active_window(self.resolved(), self.deps)
        self.assertEqual([argv for argv, *_ in self.fake.calls], [["herdr-app", "status"]] * 2)
