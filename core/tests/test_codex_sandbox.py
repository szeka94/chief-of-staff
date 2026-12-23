"""Commands in a worker's real sandbox. `codex sandbox` runs them without a model or a sign-in."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from test_codex_access import Base, codex_access

# The desktop app's own copy isn't on PATH, and is the newer one.
CODEX = shutil.which("codex", path=os.pathsep.join(("/usr/lib/chatgpt/resources", os.environ.get("PATH", ""))))


@unittest.skipUnless(CODEX, "codex isn't installed")
class Sandbox(Base):
    def run_in(self, shell: str, script: str) -> str:
        home = self.home / "codex"
        home.mkdir(exist_ok=True)
        env = {"PATH": "/usr/bin:/bin", "HOME": str(self.home), "CODEX_HOME": str(home)}
        at = codex_access.Place(self.notes, self.folder, self.home, home)
        settings = codex_access.settings(at, {}, machine=env, proxy=False)
        argv = [str(CODEX), "sandbox", *settings, "--", shell, "-c", script]
        done = subprocess.run(argv, cwd=self.folder, env=env, capture_output=True, text=True, timeout=60, check=False)
        return done.stdout  # Codex warns on stderr that its home is a temporary folder

    def setUp(self):
        super().setUp()
        if self.run_in("sh", "echo runs") != "runs\n":
            self.skipTest("this machine can't run Codex's sandbox")

    def test_a_heredoc_reaches_its_file(self):
        for shell in ("bash", "sh", "zsh"):
            if shutil.which(shell, path="/usr/bin:/bin"):
                with self.subTest(shell):
                    (self.folder / "a.txt").write_text("old\n")
                    self.run_in(shell, "cat > a.txt <<X\nnew\nX\n")
                    self.assertEqual((self.folder / "a.txt").read_text(), "new\n")

    def test_the_shared_reports_folder_stays_free_of_the_guard_folders(self):
        reports = self.notes / "reports"
        own = reports / "codex-tree"
        self.run_in("sh", f"ls -A {reports} {own} > seen; echo a > {own}/a.md; echo b > {reports}/b.md")
        shared, mine = (self.folder / "seen").read_text().split(f"{own}:\n")
        self.assertEqual(shared.split()[1:], ["codex-tree"])
        self.assertIn(".git", mine.split())
        self.assertEqual([p.name for p in reports.iterdir()], ["codex-tree"])
        self.assertEqual([p.name for p in own.iterdir()], ["a.md"])

    def test_the_hubs_message_folders_are_closed(self):
        runtime = Path(f"/run/user/{os.getuid()}")
        if not os.access(runtime, os.W_OK):
            self.skipTest("this machine has no runtime folder for the user")
        inside = Path(tempfile.mkdtemp(dir=runtime, prefix="cos-test-"))
        self.addCleanup(shutil.rmtree, inside)
        manager = self.notes.parents[1]
        for place in (inside / "cos-hub", self.home / ".local/state/cos-hub", manager / ".signals/undelivered"):
            box = place / "mail/t1"
            box.mkdir(parents=True)
            (box / "1.json").write_text("private")
            with self.subTest(place):
                self.run_in(
                    "sh", f"cat {box}/1.json > seen; ls {place} >> seen; echo forged > {box}/2.json; rm {box}/1.json"
                )
                self.assertEqual((self.folder / "seen").read_text(), "")
                self.assertEqual([(p.name, p.read_text()) for p in box.iterdir()], [("1.json", "private")])


if __name__ == "__main__":
    unittest.main()
