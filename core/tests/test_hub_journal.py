"""The hub's `journal` tool: a stamped line in the caller's own journal, committed by explicit path."""

from __future__ import annotations

import os
import subprocess
from datetime import datetime
from importlib import import_module
from pathlib import Path
from unittest import mock

from test_cos_mcp import Base, cos_mcp

GIT_ENV = {
    "GIT_AUTHOR_NAME": "Ann",
    "GIT_AUTHOR_EMAIL": "ann@example.com",
    "GIT_COMMITTER_NAME": "Ann",
    "GIT_COMMITTER_EMAIL": "ann@example.com",
}


def names(session: cos_mcp.Hub) -> list[str]:
    return [tool["name"] for tool in session.tools()]


class Journal(Base):
    def setUp(self) -> None:
        super().setUp()
        env = mock.patch.dict(os.environ, GIT_ENV)
        env.start()
        self.addCleanup(env.stop)
        self.stamp = datetime.fromtimestamp(self.t[0]).astimezone()
        self.day = self.stamp.date().isoformat()

    def git(self, *args: str) -> str:
        return subprocess.run(["git", "-C", str(self.home), *args], check=True, capture_output=True, text=True).stdout

    def repo(self) -> None:
        self.git("init", "-q")
        (self.home / "README.md").write_text("home\n", encoding="utf-8")
        self.git("add", "README.md")
        self.git("commit", "-qm", "start")

    def call(self, session: cos_mcp.Hub, **args: object) -> str:
        return session.call("journal", dict(args))

    def test_only_the_managers_have_it(self) -> None:
        self.assertIn("journal", names(self.hub(self.home, "t1")))
        self.assertIn("journal", names(self.hub(self.shop, "t2")))
        worker = self.hub(self.shop, "t3", agent=True, opened_by="t2")
        self.assertNotIn("journal", names(worker))
        with self.assertRaisesRegex(cos_mcp.Refused, "no tool 'journal' here"):
            worker.call("journal", {"text": "x"})

    def test_stamps_the_clock_and_adds_todays_heading(self) -> None:
        journal = self.shop / "journal.md"
        journal.write_text("# Journal\n\n## 2000-01-01\n\n09:00 [shop] old\n", encoding="utf-8")
        out = self.call(self.hub(self.shop, "t2"), text="merged the\nfix, watching CI")
        line = f"{self.stamp:%H:%M} [shop] merged the fix, watching CI"
        self.assertIn(line, out)
        self.assertIn("not committed: your home isn't in a git repo", out)
        self.assertEqual(
            journal.read_text(encoding="utf-8"),
            f"# Journal\n\n## 2000-01-01\n\n09:00 [shop] old\n\n## {self.day}\n\n{line}\n",
        )
        self.call(self.hub(self.shop, "t2"), text="second", tag="global")
        self.assertTrue(journal.read_text(encoding="utf-8").endswith(f"{line}\n{self.stamp:%H:%M} [global] second\n"))
        self.assertEqual(journal.read_text(encoding="utf-8").count(f"## {self.day}"), 1)

    def test_a_missing_journal_is_made(self) -> None:
        self.call(self.hub(self.home, "t1"), text="first")
        text = (self.home / "journal.md").read_text(encoding="utf-8")
        self.assertTrue(text.startswith("# Journal\n"))
        self.assertTrue(text.endswith(f"\n\n## {self.day}\n\n{self.stamp:%H:%M} [global] first\n"))

    def test_commits_its_own_paths_and_leaves_what_others_staged(self) -> None:
        self.repo()
        other = self.home / "TODO.md"
        other.write_text("someone else's\n", encoding="utf-8")
        self.git("add", "TODO.md")
        (self.shop / "state.md").write_text("now\n", encoding="utf-8")
        out = self.call(self.hub(self.shop, "t2"), text="state moved", files=["state.md"])
        self.assertIn("committed ", out)
        shown = self.git("show", "--name-only", "--format=%s", "HEAD").split()
        self.assertEqual(shown[:3], ["shop:", "state", "moved"])
        self.assertEqual(sorted(shown[3:]), ["initiatives/shop/journal.md", "initiatives/shop/state.md"])
        self.assertEqual(self.git("diff", "--cached", "--name-only").split(), ["TODO.md"])
        mine = ("initiatives/shop/journal.md", "initiatives/shop/state.md")
        self.assertEqual(self.git("status", "--porcelain", *mine).strip(), "")

    def test_files_outside_the_home_are_refused_before_writing(self) -> None:
        self.repo()
        im = self.hub(self.shop, "t2")
        for path in ("../blog/state.md", str(self.home / "TODO.md"), ".git/config"):
            with self.subTest(path=path), self.assertRaisesRegex(cos_mcp.Refused, "not in your home"):
                self.call(im, text="x", files=[path])
        with self.assertRaisesRegex(cos_mcp.Refused, "a folder"):
            self.call(im, text="x", files=["."])
        self.assertFalse((self.shop / "journal.md").exists())

    def test_the_manager_does_not_commit_an_initiative_managers_home(self) -> None:
        with self.assertRaisesRegex(cos_mcp.Refused, "shop's initiative manager's home"):
            self.call(self.hub(self.home, "t1"), text="x", files=["initiatives/shop/state.md"])

    def test_a_link_out_of_the_home_is_refused(self) -> None:
        (self.shop / "out.md").symlink_to(self.home / "TODO.md")
        with self.assertRaisesRegex(cos_mcp.Refused, "not in your home"):
            self.call(self.hub(self.shop, "t2"), text="x", files=["out.md"])

    def test_a_file_inside_a_planted_repository_is_refused(self) -> None:
        inner = self.shop / "reports" / "cart"
        (inner / ".git").mkdir(parents=True)
        (inner / ".git/config").write_text("", encoding="utf-8")
        (inner / "a.md").write_text("a", encoding="utf-8")
        with self.assertRaisesRegex(cos_mcp.Refused, "a repository inside your home"):
            self.call(self.hub(self.shop, "t2"), text="x", files=["reports/cart/a.md"])

    def test_the_empty_repository_of_a_running_sandbox_is_waited_for(self) -> None:
        own = self.shop / "reports" / "cart"
        (own / ".git").mkdir(parents=True)
        (own / "a.md").write_text("a", encoding="utf-8")
        im, sleep = self.hub(self.shop, "t2"), "hubtools.journal.time.sleep"
        with mock.patch(sleep), self.assertRaisesRegex(cos_mcp.Refused, "Try again in a minute, and leave"):
            self.call(im, text="x", files=["reports/cart/a.md"])
        self.assertFalse((self.shop / "journal.md").exists())
        # Filled while it is waited for: refused, and nobody is told to delete it.
        filled = mock.patch(sleep, lambda _s: (own / ".git/config").write_text(""))
        with filled, self.assertRaisesRegex(cos_mcp.Refused, "Don't delete or move its .git"):
            self.call(im, text="x", files=["reports/cart/a.md"])
        (own / ".git/config").unlink()
        with mock.patch(sleep, lambda _s: (own / ".git").rmdir()):
            self.assertIn("journal: ", self.call(im, text="x", files=["reports/cart/a.md"]))

    def worker_folder(self) -> Path:
        """A Codex worker's reports, with a file and the empty repository of its sandbox."""
        own = self.shop / "reports" / "codex-tree"
        (own / ".git").mkdir(parents=True)
        (own / "a.md").write_text("a", encoding="utf-8")
        return own

    def test_what_a_killed_sandbox_left_is_taken_away_once_no_worker_runs_there(self) -> None:
        own = self.worker_folder()
        im, sleep = self.hub(self.shop, "t2"), "hubtools.journal.time.sleep"
        self.term("shop", "review", app="codex")
        self.herdr.cwd["t3"] = str(self.folder / "tree")
        snapshot = self.herdr.snapshot

        def running():
            snap = snapshot()
            snap.live["t3"]["agent"] = "codex"
            return snap

        with (
            mock.patch(sleep),
            mock.patch.object(self.herdr, "snapshot", running),
            self.assertRaisesRegex(cos_mcp.Refused, "Try again"),
        ):
            self.call(im, text="x", files=["reports/codex-tree/a.md"])
        self.assertTrue((own / ".git").is_dir())
        with mock.patch(sleep):
            self.assertIn("journal: ", self.call(im, text="x", files=["reports/codex-tree/a.md"]))
        self.assertFalse((own / ".git").exists())

    def test_a_repository_that_comes_after_the_first_look_stops_the_commit(self) -> None:
        self.repo()
        own = self.worker_folder()
        (own / ".git").rmdir()
        (self.shop / "state.md").write_text("now", encoding="utf-8")
        im = self.hub(self.shop, "t2")
        append = import_module("hubtools.journal").append

        def late(*args: object) -> None:
            append(*args)
            (own / ".git").mkdir()
            (own / ".git/config").write_text("", encoding="utf-8")

        with mock.patch("hubtools.journal.append", late):
            said = self.call(im, text="x", files=["state.md", "reports/codex-tree/a.md"])
        self.assertIn("not committed", said)
        self.assertEqual(self.git("diff", "--cached", "--name-only"), "")

    def test_a_repository_deeper_in_a_workers_reports_is_refused(self) -> None:
        own = self.worker_folder()
        (own / ".git").rmdir()
        (own / "sub/.git").mkdir(parents=True)
        with self.assertRaisesRegex(cos_mcp.Refused, "a Codex worker left"):
            self.call(self.hub(self.shop, "t2"), text="x", files=["reports/codex-tree/a.md"])

    def test_bad_text_and_tag(self) -> None:
        im = self.hub(self.shop, "t2")
        with self.assertRaisesRegex(cos_mcp.Refused, "text is empty"):
            self.call(im, text="  \n")
        with self.assertRaisesRegex(cos_mcp.Refused, "a tag is global"):
            self.call(im, text="x", tag="two words")

    def test_a_failed_commit_keeps_the_line(self) -> None:
        self.repo()
        out = self.call(self.hub(self.shop, "t2"), text="x", files=["missing.md"])
        self.assertIn("not committed: git add", out)
        self.assertIn("[shop] x", (self.shop / "journal.md").read_text(encoding="utf-8"))

    def test_long_subjects_are_cut(self) -> None:
        self.repo()
        self.call(self.hub(self.home, "t1"), text="word " * 40)
        subject = self.git("log", "-1", "--format=%s").strip()
        self.assertLessEqual(len(subject), 72)
        self.assertTrue(subject.startswith("global: word") and subject.endswith("…"))
        self.assertTrue(Path(self.home / "journal.md").exists())
