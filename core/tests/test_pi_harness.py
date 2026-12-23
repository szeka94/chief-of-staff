"""Pi launch settings and argv. A probe never runs pi."""

from __future__ import annotations

import json
import os
import runpy
import subprocess
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

import test_attention
import test_cos
import test_cos_mcp

cos = test_cos.cos
attention, hub, harness, instance = cos.attention, cos.hub, cos.harness, cos.instance
ROOT = test_cos.ROOT
STAND_IN = ROOT / "core" / "harness" / "pi" / "bin" / "claude"
SETTINGS = '''[harness]
agent = "pi"
initiative_manager = "pi"
[pi]
model_agent = "acme/agent:medium"
model_initiative_manager = "acme/team/heavy:high"
model_light = "acme/light:low"
'''


class Settings(test_cos.Base):
    def setUp(self):
        super().setUp()
        self.manager_toml()
        self.manager = self.home / "manager.toml"
        self.bin = self.home / "bin"
        self.bin.mkdir()
        self.runtime = self.home / "run"
        entered = mock.patch.dict(os.environ, {"HOME": str(self.home), "XDG_RUNTIME_DIR": str(self.runtime),
                                             "PATH": str(self.bin)}, clear=True)
        entered.start()
        self.addCleanup(entered.stop)
        launcher = self.bin / "shop-launch"
        launcher.touch(mode=0o700)
        self.base = 'launcher = "shop-launch --local"\n[parts]\nmanager = {}\nworker = {}\n'
        self.write(self.base)

    def test_resolution_order_and_model_slots(self):
        ini = self.load()
        im, agent = ini.parts["manager"], ini.parts["worker"]
        self.assertEqual(harness.resolve(instance.load(self.home), ini, agent).name, "claude")
        self.manager.write_text(SETTINGS)
        inst = instance.load(self.home)
        self.assertEqual(harness.resolve(inst, ini, hub.MANAGER).name, "claude")
        self.assertEqual(harness.resolve(inst, ini, hub.OTHER).name, "claude")
        self.assertEqual(harness.resolve(inst, ini, agent).model, "acme/agent:medium")
        self.assertEqual(harness.resolve(inst, ini, im).model, "acme/team/heavy:high")
        self.assertEqual(harness.resolve(inst, ini, hub.TICKET_AGENT).model, "acme/agent:medium")
        self.assertEqual(harness.resolve(inst, ini, hub.AGENT, light=True).model, "acme/light:low")
        self.write('harness = "claude"\nmodel = "acme/shop"\n' + self.base +
                   '[parts.review]\nharness = "pi"\nmodel = "acme/review"\n')
        ini = self.load()
        self.assertEqual(harness.resolve(inst, ini, ini.parts["worker"]).name, "claude")
        review = ini.parts["review"]
        self.assertEqual(harness.resolve(inst, ini, review).model, "acme/review")
        self.assertEqual(harness.resolve(inst, ini, review).name, "pi")
        self.assertEqual(harness.resolve(inst, ini, hub.AGENT, override="pi").model, "acme/shop")
        self.assertEqual(harness.resolve(inst, ini, review, override="claude").name, "claude")
        self.write('harness = "pi"\nmodel = "acme/shop"\n' + self.base + '[parts.review]\nharness = "claude"\n')
        ini = self.load()
        self.assertEqual(harness.resolve(inst, ini, ini.parts["worker"]).model, "acme/shop")
        self.assertEqual(harness.resolve(inst, ini, ini.parts["review"]).name, "claude")

    def check(self, expected: str = "", name="shop"):
        self.out.seek(0)
        self.out.truncate()
        self.assertEqual(self.cos.check(name), bool(expected), self.output())
        self.assertIn(expected or "ok", self.output())

    def test_cos_check_refuses_each_bad_setting(self):
        for settings, ini, why in (
            ('[harness]\nmanager = "pi"\n', self.base, "always runs Claude Code"),
            ('[harness]\ninitiative_manager = "swift"\n', self.base, 'set it to "claude" or "pi"'),
            ('[harness]\nagent = false\n', self.base, 'set it to "claude" or "pi"'),
            ("", 'harness = "swift"\n' + self.base, 'initiative.toml harness is'),
            ("", self.base + '[parts.draft]\nharness = ""\n', 'parts.draft harness is'),
            ("", self.base + '[parts.draft]\nharness = "pi"\n', "set [pi] model_agent"),
            ('[harness]\ninitiative_manager = "pi"\n', self.base, "set [pi] model_initiative_manager"),
            (SETTINGS.replace('"acme/light:low"', '""'), self.base, "set [pi] model_light"),
            ('[pi]\nuser_skills = "no"\n', self.base, "user_skills must be true or false"),
            ("", 'model = 1\n' + self.base, "model must be a quoted string"),
        ):
            with self.subTest(settings=settings, why=why):
                self.manager.write_text(settings)
                self.write(ini)
                self.check(why)

    def test_guide_warns_about_launchers_that_bypass_path(self):
        guide = (ROOT / "docs" / "GUIDE.md").read_text(encoding="utf-8").split(
            "## 16. Choosing Claude Code or pi", 1)[1]
        settings = guide.split("```toml\n", 1)[1].split("```", 1)[0]
        adapter = self.home / "adapter.ts"
        adapter.touch()
        self.manager.write_text(settings + f'adapter = "{adapter}"\n')
        (self.bin / "pi").touch(mode=0o700)
        claude = self.bin / "claude"
        claude.write_text("#!/bin/sh\necho original-launcher-target\n")
        claude.chmod(0o700)
        (self.bin / "shop-launch").write_text(f'#!/bin/sh\nexec "{claude}" "$@"\n')
        self.runtime.mkdir()
        self.check()
        ini = self.load()
        argv = self.cos.argv(ini, ini.parts["worker"])
        self.assertTrue(harness.wrapped(argv))
        result = subprocess.run(argv, cwd=self.folder, capture_output=True, text=True, check=True, timeout=10,
                                env={**os.environ, "PATH": str(self.bin) + os.pathsep + os.defpath,
                                     "COS_HARNESS_PROBE": "1"})
        self.assertEqual(result.stdout.strip(), "original-launcher-target")
        prose = " ".join(guide.split())
        self.assertRegex(prose, r"launcher[^.]*`claude`[^.]*`PATH`")
        self.assertIn("absolute path", prose)

    def test_initiative_template_pi_override_keeps_part_launcher(self):
        template = (ROOT / "core" / "templates" / "initiative.toml").read_text(encoding="utf-8")
        example = next(line for line in template.splitlines()
                       if line.startswith("# ") and 'harness = "pi", model = ' in line)
        override = example[2:]
        if not override.startswith("manager ="):
            override = 'manager = { launcher = "shop-launch --local", ' + override + ' }'
        self.write(template.replace("{{folder_line}}", "").replace(example, override))
        adapter = self.home / "adapter.ts"
        adapter.touch()
        self.manager.write_text(f'[pi]\nadapter = "{adapter}"\n')
        (self.bin / "pi").touch(mode=0o700)
        self.check()
        self.assertEqual(self.load().parts["manager"].launcher, "shop-launch --local")

    def test_cos_check_binaries_and_user_skills_only_for_pi(self):
        self.manager.write_text(SETTINGS)
        self.write(self.base.replace("shop-launch --local", "claude"))
        self.assertEqual(self.load().problems, [])  # the stand-in is enough, without a real Claude
        self.check("pi is not on PATH")
        (self.bin / "pi").touch(mode=0o700)
        self.check("pi-mcp-adapter is missing")
        adapter = self.home / ".pi" / "agent" / "npm" / "node_modules" / "pi-mcp-adapter"
        adapter.mkdir(parents=True)
        self.check("pi-mcp-adapter is missing")
        (adapter / "package.json").write_text(json.dumps({"pi": {"extensions": ["./adapter.ts"]}}))
        self.check("pi-mcp-adapter is missing")
        (adapter / "adapter.ts").touch()
        self.check()
        bad = self.home / ".claude" / "skills" / "shop" / "SKILL.md"
        bad.parent.mkdir(parents=True)
        bad.write_text("---\nname: shop\ndescription: a: b\n---\n")
        self.check("shop: description must be quoted")
        self.manager.write_text(SETTINGS + 'user_skills = false\n')
        self.check()
        self.manager.write_text(SETTINGS + 'user_skills = false\nadapter = "missing.ts"\n')
        self.check("set [pi] adapter to its path")
        (self.home / "adapter.ts").touch()
        self.manager.write_text(SETTINGS + 'user_skills = false\nadapter = "adapter.ts"\n')
        self.check()
        self.write(self.base)
        self.manager.write_text('')
        self.check()

    def test_cos_check_refuses_an_empty_explicit_adapter_directory(self):
        (self.bin / "pi").touch(mode=0o700)
        (self.home / "empty-adapter").mkdir()
        self.manager.write_text(SETTINGS + 'adapter = "empty-adapter"\n')
        self.check("set [pi] adapter to its path")

    def test_unrelated_flat_manager_settings_do_not_break_check_or_argv(self):
        ini = self.load()
        part = ini.parts["manager"]
        before = self.cos.argv(ini, part)
        self.manager.write_text('[local]\nnotes = "shop"\n')
        self.check()
        self.assertEqual(self.cos.argv(ini, part), before)

    def test_unparsable_manager_settings_are_refused_by_check_and_argv(self):
        ini = self.load()
        part = ini.parts["manager"]
        for settings, why in (
            ('[local.notes]\n', "only plain [section] headers are supported"),
            ('[local]\nnotes = """\nshop\n"""\n', "multi-line strings are not supported"),
            ('[harness]\ninitiative_manager = { value = "pi" }\n', "unsupported value"),
        ):
            with self.subTest(settings=settings):
                self.manager.write_text(settings)
                with self.assertRaises(ValueError) as parsed:
                    instance.load(self.home)
                self.assertIn(why, str(parsed.exception))
                self.check(str(parsed.exception))
                with self.assertRaises(ValueError) as launched:
                    self.cos.argv(ini, part)
                self.assertEqual(str(launched.exception), str(parsed.exception))

    def test_check_global_pi_default_even_without_a_manager_part(self):
        self.manager.write_text('[harness]\ninitiative_manager = "pi"\n')
        self.write('launcher = "shop-launch"\n[parts]\nworker = {}\n')
        for name in (None, "shop"):
            with self.subTest(name=name):
                self.check("set [pi] model_initiative_manager", name=name)

    def test_check_pi_dependencies_for_attention_without_a_manager_part(self):
        (self.home / "adapter.ts").touch()
        self.manager.write_text('[harness]\ninitiative_manager = "pi"\n[pi]\n'
                                'model_initiative_manager = "acme/heavy"\nadapter = "adapter.ts"\n')
        self.write('launcher = "shop-launch"\n[parts]\nworker = {}\n')
        argv, _ = attention.resume_argv(self.home, {"initiative": "shop", "role": hub.INITIATIVE_MANAGER,
                                                    "session": "shop-session"})
        self.assertTrue(harness.wrapped(argv))
        self.check("pi is not on PATH")
        (self.bin / "pi").touch(mode=0o700)
        self.check()

    def test_check_global_pi_uses_the_selected_parts_path(self):
        tab_bin = self.home / "tab-bin"
        tab_bin.mkdir()
        (tab_bin / "pi").touch(mode=0o700)
        (self.home / "adapter.ts").touch()
        self.manager.write_text('[harness]\ninitiative_manager = "pi"\n[pi]\n'
                                'model_initiative_manager = "acme/heavy"\nadapter = "adapter.ts"\n')
        path = os.pathsep.join([str(tab_bin), str(self.bin)])
        self.write(self.base.replace('manager = {}', f'manager = {{ env = {{ PATH = "{path}" }} }}'))
        self.check()

    def test_check_manager_without_initiatives(self):
        self.manager.write_text('[harness]\nmanager = "pi"\n')
        (self.home / "initiatives" / "shop" / "initiative.toml").unlink()
        self.check("the manager always runs Claude Code", name=None)

    def test_cos_argv_only_wraps_pi(self):
        self.write('env = { SHOP_ENV = "local" }\n' + self.base)
        ini = self.load()
        part = ini.parts["manager"]
        settings = ini.notes / ".claude" / "settings.json"
        settings.parent.mkdir()
        settings.touch()
        before = ["env", "SHOP_ENV=local", "shop-launch", "--local", f"--add-dir={ini.notes}",
                  f"--settings={settings}", *hub.claude_args(ini.notes)]
        self.manager.write_text('[harness]\ninitiative_manager = "claude"\n')
        self.assertEqual(self.cos.argv(ini, part), before)
        self.assertIs(harness.wrap(before, harness.resolve(instance.load(self.home), ini, part), "shop"), before)
        self.manager.write_text(SETTINGS)
        after = self.cos.argv(ini, part)
        self.assertEqual(after[:2], before[:2])
        self.assertTrue(harness.wrapped(after))
        self.assertEqual(after[after.index("--") + 1:], before[2:])
        self.assertEqual(after[after.index("--role") + 1], hub.INITIATIVE_MANAGER)


def mark_pi(herdr):
    snapshot = herdr.snapshot

    def with_pi():
        snap = snapshot()
        for space in snap.spaces:
            for tab in space["tabs"]:
                if harness.wrapped(tab.get("argv") or []):
                    for term in snap.live_terminals(tab):
                        snap.live[term["terminal"]]["agent"] = "pi"
        return snap

    herdr.snapshot = with_pi


class HubArgv(test_cos_mcp.Base):
    def setUp(self):
        super().setUp()
        env = mock.patch.dict(os.environ, {"HOME": str(self.home)})
        env.start()
        self.addCleanup(env.stop)

    def test_open_agent_override_and_unchanged_claude_argv(self):
        self.assertEqual(Path.home(), self.home)  # launcher lookup must stay in the test home
        mark_pi(self.herdr)
        (self.home / "manager.toml").write_text(SETTINGS)
        im = self.hub(self.shop, "t2")
        schema = next(tool["inputSchema"] for tool in im.tools() if tool["name"] == "open_agent")
        self.assertEqual(schema["properties"]["harness"]["enum"], ["claude", "pi", "codex"])
        self.assertNotIn("harness", schema["required"])
        with self.assertRaisesRegex(test_cos_mcp.cos_mcp.Refused, "open_agent harness"):
            im.open_agent("shop", "draft", "Review it.", harness="other")
        im.open_agent("shop", "draft", "Review it.")
        pi_argv = self.herdr.tab_argv("shop", "draft")
        im.open_agent("shop", "browser", "Read it.", harness="claude")
        claude_argv = self.herdr.tab_argv("shop", "browser")
        want = hub.claude_args(self.home, opened_by="t2", at=im.place)
        self.assertEqual(claude_argv, ["sh", "-l", *want])
        self.assertTrue(harness.wrapped(pi_argv))
        self.assertEqual(pi_argv[pi_argv.index("--") + 1:], claude_argv)


    def test_open_agent_says_where_the_agent_really_started(self):
        mark_pi(self.herdr)
        (self.home / "manager.toml").write_text(SETTINGS)
        im, real = self.hub(self.shop, "t2"), self.herdr.do
        notes = self.spool.root / "harness"
        notes.mkdir(parents=True)

        def starting(noted, *, runs=True):
            def do(command, args):
                out = real(command, args)
                if command == "tab.new":
                    tab = self.herdr.spaces[1]["tabs"][-1]
                    term = tab["terminals"][0]["terminal"]
                    (notes / f"{term}.json").write_text(json.dumps(noted))
                    self.herdr.cwd[term] = noted["folder"]
                    if not runs:
                        self.herdr.shell.add(tab["id"])
                return out
            return mock.patch.object(self.herdr, "do", do)

        folder = str(self.folder)
        with starting({"folder": folder}):
            self.assertIn(f"running (tab draft) in {folder}\nits id: ", im.open_agent("shop", "draft", "Review it."))
        why = harness.moved(folder, self.home, hub.AGENT)
        failed = self.assertRaises(test_cos_mcp.cos_mcp.Refused)
        with starting({"folder": str(self.home), "error": why}, runs=False), failed as refused:
            im.open_agent("shop", "moved", "Review it.")
        self.assertIn(f"moved this agent from {folder} to {self.home}", str(refused.exception))
        self.assertIsNone(self.herdr.snapshot().tab("shop", "moved"))  # the name is free to try again
        with starting({"folder": str(self.home)}):
            out = im.open_agent("shop", "browser", "Read it.", harness="claude")
        self.assertIn(f"its folder: {self.home}, not {folder}", out)

    def test_a_note_left_by_an_earlier_terminal_is_not_this_start(self):
        note = self.home / "t9.json"
        note.write_text('{"folder": "/srv/shop", "ran": []}')
        written = note.stat().st_mtime
        self.assertEqual(harness.note_start(note, written - 1), {"folder": "/srv/shop"})
        self.assertEqual(harness.note_start(note, written + 1), {})
        note.write_text("half")
        self.assertEqual(harness.note_start(note, 0), {})


class AttentionArgv(test_attention.SplitBase):
    def setUp(self):
        super().setUp()
        env = mock.patch.dict(os.environ, {"HOME": str(self.home)})
        env.start()
        self.addCleanup(env.stop)

    def test_discuss_and_resume_use_the_wrapper_only_for_pi(self):
        self.assertEqual(Path.home(), self.home)  # launcher lookup must stay in the test home
        self.herdr.dead.add(self.tab_id("review"))
        manager = self.home / "manager.toml"
        with mock.patch.object(attention.subprocess, "Popen") as confirm:
            before = self.discuss()["argv"]
            self.assertEqual(before, ["sh", "-l", "--resume", "sess-123", *hub.claude_args(self.home, opened_by="t2")])
            confirm.assert_called_once()
            self.back()
            manager.write_text(SETTINGS)
            pi = self.discuss()["argv"]
            self.assertTrue(harness.wrapped(pi))
            self.assertEqual(pi[pi.index("--") + 1:], before)
            self.back()
            self.respond("shop.pricing-page", {"choice": "Ship it", "answers": {"price": "$9", "who": "Ann"}})
            resumed = attention.resume(self.home, self.queue, "shop.pricing-page", self.herdr,
                                       self.clock.sleep, self.clock)
            self.assertEqual(resumed["argv"], pi)
            confirm.assert_called_once()  # only Claude Code has a channel warning

    def test_discuss_starts_its_assistant_on_the_light_model(self):
        self.assertEqual(Path.home(), self.home)
        (self.home / "manager.toml").write_text(SETTINGS)
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": ""}):
            self.raise_as("t3")
        self.herdr.dead.add(self.tab_id("review"))
        out = self.discuss()
        self.assertEqual(out["assistant"], "new")
        argv = out["argv"]
        self.assertTrue(harness.wrapped(argv))
        self.assertEqual(json.loads(argv[1].split("=", 1)[1])["model"], "acme/light:low")
        self.assertEqual(argv[argv.index("--role") + 1], hub.AGENT)


class Probe(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.home, self.folder, self.runtime = (root / folder for folder in ("home", "shop", "run"))
        for path in (self.home, self.folder, self.runtime):
            path.mkdir()
        self.log = self.runtime / "cos-hub" / "harness"
        self.bin = root / "bin"
        self.bin.mkdir()
        # The test launcher finds the stand-in by name. Probe mode never execs pi.
        (self.bin / "python3").symlink_to(sys.executable)
        self.adapter = self.home / "adapter.ts"
        self.adapter.touch()
        self.choice = harness.Choice("pi", hub.AGENT, "acme/agent:medium", str(self.adapter))
        self.env = {"HOME": str(self.home), "XDG_RUNTIME_DIR": str(self.runtime),
                    "PATH": os.pathsep.join([str(self.bin), os.defpath]),
                    "HC_TERMINAL_ID": "t1x2", "COS_HARNESS_PROBE": "1"}

    def put(self, root, path, text=""):
        dest = root / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(text)
        return dest

    def probe(self, *argv, launcher=None, choice=None, code=0):
        command = [*(launcher or ["claude"]), *argv]
        cmd = harness.wrap(command, choice or self.choice, "shop")
        p = subprocess.run(cmd, cwd=self.folder, env=self.env, capture_output=True, text=True, timeout=10)
        self.assertEqual(p.returncode, code, p.stderr)
        text = (self.log / "t1x2.json").read_text()
        self.assertEqual(p.stdout, text)
        log = json.loads(text)
        self.assertEqual(log["received"], list(argv))
        return log, p.stderr

    def values(self, cmd, flag):
        return [cmd[i + 1] for i, arg in enumerate(cmd) if arg == flag]

    def test_a_launcher_that_leaves_the_folder_starts_no_worker(self):
        other = self.home / "workspace"
        other.mkdir()
        launcher = self.put(self.bin, "shop-launch", f'#!/bin/sh\ncd "{other}"\nexec claude "$@"\n')
        launcher.chmod(0o700)
        cmd = harness.wrap(["shop-launch", "Read the brief."], self.choice, "shop")
        p = subprocess.run(cmd, cwd=self.folder, env=self.env, capture_output=True, text=True, timeout=10, check=False)
        self.assertEqual(p.returncode, 2)
        log = json.loads((self.log / "t1x2.json").read_text())
        self.assertEqual((log["ran"], log["folder"]), ([], str(other)))
        for text in (p.stderr, log["error"]):
            self.assertIn(f"from {self.folder} to {other}", text)
        same = self.put(self.bin, "stay-launch", f'#!/bin/sh\ncd "{other}"\ncd "{self.folder}"\nexec claude "$@"\n')
        same.chmod(0o700)
        self.assertEqual(self.probe(launcher=["stay-launch"])[0]["folder"], str(self.folder))
        manager = harness.Choice("pi", hub.INITIATIVE_MANAGER, "acme/im", str(self.adapter))
        self.assertEqual(self.probe(launcher=["shop-launch"], choice=manager)[0]["folder"], str(other))

    def test_basics_mcp_merge_launchers_skills_and_global_instructions(self):
        self.env["COS_TRACE"] = "0"
        launcher = self.put(self.bin, "shop-launch", '#!/bin/sh\nshift\nexec claude "$@"\n')
        launcher.chmod(0o700)
        config = {"mcpServers": {"cos": {"command": "python3", "args": ["cos-mcp.py", "--channel"]},
                                 "shop": {"command": "shop-tools", "env": {"SHOP_ENV": "local"}},
                                 "blog": {"command": "old"}}}
        self.put(self.folder, "mcp.json", json.dumps(config))
        self.put(self.home, ".claude/CLAUDE.md", 'Read this.\n@rules.md\n```\n@inline.md\n```\n'
                 '`@inline.md` is literal. See @inline.md!\n')
        self.put(self.home, ".claude/rules.md", '@~/more.md\nA rule.\n')
        self.put(self.home, ".claude/inline.md", 'the records\n')
        self.put(self.home, "more.md", 'One more.\n@.claude/CLAUDE.md\n')
        dirs = [self.folder / "notes", self.folder, self.home]
        for root in dirs:
            (root / ".claude" / "skills").mkdir(parents=True)
        inline = json.dumps({"mcpServers": {"blog": {"command": "new"}}})
        log, stderr = self.probe("--mcp-config", "mcp.json", "--mcp-config=" + inline,
                                 "--add-dir", "notes", "--add-dir=missing", "--print", "Read it.",
                                 launcher=["shop-launch", "--local"])
        self.assertEqual(stderr, "")
        cmd = log["ran"]
        self.assertEqual(cmd[:2], ["pi", "--no-extensions"])
        self.assertEqual(self.values(cmd, "-e"), [str(self.adapter), str(ROOT / "core/pi/cos-bridge.ts"),
                                                  str(ROOT / "core/pi/cos-gate.ts")])
        self.env["COS_TRACE"] = "1"
        traced, _ = self.probe(launcher=["shop-launch", "--local"])
        self.assertEqual(self.values(traced["ran"], "-e")[-1], str(ROOT / "core/pi/cos-trace.ts"))
        self.assertEqual(self.values(cmd, "--model"), [self.choice.model])
        self.assertIn("--approve", cmd)
        self.assertEqual(cmd[-2:], ["--print", "Read it."])
        self.assertEqual(self.values(cmd, "--skill"), [str(d / ".claude/skills") for d in dirs])
        mcp, = self.values(cmd, "--mcp-config")
        self.assertEqual(Path(mcp), self.log / "t1x2.mcp.json")
        config["mcpServers"]["cos"].update(lifecycle="keep-alive", directTools=True)
        config["mcpServers"]["blog"] = {"command": "new"}
        self.assertEqual(json.loads(Path(mcp).read_text()), config)
        _, global_prompt = self.values(cmd, "--append-system-prompt")
        text = Path(global_prompt).read_text()
        self.assertIn("Read this.\nOne more.", text)
        self.assertIn("A rule.", text)
        self.assertIn("```\n@inline.md\n```", text)
        self.assertIn("`@inline.md` is literal. See the records!", text)
        self.assertNotIn("@rules.md", text)
        self.assertNotIn("@.claude/CLAUDE.md", text)
        session, = self.values(cmd, "--session-id")
        self.assertEqual(uuid.UUID(session).version, 4)
        self.assertNotEqual(self.probe()[0]["ran"][-1], session)

    def test_mcp_config_takes_multiple_values(self):
        servers = {"shop": {"command": "shop-tools"}, "blog": {"command": "blog-tools"}}
        for name, server in servers.items():
            self.put(self.folder, name + ".json", json.dumps({"mcpServers": {name: server}}))
        for args in (["--mcp-config", "shop.json", "blog.json"],
                     ["--mcp-config=shop.json", "--mcp-config=blog.json"]):
            with self.subTest(args=args):
                log, _ = self.probe(*args, "-p", "Review it.")
                cmd = log["ran"]
                mcp, = self.values(cmd, "--mcp-config")
                self.assertEqual(json.loads(Path(mcp).read_text()), {"mcpServers": servers})
                self.assertNotIn("blog.json", cmd)
                self.assertEqual(cmd[-2:], ["-p", "Review it."])

    def test_mcp_config_preserves_a_positional_task(self):
        config = {"mcpServers": {"shop": {"command": "shop-tools"}}}
        log, _ = self.probe("--mcp-config=" + json.dumps(config), "Review it.")
        cmd = log["ran"]
        self.assertEqual(cmd[-1], "Review it.")
        mcp, = self.values(cmd, "--mcp-config")
        self.assertEqual(json.loads(Path(mcp).read_text()), config)

    def test_settings_and_agent_search_with_and_without_a_settings_file(self):
        settings = self.put(self.folder / "notes", ".claude/settings.json", json.dumps({
            "agent": "worker", "env": {"SHOP_ENV": "local"}, "permissions": {"deny": ["Write"]}}))
        self.put(self.folder, ".claude/agents/worker.md", "---\nname: worker\n---\nWrong file.\n")
        self.put(self.folder / "notes", ".claude/agents/worker.md", "---\nname: worker\n---\nDo work.\n")
        self.put(self.folder / "more", ".claude/agents/review.md", "---\nname: review\n---\nReview work.\n")
        self.put(self.folder, ".claude/agents/local.md", "Local work.\n")
        for args, expected in ((["--settings=" + str(settings)], "Do work.\n"),
                               (["--settings", str(settings), "--agent", "review", "--add-dir=more"], "Review work.\n"),
                               (["--agent", "local"], "Local work.\n")):
            with self.subTest(args=args):
                log, _ = self.probe(*args, "--append-system-prompt", "Add this.")
                agent, text = self.values(log["ran"], "--append-system-prompt")
                self.assertEqual(Path(agent).read_text(), expected)
                self.assertEqual(text, "Add this.")
                self.assertFalse(set(log["ran"]) & {"--settings", "--agent", "--permissions"})
        for role in (hub.INITIATIVE_MANAGER, hub.AGENT, hub.TICKET_AGENT):
            with self.subTest(role=role):
                env = {**self.env, "COS_ROLE": role, "COS_HARNESS": "pi", "COS_HARNESS_PROBE": "0",
                       "COS_HARNESS_OPTIONS": json.dumps({"adapter": str(self.adapter), "model": "acme/heavy"})}
                # Catch the exec at the boundary: no pi process is started.
                with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(Path, "cwd", return_value=self.folder), \
                        mock.patch.object(os, "execvpe", side_effect=SystemExit(0)) as run, \
                        mock.patch.object(sys, "argv", [str(STAND_IN), "--settings", str(settings)]):
                    with self.assertRaises(SystemExit) as result:
                        runpy.run_path(str(STAND_IN), run_name="__main__")
                self.assertEqual(result.exception.code, 0)
                exe, _, given = run.call_args.args
                self.assertEqual(exe, "pi")
                self.assertEqual(given["SHOP_ENV"], "local")
                self.assertEqual(given.get("COS_HUB_SIGNALS"), "1" if role == hub.INITIATIVE_MANAGER else None)
                self.assertIn("initiative-manager skill" if role == hub.INITIATIVE_MANAGER else "read your brief",
                              given["COS_COMPACT_MESSAGE"])
                self.assertNotIn("permissions", given)

    def test_session_print_prompt_model_and_dropped_arguments(self):
        for session in (["--resume", "a"], ["--resume=a"], ["--session-id", "a"], ["--continue"]):
            with self.subTest(session=session):
                cmd = self.probe(*session, "-p", "A prompt.")[0]["ran"]
                expected = ["--continue"] if session == ["--continue"] else ["--session-id", "a"]
                self.assertEqual(cmd[-len(expected) - 2:], expected + ["-p", "A prompt."])
        dropped = ["--model", "--permission-mode", "--tools", "--allowedTools", "--disallowedTools",
                   "--chrome", "--dangerously-load-development-channels", "--teleport", "--from-pr", "--fork-session"]
        for channels in (['--dangerously-load-development-channels=server:cos'],
                         ['--dangerously-load-development-channels', 'server:cos', 'server:blog']):
            log, stderr = self.probe("--model", "old", "--permission-mode=default", "--tools", "Read", "Edit",
                                     "--allowedTools=Read", "--disallowedTools", "Write", "--chrome", *channels,
                                     "--teleport", "old-id", "--from-pr=12", "--fork-session", "A prompt.")
            self.assertEqual(log["dropped"], dropped)
            self.assertEqual(stderr.splitlines(), [f"cos-harness: pi dropped {flag}" for flag in dropped[5:]])
            self.assertEqual(self.values(log["ran"], "--model"), [self.choice.model])
            self.assertEqual(log["ran"][-1], "A prompt.")
            self.assertFalse(set(dropped[1:]) & set(log["ran"]))

    def test_unknown_arguments_refused_and_user_skills_opt_out(self):
        for unknown in ("--made-up", "-z", "--chrome=wrong"):
            log, stderr = self.probe(unknown, code=2)
            self.assertIn(f"unknown argument '{unknown}'", stderr)
            self.assertIn(f"unknown argument '{unknown}'", log["error"])
            self.assertEqual(log["ran"], [])
        (self.home / ".claude/skills").mkdir(parents=True)
        log, _ = self.probe(choice=self.choice._replace(user_skills=False))
        self.assertNotIn("--skill", log["ran"])

    def test_tab_path_and_wrapper_environment(self):
        script = self.put(self.bin, "tell", f'#!{sys.executable}\nimport json, os, sys\n'
                          'print(json.dumps([sys.argv[1:], *(os.environ[k] for k in '
                          '("PATH", "COS_HARNESS", "COS_ROLE", "COS_INITIATIVE", "SHOP_ENV"))]))\n')
        script.chmod(0o700)
        argv = harness.wrap(["env", f"PATH={self.bin}", "SHOP_ENV=local", "tell", "a space", "--help"],
                            self.choice, "shop")
        env = {**self.env, "PATH": os.defpath}
        p = subprocess.run(argv, env=env, cwd=self.folder, capture_output=True, text=True, timeout=10)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(p.stdout), [["a space", "--help"],
                         os.pathsep.join([str(STAND_IN.parent), str(self.bin)]), "pi", "agent", "shop", "local"])
