"""The boards the owner approved: a changed one asks, and what is claimed twice is named."""

from __future__ import annotations

import io
import json
import sys
import time
from argparse import ArgumentParser
from pathlib import Path
from unittest import main
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import board
import boards
import test_board
from checks import boards_approved
from commands import board as command
from watch import load_sources

CORE = Path(__file__).resolve().parents[1]


class ElsewhereTests(test_board.unittest.TestCase):
    named = test_board.BOARD._replace(names=("SHOP", "Web Shop"))

    def said(self, tool: str, found: board.Board | None = None, **args: object) -> str:
        call = {"project_id": "SHOP", **args}
        answer = board.decide(found or self.named, "shop", f"mcp__plane__{tool}", call)
        assert answer is not None
        return answer.decision

    def test_another_projects_number_on_its_own_project_asks(self) -> None:
        for tool, args in (
            ("workitem", {"action": "update", "workitem_id": "BLOG-12"}),
            ("workitem", {"action": "update", "workitem_id": "SHOP-1", "parent": "blog-12"}),
            ("workitem", {"action": "bulk_update", "update_items": [{"id": "x", "parent": "BLOG-1"}]}),
            ("workitem", {"action": "bulk_update", "update_items": [{"id": "BLOG-1", "name": "x"}]}),
            ("workitem", {"action": "bulk_update", "update_items": '[{"id": "BLOG-1"}]'}),
            ("workitem", {"action": "bulk_update", "update_items": json.dumps(json.dumps('[{"id": "BLOG-1"}]'))}),
            ("workitem", {"action": "bulk_update", "options": {"rows": [{"fields": {"workitem_id": ["BLOG-1"]}}]}}),
            ("workitem", {"action": "bulk_create", "items": [{"name": "x", "project_id": "BLOG"}]}),
            ("workitem", {"action": "bulk_update", "update_items": "[" * 20000 + "]" * 20000}),
            ("workitem_relation", {"action": "create", "workitem_id": "SHOP-1", "workitem_ids": ["SHOP-2", "BLOG-1"]}),
            ("cycle", {"action": "manage_workitems", "cycle_id": "Sprint-24", "add_ids": "SHOP-1 BLOG-12"}),
            ("module", {"action": "manage_workitems", "remove_ids": '["BLOG-12"]'}),
            ("intake", {"action": "update", "duplicate_to": "BLOG-3"}),
            ("initiative", {"action": "update", "project_ids": "SHOP,BLOG"}),
            ("project", {"action": "create", "name": "New", "identifier": "NEW"}),
            ("create_project", {"name": "New"}),
        ):
            with self.subTest(tool, args=args):
                self.assertEqual(self.said(tool, **args), "ask")

    def test_its_own_numbers_ids_names_and_text_do_not(self) -> None:
        ident = "46ce02a4-8862-45c9-8b6e-62da9e56a31c"
        for tool, args in (
            ("workitem", {"action": "update", "workitem_id": "shop-12", "parent": None}),
            ("workitem", {"action": "update", "workitem_id": ident, "description_html": "see BLOG-12, UTF-8"}),
            ("workitem", {"action": "create", "name": "BLOG-12", "cycle_id": "Sprint-24", "labels": ["P-1"]}),
            ("cycle", {"action": "manage_workitems", "add_ids": f"SHOP-1,{ident}"}),
            ("workitem", {"action": "bulk_update", "update_items": [{"id": "SHOP-1", "name": "as BLOG-1"}]}),
            ("workitem", {"action": "bulk_create", "items": [{"name": "[BLOG-1] {x", "project_id": "Web Shop"}]}),
            ("workitem", {"action": "retrieve", "workitem_id": "BLOG-12"}),
            ("project", {"action": "update", "description": "New"}),
            ("initiative", {"action": "update", "project_ids": "Web Shop, SHOP"}),
        ):
            with self.subTest(tool, args=args):
                self.assertEqual(self.said(tool, **args), "allow")
        bare = {"action": "update", "project_id": test_board.SHOP, "workitem_id": "SHOP-1"}
        self.assertEqual(self.said("workitem", test_board.BOARD, **bare), "allow")  # no names: can't be told

    def test_only_the_letters_a_to_z_lose_their_capitals(self) -> None:
        self.assertEqual(self.said("workitem", action="update", project_id="sHoP"), "allow")
        for other in ("\u017fHOP", "\uff33HOP"):
            self.assertEqual(self.said("workitem", action="update", project_id=other), "ask")


class ApprovedTests(test_board.HomeCase):
    def names(self, *names: str, initiative: str = "shop", project: str = test_board.SHOP) -> None:
        folder = self.home / "initiatives" / initiative
        folder.mkdir(exist_ok=True)
        (folder / "initiative.toml").write_text(
            f'folder = "{self.repo}"\n[parts.agent]\nlauncher = "sh"\n[board]\ntools = ["mcp__plane__*"]\n'
            f'project = "{project}"\nnames = {list(names)}\n'
        )

    def write(self, project: str = test_board.SHOP) -> str:
        return self.answer(self.ini, self.repo, "update", project)

    def test_a_changed_board_gives_nothing_until_it_is_approved(self) -> None:
        self.names("SHOP")
        self.assertEqual(self.write(), "allow")  # no record yet: as before
        boards.approve(self.home)
        self.assertEqual((self.write("SHOP"), boards.problems(self.home)), ("allow", {}))
        self.names("BLOG", "SHOP")
        self.assertEqual((self.write("BLOG"), self.write("SHOP")), ("ask", "ask"))
        (line,) = boards_approved.problems(self.home)
        self.assertTrue(line.startswith(f"{self.ini / 'initiative.toml'}: "), line)
        self.assertIn("changed since it was approved: now names ['BLOG', 'SHOP']", line)
        self.names("SHOP", initiative="new", project="p-new")
        self.assertIn("never approved", " ".join(boards.problems(self.home)["new"]))
        boards.approve(self.home)
        self.assertEqual(self.write("BLOG"), "allow")
        for broken in ("{", "[]"):
            (self.home / boards.FILE).write_text(broken)
            self.assertEqual(self.write(), "ask")
        (self.home / boards.FILE).unlink()  # it existed, so nothing is allowed without it
        self.assertEqual(self.write(), "ask")
        self.assertIn("is gone", " ".join(boards.problems(self.home)["shop"]))

    def test_a_board_that_is_gone_asks_for_the_approved_ones_writes(self) -> None:
        self.names("SHOP")
        path = self.ini / "initiative.toml"
        whole = path.read_text()
        bare = whole.split("[board]")[0]
        path.write_text(bare)
        self.assertIsNone(self.write())  # never approved: no opinion, as before
        path.write_text(whole)
        boards.approve(self.home)
        for text in (bare, bare.replace(str(self.repo), str(self.home)), "x = ", "x = " + "[" * 20000, None):
            path.unlink(missing_ok=True)
            if text is not None:
                path.write_text(text)
            for home, cwd in ((self.ini, Path("/")), (self.home, self.repo)):
                with self.subTest(text=str(text)[:20], home=home.name):
                    self.assertEqual(self.answer(home, cwd, "update"), "ask")
                    self.assertEqual(self.answer(home, cwd, "delete"), "ask")
                    self.assertIsNone(self.answer(home, cwd, "list"))
        self.assertIn("is gone", boards.standing(self.home, "shop")[1])
        self.assertIsNone(boards.standing(self.home, "blog")[0])

    def test_a_changed_board_is_judged_by_the_approved_one(self) -> None:
        self.names("SHOP")
        boards.approve(self.home)
        path = self.ini / "initiative.toml"
        whole = path.read_text()
        call = {"action": "update", "project_id": "SHOP", "note": "list"}
        for text in (whole + 'action_arg = "note"\n', whole.replace("mcp__plane__*", "mcp__other__*")):
            path.write_text(text)
            out = test_board.cli.answer(self.ini, {"tool_name": test_board.TOOL, "tool_input": call, "cwd": "/"})
            self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "ask")
            for action, project in (("delete", "SHOP"), ("update", "BLOG")):
                self.assertEqual(self.answer(self.ini, self.repo, action, project), "ask")
            self.assertIsNone(self.answer(self.ini, self.repo, "list"))

    def bare(self, name: str, *places: Path | str) -> None:
        """Another initiative's file, with these folders and no board."""
        folder = self.home / "initiatives" / name
        folder.mkdir(exist_ok=True)
        found = json.dumps([str(place) for place in places[1:]])
        text = f'folder = {json.dumps(str(places[0]))}\nrepos = {found}\n[parts.agent]\nlauncher = "sh"\n'
        (folder / "initiative.toml").write_text(text)

    def test_an_approved_folder_stays_its_initiatives(self) -> None:
        self.names("SHOP")
        boards.approve(self.home)
        root = self.home.parent
        git = ["git", "-c", "user.name=Ann", "-c", "user.email=ann@example.invalid", "-C", str(self.repo)]
        for args in (["init", "-q"], ["commit", "-q", "--allow-empty", "-m", "x"]):
            test_board.subprocess.run([*git, *args], check=True)
        test_board.subprocess.run([*git, "worktree", "add", "-q", str(root / "trees" / "fix")], check=True)
        (root / "link").symlink_to(self.repo)
        (self.repo / "api").mkdir()
        for place in (self.repo, root / "link", self.repo / "api", root / "trees", root):
            self.bare("blog", self.home, place)
            for cwd in (self.repo, self.repo / "api", root / "trees" / "fix"):
                with self.subTest(place=place.name, cwd=cwd.name):
                    self.assertEqual(self.answer(self.home, cwd, "delete"), "ask")
                    self.assertEqual(self.answer(self.home, cwd, "update"), "allow")
            told = " ".join(boards.problems(self.home).get("blog", []))
            self.assertEqual("overlaps shop's approved folder" in told, place != root / "trees", told)
        (root / "loop").symlink_to(root / "loop")
        self.bare("blog", root / "loop", "a\0b")
        self.assertEqual(self.answer(self.home, self.repo, "update"), "allow")

    def hook(self, home: Path, tool: str = test_board.TOOL, **args: object) -> str:
        call = {"tool_name": tool, "tool_input": args, "cwd": str(self.repo)}
        out = io.StringIO()
        with patch.object(sys, "stdin", io.StringIO(json.dumps(call))), patch.object(sys, "stdout", out):
            self.assertEqual(test_board.cli.hook(home), 0)
        return json.loads(out.getvalue())["hookSpecificOutput"]["permissionDecision"] if out.getvalue() else ""

    def test_when_the_gate_fails_a_write_asks(self) -> None:
        self.names("SHOP")
        with patch.object(test_board.cli, "answer", side_effect=RuntimeError("x")):
            self.assertEqual(self.hook(self.ini, action="update"), "")  # nothing approved: as before
            boards.approve(self.home)
            for home in (self.ini, self.home):
                self.assertEqual((self.hook(home, action="update"), self.hook(home, action="delete")), ("ask", "ask"))
                self.assertEqual(self.hook(home, action="list"), "")
                self.assertEqual(self.hook(home, tool="mcp__cos__send", to="manager"), "")

    def test_the_record_and_a_board_gone_together_are_both_told(self) -> None:
        self.names("SHOP")
        boards.approve(self.home)
        (self.home / boards.FILE).unlink()
        self.bare("shop", self.repo)
        for home in (self.ini, self.home):
            self.assertEqual(self.answer(home, self.repo, "update"), "ask")
        source = next(one for one in load_sources(CORE / "sources") if one.name == "board_claims")
        source.home = self.home
        lines = source.poll({"record": "the approved one"})
        self.assertEqual([one.tag for one in lines], ["", "shop"])
        self.assertIn("[board] is gone", lines[1].text)

    def test_what_two_claim_is_named_for_both(self) -> None:
        self.names("SHOP")
        self.names("shop", initiative="blog", project="p-blog")
        found = boards.problems(self.home)
        self.assertEqual(found["shop"], ["[board] claims 'shop', and so does blog"])
        self.assertEqual(found["blog"], ["[board] claims 'shop', and so does shop"])
        self.assertEqual(self.run_command("approve")[0], 1)

    def run_command(self, *args: str, tty: bool = True, typed: str = "\n") -> tuple[int, str]:
        out, stdin = io.StringIO(), io.StringIO(typed)
        with patch.object(stdin, "isatty", lambda: tty), patch.object(sys, "stdin", stdin):
            parser = ArgumentParser()
            command.arguments(parser)
            code = command.run(parser.parse_args(args), CORE.parent, self.home, out, err=out)
        return code, out.getvalue()

    def test_only_enter_in_a_terminal_approves(self) -> None:
        self.names("SHOP")
        self.assertIn("SHOP", self.run_command()[1])
        self.assertEqual(self.run_command("approve", tty=False)[0], 1)
        self.assertIn("Left as it was", self.run_command("approve", typed="")[1])
        self.assertIsNone(boards.approved(self.home))
        self.assertIn("Approved.", self.run_command("approve")[1])
        self.assertEqual(boards.problems(self.home), {})

    def test_the_line_comes_at_once_and_then_daily(self) -> None:
        source = next(one for one in load_sources(CORE / "sources") if one.name == "board_claims")
        source.home, memory, now = self.home, {}, time.time()

        def said(minutes: float) -> list[tuple[str, str]]:
            with patch("time.time", return_value=now + minutes * 60):
                return [(one.level, one.tag) for one in source.poll(memory)]

        self.names("SHOP")
        self.assertEqual((said(0), said(5)), ([("info", "")], []))
        boards.approve(self.home)
        self.assertEqual((said(10), said(15)), ([("important", "")], []))  # the owner's own approval shows too
        self.names("SHOP", "BLOG")
        self.assertEqual((said(20), said(25)), ([("important", "shop")], []))
        self.assertEqual((said(1500), said(1505)), ([("important", "shop")], []))  # a day later
        boards.approve(self.home)  # by an agent, say: its [board] is fine now, and the file isn't
        self.assertEqual((said(1510), said(1515)), ([("important", "")], []))
        (self.home / boards.FILE).unlink()
        self.assertEqual((said(1520), said(1525)), ([("important", ""), ("important", "shop")], []))
        (self.home / boards.MARK).unlink()  # in another round than the record
        self.assertEqual((said(1530), said(1535)), ([("important", "")], []))
        self.assertEqual(said(9000), [("important", "")])
        source.home = self.ini
        self.assertEqual(said(9000), [])

    def test_a_file_that_cannot_be_read_hides_no_change(self) -> None:
        source = next(one for one in load_sources(CORE / "sources") if one.name == "board_claims")
        source.home, memory = self.home, {}
        self.names("SHOP")
        self.names("BLOG", initiative="blog", project="p-blog")
        boards.approve(self.home)
        self.assertEqual(source.poll(memory), [])
        for text in ("x = ", "x = " + "[" * 20000):
            with self.subTest(text=text[:6]):
                (self.home / "initiatives" / "blog" / "initiative.toml").write_text(text)
                self.names("SHOP", text)
                (self.home / boards.FILE).write_text('{"blog": {}}' + " " * len(text))  # forged meanwhile
                memory = {"record": "the approved one"}
                lines = source.poll(memory)
                self.assertEqual([one.tag for one in lines], ["", "blog", "shop"])
                self.assertIn("can't be read", lines[1].text)
                self.assertIn("blog: ", self.run_command()[1])
        kept = dict(memory)
        (self.home / boards.FILE).write_text("{ }")
        with patch.object(boards, "problems", side_effect=RuntimeError), self.assertRaises(RuntimeError):
            source.poll(memory)
        self.assertEqual(memory, kept)
        self.assertIn("changed", source.poll(memory)[0].text)


if __name__ == "__main__":
    main()
