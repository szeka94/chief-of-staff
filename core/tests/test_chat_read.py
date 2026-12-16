"""The chat's `read`: a thread's timeline from real session records (Claude Code and pi), by cursor.

The records are fixtures in chat_read/ (made-up content). Without the window's read token a read
gives the thread's state and nothing of its conversation; with it, of the planted MARKER strings
only the tool arguments and hub messages show.
"""

from __future__ import annotations

import datetime
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from unittest.mock import patch

CODE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(CODE / "core" / "lib"))

import attention
import hub
import place
from chat import owner, transcript
from chat.commands import read as read_command
from chat.commands import threads as threads_command
from herdr import Snapshot

FIXTURES = Path(__file__).resolve().parent / "chat_read"
SPEC = spec_from_file_location("chat_cli_read", CODE / "core" / "bin" / "chat.py")
assert SPEC is not None and SPEC.loader is not None
cli = module_from_spec(SPEC)
SPEC.loader.exec_module(cli)

MGR = "5a1e0000-0000-4000-8000-000000000001"
SHOP = "5a1e0000-0000-4000-8000-000000000002"
WORKER = "5a1e0000-0000-4000-8000-000000000003"
NEXT = "5a1e0000-0000-4000-8000-000000000004"
HOME_CWD, SHOP_CWD = "/work/ann/home", "/work/ann/shop"
NEVER = (
    "MARKER-OUTPUT",
    "MARKER-SUMMARY",
    "MARKER-META",
    "MARKER-THINKING",
    "MARKER-REMINDER",
    "MARKER-SIDECHAIN",
    "MARKER-BRANCH",
    "MARKER-COMPACT",
    "MARKER-BODY",
    "MARKER-WORKER",
)


class Window:
    """A stand-in Herdr for one place: its agents' spaces, tabs, live terminals and labels."""

    def __init__(self, agents: dict[str, dict]) -> None:
        self.agents = agents

    def snapshot(self) -> Snapshot:
        spaces: dict[str, dict] = {}
        for tid, a in self.agents.items():
            space = spaces.setdefault(a["space"], {"name": a["space"], "id": "s-" + a["space"], "tabs": []})
            space["tabs"].append(
                {
                    "name": a["tab"],
                    "id": "tab-" + tid,
                    "terminals": [{"terminal": tid, "app": a["app"], "status": a["status"]}],
                }
            )
        return Snapshot(
            list(spaces.values()), {t: {"agent": a["app"], "cwd": a["cwd"]} for t, a in self.agents.items()}
        )

    def labeled(self, label: str = "cos=1") -> dict[str, dict[str, str]]:
        return {tid: a["labels"] for tid, a in self.agents.items() if a["labels"]}


def agent(space, tab, app, cwd, status="idle", **labels) -> dict:
    return {
        "space": space,
        "tab": tab,
        "app": app,
        "cwd": cwd,
        "status": status,
        "labels": {"cos": "1", **{k.replace("_", "."): v for k, v in labels.items()}} if labels else {},
    }


class Home(unittest.TestCase):
    """A manager home with chat on: shop (its initiative manager on pi, t2, and a Claude Code ticket
    agent, t3), blog (nobody), acme (a ticket agent only, t4), and the manager on Claude Code (t1)."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.home, self.user, self.herdr_home, self.run_dir = root / "home", root / "user", root / "herdr", root / "run"
        self.herdr_home.mkdir()
        self.make_home(self.home)
        env = patch.dict(
            os.environ,
            {
                "HOME": str(self.user),
                "HERDR_APP_HOME": str(self.herdr_home),
                "XDG_RUNTIME_DIR": str(self.run_dir),
                "PATH": os.environ.get("PATH", ""),
            },
            clear=True,
        )
        env.start()
        self.addCleanup(env.stop)
        self.token = self.read_token(self.home)
        self.spool = self.run_dir / "cos-hub"
        (self.spool / "sessions").mkdir(parents=True)
        (self.spool / "sessions" / "t2").write_text(SHOP + "\n", encoding="utf-8")
        self.windows = {
            "default": Window(
                {
                    "t1": agent(
                        hub.MANAGER_SPACE,
                        hub.MANAGER_TAB,
                        "claude-code",
                        HOME_CWD,
                        "working",
                        cos_role="manager",
                        cos_session=MGR,
                    ),
                    "t2": agent(
                        "shop",
                        "im",
                        "pi",
                        SHOP_CWD,
                        cos_role="initiative-manager",
                        cos_initiative="shop",
                        cos_session=SHOP,
                    ),
                    "t3": agent("shop", "review", "claude-code", SHOP_CWD, "blocked"),
                    "t4": agent("acme", "fix", "claude-code", "/work/ann/acme"),
                }
            )
        }
        self.claude_path = self.user / ".claude/projects/-work-ann-home" / f"{MGR}.jsonl"
        self.pi_path = self.user / ".pi/agent/sessions/--work-ann-shop--" / f"2026-11-30T10-00-00-000Z_{SHOP}.jsonl"
        for source, target in (("claude.jsonl", self.claude_path), ("pi.jsonl", self.pi_path)):
            target.parent.mkdir(parents=True)
            shutil.copy(FIXTURES / source, target)
        worker = self.user / ".claude/projects/-work-ann-shop" / f"{WORKER}.jsonl"
        worker.parent.mkdir(parents=True)
        worker.write_text(
            json.dumps(
                {
                    "type": "user",
                    "sessionId": WORKER,
                    "cwd": SHOP_CWD,
                    "uuid": "w1",
                    "message": {"role": "user", "content": "MARKER-WORKER"},
                }
            )
            + "\n",
            encoding="utf-8",
        )
        self.raise_items()

    def make_home(self, home: Path, extra: str = "") -> None:
        for name, toml in (
            ("shop", 'launcher = "sh -l"\n[parts]\nmanager = { tab = "im" }\n'),
            ("blog", 'launcher = "sh -l"\n'),
            ("acme", 'launcher = "sh -l"\n'),
        ):
            (home / "initiatives" / name).mkdir(parents=True)
            (home / "initiatives" / name / "initiative.toml").write_text(toml, encoding="utf-8")
        (home / "manager.toml").write_text(extra + "[chat]\nenabled = true\n", encoding="utf-8")

    def raise_items(self) -> None:
        queue = attention.queue_dir(self.home)
        queue.mkdir()
        fields = {
            "title": "Raise the mug price?",
            "kind": "decision",
            "about": "Mugs sell out.",
            "decide": "Raise it or keep it.",
            "options": ["Raise", "Keep"],
        }
        attention.raise_item(
            queue, {**fields, "key": "price-check"}, {"raised_by": "t1", "role": "manager", "session": MGR}, RAISED
        )
        attention.raise_item(
            queue,
            {**fields, "key": "discount", "title": "Discount mugs?"},
            {"raised_by": "t2", "role": "initiative-manager", "initiative": "shop", "session": SHOP},
            RAISED,
        )

    def read_token(self, home: Path) -> str:
        """What `install-mod` leaves for the window of `home`'s place: the record, and the read token."""
        herdr = place.current(home).herdr_home
        herdr.mkdir(parents=True, exist_ok=True)
        owner.record(home, herdr)
        return attention.read_token(herdr / owner.READ_FILE)

    def window_for(self, at) -> Window:
        return self.windows.get(at.hc_session, Window({}))

    def chat(self, *argv: str, home: Path | None = None, token: str | None = None) -> tuple[int, dict]:
        """Run the CLI; `token` is what the window would put on its stdin (read and traffic)."""
        out = io.StringIO()
        piped = () if token is None else ("--read-token-stdin",)
        with (
            redirect_stdout(out),
            patch.object(sys, "stdin", io.StringIO("" if token is None else f"{token}\n")),
            patch.object(read_command, "Herdr", self.window_for),
            patch.object(threads_command, "Herdr", self.window_for),
        ):
            code = cli.main(["--home", str(home or self.home), *argv, *piped, "--json"])
        return code, json.loads(out.getvalue())

    def read(self, thread: str, *more: str, full: bool = True, token: str | None = None) -> dict:
        code, out = self.chat("read", thread, *more, token=token if token is not None else self.token if full else None)
        self.assertEqual(code, 0, out)
        return out

    def expected(self, name: str) -> list[dict]:
        return json.loads((FIXTURES / name).read_text(encoding="utf-8"))

    def append(self, path: Path, *rows: dict) -> None:
        with path.open("a", encoding="utf-8") as f:
            f.writelines(json.dumps(r) + "\n" for r in rows)


RAISED = datetime.datetime.fromisoformat("2026-11-30T10:00:00")  # local, as the Attention queue writes it


def said(role: str, text: str, n: int, session: str = MGR, cwd: str = HOME_CWD) -> dict:
    return {
        "type": role,
        "uuid": f"new-{n}",
        "sessionId": session,
        "cwd": cwd,
        "timestamp": "2026-11-30T11:00:00Z",
        "message": {"role": role, "content": text if role == "user" else [{"type": "text", "text": text}]},
    }


class Read(Home):
    def test_claude_record_gives_the_expected_events(self) -> None:
        full = self.read("manager")
        self.assertEqual(
            (full["state"], full["detail"], full["session"], full["reset"]), ("running", "full", MGR, False)
        )
        self.assertEqual(full["folder"], str(self.claude_path.parent))
        self.assertEqual(full["events"], self.expected("claude.full.json"))
        self.assertEqual([i["id"] for i in full["attention"]], ["manager.price-check"])
        self.assertEqual(
            full["attention"][0],
            {
                "id": "manager.price-check",
                "kind": "decision",
                "initiative": "",
                "title": "Raise the mug price?",
                "about": "Mugs sell out.",
                "decide": "Raise it or keep it.",
                "recommendation": "",
                "file": "",
                "created": "2026-11-30T10:00:00",
                "updated": "2026-11-30T10:00:00",
                "options": ["Raise", "Keep"],
                "questions": [],
                "relay": False,
                "panel_only": False,
            },
        )

    def test_cards_come_oldest_raised_first_whatever_was_updated_since(self) -> None:
        queue = attention.queue_dir(self.home)
        raiser = {"raised_by": "t1", "role": "manager", "session": MGR}
        fields = {"kind": "decision", "about": "Mugs.", "decide": "Yes or no.", "options": ["Yes", "No"]}
        for key, hour in (("later", 12), ("earlier", 9)):
            attention.raise_item(queue, {**fields, "key": key, "title": key}, raiser, RAISED.replace(hour=hour))
        # raised first of all, then updated last: it keeps its place
        attention.raise_item(queue, {**fields, "key": "price-check", "title": "again"}, raiser, RAISED.replace(hour=13))
        cards = self.read("manager")["attention"]
        self.assertEqual(
            [(i["id"], i["created"]) for i in cards],
            [
                ("manager.earlier", "2026-11-30T09:00:00"),
                ("manager.price-check", "2026-11-30T10:00:00"),
                ("manager.later", "2026-11-30T12:00:00"),
            ],
        )
        self.assertEqual(cards[1]["updated"], "2026-11-30T13:00:00")

    def test_pi_record_gives_the_expected_events(self) -> None:
        full = self.read("shop")
        self.assertEqual((full["state"], full["session"]), ("running", SHOP))
        self.assertEqual(full["events"], self.expected("pi.full.json"))
        self.assertEqual([i["id"] for i in full["attention"]], ["shop.discount"])

    def test_without_the_read_token_nothing_of_the_conversation_shows(self) -> None:
        panel = attention.read_token(attention.make_token(self.herdr_home / attention.TOKEN))
        hidden = {"detail": "none", "state": "running", "session": "", "cursor": "", "folder": "", "events": []}
        for thread in ("manager", "shop"):
            for wrong in (None, "not-the-token", "", panel):
                out = self.read(thread, full=False, token=wrong)
                self.assertEqual({k: out[k] for k in hidden}, hidden, wrong)
                self.assertEqual(out["attention"], [])  # nor what it raised
                self.assertNotIn("Mug", json.dumps(out))
            full = json.dumps(self.read(thread)["events"])
            self.assertIn("MARKER-ARGS", full)
            self.assertIn("MARKER-HUB", full)
            for marker in NEVER:
                self.assertNotIn(marker, full)

    def test_the_token_is_taken_from_stdin_and_never_as_an_argument(self) -> None:
        self.assertEqual(self.read("manager")["detail"], "full")  # its first line, as the window pipes it
        self.assertEqual(self.read("manager", token=f"\n{self.token}")["detail"], "none")  # not a later line
        self.assertEqual(self.read("manager", token="x" * 10_000)["detail"], "none")
        with patch.object(sys, "stdin", None):  # no stdin at all
            self.assertEqual(owner.stdin_token(sys.stdin), "")
        for argv in (
            ("--read-token", self.token),
            (f"--read-token={self.token}",),
            (f"--read-token-stdin={self.token}",),
        ):
            with self.assertRaises(SystemExit) as refused, redirect_stderr(io.StringIO()):
                self.chat("read", "manager", *argv)
            self.assertEqual(refused.exception.code, 2, argv)

    def test_a_token_file_in_another_folder_never_counts(self) -> None:
        made_up = self.home.parent / "made-up"
        made_up.mkdir()
        (made_up / owner.READ_FILE).write_text("made-up\n", encoding="utf-8")
        with patch.dict(os.environ, {"HERDR_APP_HOME": str(made_up)}):
            self.assertEqual(self.read("manager", token="made-up")["detail"], "none")
            self.assertEqual(self.read("manager", full=True)["detail"], "none")  # not even the real one, from there
        (self.home / owner.RECORD).unlink()  # install-mod never ran: no Herdr home is the window's
        self.assertEqual(self.read("manager")["detail"], "none")

    def test_a_later_read_gives_only_new_events(self) -> None:
        first = self.read("manager")
        self.append(self.claude_path, said("user", "Any news?", 1), said("assistant", "Nothing new.", 2))
        later = self.read("manager", "--after", first["cursor"])
        self.assertFalse(later["reset"])
        self.assertEqual(
            [(e["id"], e["type"], e["text"]) for e in later["events"]],
            [("new-1:0", "owner", "Any news?"), ("new-2:0", "assistant", "Nothing new.")],
        )
        again = self.read("manager", "--after", later["cursor"])
        self.assertEqual((again["events"], again["cursor"]), ([], later["cursor"]))
        self.append(self.claude_path, said("user", "One", 3), said("user", "Two", 4))
        one = self.read("manager", "--after", again["cursor"], "--limit", "1")
        two = self.read("manager", "--after", one["cursor"], "--limit", "1")
        self.assertEqual([e["text"] for e in one["events"] + two["events"]], ["One", "Two"])

    def test_a_row_still_being_written_waits_for_the_next_read(self) -> None:
        first = self.read("manager")
        with self.claude_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(said("user", "Half", 5))[:30])
        self.assertEqual(self.read("manager", "--after", first["cursor"])["cursor"], first["cursor"])

    def test_pi_later_read_gives_only_new_events(self) -> None:
        first = self.read("shop", "--limit", "2")
        self.assertEqual([e["id"] for e in first["events"]], ["e10:0", "e11:0"])
        self.append(
            self.pi_path,
            {
                "type": "message",
                "id": "e12",
                "parentId": "e11",
                "timestamp": "2026-11-30T11:00:00Z",
                "message": {"role": "user", "content": "And plates?"},
            },
        )
        later = self.read("shop", "--after", first["cursor"])
        self.assertEqual([(e["id"], e["text"]) for e in later["events"]], [("e12:0", "And plates?")])
        self.assertFalse(later["reset"])

    def test_a_new_session_or_a_shorter_record_starts_over(self) -> None:
        first = self.read("manager")
        self.windows["default"].agents["t1"]["labels"]["cos.session"] = NEXT
        self.append(self.claude_path.with_name(f"{NEXT}.jsonl"), said("user", "Fresh start", 1, NEXT))
        changed = self.read("manager", "--after", first["cursor"])
        self.assertTrue(changed["reset"])
        self.assertEqual([e["type"] for e in changed["events"]], ["notice", "owner"])
        self.assertEqual(changed["session"], NEXT)
        self.claude_path.with_name(f"{NEXT}.jsonl").write_text(
            json.dumps(said("user", "Short", 2, NEXT)) + "\n", encoding="utf-8"
        )
        shrunk = self.read("manager", "--after", changed["cursor"])
        self.assertTrue(shrunk["reset"])
        self.assertEqual([e["text"] for e in shrunk["events"]], ["Short"])
        pi_first = self.read("shop")
        self.pi_path.write_text(
            self.pi_path.read_text(encoding="utf-8").replace('"id": "e11"', '"id": "e99"'), encoding="utf-8"
        )
        self.assertTrue(self.read("shop", "--after", pi_first["cursor"])["reset"])

    def test_a_first_read_of_a_long_record_reads_back_from_the_end(self) -> None:
        self.append(self.claude_path, *(said("user", f"note {n}", n) for n in range(40)))
        with self.claude_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(said("user", "x" * 5000, 99)) + "\n")
        self.append(self.claude_path, said("user", "last", 100))
        with patch.object(transcript, "TAIL_START", 300), patch.object(transcript, "LINE_MAX", 4096):
            out = self.read("manager", "--limit", "3")
        self.assertEqual([e["text"] for e in out["events"]], ["note 38", "note 39", "last"])


if __name__ == "__main__":
    unittest.main()
