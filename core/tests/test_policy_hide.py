"""A search from above a hidden path runs, and prints nothing from it."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_policy_paths import Gate

CORE = Path(__file__).resolve().parents[1]
SECRET = "hunter2"
DRIVER = """
import gate from "GATE";
const on = {}, event = { toolName: "bash", toolCallId: "c1", input: { command: process.argv[2] } };
gate({ on: (name, handler) => { on[name] = handler; } });
const blocked = on.tool_call(event, { cwd: process.cwd() });
const changed = on.tool_result({ ...event, content: [{ type: "text", text: "found" }] });
console.log(JSON.stringify({ input: event.input, blocked, content: changed?.content }));
"""


class HiddenPaths(Gate):
    """The shop's folder with a hidden keys/ and a hidden login file beside ordinary code."""

    def setUp(self) -> None:
        super().setUp()
        self.keys, self.login = self.shop / "keys", self.shop / "app" / "login.json"
        for folder in (self.keys / "old", self.shop / "app" / "ui"):
            folder.mkdir(parents=True)
        for path in (self.keys / "a.json", self.keys / "old" / "b.json", self.login):
            path.write_text(f'{{"password": "{SECRET}"}}\n', encoding="utf-8")
        for path in (self.shop / "app" / "main.py", self.shop / "app" / "ui" / "form.json", self.shop / "notes.md"):
            path.write_text("password field\n", encoding="utf-8")
        (self.shop / "again").symlink_to(self.shop)
        self.hide(self.keys, self.login)

    def hide(self, *paths: Path) -> None:
        self.rules("Bash", "Read", "Grep", "mcp__board__*", protected_paths=[], hidden_paths=[str(p) for p in paths])

    def run_allowed(self, command: str, cwd: Path) -> str:
        """What the shell prints for a call, run as the gate lets it run."""
        result = self.call("bash", {"command": command}, cwd)
        self.assertEqual(result["decision"], "allow", result)
        env = {"PATH": os.environ["PATH"], "HOME": str(self.root), "LC_ALL": "C"}
        run = subprocess.run(
            ["bash", "-c", result.get("command", command)],
            cwd=cwd, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False,
        )  # fmt: skip
        self.assertNotIn(SECRET, run.stdout + run.stderr, result)
        return run.stdout

    def test_a_search_from_above_leaves_them_out(self) -> None:
        app = self.shop / "app"
        for command, cwd in (
            ("grep -rn password .", self.shop),
            ("grep -rn password", self.shop),
            ("grep -rni -e password .", self.shop),
            ("grep -rn --include='*.json' password .", self.shop),
            ("grep -rn password -- .", self.shop),
            ("grep -rn -- password app", self.shop),
            (f"grep -rn password {self.shop}", self.root),
            ("grep -rn password ..", app),
            ("cd app && grep -rn password .", self.shop),
            ("grep -rn password . | head -20", self.shop),
            ("timeout 20 grep -rn password .", self.shop),
            ("grep -d recurse password .", self.shop),
            ("git status; grep -rn password app", self.shop),
        ):
            with self.subTest(command=command):
                self.assertIn("password field", self.run_allowed(command, cwd))

    @unittest.skipUnless(shutil.which("rg"), "needs ripgrep")
    def test_ripgrep_leaves_them_out(self) -> None:
        app = self.shop / "app"
        for command, cwd in (
            ("rg password", self.shop),
            ("rg -n --hidden -uuu password .", self.shop),
            ("rg password -g '*.json'", self.shop),
            ("rg password --iglob '*.JSON' .", self.shop),
            ("rg -tjson password ./", self.shop),
            ("rg -C2 password app", self.shop),
            ("rg password app/..", self.shop),
            ("rg password again", self.shop),
            ("rg password ..", app),
            (f"rg password {self.shop}", self.root),
            (f"rg password {self.shop / 'again'}", self.shop),
            ("rg -- password .", self.shop),
            ("rg -e password -- app", self.shop),
            ("cd app; rg password", self.shop),
            ("rg -l password . | sort", self.shop),
            ("rg password $PWD", self.shop),
        ):
            with self.subTest(command=command):
                self.assertTrue(self.run_allowed(command, cwd).strip())

    @unittest.skipUnless(shutil.which("rg"), "needs ripgrep")
    def test_another_path_of_the_same_name_is_still_searched(self) -> None:
        (self.shop / "app" / "keys").mkdir()
        (self.shop / "app" / "keys" / "map.json").write_text("password field\n", encoding="utf-8")
        self.assertIn("app/keys/map.json", self.run_allowed("rg password .", self.shop))

    def test_the_answer_says_what_was_left_out(self) -> None:
        result = self.call("bash", {"command": "grep -rn password ."}, self.shop)
        self.assertEqual(result["left_out"], [str(self.keys), str(self.login)])
        self.assertTrue(result["command"].startswith("grep -rn password . --exclude-dir=keys"))
        for command in ("grep -rn password docs", "rg password notes.md", "grep password notes.md", "git status"):
            with self.subTest(command=command):
                self.assertNotIn("command", self.call("bash", {"command": command}, self.shop))

    def test_naming_one_is_refused(self) -> None:
        self.assert_bash(
            "deny", self.shop,
            "cat keys/a.json", "rg password keys", "grep -r password keys/old", "rg password app/login.json",
            "rg password app/*", "rg -f keys/a.json .", "grep -rf app/login.json .", "rg -e x keys/a.json",
            "cd keys && rg password", "rg password again/keys", "python3 -c 'open(\"keys/a.json\")'",
            f"rg password {self.keys}", "ls keys", "rg -e -g keys/a.json", "find keys -name a.json",
            "find docs -exec cat keys/a.json +",
        )  # fmt: skip
        for tool in ("read", "grep"):
            self.assertEqual(self.call(tool, {"path": "keys/a.json", "pattern": "x"}, self.shop)["decision"], "deny")

    def test_what_would_open_them_on_its_way_is_refused_with_what_works(self) -> None:
        for command in (
            "cp -r . /tmp/copy", "tar czf /tmp/shop.tgz .", "diff -r app other", "bash -c 'grep -r password .'",
            "find . -name '*.json' -exec cat {} +", "find . -type f | xargs grep password", "find . -delete",
            "git grep --untracked password", "rg --some-new-option password .", "rg password . # all",
            "POSIXLY_CORRECT=1 grep -r password .", "ag password", "grep -Rn password docs", "rg -L password docs",
        ):  # fmt: skip
            with self.subTest(command=command):
                result = self.call("bash", {"command": command}, self.shop)
                self.assertEqual((result["decision"], result["rule"]), ("deny", "never-list"), result)
                self.assertIn("search with a plain `rg` or `grep -r`", result["reason"])

    def test_listing_names_stays_open(self) -> None:
        top = self.shop / "login.json"
        top.write_text(SECRET, encoding="utf-8")
        self.hide(self.keys, top)
        for command in (
            "find . -name '*.json'", "find . -type f | head -5", "find . -path ./keys -prune -o -name '*.py'",
            "tree", "ls -R", "du -a . | sort -n",
        ):  # fmt: skip
            with self.subTest(command=command):
                result = self.call("bash", {"command": command}, self.shop)
                self.assertEqual(result["decision"], "allow", result)
                self.assertNotIn("command", result)

    def test_a_name_that_is_a_pattern_is_refused(self) -> None:
        odd = self.shop / "keys[1]"
        odd.mkdir()
        self.hide(odd)
        self.assert_bash("deny", self.shop, "rg password .", "grep -r password .")

    def test_a_protected_path_still_stops_the_search(self) -> None:
        self.rules("Bash", hidden_paths=[str(self.keys)])
        self.assert_bash("deny", self.shop, "rg password .", "find . -name x")

    def test_the_change_needs_a_rule_that_allows_the_search(self) -> None:
        self.rules("Bash(git status *)", protected_paths=[], hidden_paths=[str(self.keys)])
        result = self.call("bash", {"command": "rg password ."}, self.shop)
        self.assertEqual(result["decision"], "deny")
        self.assertNotIn("command", result)

    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_the_gate_runs_the_changed_search_and_says_so(self) -> None:
        driver = self.root / "driver.mjs"
        driver.write_text(DRIVER.replace("GATE", (CORE / "pi" / "cos-gate.ts").as_uri()), encoding="utf-8")
        env = {
            "PATH": os.environ["PATH"], "HOME": str(self.root), "MANAGER_HOME": str(self.home),
            "XDG_RUNTIME_DIR": str(self.root), "COS_INITIATIVE": "shop", "COS_ROLE": "agent",
        }  # fmt: skip

        def through(command: str) -> dict:
            run = subprocess.run(
                ["node", "--experimental-strip-types", "--no-warnings", str(driver), command],
                cwd=self.shop, env=env, capture_output=True, text=True, check=True,
            )  # fmt: skip
            return json.loads(run.stdout)

        searched = through("grep -rn password .")
        self.assertIn("--exclude-dir=keys", searched["input"]["command"])
        self.assertNotIn("blocked", searched)
        self.assertEqual(searched["content"][0], {"type": "text", "text": "found"})
        self.assertIn(f"Left out of this search by policy, with what else has the same name: {self.keys}",
                      searched["content"][1]["text"])  # fmt: skip
        self.assertEqual(through("git status"), {"input": {"command": "git status"}})
        self.assertTrue(through("cat keys/a.json")["blocked"]["block"])


if __name__ == "__main__":
    unittest.main()
