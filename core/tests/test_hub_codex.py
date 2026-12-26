"""Exercise both manager roles, using a local rollout and a stand-in Herdr."""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import unittest
from datetime import datetime, timezone
from functools import partial
from pathlib import Path
from unittest.mock import MagicMock, patch
from uuid import UUID

import tomllib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import agent_read
import codex_cli
import codex_home
import codex_proxy
import codex_worker
import initiative
import kept_messages
import launcher_servers
import own_repos
import test_cos_mcp
import worker_git
from hubtools import worker_repo

# What Codex gives a tool server of the environment it runs in; `env_vars` adds to it.
CODEX_PASSES = {"HOME", "LOGNAME", "PATH", "SHELL", "USER", "LANG", "LC_ALL", "TERM", "TMPDIR", "TZ"}
CATALOG = {"models": [{"slug": "acme/model", "supported_reasoning_levels": [{"effort": "low"}, {"effort": "medium"}]}]}


def fake_cli(path: Path, *, options: str = "--no-daemon", catalog: str = json.dumps(CATALOG)) -> str:
    """A stand-in codex that answers what a check asks, and nothing else."""
    path.write_text(
        "#!/bin/sh\n"
        f"case \"$*\" in --version) echo codex-cli 9.9;; --help) echo '{options}';;\n"
        f"'debug models') echo '{catalog}';; *) exit 2;; esac\n"
    )
    path.chmod(0o755)
    return str(path)


class Restricted(unittest.TestCase):
    """The hub answers one question at a worker's start, and only that one."""

    ASKED = """Folder access
Config, hooks, and exec policies from untrusted folders stay disabled. Trusted project
\u203a 1. Open restricted
  2. Back to Agent Command Center"""

    def pressed(self, screen):
        ui = MagicMock()
        ui.snapshot.return_value.live_terminals.return_value = [{"terminal": "t7"}]
        ui.read.return_value = screen
        codex_worker._open_restricted(ui, MagicMock(space="shop"), MagicMock(tab="docs"))
        return [call.args for call in ui.keys.call_args_list]

    def test_only_that_question(self):
        self.assertEqual(self.pressed(self.ASKED), [("t7", "enter")])
        moved = self.ASKED.replace("\u203a 1.", "  1.").replace("  2.", "\u203a 2.")
        for screen in ("", "Trust this folder?\n\u203a 1. Yes", moved):
            with self.subTest(screen):
                self.assertEqual(self.pressed(screen), [])


class CodexWorker(test_cos_mcp.Base):
    def setUp(self):
        super().setUp()
        env = patch.dict(os.environ, HOME=str(self.home))
        env.start()
        self.addCleanup(env.stop)
        self.cli = fake_cli(self.home / "codex")
        real = shutil.which
        binary = patch.object(
            shutil, "which", side_effect=lambda name, path=None: self.cli if name == "codex" else real(name, path=path)
        )
        binary.start()
        self.addCleanup(binary.stop)
        (self.home / ".codex").mkdir()
        (self.home / ".codex/auth.json").write_text("{}")
        self.sid = "01912345-1234-7123-8123-123456789abc"
        day = datetime.fromtimestamp((UUID(self.sid).int >> 80) / 1000, timezone.utc)
        self.kept = self.home / codex_home.HOME / "shop/one"
        path = self.kept / "sessions" / day.strftime("%Y/%m/%d")
        path.mkdir(parents=True)
        self.path = path / f"rollout-test-{self.sid}.jsonl"
        clone, self.folder = self.home / "clone", self.home / "tree"
        for args in (
            ("init", "-q", clone),
            ("-C", clone, "-c", "user.name=a", "-c", "user.email=a@b.co", "commit", "-q", "--allow-empty", "-m", "a"),
            ("-C", clone, "worktree", "add", "-q", self.folder, "-b", "feat/docs"),
        ):
            subprocess.run(["git", *map(str, args)], check=True)
        note = self.shop / "initiative.toml"
        note.write_text(re.sub("^folder.*$", f'folder = "{clone}"', note.read_text(), flags=re.MULTILINE))

    def check_access(self, argv, config):
        self.assertIn('"send"={approval_mode="approve"}', config)
        self.assertNotIn('"answer"', config)
        self.assertIn('approval_policy="never"', argv)
        homes = [a.removeprefix("CODEX_HOME=") for a in argv if a.startswith("CODEX_HOME=")]
        self.assertEqual([Path(home).parent for home in homes], [self.home / codex_home.HOME / "shop"])
        server = tomllib.loads(config.removeprefix("mcp_servers."))["cos"]
        places = {key: os.environ[key] for key in ("XDG_RUNTIME_DIR", "XDG_STATE_HOME")}
        self.assertEqual(server["env"], places | {"COS_WORKER_FOLDER": str(self.folder)})
        # A tool it sees and can't have approved is one it tries and fails with.
        self.assertEqual(server["enabled_tools"], list(server["tools"]))
        self.assertNotIn("show", server["enabled_tools"])
        self.assertNotIn("--add-dir", argv)

    def fake_worker(self, model=None, effort=None):
        ui = self.herdr
        previous = ui.do
        snapshot = ui.snapshot
        workers = set()

        def do(name, args):
            previous(name, args)
            if name != "tab.new":
                return
            argv = args["argv"]
            self.assertIn(self.cli, argv)
            if model:
                self.assertEqual(argv[argv.index("--model") + 1], model)
            else:
                self.assertNotIn("--model", argv)
            efforts = [a for a in argv if a.startswith("model_reasoning_effort=")]
            self.assertEqual(efforts, [f'model_reasoning_effort="{effort}"'] if effort else [])
            self.assertNotIn("--approve-for-me", argv)
            self.assertNotIn("--channel", " ".join(argv))
            self.assertNotIn("sh", argv)
            config = next(a for a in argv if a.startswith("mcp_servers.cos="))
            params, _ = json.JSONDecoder().raw_decode(config.split("args=", 1)[1])
            self.assertEqual(
                params[1:],
                [
                    *("--home", str(self.home), "--agent", "--initiative", "shop", "--opened-by", self.opener),
                    *("--hub-dir", str(self.spool.root)),
                ],
            )
            tid = self.term("shop", args["name"], app="codex")["terminal"]
            workers.add(tid)
            ui.cwd[tid] = str(self.folder)
            ui.label(
                tid,
                {
                    "cos": "1",
                    "cos.role": "agent",
                    "cos.initiative": "shop",
                    "cos.opened_by": self.opener,
                    "cos.hub": "tools",
                    "cos.pid": str(os.getpid()),
                },
            )
            self.check_access(argv, config)
            if "resume" in argv:
                self.assertEqual(argv[-2:], ["resume", self.sid])
                self.assertNotIn("task", args)
                return
            self.assertIn("Check the docs", args["task"])
            with self.path.open("w") as f:
                print(json.dumps({"type": "session_meta", "payload": {"id": self.sid, "cwd": args["folder"]}}), file=f)
                for kind, text in [("UserMessage", args["task"]), ("Reasoning", "private"), ("AgentMessage", "Done")]:
                    item = {"type": kind, "content": [{"type": "text", "text": text}]}
                    print(
                        json.dumps({"type": "event_msg", "payload": {"type": "item_completed", "item": item}}), file=f
                    )

        def running():
            snap = snapshot()
            for tid in workers.intersection(snap.live):
                snap.live[tid]["agent"] = "codex"
            return snap

        ui.do, ui.snapshot = do, running

    def test_manager_worker_round_trip(self):
        self.opener = "t1"
        self.fake_worker()
        manager = self.hub(self.home, self.opener)
        result = manager.open_agent("shop", "docs", "Check the docs", folder=str(self.folder), harness="codex")
        tid = result.split("its id: ")[-1]
        self.assertIn("You get a message when it stops working", result)
        self.assertEqual([(w.when, w.target) for w in manager.waits.waits.values()], [("agent_idle", tid)])
        self.assertEqual(self.herdr.labels[tid]["cos.session"], self.sid)
        text = manager.read_agent(tid)
        self.assertIn("Assistant: Done", text)
        self.assertNotIn("private", text)
        self.assertNotIn("Herdr launch ID", text)
        self.assertIsNone(agent_read.record_path(self.home, "codex", "/other", self.sid))
        own = self.shop / "reports" / f"codex-{self.folder.name}"
        (own / "sub/.git").mkdir(parents=True)
        (own / ".git").mkdir()
        self.assertIn(f"WARNING: {own}/sub is a repository", manager.read_agent(tid))
        self.assertTrue((own / ".git").exists())
        closed = manager.close_agent(tid)
        self.assertIn(self.sid, closed)
        self.assertIn("WARNING", closed)
        self.assertEqual([p.name for p in own.iterdir()], ["sub"])
        self.assertIn("Resumed session", manager.open_agent("shop", "docs", resume=self.sid, harness="codex"))

    def worker_hub(self, argv: list[str], me: str, **change: str):
        """The hub of a worker started with this command, with no more of its tab's environment than Codex passes on."""
        cos_mcp, started = test_cos_mcp.cos_mcp, []
        session = partial(cos_mcp.Hub.session, herdr=self.herdr)
        said = next(a for a in argv if a.startswith("mcp_servers.cos=")).removeprefix("mcp_servers.")
        server = tomllib.loads(said)["cos"]
        passed = {*CODEX_PASSES, *server["env_vars"]}
        env = {k: v for k, v in os.environ.items() if k in passed} | server["env"] | {"HC_TERMINAL_ID": me} | change
        with (
            patch.dict(os.environ, env, clear=True),
            patch.object(cos_mcp.Hub, "session", session),
            patch.object(cos_mcp, "serve_session", lambda hub, *_: started.append(hub) or 0),
        ):
            code = cos_mcp.main(server["args"][1:])
        return started[0] if code == 0 else None

    def test_what_a_worker_and_its_hub_say_reaches_its_manager(self):
        self.opener, got = "t2", []
        self.fake_worker()
        manager = test_cos_mcp.cos_mcp.Hub.session(
            self.shop, False, herdr=self.herdr, me="t2", channel=True, notify=lambda content, _meta: got.append(content)
        )
        opened = manager.open_agent("shop", "docs", "Check the docs", folder=str(self.folder), harness="codex")
        argv = [args for name, args in self.herdr.calls if name == "tab.new"][-1]["argv"]
        worker = self.worker_hub(argv, opened.split("its id: ")[-1])
        shown = MagicMock(shown=["app/run.py"], named=[])
        pushed = ("feat/docs", own_repos.Repo("acme/shop", "dev"), "a" * 40)
        held = worker_git.NotAllowedError("held: .github/workflows/ci.yml")
        folder = patch.dict(os.environ, {worker_repo.FOLDER: str(self.folder)})
        with folder, patch.object(worker_repo, "_open_url", return_value="https://github.com/acme/shop/pull/7"):
            worker.call("send", {"to": "shop", "kind": "escalation", "title": "Stuck", "body": "No database"})
            with self.assertRaises(test_cos_mcp.cos_mcp.Refused):
                worker.call("commit", {"message": ""})
            with patch.multiple(worker_repo.Tree, push=lambda _t: pushed, pushed=lambda _t: shown):
                worker.call("push", {})
            with (
                patch.object(worker_repo.Tree, "push", side_effect=held),
                self.assertRaises(test_cos_mcp.cos_mcp.Refused),
            ):
                worker.call("push", {})
        waiting = kept_messages.files(self.home, "im.shop")
        self.assertEqual(len(waiting), 4)
        manager.dispatch.run_once()
        self.assertEqual(kept_messages.files(self.home, "im.shop"), [])
        for text in ("No database", "refused", "look at these files first", "use push_worker with worker = "):
            self.assertIn(text, "\n".join(got))
        self.assertEqual(len(got), 4)

    def test_a_worker_hub_shares_its_openers_folder_or_does_not_start(self):
        self.opener = "t2"
        self.fake_worker()
        manager = self.hub(self.shop, "t2")
        opened = manager.open_agent("shop", "docs", "Check the docs", folder=str(self.folder), harness="codex")
        argv = [args for name, args in self.herdr.calls if name == "tab.new"][-1]["argv"]
        me = opened.split("its id: ")[-1]
        with contextlib.redirect_stderr(io.StringIO()) as said:
            self.assertIsNone(self.worker_hub(argv, me, XDG_RUNTIME_DIR=str(self.home / "elsewhere")))
        self.assertIn("a message would reach nobody", said.getvalue())
        worker = self.worker_hub(argv, me)
        self.assertEqual(worker.spool.root, manager.spool.root)
        # An entry the managers' hubs have delivered is not new to the worker's.
        self.t[0] += 3600
        self.hub(self.home, "t1").send("shop", "Do it", "task", "Old work")
        manager.dispatch.run_once()
        worker.dispatch.now = manager.dispatch.now
        worker.dispatch.run_once()
        self.assertEqual((self.queued("t2"), self.herdr.sent), ([], []))

    def test_a_worker_from_an_older_folder_is_read_but_not_resumed(self):
        ini, part = initiative.load(self.home, "shop"), initiative.Part("docs")
        part.folder = self.folder
        head = {"type": "session_meta", "payload": {"id": self.sid, "cwd": str(self.folder)}}
        for store in (self.home / ".codex/sessions", self.home / codex_home.HOME / "sessions"):
            old = store / self.path.relative_to(self.kept / "sessions")
            old.parent.mkdir(parents=True)
            old.write_text(json.dumps(head) + "\n")
            with self.subTest(store):
                self.assertEqual(agent_read.record_path(self.home, "codex", str(self.folder), self.sid), old)
                with self.assertRaisesRegex(ValueError, "can't be resumed"):
                    codex_worker.worker_command(self.home, ini, part, "", resume=self.sid)
            old.unlink()

    def test_a_ticket_goes_with_the_worker_and_comes_back_with_a_resume(self):
        ini = test_cos_mcp.cos_mcp.ini_lib.load(self.home, "shop")
        part = test_cos_mcp.cos_mcp.ini_lib.Part("docs")
        part.folder, part.ticket = self.folder, "SHOP-12"
        with patch.object(codex_worker.own_ticket, "way", return_value={"server": {}}):
            argv, task = codex_worker.worker_command(self.home, ini, part, "")
            self.assertIn("Your ticket is SHOP-12: the cos tool ticket reads it", task)
            home = next(a.removeprefix("CODEX_HOME=") for a in argv if a.startswith("CODEX_HOME="))
            self.assertIn(f'COS_WORKER_HOME="{home}"', " ".join(argv))
            part.ticket = ""
            codex_worker.own_ticket.keep(self.kept, "SHOP-7", {"server": {}})
            self.path.write_text(json.dumps({"payload": {"id": self.sid, "cwd": str(part.folder)}}) + "\n")
            with patch.object(codex_worker.codex_record, "locate", return_value=self.path):
                argv, _ = codex_worker.worker_command(self.home, ini, part, "", resume=self.sid)
        self.assertIn(f'COS_WORKER_HOME="{self.kept}"', " ".join(argv))
        self.assertEqual(codex_worker.own_ticket.kept(self.kept), "SHOP-7")

    def test_a_ticket_is_checked_before_a_tab_and_is_for_codex_only(self):
        manager = self.hub(self.home, "t1")
        for harness, says in (("codex", r"SHOP-12: shop has no \[board\]"), ("claude", "is for a Codex worker")):
            with self.subTest(harness), self.assertRaisesRegex(test_cos_mcp.cos_mcp.Refused, says):
                manager.open_agent("shop", "docs", "Do it", folder=str(self.folder), harness=harness, ticket="SHOP-12")
        with self.assertRaisesRegex(test_cos_mcp.cos_mcp.Refused, "only to new ordinary workers"):
            manager.open_agent("shop", "docs", resume=self.sid, harness="codex", ticket="SHOP-12")

    def test_a_resumed_worker_is_in_its_own_home_again(self):
        ini, part = initiative.load(self.home, "shop"), initiative.Part("docs")
        part.folder = self.folder
        head = {"type": "session_meta", "payload": {"id": self.sid, "cwd": str(self.folder)}}
        self.path.write_text(json.dumps(head) + "\n")
        argv, _ = codex_worker.worker_command(self.home, ini, part, "", resume=self.sid)
        self.assertIn(f"CODEX_HOME={self.kept}", argv)
        self.assertNotIn(f"CODEX_HOME={self.kept}", codex_worker.worker_command(self.home, ini, part, "")[0])

    def test_its_tool_servers_are_in_its_home_and_not_on_its_command_line(self):
        ini, part = initiative.load(self.home, "shop"), initiative.Part("docs")
        part.folder = self.folder
        server = {"command": "db", "env": {"KEY": "k-1"}}
        with patch.object(codex_worker.launcher_servers, "record", return_value={"db": server}) as asked:
            codex_worker.worker_command(self.home, ini, part, "")
            asked.assert_not_called()
            (ini.notes / "codex-tools.toml").write_text(
                f'[servers.db]\nenvironment = "local"\nat = "{launcher_servers.where(server)}"\ntools = ["read"]\n'
            )
            argv, task = codex_worker.worker_command(self.home, ini, part, "")
        self.assertNotIn("k-1", " ".join(argv) + task)
        home = next(Path(a.removeprefix("CODEX_HOME=")) for a in argv if a.startswith("CODEX_HOME="))
        self.assertNotIn("k-1", (home / "config.toml").read_text())
        self.assertIn("codex-tools.py", (home / "config.toml").read_text())
        self.assertEqual(codex_proxy.read(home, "db").tools, ["read"])

    def test_model_reaches_native_cli_without_changing_approvals(self):
        self.opener = "t2"
        self.fake_worker(model="acme/model")
        im = self.hub(self.shop, self.opener)
        result = im.open_agent(
            "shop", "docs", "Check the docs", folder=str(self.folder), harness="codex", model="acme/model"
        )
        self.assertIn("its id:", result)

    def test_an_initiative_can_be_closed_to_codex(self):
        rules = self.home / "bin/projects.toml"
        rules.parent.mkdir(exist_ok=True)
        manager = self.hub(self.home, "t1")
        ini, part = initiative.load(self.home, "shop"), initiative.Part("docs")
        part.folder, part.task = self.folder, "Check"
        for rule, says in (("codex = false", "Codex workers are off for shop"), ("codex = 1", "takes codex = true")):
            rules.write_text(f"[projects.shop]\n{rule}\n")
            for preview in (True, False):
                with self.subTest(rule, preview=preview), self.assertRaisesRegex(test_cos_mcp.cos_mcp.Refused, says):
                    manager.open_agent(
                        "shop", "docs", "Check", folder=str(self.folder), harness="codex", preview=preview
                    )
            with self.assertRaisesRegex(ValueError, says):
                codex_worker.worker_command(self.home, ini, part, "", resume=self.sid)
        self.assertIsNone(self.herdr.snapshot().tab("shop", "docs"))
        rules.write_text('[projects.shop]\ncodex_closed = ["app/"]\n')
        self.assertIn("is refused: app/.", codex_worker.worker_command(self.home, ini, part, "")[1])

    def test_effort_reaches_native_cli(self):
        self.opener = "t1"
        self.fake_worker(model="acme/model", effort="medium")
        manager = self.hub(self.home, self.opener)
        asked = {"harness": "codex", "model": "acme/model", "effort": "medium"}
        plan = manager.open_agent("shop", "docs", "Check the docs", folder=str(self.folder), preview=True, **asked)
        self.assertIn("effort: medium", plan)
        self.assertIn(f"{self.cli} (codex-cli 9.9)", plan)
        self.assertIn("its id:", manager.open_agent("shop", "docs", "Check the docs", folder=str(self.folder), **asked))

    def tree(self, clone: Path, folder: Path) -> Path:
        name = f"feat/{folder.name}"
        subprocess.run(["git", "-C", clone, "worktree", "add", "-q", folder, "-b", name], check=True)
        return folder

    def not_there(self, folder: Path | str, says: str) -> None:
        manager = self.hub(self.home, "t1")
        for preview in (True, False):
            with (
                self.subTest(folder, preview=preview),
                self.assertRaisesRegex(test_cos_mcp.cos_mcp.Refused, f"{says}.*git worktree add"),
            ):
                manager.open_agent("shop", "docs", "Check", harness="codex", folder=str(folder), preview=preview)
        self.assertIsNone(self.herdr.snapshot().tab("shop", "docs"))

    def test_a_worker_starts_only_in_a_worktree_of_its_own_initiative(self):
        clone, other = self.home / "clone", self.home / "other"
        for folder in ("", clone, self.home):
            self.not_there(folder, "is not a git worktree")
        subprocess.run(["git", "clone", "-q", clone, other], check=True)
        self.not_there(self.tree(other, self.home / "theirs"), "is not a worktree of a clone of shop")
        forged = self.folder / "forged"  # a worker made a clone and a worktree of it inside its folder
        subprocess.run(["git", "clone", "-q", clone, forged], check=True)
        self.not_there(self.tree(forged, self.folder / "made"), "is not a worktree of a clone of shop")
        self.not_there(self.tree(clone, self.folder / "nested"), "are one inside the other")
        self.not_there(self.folder, "are one inside the other")

    def test_a_worktree_on_a_branch_it_cannot_commit_to_is_refused_at_the_start(self):
        for change in (("branch", "-m", "docs/shop-12"), ("checkout", "-q", "--detach")):
            subprocess.run(["git", "-C", self.folder, *change], check=True)
            self.not_there(self.folder, "only a feat/ or fix/ branch is a worker's own")

    def test_the_clones_in_its_folder_and_its_own_repos_beside_it_count(self):
        clone = self.home / "clone"
        inside, beside = clone / "app", self.home / "web"
        for path in (inside, beside):
            subprocess.run(["git", "clone", "-q", clone, path], check=True)
        manager = self.hub(self.home, "t1")
        for number, path in enumerate((inside, beside)):
            tree = self.tree(path, self.home / f"tree-{number}")
            if path == beside:
                self.not_there(tree, "is not a worktree of a clone of shop")
                (self.home / "bin").mkdir(exist_ok=True)
                (self.home / "bin/projects.toml").write_text('[projects.shop]\nrepos = [{ name = "acme/web" }]\n')
                subprocess.run(
                    ["git", "-C", path, "remote", "set-url", "origin", "git@github.com:acme/web.git"], check=True
                )
            manager.open_agent("shop", "docs", "Check", harness="codex", folder=str(tree), preview=True)

    def test_no_error_holds_a_variables_value(self):
        note = self.shop / "initiative.toml"
        text = note.read_text()
        manager = self.hub(self.home, "t1")
        note.write_text(f'env = {{ KEY = "{"k" * 300}" }}\n{text}')
        manager.open_agent("shop", "docs", "Check", harness="codex", folder=str(self.folder), preview=True)
        note.write_text(f'env = {{ KEY = "{self.folder}/k-1" }}\n{text}')
        with self.assertRaisesRegex(test_cos_mcp.cos_mcp.Refused, "a variable of shop uses something") as said:
            manager.open_agent("shop", "docs", "Check", harness="codex", folder=str(self.folder), preview=True)
        self.assertNotIn("k-1", str(said.exception))
        loop = self.home / "loop-k-2"
        loop.symlink_to(loop)
        note.write_text(f'env = {{ KEY = "{loop}" }}\n{text}')
        with self.assertRaisesRegex(test_cos_mcp.cos_mcp.Refused, "can't be followed") as said:
            manager.open_agent("shop", "docs", "Check", harness="codex", folder=str(self.folder), preview=True)
        self.assertNotIn("k-2", str(said.exception))

    def test_a_worker_never_starts_where_something_else_runs(self):
        holder = self.tree(self.home / "clone", self.home / "holder")
        program = holder / "bin/claude-shop"
        program.parent.mkdir()
        program.write_text("#!/bin/sh\n")
        program.chmod(0o755)
        middle, link = self.home / "middle", self.home / "claude-shop"
        middle.symlink_to(program)
        link.symlink_to(middle)
        (holder / "again").symlink_to("/bin/sh")
        through = self.home / "through"
        through.symlink_to(holder / "again")
        note, blog = self.shop / "initiative.toml", self.home / "initiatives/blog/initiative.toml"
        text, theirs = note.read_text(), blog.read_text()
        for line in (
            f"{link} --local",
            f"bash {program} --local",
            f"env SETTINGS={holder}/s.json claude",
            f"claude --settings={holder}/s.json",
            f"{through} -l",
        ):
            note.write_text(re.sub("^launcher.*$", f'launcher = "{line}"', text, flags=re.MULTILINE))
            self.not_there(holder, "outside a worker's sandbox")
        note.write_text(text.replace('"npm start"', f'"cd {holder} && npm start"'))
        self.not_there(holder, "outside a worker's sandbox")
        note.write_text(text)
        blog.write_text(f'{theirs}\nfolder = "{holder}/docs"\n')
        self.not_there(holder, "outside a worker's sandbox")
        blog.write_text(theirs)
        with patch.dict(os.environ, PATH=f"{holder}/bin:{os.environ['PATH']}"):
            self.not_there(holder, "outside a worker's sandbox")
        self.hub(self.home, "t1").open_agent("shop", "docs", "Check", harness="codex", folder=str(holder), preview=True)

    def test_unsuitable_choices_are_refused_in_preview_and_before_a_tab(self):
        manager = self.hub(self.home, "t1")
        old = fake_cli(self.home / "old", options="--help")
        cases = [
            ("no --no-daemon", old, {}),
            ("doesn't offer acme/new; it has acme/model", self.cli, {"model": "acme/new"}),
            ("no effort high; it has low, medium", self.cli, {"model": "acme/model", "effort": "high"}),
            ("one word", self.cli, {"effort": 'a" b'}),
        ]
        for reason, cli, fields in cases:
            for preview in (True, False):
                with (
                    self.subTest(reason, preview=preview),
                    patch.object(codex_cli.shutil, "which", return_value=cli),
                    self.assertRaisesRegex(test_cos_mcp.cos_mcp.Refused, reason),
                ):
                    manager.open_agent(
                        "shop", "docs", "Check", folder=str(self.folder), harness="codex", preview=preview, **fields
                    )
        with self.assertRaisesRegex(test_cos_mcp.cos_mcp.Refused, "for Codex workers"):
            manager.open_agent("shop", "docs", "Check", folder=str(self.folder), harness="claude", effort="medium")
        self.assertIsNone(self.herdr.snapshot().tab("shop", "docs"))

    def test_the_manager_can_name_the_cli(self):
        settings = self.home / "manager.toml"
        before = settings.read_text() if settings.exists() else ""
        named = fake_cli(self.home / "named", catalog="not json")
        settings.write_text(f'{before}\n[codex]\ncommand = "{named}"\n')
        # A CLI that can't list its models is trusted with any.
        self.assertEqual(codex_cli.check(self.home, codex_cli.Wanted("acme/new", "high")).binary, named)
        for wrong in ("codex", str(self.home), str(self.home / "gone")):
            settings.write_text(f'{before}\n[codex]\ncommand = "{wrong}"\n')
            with self.subTest(wrong), self.assertRaisesRegex(ValueError, "executable"):
                codex_cli.check(self.home)

    def test_plans_are_side_effect_free_and_reject_flags(self):
        manager = self.hub(self.home, "t1")
        for name, via in (("pi", "Pi gate"), ("codex", "terminal"), ("claude", "Claude settings")):
            plan = manager.open_agent(
                "shop", "docs", "Check", folder=str(self.folder), harness=name, model="acme/model", preview=True
            )
            self.assertIn(via, plan)
            self.assertIn("acme/model (override)", plan)
            self.assertIn("Resume with the same harness", plan)
            with self.assertRaisesRegex(test_cos_mcp.cos_mcp.Refused, "empty"):
                manager.open_agent(
                    "shop", "docs", "  ", folder=str(self.folder), harness=name, model="acme/model", preview=True
                )
            with self.assertRaisesRegex(test_cos_mcp.cos_mcp.Refused, "identifier"):
                manager.open_agent("shop", "docs", "Check", folder=str(self.folder), harness=name, model="--other")
        self.assertIsNone(self.herdr.snapshot().tab("shop", "docs"))

    def test_im_and_scope(self):
        self.opener = "t2"
        self.fake_worker()
        im = self.hub(self.shop, self.opener)
        with self.assertRaises(test_cos_mcp.cos_mcp.Refused):
            im.open_agent("blog", "docs", "Check the docs", harness="codex")
        self.assertIn(
            "its id:", im.open_agent("shop", "docs", "Check the docs", folder=str(self.folder), harness="codex")
        )

    def test_bare_shell_is_not_success(self):
        manager = self.hub(self.home, "t1")
        with self.assertRaisesRegex(test_cos_mcp.cos_mcp.Refused, "registration"):
            manager.open_agent("shop", "docs", "Check the docs", folder=str(self.folder), harness="codex")

    def test_missing_cli_leaves_the_space_unchanged(self):
        manager = self.hub(self.home, "t1")
        with (
            patch.object(codex_cli.shutil, "which", return_value=None),
            self.assertRaisesRegex(test_cos_mcp.cos_mcp.Refused, "PATH"),
        ):
            manager.open_agent("shop", "docs", "Check the docs", folder=str(self.folder), harness="codex")
        self.assertIsNone(self.herdr.snapshot().tab("shop", "docs"))

    def test_wrong_launch_marker_and_child_threads_cannot_bind(self):
        task = "Check the docs\nHerdr launch ID: " + "b" * 32
        head = {"type": "session_meta", "payload": {"id": self.sid, "cwd": str(self.folder)}}
        item = {"type": "UserMessage", "content": [{"type": "text", "text": task}]}
        message = {"type": "event_msg", "payload": {"type": "item_completed", "item": item}}

        def write():
            self.path.write_text(json.dumps(head) + "\n" + json.dumps(message) + "\n")

        write()
        self.assertEqual(codex_worker.find_session(self.home, "shop", self.folder, task + "c"), "")
        self.assertEqual(codex_worker.find_session(self.home, "shop", self.folder, task), self.sid)
        head["payload"]["parent_thread_id"] = self.sid
        write()
        self.assertEqual(codex_worker.find_session(self.home, "shop", self.folder, task), "")
        self.assertIsNone(agent_read.record_path(self.home, "codex", str(self.folder), self.sid))

    def test_manager_home_cannot_be_a_worker_folder(self):
        manager = self.hub(self.home, "t1")
        for home in (self.home, self.shop):
            with self.assertRaisesRegex(test_cos_mcp.cos_mcp.Refused, "folder"):
                manager.open_agent("shop", "docs", "Check the docs", folder=str(home), harness="codex")
        self.assertIsNone(self.herdr.snapshot().tab("shop", "docs"))
