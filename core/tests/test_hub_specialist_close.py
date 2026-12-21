"""Close and resume real hub specialist launches against a stand-in Herdr."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import test_hubtools_specialist_launch as fixture
from specialists import store
from test_cos_mcp import Base, cos_mcp, hub
from test_pi_harness import mark_pi
from test_specialists_job_close import SESSION

JOB, TAB = fixture.JOB, fixture.TAB


class SpecialistClose(Base):
    prepare = fixture.SpecialistLaunch.prepare
    inputs = fixture.SpecialistLaunch.inputs

    def start(self, initiative="shop", *, harness="claude"):
        env = patch.dict(os.environ, HOME=str(self.home))
        env.start()
        self.addCleanup(env.stop)
        self.prepare(initiative)
        self.inputs()
        if not initiative:
            (self.home / "manager.toml").write_text('[specialists]\nlauncher = "claude"\n', encoding="utf-8")
        if harness == "pi":
            self.pi_settings()
        self.opener = self.im if initiative else self.manager
        result = self.opener.open_agent(initiative, specialist="card", job=JOB)
        self.address = result.split("its id: ")[1]
        self.labels = {
            "cos": "1",
            "cos.role": "specialist",
            "cos.initiative": initiative,
            "cos.home": initiative or "owner",
            "cos.specialist": "card",
            "cos.job": JOB,
            "cos.session": SESSION,
        }
        self.herdr.label(self.address, self.labels)
        folder = self.folder if initiative else self.home
        self.herdr.cwd[self.address] = str(folder)
        if harness == "claude":
            self.native = (
                self.home / ".claude" / "projects" / re.sub(r"[^a-zA-Z0-9-]", "-", str(folder)) / f"{SESSION}.jsonl"
            )
        else:
            self.native = self.folder_job / "sessions" / f"2030_{SESSION}.jsonl"
        self.archived = store.job_transcripts(self.home, store.HomeRef(initiative), "card", JOB)
        self.native.parent.mkdir(parents=True, exist_ok=True)
        self.native.write_bytes(b"conversation\n")

    def pi_settings(self):
        adapter = self.home / "adapter.ts"
        adapter.touch()
        (self.home / "manager.toml").write_text(
            f'[harness]\nagent = "pi"\n[pi]\nmodel_agent = "acme/light"\nadapter = "{adapter}"\n',
            encoding="utf-8",
        )
        notes = self.shop / "initiative.toml"
        notes.write_text(notes.read_text(encoding="utf-8").replace('"sh -l"', '"claude"'), encoding="utf-8")
        mark_pi(self.herdr)

    def probe(self, argv):
        result = subprocess.run(
            argv,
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
        return json.loads(result.stdout)["ran"]

    def test_claude_closes_and_resumes_in_scope(self):
        self.start()
        manifest = self.spool.root / "assembly" / f"shop--{TAB}" / "manifest.json"
        launch_manifest = manifest.read_bytes()
        manifest.write_text("another launch", encoding="utf-8")
        out = self.im.call("close_agent", {"id": self.address})
        self.assertIn(f"job id: {JOB}", out)
        self.assertEqual((self.archived / self.native.name).read_bytes(), b"conversation\n")
        self.assertEqual((self.archived / "manifest.json").read_bytes(), launch_manifest)
        blog = self.home / "initiatives" / "blog"
        (blog / "manager.toml").write_text(
            f'[instance]\nkind = "initiative"\ninitiative = "blog"\nparent = "{self.home}"\n',
            encoding="utf-8",
        )
        with self.assertRaisesRegex(cos_mcp.Refused, "own initiative only"):
            self.hub(blog, "t5").open_agent("shop", specialist="card", resume=JOB)
        (self.folder_job / "brief.md").unlink()
        self.im.call("open_agent", {"initiative": "shop", "specialist": "card", "resume": JOB})
        command, spec = self.herdr.calls[-1]
        self.assertEqual(command, "tab.new")
        self.assertEqual(Path(spec["folder"]), self.folder)
        index = spec["argv"].index("--resume")
        self.assertEqual(spec["argv"][index + 1], SESSION)
        self.assertNotIn("task", spec)
        with self.assertRaisesRegex(cos_mcp.Refused, "is not closed"):
            self.im.open_agent("shop", specialist="card", resume=JOB)

    def test_owner_close_checks_idle_and_solo_and_resume_is_manager_only(self):
        self.start("")
        with self.assertRaisesRegex(cos_mcp.Refused, "outside shop"):
            self.im.close_agent(self.address)
        self.herdr.statuses[self.address] = "working"
        with self.assertRaisesRegex(cos_mcp.Refused, "is working"):
            self.manager.close_agent(self.address)
        tab = self.herdr.spaces[0]["tabs"][-1]
        other = {"terminal": "t90"}
        tab["terminals"].append(other)
        with self.assertRaisesRegex(cos_mcp.Refused, "alone in its tab"):
            self.manager.close_agent(self.address, force=True)
        tab["terminals"].remove(other)
        self.manager.close_agent(self.address, force=True)
        with self.assertRaisesRegex(cos_mcp.Refused, "only the manager"):
            self.im.open_agent(specialist="card", resume=JOB)
        self.manager.open_agent(specialist="card", resume=JOB)
        self.assertEqual(self.herdr.calls[-1][1]["space"], f"sp-{hub.MANAGER_SPACE}")

    def test_pi_uses_only_native_session_and_restores_position(self):
        self.start(harness="pi")
        native = self.probe(self.herdr.tab_argv("shop", TAB))
        self.assertEqual(native[native.index("--session-dir") + 1], str(self.native.parent))
        self.herdr.spaces[1]["tabs"].append(self.herdr._tab("card-notes"))
        self.im.close_agent(self.address)
        self.assertEqual((self.archived / self.native.name).read_bytes(), b"conversation\n")
        self.native.unlink()
        with self.assertRaisesRegex(cos_mcp.Refused, "original conversation was not found"):
            self.im.open_agent("shop", specialist="card", resume=JOB)
        self.native.write_bytes(b"conversation\n")
        self.im.open_agent("shop", specialist="card", resume=JOB)
        native = self.probe(self.herdr.tab_argv("shop", TAB))
        self.assertEqual(native[native.index("--session") + 1], str(self.native))
        self.assertNotIn("--session-id", native)
        self.assertEqual(self.herdr.tabs("shop")[-2:], [TAB, "card-notes"])

    def test_resume_refuses_overrides_and_changes_to_harness_or_folder(self):
        self.start()
        self.im.close_agent(self.address)
        args = {"initiative": "shop", "specialist": "card", "resume": JOB}
        for override, message in (
            ({"folder": "other"}, "does not take folder"),
            ({"task": "another brief"}, "omit job and task"),
        ):
            with self.subTest(override=override), self.assertRaisesRegex(cos_mcp.Refused, message):
                self.im.open_agent(**args, **override)
        notes = self.shop / "initiative.toml"
        original = notes.read_text(encoding="utf-8")
        notes.write_text(original.replace('"sh -l"', '"sh -l --fork-session"'), encoding="utf-8")
        with self.assertRaisesRegex(cos_mcp.Refused, "remove conversation options"):
            self.im.open_agent(**args)
        notes.write_text(original.replace(str(self.folder), str(self.home)), encoding="utf-8")
        with self.assertRaisesRegex(cos_mcp.Refused, "working folder does not match"):
            self.im.open_agent(**args)
        notes.write_text(original, encoding="utf-8")
        self.pi_settings()
        with self.assertRaisesRegex(cos_mcp.Refused, "selected harness does not match"):
            self.im.open_agent(**args)

    def test_resume_waits_for_old_tab_and_refuses_live_duplicate(self):
        self.start()
        old = self.herdr.spaces[1]["tabs"][-1]
        self.im.close_agent(self.address)
        self.herdr.spaces[1]["tabs"].append(old)
        with self.assertRaisesRegex(cos_mcp.Refused, "old tab is still closing"):
            self.im.open_agent("shop", specialist="card", resume=JOB)
        self.herdr.spaces[1]["tabs"].remove(old)
        self.herdr.label("t3", {"cos.session": SESSION})
        with self.assertRaisesRegex(cos_mcp.Refused, "conversation is already running"):
            self.im.open_agent("shop", specialist="card", resume=JOB)
