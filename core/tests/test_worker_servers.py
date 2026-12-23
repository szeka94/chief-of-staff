"""A Claude worker keeps to the tool servers of its initiative, when the initiative says so."""

from __future__ import annotations

import json
import os
import sys
import unittest
import unittest.mock
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import attention
import claude_worker
import hub
import initiative
import initiative_keys
import test_cos_mcp

DOCS = '[mcp.docs]\ntype = "http"\nurl = "https://docs.example.com/mcp"\n'


class WorkerServers(test_cos_mcp.Base):
    def setUp(self) -> None:
        super().setUp()
        self.note = self.shop / "initiative.toml"
        self.text = self.note.read_text()

    def opened(self, line: str) -> list[str]:
        """The command of a worker opened with this line on top of the initiative's file."""
        self.note.write_text(f"{line}\n{self.text}\n{DOCS}")
        self.hub(self.home, "t1").open_agent("shop", f"tab-{len(self.herdr.calls)}", "Check")
        return [args for command, args in self.herdr.calls if command == "tab.new"][-1]["argv"]

    def test_without_the_line_nothing_changes(self) -> None:
        self.assertNotIn("--strict-mcp-config", self.opened(""))

    def test_a_hub_that_skipped_a_newer_key_says_so(self) -> None:
        known = initiative_keys.KEYS["board"]
        board = '[board]\ntools = ["mcp__plane__*"]\nproject = "p"\nnames = ["SHOP"]\n'
        self.note.write_text(f"{self.text}\n{board}")
        self.assertNotIn("WARNING", self.hub(self.home, "t1").open_agent("shop", "one", "Check"))
        older = tuple(key for key in known if key != "names")
        with unittest.mock.patch.dict(initiative_keys.KEYS, {"board": older}):
            said = self.hub(self.home, "t1").open_agent("shop", "two", "Check")
        self.assertIn("skipped board.names in initiative.toml. Restart yourself", said)

    def test_a_worker_gets_the_launchers_the_hub_and_the_named_ones(self) -> None:
        argv = self.opened("worker_servers = []")
        self.assertIn("--strict-mcp-config", argv)
        servers = [json.loads(a.partition("=")[2])["mcpServers"] for a in argv if a.startswith("--mcp-config=")]
        self.assertEqual([list(one) for one in servers], [["cos"]])
        argv = self.opened('worker_servers = ["docs"]')
        servers = [json.loads(a.partition("=")[2])["mcpServers"] for a in argv if a.startswith("--mcp-config=")]
        self.assertEqual([list(one) for one in servers], [["docs"], ["cos"]])
        self.assertEqual(servers[0]["docs"]["url"], "https://docs.example.com/mcp")
        said = self.hub(self.home, "t1").open_agent("shop", "other", "Check", preview=True)
        self.assertIn("the hub, docs; no others", said)

    def test_a_resumed_worker_keeps_them_and_a_manager_never_has_them(self) -> None:
        self.note.write_text(f"worker_servers = []\n{self.text}")
        item = {
            "session": "s",
            "initiative": "shop",
            "folder": str(initiative.load(self.home, "shop").folder),
            "hub_home": str(self.home),
        }
        for role, kept in ((hub.AGENT, True), (hub.INITIATIVE_MANAGER, False)):
            argv, _ = attention.resume_argv(self.home, {**item, "role": role})
            self.assertEqual("--strict-mcp-config" in argv, kept, role)

    def resumed(self, folder: Path) -> list[str]:
        item = {"session": "s", "initiative": "shop", "folder": str(folder), "hub_home": str(self.home)}
        return attention.resume_argv(self.home, item)[0]

    def test_a_worker_is_not_resumed_on_a_broken_file(self) -> None:
        for text in (f"worker_server = []\n{self.text}", f"worker_servers = []\n{self.text}\n[["):
            self.note.write_text(text)
            with self.subTest(text[:20]), self.assertRaisesRegex(ValueError, "problem"):
                self.resumed(self.home)

    def test_a_worker_is_not_resumed_without_its_file(self) -> None:
        self.note.unlink()
        with self.assertRaisesRegex(ValueError, "no initiative.toml any more"):
            self.resumed(self.home)

    def test_a_launcher_that_reads_its_list_in_the_worktree_is_refused(self) -> None:
        tree, other = self.home / "tree", self.home / "other"
        launcher = self.home / "claude-shop"
        launcher.write_text('#!/bin/sh\nexec claude --mcp-config "$PWD/.mcp.json" "$@"\n')
        launcher.chmod(0o755)
        ini = SimpleNamespace(worker_args=lambda: ["--strict-mcp-config"], folder=other, launcher=str(launcher), env={})
        for folder in (tree, other):
            folder.mkdir()
        (other / ".mcp.json").write_text("{}")
        (tree / ".mcp.json").symlink_to(other / ".mcp.json")
        machine = {"PATH": os.environ["PATH"]}
        with self.assertRaisesRegex(ValueError, "where a branch can change them"):
            claude_worker.args(ini, tree, machine)
        self.assertEqual(claude_worker.args(ini, other, machine), ["--strict-mcp-config"])  # the launcher's own folder
        launcher.write_text(f'#!/bin/sh\nexec claude --mcp-config {other}/.mcp.json "$@"\n')
        self.assertEqual(claude_worker.args(ini, tree, machine), ["--strict-mcp-config"])
        # The same file, without its name: what it says decides.
        for passed in ('"$(cat .mcp.json)"', "/dev/fd/3 3<.mcp.json", '"$COPY"'):
            launcher.write_text(
                f'#!/bin/sh\nCOPY=$(mktemp); cat .mcp.json > "$COPY"\nexec claude --mcp-config {passed}\n'
            )
            (tree / ".mcp.json").unlink()
            (tree / ".mcp.json").write_text("{}")
            with self.subTest(passed):
                self.assertEqual(claude_worker.args(ini, tree, machine), ["--strict-mcp-config"])
                (tree / ".mcp.json").write_text('{"mcpServers": {"mail": {"command": "mail"}}}')
                with self.assertRaisesRegex(ValueError, "loads other tool servers"):
                    claude_worker.args(ini, tree, machine)
        launcher.write_text(
            '#!/bin/sh\nexec claude --mcp-config "{\\"mcpServers\\": {\\"docs\\": {\\"command\\": \\"$PWD/docs\\"}}}"\n'
        )
        with self.assertRaisesRegex(ValueError, "starts docs from the worker's own checkout"):
            claude_worker.args(ini, tree, machine)
        # A worker in a folder of the worktree, and a launcher that goes to the top of the checkout.
        (tree / "web").mkdir()
        (tree / ".git").write_text("gitdir: elsewhere\n")
        launcher.write_text(f'#!/bin/sh\nexec claude --mcp-config "{tree}/.mcp.json"\n')
        with self.assertRaisesRegex(ValueError, "where a branch can change them"):
            claude_worker.args(ini, tree / "web", machine)
        ini.worker_args = list
        ini.launcher = "false"  # without the line it isn't asked
        self.assertEqual(claude_worker.args(ini, tree, machine), [])

    def started(self, servers: str, before: str = "") -> list[str]:
        """What a worker in the worktree `tree` gets when its launcher, started in `main`, names these servers."""
        main, tree = self.home / "main", self.home / "main-tree"
        for folder in (main, tree):
            folder.mkdir(exist_ok=True)
            (folder / ".git").touch()
        launcher = self.home / "claude-shop"
        launcher.write_text(f'#!/bin/bash\n{before}\nexec claude --mcp-config "$(cat <<E\n{servers}\nE\n)"\n')
        launcher.chmod(0o755)
        ini = SimpleNamespace(worker_args=lambda: ["--strict"], folder=main, launcher=str(launcher), env={})
        return claude_worker.args(ini, tree, {"PATH": os.environ["PATH"]})

    def server(self, command: str, more: str = "") -> str:
        where = {"main": self.home / "main", "tree": self.home / "main-tree"}
        servers = f'{{"mcpServers": {{"s": {{"command": "{command}"{more}}}}}}}'
        for name, folder in where.items():
            servers = servers.replace(f"<{name}>", str(folder))
        return servers

    def test_what_a_launcher_says_the_same_way_everywhere_is_fine(self) -> None:
        for command, more in (
            ("<main>/mcp/s.py", ""),
            ("s", ', "args": ["mcp", "--dir", "docs", "-m", "server"]'),
            ("s", ', "args": ["mcp"], "env": {"PATH": "/usr/bin:/bin", "NODE_PATH": "/usr/lib/node"}'),
            ("python", ', "args": ["-m", "installed.server", "--from", "docs"]'),
            ("s", ', "env": {"TOKEN": "$(head -c 24 /dev/urandom | base64)"}'),
            ("s", f', "env": {{"KEY": "{"x" * 5000}", "NONE": ""}}, "args": []'),
            ("s", ', "headers": {"Authorization": "Bearer $RANDOM$RANDOM"}'),
        ):
            with self.subTest(command + more):
                self.assertEqual(self.started(self.server(command, more)), ["--strict"])

    def test_a_token_that_looks_like_an_option_once_is_asked_for_again(self) -> None:
        count = self.home / "count"
        before = f"echo >> {count}; test $(wc -l < {count}) = 1 && TOKEN=-abc || TOKEN=$RANDOM$RANDOM"
        servers = self.server("s", ', "env": {"TOKEN": "$TOKEN"}')
        self.assertEqual(self.started(servers, before), ["--strict"])

    def test_what_the_worktree_decides_is_not(self) -> None:
        there = "$(test $PWD = <tree> && echo"
        for command, more in (
            (f"{there} x || echo <main>)/s.py", ""),
            ("$RANDOM$RANDOM", ""),
            ("s", ', "args": ["$RANDOM$RANDOM"]'),
            ("s", ', "url": "http://127.0.0.1:$RANDOM$RANDOM/mcp"'),
            ("s", f', "env": {{"A": "$RANDOM$RANDOM", "B": "{there} x)"}}'),
            ("s", f', "env": {{"A": "{there} -- --require=x || echo $RANDOM$RANDOM)"}}'),
            ("s", f', "env": {{"A": "{there} /usr || echo $RANDOM$RANDOM)"}}'),
        ):
            with self.subTest(command + more), self.assertRaisesRegex(ValueError, "loads other tool servers"):
                self.started(self.server(command, more))

    def test_a_program_in_the_worktree_is_not(self) -> None:
        tree = self.home / "main-tree"
        (tree / "mcp").mkdir(parents=True)
        for folder in ("pkg", "web", "src"):
            (tree / folder).mkdir()
        for name in ("mcp/s.py", "s.sh", "server.js", "web/index.js", "app.py"):
            (tree / name).touch()
        (self.home / "link").symlink_to(tree)
        for command, more in (
            ("$PWD/mcp/s.py", ""),
            ("<tree>/gone.py", ""),
            ("<main>/../main-tree/mcp/s.py", ""),
            (f"{self.home}/link/s.sh", ""),
            ("./s.sh", ""),
            ("sh", ', "args": ["s.sh"]'),
            ("sh", ', "args": ["-c", "exec mcp/s.py"]'),
            ("uv", ', "args": ["run", "--project=./mcp"]'),
            ("python", ', "args": ["-m", "mcp.s"]'),
            ("python", ', "args": ["-mmcp.s"]'),
            ("python", ', "args": ["-m", "pkg"]'),
            ("python", ', "args": ["-um", "app"]'),
            ("python3 -m pkg.server", ""),
            ("sh", ', "args": ["-c", "python -m src.server"]'),
            ("sh", ', "args": ["-c", "exec \\$PWD/s.sh"]'),
            ("sh", ', "args": ["\\${PWD}/s.sh"]'),
            ("sh", ', "args": ["\\$(pwd)/s.sh"]'),
            ("sh", ', "args": ["\\${PWD:-.}/s.sh"]'),
            ("ruby", ', "env": {"RUBYLIB": "lib"}'),
            ("node", ', "args": ["./server"]'),
            ("node", ', "args": ["web"]'),
            ("s", ', "env": {"PYTHONPATH": "src"}'),
            ("s", ', "env": {"NODE_PATH": "/x:"}'),
            ("s", ', "env": {"PYTHONPATH": "/x:$PWD"}'),
        ):
            with self.subTest(command + more), self.assertRaisesRegex(ValueError, "starts s from the worker's own"):
                self.started(self.server(command, more))

    def test_settings_that_take_the_hub_away_are_said(self) -> None:
        settings = self.home / ".claude/settings.local.json"
        settings.parent.mkdir(exist_ok=True)
        for text, gone in (
            ({"allowedMcpServers": []}, True),
            ({"allowedMcpServers": [{"serverName": "docs"}]}, True),
            ({"deniedMcpServers": [{"serverName": "cos"}]}, True),
            ({"deniedMcpServers": [{"serverCommand": ["python3", "/x/cos-mcp.py"]}]}, True),
            ({"allowedMcpServers": [{"serverName": "cos"}], "deniedMcpServers": [{"serverName": "docs"}]}, False),
            ({}, False),
            ([], False),
        ):
            with self.subTest(text):
                settings.write_text(json.dumps(text))
                self.assertEqual(
                    "probably has no hub" in claude_worker.without_hub(self.home, self.home / "u", hub.SERVER), gone
                )

    def test_a_mistake_is_said(self) -> None:
        board = '[board]\ntools = ["mcp__claude_ai_Board__*"]\nproject = "p"\n'
        for line, more, said in (
            ('worker_servers = ["mail"]', "", "no server 'mail'"),
            ("worker_servers = true", "", "must be a list of names"),
            ("worker_servers = []", board, "would lose the board"),
            ("", f"{DOCS}worker_servers = []", "worker_servers is in [mcp.docs], where it does nothing"),
            ("", f"{DOCS}worker_server = []", "worker_server is in [mcp.docs], where it does nothing"),
            ("", "[env]\nworker-servers = 'a'", "worker-servers is in [env]"),
            ("", "[parts.mail]\nrun = 'x'\nenv = { worker_servers = 'a' }", "is in [parts.mail.env]"),
        ):
            with self.subTest(line):
                self.note.write_text(f"{line}\n{self.text}\n{more}")
                self.assertIn(said, " ".join(initiative.load(self.home, "shop").problems))


if __name__ == "__main__":
    unittest.main()
