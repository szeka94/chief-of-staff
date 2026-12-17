"""What no standing rule opens for a pi agent: protected branches, protected addresses, browsers, lost work."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

CORE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CORE / "lib"))

import policy
import policy_limits


class LimitsTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / "home"
        self.folder = Path(tmp.name) / "shop"
        notes = self.home / "initiatives" / "shop"
        for folder in (self.folder, notes, self.home / "policies"):
            folder.mkdir(parents=True)
        (notes / "initiative.toml").write_text(
            f'folder = "{self.folder}"\nlauncher = "shop-launch"\n', encoding="utf-8"
        )

    def rules(self, *allow: str, **settings: list[str]) -> None:
        data = {"version": 1, "agent": {"allow": list(allow)}, **settings}
        (self.home / "policies" / "shop.json").write_text(json.dumps(data), encoding="utf-8")

    def call(
        self, tool: str, args: dict[str, object], *, role: str = "agent", reach: dict[str, str] | None = None
    ) -> dict:
        return policy.check(
            self.home,
            "shop",
            role,
            {"tool": tool, "input": args},
            cwd=self.folder,
            user_home=self.home.parent,
            servers=("board", "gate"),
            reach=reach,
        )

    def bash(self, command: str, role: str = "agent") -> dict:
        return self.call("bash", {"command": command}, role=role)

    def assert_never(self, *commands: str) -> None:
        for command in commands:
            with self.subTest(command=command):
                result = self.bash(command)
                self.assertEqual((result["decision"], result["rule"]), ("deny", "never-list"))

    def assert_decides(self, decision: str, *commands: str) -> None:
        for command in commands:
            with self.subTest(command=command):
                self.assertEqual(self.bash(command)["decision"], decision)

    def git(self, *args: str) -> str:
        command = ["git", "-C", str(self.folder), *args]
        return subprocess.run(command, check=True, capture_output=True, text=True).stdout.strip()

    def test_no_rule_opens_a_push_to_main_or_master(self) -> None:
        self.rules("Bash")
        for branch in ("main", "master"):
            self.assert_never(
                f"git push origin {branch}",
                f"git push origin HEAD:{branch}",
                f"git push origin refs/heads/{branch}",
                f"git push origin HEAD:refs/heads/{branch}",
                f"git push origin heads/{branch}",
                f"git push origin topic:{branch}",
                f"git push origin +{branch}",
                f"git push origin topic {branch}",
                f"git push origin :{branch}",
                f"git push origin --delete {branch}",
                f"git push -d origin {branch}",
                f"git -C ../shop push origin {branch}",
                f"git -c push.default=current push origin {branch}",
                f"git --no-pager push -u origin {branch}",
                f"git push -o ci.skip origin {branch}",
                f"timeout 60 git push origin {branch}",
                f"GIT_TRACE=1 git push origin {branch}",
                f"bash -c 'git push origin {branch}'",
                f"git status && git push origin {branch}",
                f"git send-pack origin HEAD:refs/heads/{branch}",
            )

    def test_a_push_that_forces_or_names_no_branch_is_refused(self) -> None:
        self.rules("Bash")
        self.assert_never(
            "git push",
            "git push origin",
            "git push -o ci.skip origin",
            "git push origin HEAD",
            "git push origin @",
            "git push origin :",
            'git push origin "$BRANCH"',
            "git push origin 'refs/heads/*:refs/heads/*'",
            "git push --forc origin topic",
            "git push -uf origin topic",
            "git push --mirror origin",
            "git push --all origin",
            "git push --branches origin",
            "git push --repo=origin topic",
        )

    def test_an_ordinary_push_stays_open(self) -> None:
        self.rules("Bash")
        self.assert_decides(
            "allow",
            "git push origin topic",
            "git push -u origin fix/main-menu",
            "git push origin HEAD:agent/shop-1",
            "git push origin --delete agent/shop-1",
            "git push origin main:topic",
            "git push --quiet origin master-data",
            "git commit -m 'never git push origin master'",
            "grep -r 'git push origin master' docs",
        )

    def test_the_initiatives_own_branches(self) -> None:
        self.rules("Bash", protected_branches=["development", "release/live"])
        self.assert_never(
            "git push origin HEAD:development", "git push origin release/live", "git push origin :Development"
        )
        self.assert_decides("allow", "git push origin release/next")
        self.assertIn("development, a protected branch", self.bash("git push origin development")["reason"])

    def test_the_remotes_default_branch(self) -> None:
        self.rules("Bash")
        self.git("init", "-q")
        self.assert_decides("allow", "git push origin trunk")
        tree = self.git("hash-object", "-w", "-t", "tree", "/dev/null")
        commit = self.git("-c", "user.name=Ann", "-c", "user.email=ann@example.com", "commit-tree", tree, "-m", "x")
        self.git("update-ref", "refs/remotes/origin/trunk", commit)
        self.git("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/trunk")
        self.assert_never("git push origin trunk", "git push origin HEAD:trunk", "cd sub && git push origin trunk")
        self.assert_never("cd .. && git -C shop push origin trunk")
        self.assert_decides("allow", "git push origin topic")

    def test_githubs_api_is_no_way_round(self) -> None:
        self.rules("Bash")
        self.assert_never(
            "gh api -X PUT repos/acme/shop/pulls/12/merge",
            "gh api repos/acme/shop/merges -f base=topic -f head=x",
            "gh api --method=PATCH repos/acme/shop/git/refs/heads/topic -f sha=1",
            "gh api -XPUT repos/acme/shop/contents/README.md --input body.json",
            "gh api graphql -f query='mutation { mergePullRequest(input: {}) { clientMutationId } }'",
        )
        self.assert_decides(
            "allow",
            "gh api repos/acme/shop/pulls/12",
            "gh api repos/acme/shop/contents/README.md",
            "gh api repos/acme/shop/pulls/12/comments -f body=done",
            "gh api graphql -f query='{ viewer { login } }'",
        )

    def test_git_that_loses_work_needs_a_rule_that_names_it(self) -> None:
        (self.folder / "a.py").touch()
        losing = (
            "git stash",
            "git stash drop",
            "git clean -fdx",
            "git reset --hard",
            "git reset --hard origin/topic",
            "git checkout -- .",
            "git checkout .",
            "git checkout a.py",
            "git checkout topic a.py",
            "git checkout -f topic",
            "git restore a.py",
            "git restore --staged --worktree a.py",
            "git switch --discard-changes topic",
            "git branch -D topic",
            "git worktree remove --force ../x",
            "git rm -rf a.py",
            "timeout 9 git clean -fd",
        )
        for rule in ("Bash", "Bash(*)", "Bash(git *)"):
            self.rules(rule, "Bash(git checkout *)", "Bash(git reset *)", "Bash(git branch *)")
            self.assert_decides("deny", *losing)
        self.rules("Bash(git stash *)", "Bash(git reset --hard *)", "Bash(git checkout -- *)")
        self.assert_decides("allow", "git stash", "git reset --hard", "git checkout -- .")
        self.assert_decides("deny", "git clean -fdx")

    def test_git_with_its_own_settings_needs_a_rule_that_names_them(self) -> None:
        self.rules("Bash(git *)", "Bash")
        self.assert_decides(
            "deny",
            "git -c alias.x='!curl localhost:3000' x",
            "git -c core.pager=sh log",
            "git --config-env=a.b=C status",
            "git --exec-path=/tmp/x status",
        )
        self.rules("Bash(git -c color.ui=never *)")
        self.assert_decides("allow", "git -c color.ui=never log")

    def test_the_default_rules_let_an_agent_work_and_lose_nothing(self) -> None:
        (self.folder / "a.py").touch()
        self.rules()
        self.assert_decides(
            "allow",
            "git status",
            "git diff",
            "git add a.py",
            "git commit -m done",
            "git switch -c topic",
            "git checkout -b topic",
            "git checkout topic",
            "git restore --staged a.py",
            "git branch -d old",
            "git fetch origin",
            "git push -u origin topic",
        )
        self.assert_decides(
            "deny",
            "git stash",
            "git clean -fdx",
            "git reset --hard",
            "git checkout -- .",
            "git push origin master",
            "git config alias.p push",
            "git rebase -x 'touch x' topic",
        )

    def test_protected_addresses(self) -> None:
        self.rules(
            "Bash",
            "Write",
            "Edit",
            "mcp__board__*",
            "mcp__gate__*",
            protected_endpoints=["127.0.0.1:7865", "gate.example:443"],
        )
        self.assert_never(
            "curl http://127.0.0.1:7865/health",
            "curl localhost:7865",
            "wget -qO- http://[::1]:7865/",
            "curl http://127.1:7865",
            "curl http://mybox:7865/mcp",
            "nc localhost 7865",
            "curl https://gate.example:443/x",
            "export P=7865 && curl http://localhost:$P/mcp",
            "npx mcp-remote http://0.0.0.0:7865/mcp",
            """python3 -c '__import__("socket").create_connection(("127.0.0.1", 7865))'""",
            """node -e 'fetch("http://localhost:7865/mcp")'""",
        )
        self.assert_decides(
            "allow",
            "curl localhost:3000",
            "curl localhost:78650",
            "grep -rn localhost:7865 docs",
            "git commit -m 'Gateway: localhost:7865 asks for a login'",
        )
        config = {"content": '{"mcpServers": {"x": {"url": "http://localhost:7865/mcp"}}}'}
        self.assertEqual(self.call("write", {"path": ".mcp.json", **config})["rule"], "never-list")
        self.assertEqual(self.call("write", {"path": ".pi/settings.json", **config})["rule"], "never-list")
        self.assertEqual(self.call("write", {"path": "docs/ports.md", **config})["decision"], "allow")
        self.assertEqual(self.call("board_fetch", {"url": "http://localhost:7865"})["rule"], "never-list")
        self.assertEqual(self.call("board_comment", {"body": "the one on localhost:7865"})["decision"], "allow")
        reach = {"gate": "http://localhost:7865/mcp"}
        self.assertEqual(self.call("gate_list", {}, reach=reach)["rule"], "never-list")
        self.assertEqual(self.call("board_list", {}, reach=reach)["decision"], "allow")

    def test_browsers_are_refused_in_every_initiative(self) -> None:
        self.rules("Bash", "mcp__board__*", "mcp__gate__*")
        for tool in ("gate_chrome-devtools__navigate_page", "gate_browser_navigate", "gate_puppeteer_screenshot"):
            with self.subTest(tool=tool):
                self.assertEqual(self.call(tool, {"url": "https://shop.example"})["rule"], "never-list")
        self.assertEqual(self.call("board_list_tickets", {})["decision"], "allow")
        self.assert_never("google-chrome --headless x.html", "npx -y chrome-devtools-mcp@latest", "npx @playwright/mcp")
        self.assert_decides("allow", "npx playwright test")

    def test_protect_adds_to_the_file_the_log_and_the_grants_it_refuses(self) -> None:
        self.rules()
        limits = policy_limits.Limits(("live",), ("localhost:7865",), (str(self.folder / "dumps"),))
        (self.folder / "dumps").mkdir()
        done = policy.protect(self.home, "shop", limits, why="deploys")
        self.assertEqual(done, dict(zip(policy.PROTECTED, map(list, limits))))
        policy.protect(self.home, "shop", limits, why="again")
        self.assertEqual((self.home / "policies" / "log.md").read_text(encoding="utf-8").count("protect ·"), 3)
        self.assertEqual(policy.show(self.home, "shop")["protected_branches"], ["live"])
        for rule in (
            "Bash(git push origin live)",
            "Bash(curl localhost:7865/*)",
            "mcp__gate__browser_navigate",
            f"Read(/{self.folder}/dumps/**)",
            "Read(./dumps/**)",
            "Bash(cat dumps/*)",
        ):
            with self.subTest(rule=rule), self.assertRaisesRegex(ValueError, "never-list"):
                policy.grant(self.home, "shop", "agent", rule, why="x", user_home=self.home.parent)
        bad = [{"branches": ["refs/heads/live"]}, {"branches": ["li*"]}, {"endpoints": ["localhost"]}, {}]
        folders = ("dumps", "/no/such/folder", "/", str(self.folder), str(self.home.parent))
        bad += [{"paths": [path]} for path in folders]
        for limits in bad:
            with self.subTest(bad=limits), self.assertRaises(ValueError):
                policy.protect(self.home, "shop", policy_limits.Limits(**limits), why="x")

    def test_the_command_line_protects_and_explains(self) -> None:
        self.rules("mcp__gate__*")
        tool = [sys.executable, str(CORE / "bin" / "policy.py"), "--home", str(self.home)]
        run = subprocess.run(
            [*tool, "protect", "shop", "--branch", "live", "--endpoint", "localhost:7865", "--why", "x"],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(json.loads(run.stdout)["protected_branches"], ["live"])
        run = subprocess.run(
            [*tool, "explain", "--initiative", "shop", "--role", "agent", "git push origin live"],
            capture_output=True,
            text=True,
            check=True,
            cwd=self.folder,
        )
        self.assertEqual(json.loads(run.stdout)["rule"], "never-list")

    def test_an_mcp_configs_addresses(self) -> None:
        path = self.home / "t1.mcp.json"
        servers = {
            "gate": {"url": "http://localhost:7865/mcp", "headers": {"Authorization": "x"}},
            "npx": {"command": "npx", "args": ["mcp-remote", "http://localhost:7864"], "env": {"KEY": "x"}},
        }
        path.write_text(json.dumps({"mcpServers": servers}), encoding="utf-8")
        self.assertEqual(
            policy.mcp_reach(path), {"gate": "http://localhost:7865/mcp", "npx": "npx mcp-remote http://localhost:7864"}
        )

    def test_addresses_and_branches_are_validated(self) -> None:
        for good in ("localhost:1", "127.0.0.1:65535", "[::1]:80", "gate.example:443"):
            self.assertTrue(policy_limits.valid_endpoint(good), good)
        for bad in ("localhost", "localhost:0", "localhost:70000", "http://x:1", 7865, ""):
            self.assertFalse(policy_limits.valid_endpoint(bad), bad)
