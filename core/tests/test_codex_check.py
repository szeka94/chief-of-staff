"""A Codex worker compared with a Claude worker, by what a stand-in Codex says it loads."""

from __future__ import annotations

import json
import os
import socket
import sys
import tempfile
import time
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "sources"))

import codex_parity

import codex_ask
import codex_check
import launcher_servers
from codex_check import Given
from launcher_servers import Listed

CODEX = """#!{python}
import json, sys
answers = json.load(open("{answers}"))
for line in sys.stdin:
    said = json.loads(line)
    if "id" not in said:
        continue
    print(json.dumps({{"method": "something/happened"}}))
    page = answers[said["method"]]
    if isinstance(page, list):
        page = page[1 if said["params"].get("cursor") else 0]
    key = "error" if "message" in page else "result"
    print(json.dumps({{"id": said["id"], key: page}}), flush=True)
"""


class Compared(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()

    def skill(self, root: str, name: str, text: str = "a") -> Path:
        path = self.home / root / name / "SKILL.md"
        path.parent.mkdir(parents=True)
        path.write_text(text)
        return path

    def test_skills_by_name_and_content(self):
        for name in ("ship", "own", "gone", "bad"):
            self.skill("repo/.claude/skills", name)
        self.skill(".claude/skills", "own", "the user's")
        self.skill(".claude/skills/synced/account", "docs")
        ship, own = self.skill("codex/project", "ship"), self.home / ".claude/skills/own/SKILL.md"
        docs, extra = self.home / ".claude/skills/synced/account/docs/SKILL.md", self.skill("codex/project", "extra")
        claude = codex_check.claude_skills(self.home / "repo", self.home, self.home / "copy")
        self.assertEqual(sorted(claude), ["bad", "docs", "gone", "own", "ship"])
        errors = {str(self.home / "codex/project/bad/SKILL.md"): "no description"}
        fine, wrong = codex_check.skills(claude, codex_ask.Loaded([ship, own, docs, docs, extra], errors, {}))
        self.assertEqual(fine, ["Skills: 3 the same as Claude Code: docs, own, ship."])
        self.assertEqual(
            wrong,
            [
                "skills only Claude has: bad (no description), gone",
                "skills only Codex has: extra",
                "skills Codex shows twice: docs",
            ],
        )
        (ship.parent / "more.md").write_text("changed")
        _, wrong = codex_check.skills({"ship": claude["ship"]}, codex_ask.Loaded([ship], {}, {}))
        self.assertEqual(wrong, ["skills with other content in Codex: ship"])

    def test_only_what_each_offers_by_itself_counts(self):
        self.skill("repo/.claude/skills", "cut", "---\ndisable-model-invocation: true\n---\n")
        self.skill("repo/.claude/skills", "show")
        self.skill("repo/.claude/commands", "demo").rename(self.home / "repo/.claude/commands/demo.md")
        claude = codex_check.claude_skills(self.home / "repo", self.home, self.home / "copy")
        self.assertEqual(sorted(claude), ["demo", "show"])
        shown = self.skill("codex/project", "show")
        (shown.parent / "agents").mkdir()
        (shown.parent / "agents/openai.yaml").write_text("policy:\n  allow_implicit_invocation: false\n")
        _, wrong = codex_check.skills(claude, codex_ask.Loaded([shown], {}, {}))
        self.assertEqual(wrong, ["skills only Claude has: demo, show"])

    def test_a_link_in_the_project_leads_nowhere(self):
        secret = self.skill("elsewhere", "secret", "KEY")
        skills = self.home / "repo/.claude/skills"
        skills.mkdir(parents=True)
        (skills / "ship").symlink_to(secret.parent)
        self.assertEqual(codex_check.claude_skills(self.home / "repo", self.home, self.home / "copy"), {})

    def test_a_name_adds_no_line(self):
        _, wrong = codex_check.skills({"a\nWRONG: b": self.home}, codex_ask.Loaded([], {}, {}))
        self.assertEqual(wrong, ["skills only Claude has: 'a\\nWRONG: b'"])

    def test_servers_by_what_the_list_says(self):
        local = {"url": "http://localhost:1/mcp"}
        found = dict.fromkeys(("board", "db", "down", "new", "board-prod", "moved"), local)
        at = local["url"]
        lists = {
            "board": Listed("local", at, ["read", "write", "gone", "lost"], ["search"]),
            "db": Listed("", "", [], []),
            "down": Listed("local", at, ["read"], []),
            "old": Listed("local", at, ["read"], []),
            "moved": Listed("local", "http://localhost:2/mcp", ["read"], []),
        }
        read = {"annotations": {"readOnlyHint": True}}
        offered = [{"name": "read", **read}, {"name": "lost", **read}, {"name": "write"}, {"name": "search"}]
        given = {"board": Given(offered, ["read", "search", "extra"]), "down": Given([], [])}
        with unittest.mock.patch.object(codex_check, "_switched_off", return_value=False):
            fine, wrong = codex_check.servers(found, lists, given)
        self.assertIn("board (local): 3 of 4 tools, the ones its list names.", fine)
        self.assertTrue(any(line.startswith("db: left out on purpose") for line in fine))
        self.assertTrue(any(line.startswith("board-prod: left out on purpose, production") for line in fine))
        self.assertEqual([line.split(":")[0] for line in wrong[1:]], [*["board"] * 4, "down", "new", "moved"])
        said = "\n".join(wrong)
        for part in (
            "lists old,",
            "doesn't have: gone",
            "checked): write",
            "doesn't load: lost",
            "not listed: extra",
            "did not start",
            "nobody decided",
            "refused, it is at 'http://localhost:1/mcp' now",
        ):
            self.assertIn(part, said)

    def test_a_local_server_that_is_off_is_not_wrong(self):
        def said(server: dict) -> tuple[list[str], list[str]]:
            lists = {"db": Listed("local", launcher_servers.where(server), ["read"], [])}
            return codex_check.servers({"db": server}, lists, {"db": Given([], [])})

        with socket.create_server(("127.0.0.1", 0)) as listening:
            found = {"url": f"http://127.0.0.1:{listening.getsockname()[1]}/mcp"}
            self.assertIn("did not start", said(found)[1][0])
        self.assertEqual(said(found), (["db: not running now, for Claude neither."], []))
        self.assertIn("did not start", said({"command": "x"})[1][0])

    def ask(self, **answers) -> codex_ask.Loaded:
        base = {"initialize": {}, "skills/list": {"data": []}, "mcpServerStatus/list": {"data": []}}
        (self.home / "answers").write_text(json.dumps(base | answers))
        codex = self.home / "codex"
        codex.write_text(CODEX.format(python=sys.executable, answers=self.home / "answers"))
        codex.chmod(0o755)
        return codex_ask.loaded([str(codex)], self.home, os.environ, time.monotonic)

    def test_what_codex_says_is_read_page_by_page(self):
        skills = [{"path": "/a/ship/SKILL.md"}, {"path": "/a/off/SKILL.md", "enabled": False}]
        row = {"skills": skills, "errors": [{"path": "/a/bad/SKILL.md", "message": "no"}]}
        read, write = {"annotations": {"readOnlyHint": True}}, {"annotations": None}
        pages = [
            {"data": [{"name": "board", "tools": {"read": read, "write": write}}], "nextCursor": "2"},
            {"data": [{"name": "db", "tools": {}}]},
        ]
        said = self.ask(**{"skills/list": {"data": [row]}, "mcpServerStatus/list": pages})
        self.assertEqual(said.skills, [Path("/a/ship/SKILL.md")])
        self.assertEqual(said.errors, {"/a/bad/SKILL.md": "no"})
        self.assertEqual(said.servers, {"board": ["read", "write"], "db": []})

    def test_a_codex_that_does_not_answer_is_an_error(self):
        with self.assertRaisesRegex(ValueError, "refused skills/list"):
            self.ask(**{"skills/list": {"message": "unknown"}})
        with self.assertRaisesRegex(ValueError, "doesn't know"):
            self.ask(**{"skills/list": {}})
        with self.assertRaisesRegex(ValueError, "ended before"):
            codex_ask.loaded(["true"], self.home, os.environ, time.monotonic)


class Daily(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.home = self.root / "manager/initiatives/shop"
        self.home.mkdir(parents=True)
        (self.home / "manager.toml").write_text(
            f'[instance]\nkind = "initiative"\ninitiative = "shop"\nparent = "{self.root / "manager"}"\n'
        )
        for name, value in (("HOME", str(self.root)),):
            patched = unittest.mock.patch.dict(os.environ, {name: value})
            patched.start()
            self.addCleanup(patched.stop)
        self.now, self.started, self.memory = 1e9, [], {}
        self.source = codex_parity.CodexParity()
        self.source.home, self.source.clock = self.home, lambda: self.now
        self.source.start = lambda root, name: self.started.append((root, name))

    def poll(self) -> list[str]:
        return [f"{s.level} {s.text}" for s in self.source.poll(self.memory)]

    def found(self, wrong=(), offered=None):
        path = codex_check.result(self.root, "shop")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"when": self.now, "fine": [], "wrong": list(wrong), "offered": offered or {}}))

    def test_once_a_day_and_only_what_is_new(self):
        self.assertEqual((self.poll(), self.started), ([], []))  # no Codex worker, no list
        (self.home / launcher_servers.LIST).write_text("")
        self.poll()
        self.now += 600
        self.found(["a skill is missing"], {"board": ["read"]})
        self.assertEqual(self.poll(), ["important a skill is missing"])
        self.assertEqual((self.poll(), len(self.started)), ([], 1))
        for days, offered, says in (
            (1, {"board": ["read", "write"]}, ["info board: new tools: write"]),
            (1, {"board": []}, []),
            (1, {"board": ["read", "write"]}, []),
            (5, {}, ["important a skill is missing"]),
        ):
            self.now += days * 86400 + 1
            self.assertEqual(self.poll(), [])
            self.found(["a skill is missing"], offered)
            self.assertEqual(self.poll(), says)
        self.assertEqual(self.started[-1], (self.root / "manager", "shop"))

    def test_a_check_that_died_is_said_once(self):
        (self.home / launcher_servers.LIST).write_text("")
        self.poll()
        self.now += 3601
        self.assertEqual(self.poll(), ["important the check started but left no result"])
        self.assertEqual(self.poll(), [])


if __name__ == "__main__":
    unittest.main()
