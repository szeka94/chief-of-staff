"""Exercise specialist jobs through the real hub and a stand-in Herdr."""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from hubtools import specialist_launch
from specialists import interface, manifest, store
from test_cos_mcp import ROOT, Base, cos_mcp, hub
from test_pi_harness import mark_pi

JOB = "2030-03-12-card"
TAB = "card-2030-03-12"  # a job's tab: the class, then the job without the class it repeats


class SpecialistLaunch(Base):
    def prepare(self, initiative="shop", *, folder="", setup=True):
        ref = store.HomeRef(initiative)
        self.cls = store.class_dir(self.home, "card")
        shutil.copytree(ROOT / "core" / "examples" / "specialists" / "card", self.cls)
        if not setup:
            toml = self.cls / "specialist.toml"
            toml.write_text(toml.read_text().replace('setup = "set-up-card"\n', ""))
        if folder:
            toml = self.cls / "specialist.toml"
            toml.write_text(toml.read_text().replace('path = ["bin"]', f'path = ["bin"]\nfolder = "{folder}"'))
            policy = json.loads((self.cls / "policy.json").read_text())
            policy["allow"].remove("Write(./**)")
            (self.cls / "policy.json").write_text(json.dumps(policy))
        cls = manifest.load(self.cls).specialist
        self.assertIsNotNone(cls)
        approved = {"by": "owner", "at": "2030-03-12", "attention": "card"}
        record = {"version": 1, "class": "card", "state": "onboarded", "approved": approved}
        (self.cls / "onboarding.json").write_text(json.dumps({**record, "class_sha": cls.class_sha}), encoding="utf-8")
        folder = store.interface_dir(self.home, ref, "card")
        shutil.copytree(store.class_interface_sample(self.home, "card"), folder)
        checked = interface.load(self.home, ref, cls)
        self.assertFalse(checked.problems, checked.problems)
        path = store.instance_onboarding(self.home, ref, "card")
        path.write_text(
            json.dumps(
                {
                    **record,
                    "home": ref.label,
                    "task": "briefs/interface.md",
                    "check": {
                        "ok": True,
                        "class_sha": cls.class_sha,
                        "interface_sha": checked.interface_sha,
                    },
                }
            ),
            encoding="utf-8",
        )
        self.folder_job = store.job_dir(self.home, ref, "card", JOB)
        self.folder_job.mkdir(parents=True)
        (self.folder_job / "brief.md").write_text("Make a card.", encoding="utf-8")
        (self.folder_job / "words.md").write_text("Welcome, Ann!", encoding="utf-8")
        self.manager = self.hub(self.home, "t1")
        self.im = self.hub(self.shop, "t2")
        self.addCleanup(mock.patch.stopall)
        mock.patch.object(cos_mcp.cos_cli, "pass_channels_warning", return_value="passed").start()

    def inputs(self):
        (self.folder_job / "inputs.toml").write_text('[inputs]\nto = "Ann"\nmessage = "words.md"\n', encoding="utf-8")

    def test_refusals(self):
        self.prepare()
        with self.assertRaisesRegex(cos_mcp.Refused, "unavailable for blog"):
            self.manager.open_agent("blog", specialist="card", job=JOB)
        with self.assertRaisesRegex(cos_mcp.Refused, "needs input 'to'"):
            self.im.open_agent("shop", specialist="card", job=JOB)
        self.inputs()
        (self.cls / "mission.md").write_text("A changed mission.", encoding="utf-8")
        with self.assertRaisesRegex(cos_mcp.Refused, "class changed"):
            self.im.open_agent("shop", specialist="card", job=JOB)
        self.assertEqual(self.herdr.calls, [])

    def test_broken_interface_and_status(self):
        self.prepare()
        self.inputs()
        (self.folder_job.parents[1] / "interface" / "brand" / "brand.toml").unlink()
        with self.assertRaisesRegex(cos_mcp.Refused, "brand/brand.toml.*briefs/interface.md"):
            self.im.open_agent("shop", specialist="card", job=JOB)
        self.assertIn("shop · specialists: card unavailable", self.im.status())
        self.assertEqual(self.herdr.calls, [])

    def test_initiative_launch_and_registration(self):
        self.prepare()
        self.inputs()
        req = specialist_launch.Request("shop", "", "card", JOB)
        output = specialist_launch.open_job(self.im, req, user_home=self.home, env={})
        self.assertIn("its id:", output)
        self.assertIn("shop · specialists: card ok", self.im.status())
        address = output.split("its id: ")[1]
        self.assertEqual(self.herdr.calls[-1][0], "tab.new")
        launch = self.herdr.calls[-1][1]
        self.assertEqual(launch["name"], TAB)
        brief = self.folder_job / "brief.md"
        self.assertEqual(launch["task"], f"Job {JOB} (card): Make a card. Read {brief} and follow it.")
        argv = launch["argv"]
        self.assertIn("--strict-mcp-config", argv)
        assembled = self.spool.root / "assembly" / f"shop--{TAB}"
        self.assertTrue((assembled / ".claude" / "skills" / "write-card").is_dir())
        mission = (assembled / ".claude" / "agents" / "card.md").read_text(encoding="utf-8")
        self.assertIn("## When the work needs something running", mission)
        self.assertIn("shop's initiative manager with the cos `send` tool (to: \"shop\")", mission)
        settings = json.loads((assembled / "settings.json").read_text(encoding="utf-8"))
        self.assertIn("mcp__cos__send", settings["permissions"]["allow"])
        config = json.loads(next(a.split("=", 1)[1] for a in argv if a.startswith("--mcp-config=")))
        with mock.patch.dict(os.environ, config["mcpServers"]["cos"]["env"]):
            worker = cos_mcp.Hub.session(
                self.home, True, herdr=self.herdr, me=address, opened_by="t2", initiative="shop", spool=self.spool
            )
        worker.register()
        self.assertEqual(self.herdr.labels_of(address)["cos.job"], JOB)
        self.assertEqual(worker.directory().get(address).role, hub.SPECIALIST)
        self.assertEqual([a.id for a in worker.directory().visible_to(worker.whoami(worker.directory()))], ["t2"])
        worker.unregister()
        self.assertFalse(self.herdr.labels_of(address))
        record = json.loads((self.folder_job / "job.json").read_text(encoding="utf-8"))
        self.assertEqual((record["state"], record["opened_by"], record["harness"]), ("open", "t2", "claude"))

    def test_owner_launch(self):
        self.prepare("")
        self.inputs()
        (self.home / "manager.toml").write_text(
            '[specialists]\nlauncher = "claude"\n[mcp.notes-owner]\ncommand = "notes"\n'
            '[mcp.other]\ncommand = "other"\n',
            encoding="utf-8",
        )
        binding = store.interface_config(self.home, store.HomeRef.owner(), "card")
        binding.write_text('[mcp]\nnotes = "notes-owner"\n', encoding="utf-8")
        self.assertFalse((self.home / "words.md").exists())
        with self.assertRaisesRegex(cos_mcp.Refused, "only the manager"):
            self.im.open_agent(specialist="card", job=JOB)
        self.manager.call("open_agent", {"specialist": "card", "job": JOB})
        command, spec = self.herdr.calls[-1]
        self.assertEqual(command, "tab.new")
        self.assertEqual(spec["space"], f"sp-{hub.MANAGER_SPACE}")
        self.assertEqual(Path(spec["folder"]), self.home)
        self.assertEqual(spec["name"], TAB)
        assembled = self.spool.root / "assembly" / f"owner--{TAB}"
        mission = (assembled / ".claude" / "agents" / "card.md").read_text(encoding="utf-8")
        self.assertIn('ask the manager with the cos `send` tool (to: "manager")', mission)
        self.assertEqual(
            json.loads((assembled / "mcp.json").read_text(encoding="utf-8")),
            {"mcpServers": {"notes-owner": {"command": "notes"}}},
        )
        resume = {"role": "specialist", "session": "card", "folder": str(self.home)}
        with self.assertRaisesRegex(ValueError, "needs its job launch"):
            cos_mcp.attention.resume_argv(self.home, resume)

    def test_pi_launch_uses_exact_assembly(self):
        self.prepare()
        self.inputs()
        adapter = self.home / "adapter.ts"
        adapter.touch()
        (self.home / "manager.toml").write_text(
            f'[harness]\nagent = "pi"\n[pi]\nmodel_agent = "acme/light"\nadapter = "{adapter}"\n', encoding="utf-8"
        )
        notes = self.shop / "initiative.toml"
        notes.write_text(notes.read_text(encoding="utf-8").replace('"sh -l"', '"claude"'), encoding="utf-8")
        mark_pi(self.herdr)
        self.im.open_agent("shop", specialist="card", job=JOB)
        program = self.herdr.tab_argv("shop", TAB)
        result = subprocess.run(
            program,
            cwd=self.folder,
            check=True,
            capture_output=True,
            text=True,
            timeout=10,
            env={
                "HOME": str(self.home),
                "COS_HUB_DIR": str(self.spool.root),
                "COS_HARNESS_PROBE": "1",
                "HC_TERMINAL_ID": "t7",
                "PATH": os.pathsep.join([str(Path(sys.executable).parent), os.defpath]),
            },
        )
        args = json.loads(result.stdout)["ran"]
        self.assertIn("--no-skills", args)
        self.assertEqual(args.count("--skill"), 1)
        self.assertIn(str(self.spool.root / "assembly" / f"shop--{TAB}" / ".claude" / "skills"), args)
        resume = {"role": "specialist", "initiative": "shop", "session": "card", "folder": str(self.folder)}
        with self.assertRaisesRegex(ValueError, "needs its job launch"):
            cos_mcp.attention.resume_argv(self.home, resume)

    def test_launch_rechecks_and_assembles_only_bound_servers(self):
        self.prepare()
        self.inputs()
        ini = self.shop / "initiative.toml"
        with ini.open("a", encoding="utf-8") as config:
            config.write('\n[mcp.notes-shop]\ncommand = "notes"\n[mcp.other]\ncommand = "other"\n')
        target = store.interface_config(self.home, store.HomeRef.for_initiative("shop"), "card")
        target.write_text('[mcp]\nnotes = "notes-shop"\n', encoding="utf-8")
        self.im.open_agent("shop", specialist="card", job=JOB)
        assembled = self.spool.root / "assembly" / f"shop--{TAB}"
        self.assertEqual(
            json.loads((assembled / "mcp.json").read_text(encoding="utf-8")),
            {
                "mcpServers": {"notes-shop": {"command": "notes"}},
            },
        )
        settings = json.loads((assembled / "settings.json").read_text(encoding="utf-8"))
        self.assertEqual(settings["env"]["COS_SPECIALIST_HOME"], "shop")
        self.assertIn("mcp__claude_ai_*", settings["permissions"]["deny"])

    def test_without_a_job_a_new_one_asks_for_its_inputs(self):
        self.prepare()
        day = specialist_launch.datetime.fromtimestamp(self.t[0], specialist_launch.timezone.utc).date()
        output = self.im.open_agent("shop", specialist="card", task="A card for the shop's opening.")
        made = f"{day.isoformat()}-card"
        self.assertIn(f"job: {made}", output)
        job_folder = store.job_dir(self.home, store.HomeRef("shop"), "card", made)
        brief = (job_folder / "brief.md").read_text(encoding="utf-8")
        self.assertTrue(brief.startswith("A card for the shop's opening.\n"))
        self.assertIn("- to (text, required): Who the card is for.", brief)
        self.assertIn("- message (file, required)", brief)
        self.assertFalse((job_folder / "inputs.toml").exists())
        command, launch = self.herdr.calls[-1]
        self.assertEqual((command, launch["name"]), ("tab.new", f"card-{day.isoformat()}"))
        self.assertEqual(
            launch["task"],
            f"Job {made} (card): A card for the shop's opening. Read {job_folder / 'brief.md'} and follow it.",
        )
        self.assertEqual(json.loads((job_folder / "job.json").read_text())["opened_by"], "t2")
        self.manager.open_agent("shop", specialist="card")
        brief = (job_folder.with_name(f"{made}-2") / "brief.md").read_text(encoding="utf-8")
        self.assertIn("The owner opened this job from the Specialists list", brief)
        launch = self.herdr.calls[-1][1]
        self.assertEqual(launch["name"], f"card-{day.isoformat()}-2")
        self.assertTrue(launch["task"].startswith(f"Job {made}-2 (card): not given yet; ask the owner what it is for."))
        with self.assertRaisesRegex(cos_mcp.Refused, "give specialist"):
            self.im.open_agent("shop", specialist="card", resume="")

    def test_a_launch_that_does_not_happen_leaves_no_job(self):
        self.prepare()
        jobs = store.jobs_dir(self.home, store.HomeRef("shop"), "card")
        before = sorted(jobs.iterdir())
        with self.assertRaisesRegex(cos_mcp.Refused, "cannot be manager"):
            self.im.open_agent("shop", "manager", specialist="card")
        self.assertEqual(sorted(jobs.iterdir()), before)
        self.assertEqual(self.herdr.calls, [])

    def test_a_class_with_its_own_folder_runs_plain_claude_with_the_home_env(self):
        (self.folder / "tool").mkdir()
        notes = self.shop / "initiative.toml"
        notes.write_text(
            notes.read_text(encoding="utf-8") + '\n[env]\nSHOP_MODE = "local"\n',
            encoding="utf-8",
        )
        self.prepare(folder="tool")
        self.inputs()
        self.im.open_agent("shop", specialist="card", job=JOB)
        launch = self.herdr.calls[-1][1]
        self.assertEqual(Path(launch["folder"]), (self.folder / "tool").resolve())
        argv = launch["argv"]
        self.assertNotIn("sh", argv, "the home's launcher (sh -l) is not used")
        self.assertIn("claude", argv)
        self.assertIn("SHOP_MODE=local", argv)

    def test_setup_opens_a_tab_that_writes_only_the_home_s_interface(self):
        self.prepare()
        output = self.im.open_agent("shop", specialist="card", setup=True)
        self.assertIn("Setting up card for shop in tab card-setup", output)
        command, launch = self.herdr.calls[-1]
        self.assertEqual((command, launch["name"]), ("tab.new", "card-setup"))
        self.assertEqual(Path(launch["folder"]), self.folder.resolve(), "a class without a folder: the home's")
        interface = store.interface_dir(self.home, store.HomeRef("shop"), "card")
        self.assertTrue(interface.is_dir())
        self.assertTrue(launch["task"].startswith("Set up: write shop's card interface, nothing else."))
        self.assertIn(str(interface), launch["task"])
        self.assertIn("set-up-card", launch["task"])
        argv = launch["argv"]
        self.assertNotIn("sh", argv, "the home's launcher is not used: its own settings could widen the policy")
        self.assertIn("claude", argv)
        self.assertIn("--strict-mcp-config", argv)
        assembled = self.spool.root / "assembly" / "shop--card-setup"
        self.assertEqual(
            (assembled / ".claude" / "skills" / "set-up-card").resolve(),
            (self.cls / "skills" / "set-up-card").resolve(),
        )
        settings = json.loads((assembled / "settings.json").read_text(encoding="utf-8"))
        allow = settings["permissions"]["allow"]
        self.assertIn("mcp__cos__send", allow, "it asks its initiative manager without a prompt")
        self.assertIn(f"Edit(/{interface}/**)", allow)
        self.assertIn(f"Write(/{interface}/**)", allow)
        self.assertTrue(any(rule.startswith("Bash(python3 ") and rule.endswith(" check card shop)") for rule in allow))
        self.assertNotIn("Write", allow)
        deny = settings["permissions"]["deny"]
        for rule in ("mcp__claude_ai_*", "WebFetch", "WebSearch", "Bash(git push *)", "Bash(gh *)"):
            self.assertIn(rule, deny)
        for command in ("curl", "wget", "ssh", "scp", "nc"):
            self.assertIn(f"Bash({command} *)", deny)
        self.assertEqual(settings["permissions"]["defaultMode"], "default")
        self.assertEqual(argv[argv.index("--permission-mode") + 1], "default", "not auto: the owner decides the rest")
        (entry,) = settings["hooks"]["PreToolUse"]
        self.assertEqual(entry["matcher"], "^(Edit|Write|MultiEdit|NotebookEdit)$")
        (gate,) = entry["hooks"]
        script, where = shlex.split(gate["command"])[1:]
        self.assertTrue(script.endswith("core/bin/setup-gate.py") and Path(script).is_file())
        self.assertEqual(where, str(interface))

    def test_setup_is_the_real_specialist_with_its_class_s_mission_and_skills(self):
        self.prepare()
        self.im.open_agent("shop", specialist="card", setup=True)
        argv = self.herdr.calls[-1][1]["argv"]
        interface = store.interface_dir(self.home, store.HomeRef("shop"), "card")
        assembled = self.spool.root / "assembly" / "shop--card-setup"
        skills = sorted(p.name for p in (assembled / ".claude" / "skills").iterdir())
        self.assertEqual(skills, ["set-up-card", "write-card"], "every skill of its class")
        settings = json.loads((assembled / "settings.json").read_text(encoding="utf-8"))
        self.assertEqual(settings["agent"], "card", "with its class's mission")
        mission = (assembled / ".claude" / "agents" / "card.md").read_text(encoding="utf-8")
        self.assertIn(f"Interface: `{interface}`", mission)
        self.assertIn("## When the work needs something running", mission)
        self.assertIn(f"--settings={assembled / 'settings.json'}", argv)
        self.assertIn(f"--add-dir={interface}", argv)

    def test_setup_of_a_class_with_a_folder_starts_there_like_its_jobs(self):
        tool = self.folder / "tool"
        (tool / ".claude" / "skills" / "cut").mkdir(parents=True)
        notes = self.shop / "initiative.toml"
        notes.write_text(notes.read_text(encoding="utf-8") + '\n[env]\nSHOP_MODE = "local"\n', encoding="utf-8")
        self.prepare(folder="tool")
        self.im.open_agent("shop", specialist="card", setup=True)
        setup = self.herdr.calls[-1][1]
        self.assertEqual(Path(setup["folder"]), tool.resolve(), "its tool's own CLAUDE.md and skills load there")
        self.assertIn(f"(its folder: {self.folder})", setup["task"], "it still learns the home from the home's folder")
        argv = setup["argv"]
        self.assertIn("SHOP_MODE=local", argv)
        path = next(a for a in argv if a.startswith("PATH="))
        self.assertIn(str(self.cls / "bin"), path, "with its class's tools, as a job has")
        self.inputs()
        self.im.open_agent("shop", specialist="card", job=JOB)
        self.assertEqual(Path(self.herdr.calls[-1][1]["folder"]), tool.resolve())

    def test_pi_job_of_a_class_with_a_folder_loads_the_tool_s_skills(self):
        tool = self.folder / "tool"
        (tool / ".claude" / "skills" / "cut").mkdir(parents=True)
        self.prepare(folder="tool")
        self.inputs()
        adapter = self.home / "adapter.ts"
        adapter.touch()
        (self.home / "manager.toml").write_text(
            f'[harness]\nagent = "pi"\n[pi]\nmodel_agent = "acme/light"\nadapter = "{adapter}"\n', encoding="utf-8"
        )
        mark_pi(self.herdr)
        self.im.open_agent("shop", specialist="card", job=JOB)
        result = subprocess.run(
            self.herdr.tab_argv("shop", TAB),
            cwd=tool,
            check=True,
            capture_output=True,
            text=True,
            timeout=10,
            env={
                "HOME": str(self.home),
                "COS_HUB_DIR": str(self.spool.root),
                "COS_HARNESS_PROBE": "1",
                "HC_TERMINAL_ID": "t7",
                "PATH": os.pathsep.join([str(Path(sys.executable).parent), os.defpath]),
            },
        )
        args = json.loads(result.stdout)["ran"]
        self.assertIn("--no-skills", args)
        self.assertIn(str(tool.resolve() / ".claude" / "skills"), args)

    def test_setup_refusals(self):
        self.prepare(setup=False)
        with self.assertRaisesRegex(cos_mcp.Refused, "ships no setup skill"):
            self.manager.open_agent("shop", specialist="card", setup=True)
        with self.assertRaisesRegex(cos_mcp.Refused, "only the manager"):
            self.im.open_agent(specialist="card", setup=True)
        with self.assertRaisesRegex(cos_mcp.Refused, "takes only specialist and initiative"):
            self.im.open_agent("shop", specialist="card", setup=True, task="go")
        (self.cls / "mission.md").write_text("A changed mission.", encoding="utf-8")
        with self.assertRaisesRegex(cos_mcp.Refused, "class changed"):
            self.im.open_agent("shop", specialist="card", setup=True)
        self.assertEqual(self.herdr.calls, [])
