"""Tests for core/bin/private-guard.py. Run: python3 -m pytest -q core/tests/test_private_guard.py"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "bin" / "private-guard.py"
SPEC = importlib.util.spec_from_file_location("private_guard", SCRIPT)
guard = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(guard)

GIT_ENV = {
    "GIT_AUTHOR_NAME": "Ann",
    "GIT_AUTHOR_EMAIL": "ann@example.com",
    "GIT_COMMITTER_NAME": "Ann",
    "GIT_COMMITTER_EMAIL": "ann@example.com",
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
}


class PrivateGuardTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        # A manager home with three initiatives; the guard runs as the "blog" initiative.
        self.manager = root / "manager"
        (self.manager / "initiatives" / "blog").mkdir(parents=True)
        (self.manager / "initiatives" / "shop").mkdir()
        (self.manager / "initiatives" / "notes.md").write_text("x\n")
        (self.manager / "initiatives" / "README.md").write_text("x\n")
        self.home = self.manager / "initiatives" / "blog"
        (self.home / "private-guard.txt").write_text("# made-up private names\n\nAcme\nWidgetCo\n")
        self.repo = root / "repo"
        self.repo.mkdir()
        self.git("init", "-q", "-b", "main")
        self.commit("README.md", "# Project\n\nblog is this repo's own name.\n", "Docs: start")
        self.git("checkout", "-q", "-b", "feat/thing")
        self.root = root

    def git(self, *args: str) -> str:
        env = {**os.environ, **GIT_ENV}
        return subprocess.run(
            ["git", "-C", str(self.repo), *args], check=True, capture_output=True, text=True, env=env
        ).stdout

    def commit(self, path: str, content: str, message: str) -> None:
        target = self.repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)
        self.git("add", "--", path)
        self.git("commit", "-q", "-m", message)

    def run_guard(self, *extra: str, range_: str = "main..HEAD", home: Path | None = None) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        argv = ["--home", str(home or self.home), *extra, str(self.repo), range_]
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = guard.main(argv, env={})
        return code, out.getvalue(), err.getvalue()

    def assert_no_leak(self, *texts: str) -> None:
        for text in texts:
            for secret in ("acme", "widgetco", "shop", "notes", str(self.root)):
                self.assertNotIn(secret, text.lower())

    def test_clean_change_exits_zero(self) -> None:
        self.commit(
            "src/app.py",
            "print('hello')\nPATH = '/home/ann/x'\n",
            "App: say hello\n\nCo-Authored-By: Bot <noreply@anthropic.com>\n",
        )
        code, out, err = self.run_guard()
        self.assertEqual(code, 0, out + err)
        self.assertIn("clean: 2 added lines in 1 files, 1 commits", out)

    def test_listed_name_in_added_line_any_case(self) -> None:
        self.commit("src/app.py", "one\nclient = 'ACME corp'\nthree\n", "App: add client")
        code, out, err = self.run_guard()
        self.assertEqual(code, 1)
        self.assertEqual(out.splitlines(), ["src/app.py:2 name"])
        self.assertIn("1 hits", err)
        self.assert_no_leak(out, err)

    def test_line_numbers_across_hunks(self) -> None:
        self.commit("a.txt", "".join(f"line {n}\n" for n in range(1, 21)), "Docs: lines")
        self.git("checkout", "-q", "main")
        self.git("merge", "-q", "feat/thing")
        self.git("checkout", "-q", "feat/thing")
        lines = [f"line {n}\n" for n in range(1, 21)]
        lines[2] = "widgetco here\n"
        lines.insert(15, "and acme here\n")
        self.commit("a.txt", "".join(lines), "Docs: change lines")
        code, out, _ = self.run_guard()
        self.assertEqual(code, 1)
        self.assertEqual(out.splitlines(), ["a.txt:3 name", "a.txt:16 name"])

    def test_removed_lines_are_not_flagged(self) -> None:
        self.commit("a.txt", "acme\nkeep\n", "Docs: a")
        self.git("checkout", "-q", "main")
        self.git("merge", "-q", "feat/thing")
        self.git("checkout", "-q", "feat/thing")
        self.commit("a.txt", "keep\n", "Docs: drop a line")
        code, out, err = self.run_guard()
        self.assertEqual(code, 0, out + err)

    def test_initiative_names_but_not_the_callers_own(self) -> None:
        self.commit("a.txt", "the blog repo\nfor the shop\nsee notes\nREADME\n", "Docs: a")
        code, out, _ = self.run_guard()
        self.assertEqual(code, 1)
        self.assertEqual(out.splitlines(), ["a.txt:2 initiative", "a.txt:3 initiative"])

    def test_built_in_checks(self) -> None:
        content = (
            "\n".join(
                [
                    "host 100.101.102.103",  # tailnet address
                    "lan 192.168.77.20 and 10.1.2.3",  # private addresses
                    "public 8.8.8.8 and 127.0.0.1",  # allowed
                    "box.tail1234.ts.net",  # tailnet host
                    "open /home/bob/todo.txt",  # a real-looking home
                    "made up /home/ann/x and /Users/me/y",
                    "mail bob@corpmail.io",  # a real-looking address
                    "ann@example.com x@site.invalid noreply@anthropic.com 1+a@users.noreply.github.com",
                    "version 1.2.3.4.5",
                ]
            )
            + "\n"
        )
        self.commit("a.txt", content, "Docs: a")
        code, out, _ = self.run_guard()
        self.assertEqual(code, 1)
        self.assertEqual(
            out.splitlines(),
            [
                "a.txt:1 private-ip",
                "a.txt:2 private-ip",
                "a.txt:4 tailnet-host",
                "a.txt:5 home-path",
                "a.txt:7 email",
            ],
        )

    def test_line_that_looks_like_a_diff_header_is_content(self) -> None:
        self.commit("a.txt", "++ acme\n", "Docs: a")
        code, out, _ = self.run_guard()
        self.assertEqual(code, 1)
        self.assertEqual(out.splitlines(), ["a.txt:1 name"])

    def test_private_path_is_numbered_not_printed(self) -> None:
        self.commit("clients/acme/notes.txt", "mail bob@corpmail.io\n", "Docs: a")
        self.commit("z.txt", "fine\n", "Docs: z")
        code, out, err = self.run_guard()
        self.assertEqual(code, 1)
        self.assertEqual(out.splitlines(), ["file-1 name", "file-1 initiative", "file-1:1 email"])
        self.assert_no_leak(out, err)

    def test_commit_messages(self) -> None:
        self.commit("a.txt", "fine\n", "Docs: fine\n\nAsked by WidgetCo.\n")
        short = self.git("rev-parse", "--short", "HEAD").strip()
        code, out, _ = self.run_guard()
        self.assertEqual(code, 1)
        self.assertEqual(out.splitlines(), [f"commit-{short}:3 name"])

    def test_branch_name(self) -> None:
        self.git("checkout", "-q", "-b", "feat/acme-login")
        self.commit("a.txt", "fine\n", "Docs: fine")
        code, out, err = self.run_guard()
        self.assertEqual(code, 1)
        self.assertEqual(out.splitlines(), ["branch name"])
        self.assert_no_leak(out, err)

    def test_named_head_branch_is_checked(self) -> None:
        self.git("checkout", "-q", "-b", "shop-fix")
        self.commit("a.txt", "fine\n", "Docs: fine")
        self.git("checkout", "-q", "main")
        code, out, _ = self.run_guard(range_="main...shop-fix")
        self.assertEqual(code, 1)
        self.assertEqual(out.splitlines(), ["branch initiative"])

    def test_text_files(self) -> None:
        self.commit("a.txt", "fine\n", "Docs: fine")
        title = self.root / "title.txt"
        title.write_text("Docs: fine\n")
        body = self.root / "body.txt"
        body.write_text("Summary\n\nFor Acme.\n")
        code, out, err = self.run_guard("--text", str(title), "--text", str(body))
        self.assertEqual(code, 1)
        self.assertEqual(out.splitlines(), ["text-2:3 name"])
        self.assert_no_leak(out, err)

    def test_diff_is_against_the_merge_base(self) -> None:
        self.commit("a.txt", "fine\n", "Docs: fine")
        self.git("checkout", "-q", "main")
        self.commit("b.txt", "acme\n", "Docs: on main")
        self.git("checkout", "-q", "feat/thing")
        code, out, err = self.run_guard(range_="main...feat/thing")
        self.assertEqual(code, 0, out + err)
        code, out, err = self.run_guard(range_="main")
        self.assertEqual(code, 0, out + err)

    def test_home_from_environment(self) -> None:
        self.commit("a.txt", "acme\n", "Docs: a")
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = guard.main([str(self.repo), "main..HEAD"], env={"MANAGER_HOME": str(self.home)})
        self.assertEqual((code, out.getvalue()), (1, "a.txt:1 name\n"))

    def test_errors_exit_two_without_leaking(self) -> None:
        self.commit("a.txt", "acme\n", "Docs: a")
        cases = [
            {"range_": "main..nope"},
            {"range_": "main..--output=x"},
            {"home": self.root / "elsewhere"},
            {"extra": ("--text", str(self.root / "missing.txt"))},
        ]
        for case in cases:
            with self.subTest(case=case):
                code, out, err = self.run_guard(
                    *case.get("extra", ()), range_=case.get("range_", "main..HEAD"), home=case.get("home")
                )
                self.assertEqual(code, 2)
                self.assertEqual(out, "")
                self.assertTrue(err.startswith("private-guard: "))
                self.assert_no_leak(err)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = guard.main(["--home", str(self.home), str(self.root), "main..HEAD"], env={})
        self.assertEqual((code, err.getvalue()), (2, "private-guard: not a git repository\n"))

    def test_command_line(self) -> None:
        self.commit("a.txt", "acme\n", "Docs: a")
        run = subprocess.run(
            [sys.executable, str(SCRIPT), "--home", str(self.home), str(self.repo), "main..HEAD"],
            capture_output=True,
            text=True,
            env={**os.environ, **GIT_ENV},
            check=False,
        )
        self.assertEqual((run.returncode, run.stdout), (1, "a.txt:1 name\n"))


if __name__ == "__main__":
    unittest.main()
