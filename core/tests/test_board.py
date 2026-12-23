"""An initiative's board: what board-gate.py lets its agents do there, and how it is wired."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import unittest
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

CORE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CORE / "lib"))

import board
import initiative

_spec = importlib.util.spec_from_file_location("board_gate_cli", CORE / "bin" / "board-gate.py")
assert _spec and _spec.loader
cli = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cli)

TOOL = "mcp__plane__workitem"
COMMENT = "mcp__plane__workitem_comment"
SHOP = "p-shop"
BOARD = board.Board(("mcp__plane__*",), SHOP)


def decide(tool: str, **args):
    found = board.decide(BOARD, "shop", tool, args)
    return found.decision if found else None


class DecideTests(unittest.TestCase):
    def test_own_board_writes_and_reads_are_allowed(self) -> None:
        for action in ("create", "update", "bulk_update", "archive", "manage_label", "list"):
            self.assertEqual(decide(TOOL, action=action, project_id=SHOP), "allow", action)
        self.assertEqual(decide(COMMENT, action="create", project_id=SHOP, comment_html="<p>hi</p>"), "allow")
        self.assertEqual(
            decide("mcp__plane__cycle", action="manage_workitems", project_id=SHOP, remove_ids="x"), "allow"
        )

    def test_its_short_and_full_name_are_its_own_too(self) -> None:
        named = BOARD._replace(names=("SHOP", "Web Shop"))
        for project, said in (
            *((own, "allow") for own in (SHOP, "SHOP", "shop", "Web Shop", "WEB SHOP", SHOP.upper())),
            *((other, "ask") for other in ("BLOG", "SHOP2", "SHO", "SHOP ", "Web", "shop web", "SHOP-12", "*", "", 1)),
            (["SHOP"], "ask"),
        ):
            with self.subTest(project):
                call = {"action": "update", "project_id": project}
                self.assertEqual(board.decide(named, "shop", TOOL, call).decision, said)
        self.assertEqual(decide(TOOL, action="update", project_id="SHOP"), "ask")  # not registered: another board
        call = {"action": "delete", "project_id": "SHOP"}
        self.assertEqual(board.decide(named, "shop", TOOL, call).decision, "ask")

    def test_deletes_ask_on_every_board(self) -> None:
        for action in ("delete", "bulk_delete", "delete_definition"):
            self.assertEqual(decide(TOOL, action=action, project_id=SHOP), "ask", action)
            self.assertEqual(decide(TOOL, action=action, project_id="p-blog"), "ask", action)
        self.assertEqual(decide("mcp__plane__delete_issue", project_id=SHOP), "ask")  # an action-less tool

    def test_writes_elsewhere_ask_reads_elsewhere_are_left_alone(self) -> None:
        self.assertEqual(decide(TOOL, action="update", project_id="p-blog"), "ask")
        self.assertEqual(decide("mcp__plane__state", action="create", name="Done"), "ask")  # workspace-wide
        self.assertIsNone(decide(TOOL, action="list", project_id="p-blog"))
        self.assertIsNone(decide(TOOL, action="search", query="login"))
        self.assertIsNone(decide("mcp__plane__get_pql_reference"))

    def test_a_call_that_says_nothing_to_do_is_refused_not_asked(self) -> None:
        for tool, args in (
            (TOOL, {}),
            (TOOL, {"action": ""}),
            (TOOL, {"action": None, "name": "Fix login"}),
            (TOOL, {"action": "  ", "project_id": "p-blog"}),
            ("mcp__plane__create_issue", {}),
            ("mcp__plane__get_member", {"action": " "}),
        ):
            with self.subTest(tool, args=args):
                self.assertEqual(decide(tool, **args), "deny")
        reason = board.decide(BOARD, "shop", TOOL, {}).reason
        for word in ("action", "project_id", SHOP, "ToolSearch"):
            self.assertIn(word, reason)
        # What may do something is still the owner's to allow, whatever the tool is called.
        for tool in ("create_issue", "invite_member", "duplicate_page"):
            self.assertEqual(decide(f"mcp__plane__{tool}", title="Fix login"), "ask")
        self.assertEqual(decide(TOOL, action="create"), "ask")
        self.assertEqual(decide("mcp__plane__empty_trash"), "ask")

    def test_other_tools_get_no_decision(self) -> None:
        self.assertIsNone(decide("mcp__mail__send_message", project_id=SHOP))
        self.assertIsNone(decide("Bash", command="rm -rf /"))

    def test_argument_names_are_the_boards(self) -> None:
        other = board.Board(("mcp__tracker__*",), "T", project_arg="team", action_arg="op")
        self.assertEqual(
            board.decide(other, "shop", "mcp__tracker__issue", {"op": "update", "team": "T"}).decision, "allow"
        )
        self.assertEqual(
            board.decide(other, "shop", "mcp__tracker__issue", {"op": "remove", "team": "T"}).decision, "ask"
        )


class ParseTests(unittest.TestCase):
    def test_a_good_table(self) -> None:
        found, problems = board.parse({"tools": ["mcp__plane__*"], "project": SHOP})
        self.assertEqual((found, problems), (BOARD, []))
        found, problems = board.parse({"tools": ["mcp__plane__*"], "project": SHOP, "names": ["SHOP", " Web Shop "]})
        self.assertEqual((found, problems), (BOARD._replace(names=("SHOP", "Web Shop")), []))

    def test_mistakes_are_named(self) -> None:
        for raw, word in (
            (["x"], "table"),
            ({"project": SHOP}, "board.tools"),
            ({"tools": ["Bash"], "project": SHOP}, "mcp__"),
            ({"tools": ["mcp__plane__*"]}, "board.project"),
            ({"tools": ["mcp__plane__*"], "project": SHOP, "names": "SHOP"}, "board.names"),
            ({"tools": ["mcp__plane__*"], "project": SHOP, "names": ["SHOP", ""]}, "board.names"),
            ({"tools": ["mcp__plane__*"], "project": SHOP, "team": "x"}, "unknown key"),
        ):
            found, problems = board.parse(raw)
            self.assertIsNone(found)
            self.assertTrue(any(word in p for p in problems), (raw, problems))


class HomeCase(unittest.TestCase):
    """A manager home with one initiative, shop, that has an initiative manager and a board."""

    def setUp(self) -> None:
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.home = root / "manager"
        self.repo = root / "src" / "shop"
        self.repo.mkdir(parents=True)
        self.ini = self.home / "initiatives" / "shop"
        (self.ini / ".claude").mkdir(parents=True)
        (self.home / "manager.toml").write_text("")
        (self.ini / "manager.toml").write_text(
            f'[instance]\nkind = "initiative"\ninitiative = "shop"\nparent = "{self.home}"\nrepo = "{self.repo}"\n'
        )
        (self.ini / "initiative.toml").write_text(
            f'folder = "{self.repo}"\n\n[parts.manager]\nlauncher = "claude"\n\n'
            f'[board]\ntools = ["mcp__plane__*"]\nproject = "{SHOP}"\n'
        )

    def answer(self, home: Path, cwd: Path, action: str, project: str = SHOP):
        out = cli.answer(
            home, {"tool_name": TOOL, "tool_input": {"action": action, "project_id": project}, "cwd": str(cwd)}
        )
        return out and out["hookSpecificOutput"]["permissionDecision"]


class InitiativeTomlTests(HomeCase):
    def test_board_is_read_and_checked(self) -> None:
        ini = initiative.load(self.home, "shop")
        self.assertEqual(ini.problems, [])
        self.assertEqual(ini.board, BOARD)
        (self.ini / "initiative.toml").write_text(
            f'folder = "{self.repo}"\n[parts.manager]\nlauncher = "claude"\n[board]\nproject = "p"\n'
        )
        ini = initiative.load(self.home, "shop")
        self.assertIsNone(ini.board)
        self.assertTrue(any(p.startswith("board.tools") for p in ini.problems), ini.problems)


class HookTests(HomeCase):
    def test_the_initiative_managers_home_names_its_board_wherever_it_runs(self) -> None:
        self.assertEqual(self.answer(self.ini, Path("/"), "update"), "allow")
        self.assertEqual(self.answer(self.ini, self.repo, "delete"), "ask")
        self.assertEqual(self.answer(self.ini, self.repo, "update", "p-blog"), "ask")

    def test_an_empty_call_is_denied_with_the_reason(self) -> None:
        out = cli.answer(self.ini, {"tool_name": TOOL, "tool_input": {}, "cwd": "/"})["hookSpecificOutput"]
        self.assertEqual(out["permissionDecision"], "deny")
        self.assertIn("board-gate: this call says nothing to do", out["permissionDecisionReason"])

    def test_the_managers_home_finds_the_initiative_from_the_folder(self) -> None:
        (self.repo / "api").mkdir()
        self.assertEqual(self.answer(self.home, self.repo / "api", "create"), "allow")
        self.assertIsNone(self.answer(self.home, self.home, "create"))  # no initiative's folder
        self.assertEqual(self.answer(self.home, self.repo, "delete"), "ask")

    def test_a_worktree_elsewhere_counts_as_its_checkout(self) -> None:
        git = ["git", "-c", "user.name=Ann", "-c", "user.email=ann@example.invalid"]
        subprocess.run([*git, "init", "-q", str(self.repo)], check=True)
        subprocess.run([*git, "-C", str(self.repo), "commit", "-q", "--allow-empty", "-m", "x"], check=True)
        tree = self.home.parent / "trees" / "fix"
        subprocess.run([*git, "-C", str(self.repo), "worktree", "add", "-q", str(tree)], check=True)
        self.assertEqual(self.answer(self.home, tree, "update"), "allow")

    def test_no_board_no_decision_and_a_broken_call_says_nothing(self) -> None:
        (self.ini / "initiative.toml").write_text(f'folder = "{self.repo}"\n[parts.manager]\nlauncher = "claude"\n')
        self.assertIsNone(self.answer(self.ini, self.repo, "update"))
        out = StringIO()
        with patch("sys.stdin", StringIO("not json")), patch("sys.stdout", out):
            self.assertEqual(cli.hook(self.ini), 0)
        self.assertEqual(out.getvalue(), "")

    def test_the_hook_prints_claude_codes_decision(self) -> None:
        call = {"tool_name": COMMENT, "tool_input": {"action": "create", "project_id": SHOP}, "cwd": str(self.repo)}
        r = subprocess.run(
            [sys.executable, str(CORE / "bin" / "board-gate.py"), "hook", "--home", str(self.ini)],
            input=json.dumps(call),
            capture_output=True,
            text=True,
            check=True,
        )
        said = json.loads(r.stdout)["hookSpecificOutput"]
        self.assertEqual((said["hookEventName"], said["permissionDecision"]), ("PreToolUse", "allow"))


class WireTests(HomeCase):
    def test_wire_adds_the_hook_once_keeps_the_rest_and_backs_up(self) -> None:
        settings = self.ini / ".claude" / "settings.json"
        before = {
            "agent": "initiative-manager",
            "permissions": {"allow": ["Read"]},
            "hooks": {"PreToolUse": [{"hooks": [{"type": "command", "command": "trace"}]}]},
        }
        settings.write_text(json.dumps(before))
        with patch("sys.stdout", StringIO()):
            self.assertEqual(cli.wire(self.home, check=True, user=False), 1)
            self.assertEqual(cli.wire(self.home, check=False, user=False), 0)
            self.assertEqual(cli.wire(self.home, check=True, user=False), 0)
            cli.wire(self.home, check=False, user=False)
        after = json.loads(settings.read_text())
        self.assertEqual(after["permissions"], before["permissions"])
        self.assertEqual(after["hooks"]["PreToolUse"], [*before["hooks"]["PreToolUse"], cli.entry(self.ini)])
        self.assertEqual(json.loads((settings.parent / "settings.json.bak-board").read_text()), before)

    def test_user_wiring_names_the_managers_home_never_an_initiatives(self) -> None:
        self.assertEqual(cli.targets(self.home, user=True)[0][1], self.home)
        with self.assertRaises(SystemExit):
            cli.targets(self.ini, user=True)

    def test_the_template_carries_the_hook(self) -> None:
        data = json.loads((CORE / "templates" / "initiative-settings.json").read_text())
        self.assertTrue(cli.wired(data))
        ours = next(e for e in data["hooks"]["PreToolUse"] if cli.wired({"hooks": {"PreToolUse": [e]}}))
        self.assertEqual(ours, json.loads(json.dumps(cli.entry(Path("{{home}}")))))


if __name__ == "__main__":
    unittest.main()
