"""`chat.py say`: the owner's words typed into one thread's terminal, with a stand-in Herdr (the real
one is never touched). Every refusal sends nothing: no `send` and no keys."""

from __future__ import annotations

import io
import json
import os
import re
import sys
import tempfile
import textwrap
import unittest
from contextlib import redirect_stderr, redirect_stdout
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import attention
import herdr
import hub
from chat import owner
from chat import say as chat_say
from test_cos import FakeHerdr

ROOT = Path(__file__).resolve().parents[2]
_spec = spec_from_file_location("chat_cli_say", ROOT / "core" / "bin" / "chat.py")
assert _spec is not None and _spec.loader is not None
chat_cli = module_from_spec(_spec)
_spec.loader.exec_module(chat_cli)

ON = "[chat]\nenabled = true\n"


class Home(unittest.TestCase):
    """The manager (t1) and shop's initiative manager (t2) run; shop has a ticket agent (t3) and blog
    one (t4), but blog has no initiative manager running."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.home, self.herdr_home = root / "home", root / "herdr"
        self.herdr_home.mkdir()
        shop = self.home / "initiatives" / "shop"
        shop.mkdir(parents=True)
        (shop / "initiative.toml").write_text(
            textwrap.dedent(f"""\
            folder = "{root}"
            launcher = "sh -l"
            [parts]
            manager = {{ tab = "im" }}
            """),
            encoding="utf-8",
        )
        (self.home / "initiatives" / "blog").mkdir()
        (self.home / "initiatives" / "blog" / "initiative.toml").write_text('launcher = "sh -l"\n', encoding="utf-8")
        self.turn(ON)
        self.token_path = attention.make_token(self.herdr_home / attention.TOKEN)
        self.token = attention.read_token(self.token_path)
        self.herdr = FakeHerdr()
        self.herdr.add_space(hub.MANAGER_SPACE, "manager")
        self.herdr.add_space("shop", "im", "review")
        self.herdr.add_space("blog", "draft")
        for space in self.herdr.spaces:
            for tab in space["tabs"]:
                tab["argv"] = ["claude"]
                tab["terminals"][0]["app"] = "claude-code"
        self.herdr.labels = {
            "t1": {"cos": "1", "cos.role": "manager", "cos.hub": "channel"},
            "t2": {"cos": "1", "cos.role": "initiative-manager", "cos.hub": "channel"},
        }

    def turn(self, config: str) -> None:
        (self.home / "manager.toml").write_text(config, encoding="utf-8")

    def say(self, thread: str, text: str, token: str | None = None) -> str:
        return chat_say.say(
            self.home,
            thread,
            text,
            self.token if token is None else token,
            herdr=self.herdr,
            token_path=self.token_path,
        )

    def refused(self, why: str, thread: str = "manager", text: str = "hello", token: str | None = None) -> None:
        with self.assertRaisesRegex(ValueError, why):
            self.say(thread, text, token)
        self.assertEqual((self.herdr.sent, self.herdr.keyed), ([], []))


class Say(Home):
    def test_it_types_the_cleaned_text_into_the_one_terminal(self) -> None:
        self.assertEqual(self.say("manager", "  hello\x1b[31m\tthere\r\nnext\x07 line\x9b\n"), "t1")
        self.assertEqual(self.herdr.sent, [("t1", "hello[31m\tthere\nnext line")])
        self.assertEqual(self.say("shop", "and you"), "t2")
        self.assertEqual(self.herdr.sent[1:], [("t2", "and you")])
        self.assertEqual(self.herdr.keyed, [])

    def test_text_that_starts_like_an_option_goes_in_after_a_space(self) -> None:
        self.say("manager", "--force")
        self.say("manager", "- one\n- two")
        self.assertEqual(self.herdr.sent, [("t1", " --force"), ("t1", " - one\n- two")])

    def test_images_go_after_the_words_one_path_a_line(self) -> None:
        from chat import images

        where = images.folder(self.herdr_home)
        where.mkdir(parents=True)
        a, b = where / "1-aa.png", where / "2-bb.jpg"
        a.write_bytes(b"png")
        b.write_bytes(b"jpg")
        self.say("manager", chat_say.with_images("look at these", [str(a), str(b)]))
        self.say("manager", chat_say.with_images("", [str(a)]))
        self.assertEqual(self.herdr.sent, [("t1", f"look at these\n\n{a}\n{b}"), ("t1", str(a))])

    def test_without_the_windows_token_nothing_is_sent(self) -> None:
        self.refused("token is missing or wrong", token="")
        self.refused("token is missing or wrong", token="0" * 64)
        self.token_path.unlink()
        self.refused("token is missing or wrong")

    def test_with_chat_off_nothing_is_sent(self) -> None:
        self.turn("")
        self.refused(r"chat is off: \[chat\] enabled = true")
        self.turn('[chat]\nenabled = "yes"\n')
        self.refused(r"\[chat\] enabled must be true or false")

    def test_in_an_initiative_managers_home_nothing_is_sent(self) -> None:
        self.turn(f'[instance]\nkind = "initiative"\ninitiative = "shop"\nparent = "{self.home.parent}"\n{ON}')
        self.refused("is an initiative manager's home")

    def test_empty_or_too_long_text_is_refused(self) -> None:
        self.refused("nothing to send: the text is empty", text="")
        self.refused("nothing to send: the text is empty", text=" \x1b\x07\r\n\t ")
        self.refused("8001 characters; one turn takes at most 8000", text="x" * 8001)
        self.say("manager", "x" * 8000 + "\x07")
        self.assertEqual(len(self.herdr.sent[0][1]), 8000)

    def test_a_thread_that_isnt_running_is_refused(self) -> None:
        self.refused("blog's initiative manager is not running: start it from its space", thread="blog")
        self.herdr.dead.add(self.herdr.spaces[0]["tabs"][0]["id"])
        self.refused("the manager is not running", thread="manager")

    def test_a_thread_is_the_manager_or_an_initiative_and_nothing_else(self) -> None:
        for thread in ("t1", "t2", "t3", "acme", "../shop", "", "shop "):
            self.refused("there is no thread", thread=thread)

    def test_two_terminals_for_one_thread_are_refused(self) -> None:
        self.herdr.labels["t3"] = {"cos": "1", "cos.role": "initiative-manager", "cos.initiative": "shop"}
        self.refused(r"2 terminals are shop's initiative manager \(t2, t3\)", thread="shop")
        self.herdr.labels["t4"] = {"cos": "1", "cos.role": "manager"}
        self.refused(r"2 terminals are the manager \(t1, t4\)")

    def test_another_agent_never_answers_for_the_thread(self) -> None:
        self.herdr.dead.add(self.herdr.spaces[1]["tabs"][0]["id"])  # shop's initiative manager ended
        self.refused("shop's initiative manager is not running", thread="shop")  # its ticket agent t3 lives
        self.herdr.labels["t4"] = {"cos": "1", "cos.role": "initiative-manager", "cos.initiative": "blog"}
        self.refused("shop's initiative manager is not running", thread="shop")
        self.assertEqual(self.say("blog", "hi"), "t4")  # the hub's directory says whose it is

    def test_a_blocked_terminal_or_a_failed_send_is_reported_not_retried(self) -> None:
        self.herdr.statuses["t1"] = "blocked"
        self.refused("the manager is waiting on a prompt in its terminal: answer it there")
        self.herdr.statuses.clear()
        self.herdr.blocked.add("t1")      # a dialog opened between the check and the send
        self.refused(r"a dialog opened in the manager's terminal: answer it there, then send again")

    def test_a_busy_agent_takes_it_and_the_send_outlasts_hcs_hold_for_a_draft(self) -> None:
        self.herdr.statuses["t1"] = "working"
        self.assertEqual(self.say("manager", "Merge it"), "t1")
        self.assertEqual(self.herdr.sent, [("t1", "Merge it")])
        self.assertGreater(self.herdr.send_timeouts[0], herdr.DRAFT_HOLD)   # not the 30 s every other call gets
        self.assertEqual(chat_say.SEND_TIMEOUT, herdr.DRAFT_HOLD + 15)

    def test_someone_typing_there_past_the_hold_is_told_apart(self) -> None:
        self.herdr.statuses["t1"] = "working"
        self.herdr.held.add("t1")
        self.refused(r"someone kept typing in the manager's terminal: hc held your message for over 75 s .*"
                     r"Send or clear it there, then send again")

    def test_the_window_waits_longer_than_say_does(self) -> None:
        live = (Path(__file__).resolve().parents[1] / "herdr" / "chat" / "live.js").read_text(encoding="utf-8")
        window = int(re.search(r"^const SAY_TIMEOUT_MS = (\d+);", live, re.MULTILINE)[1])
        self.assertGreater(window, chat_say.SEND_TIMEOUT * 1000)   # its own refusal reaches the window

    def test_any_other_failure_says_hcs_own_words(self) -> None:
        self.herdr.send = mock.Mock(side_effect=chat_say.HerdrError("hc send t1: unavailable"))
        self.refused(r"the manager's terminal didn't take the text: hc send t1: unavailable")

    def test_the_window_unreadable_is_a_refusal(self) -> None:
        self.herdr.snapshot = mock.Mock(side_effect=chat_say.HerdrError("herdr-app ls: not running"))
        self.refused("the Herdr window can't be read: herdr-app ls: not running")


class Command(Home):
    """The command, in process: the stand-in Herdr is the one built for this home's place, whose
    Herdr home install-mod recorded."""

    def setUp(self) -> None:
        super().setUp()
        owner.record(self.home, self.herdr_home)

    def chat(self, *argv: str, herdr_home: Path | None = None) -> tuple[int, dict[str, object]]:
        places = []

        def window(at: object) -> FakeHerdr:
            places.append(at)
            return self.herdr

        out = io.StringIO()
        with (
            mock.patch.dict(os.environ, {"HERDR_APP_HOME": str(herdr_home or self.herdr_home)}),
            mock.patch("chat.commands.say.Herdr", window),
            redirect_stdout(out),
        ):
            code = chat_cli.main(["--home", str(self.home), *argv])
        self.assertEqual([p.home for p in places], [self.home] if places else [])
        return code, json.loads(out.getvalue())

    def test_sent_is_one_json_record(self) -> None:
        code, said = self.chat("say", "shop", "--text=-x", "--panel-token", self.token, "--json")
        self.assertEqual((code, said), (0, {"sent": True}))
        self.assertEqual(self.herdr.sent, [("t2", " -x")])

    def test_a_refusal_is_exit_1_with_its_reason(self) -> None:
        code, said = self.chat("say", "shop", "--text", "hi", "--panel-token", "nope", "--json")
        self.assertEqual(code, 1)
        self.assertEqual(
            said,
            {
                "sent": False,
                "reason": "only the chat window may type into an agent's terminal, and its token is missing or wrong",
            },
        )
        code, said = self.chat("say", "blog", "--text", "hi", "--panel-token", self.token, "--json")
        self.assertEqual((code, said["sent"]), (1, False))
        self.assertIn("not running", str(said["reason"]))
        self.assertEqual(self.herdr.sent, [])

    def test_a_token_file_in_another_folder_never_counts(self) -> None:
        made_up = self.home.parent / "made-up"
        made_up.mkdir()
        (made_up / attention.TOKEN).write_text("made-up\n", encoding="utf-8")
        for token in ("made-up", self.token):
            code, said = self.chat("say", "shop", "--text=hi", "--panel-token", token, "--json", herdr_home=made_up)
            self.assertEqual((code, said["sent"]), (1, False))
            self.assertIn(
                "only the chat window may type into an agent's terminal: this runs for the Herdr home",
                str(said["reason"]),
            )
        (self.home / owner.RECORD).unlink()  # install-mod never ran
        code, said = self.chat("say", "shop", "--text=hi", "--panel-token", self.token, "--json")
        self.assertEqual(code, 1)
        self.assertIn("no Herdr home recorded for the chat window", str(said["reason"]))
        self.assertEqual(self.herdr.sent, [])

    def test_images_are_the_windows_own_or_nothing_is_sent(self) -> None:
        from chat import images

        where = images.folder(self.herdr_home)
        where.mkdir(parents=True)
        (where / "1-aa.png").write_bytes(b"png")
        (self.herdr_home / "x.png").write_bytes(b"png")
        kept = str(where.resolve() / "1-aa.png")
        code, said = self.chat("say", "shop", "--text=", f"--image={kept}", "--panel-token", self.token, "--json")
        self.assertEqual((code, said), (0, {"sent": True}))
        bad = str(self.herdr_home / "x.png")
        code, said = self.chat("say", "shop", "--text=hi", f"--image={bad}", "--panel-token", self.token, "--json")
        self.assertEqual((code, said["sent"]), (1, False))
        self.assertIn("not an image the chat window kept", str(said["reason"]))
        self.assertEqual(self.herdr.sent, [("t2", kept)])

    def test_the_caller_names_the_thread_and_nothing_else(self) -> None:
        for extra in (["t3"], ["--to", "t3"], ["--address", "t3"]):
            with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
                self.chat("say", "shop", *extra, "--text=hi", "--panel-token", self.token, "--json")
        self.assertEqual(self.herdr.sent, [])


if __name__ == "__main__":
    unittest.main()
