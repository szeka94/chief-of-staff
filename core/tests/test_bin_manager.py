"""Run copies of the launcher with stand-ins instead of a live manager or Herdr."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from shlex import quote

ROOT = Path(__file__).resolve().parents[2]


class BinManagerTest(unittest.TestCase):
    """The fork keeps its launch contract; the split install keeps its own home."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.scratch = Path(tmp.name).resolve()
        self.root = self.scratch / "framework"
        self.launcher = self.root / "bin/manager"
        self.launcher.parent.mkdir(parents=True)
        shutil.copy2(ROOT / "bin/manager", self.launcher)
        shutil.copytree(ROOT / "core/lib", self.root / "core/lib", ignore=shutil.ignore_patterns("__pycache__"))
        (self.root / "core/bin").mkdir()
        (self.root / "core/bin/cos.py").touch()
        self.user = self.scratch / "user"
        self.user.mkdir()
        self.tools = self.scratch / "tools"
        self.tools.mkdir()
        self.herdr = self.scratch / "herdr"
        (self.herdr / "layouts").mkdir(parents=True)
        (self.herdr / "layouts/attention.json").touch()
        self.hub = self.scratch / "cos-hub-shop"
        self.hub.mkdir()
        self.env = {
            "HOME": str(self.user),
            "PATH": f"{self.tools}:/usr/bin:/bin",
            "XDG_RUNTIME_DIR": str(self.scratch),
            "HERDR_APP_HOME": str(self.herdr),
            "RECORDS": str(self.scratch),
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        self._stand_ins()

    def _executable(self, path: Path, body: str) -> None:
        path.write_text("#!/bin/sh\nset -eu\n" + body, encoding="utf-8")
        path.chmod(0o755)

    def _stand_ins(self) -> None:
        self._executable(self.tools / "claude", "exit 91\n")
        self._executable(
            self.tools / "hc",
            'case "$*" in\n'
            '  "server status") exit 0;;\n'
            '  "ls --json") cat "$RECORDS/terminals";;\n'
            "  *) exit 92;;\nesac\n",
        )
        self._executable(
            self.tools / "herdr-app",
            'case "$*" in\n'
            '  ""|status) exit 0;;\n'
            '  "do space.new "*) printf "%s" "$3" >"$RECORDS/space"; echo \'{}\';;\n'
            "  *) exit 93;;\nesac\n",
        )
        self._executable(
            self.tools / "python3",
            'case "$1" in\n'
            '  */attention.py) printf "%s\\n" "$1" "$2" >>"$RECORDS/attention"; exit 0;;\n'
            '  */hub.py) [ "$2" = args ]; printf "%s\\n" "$1" "$3" >"$RECORDS/hub-args";;\n'
            "  -c) :;;\n"
            "  *) exit 94;;\nesac\n"
            f'exec {quote(sys.executable)} "$@"\n',
        )

    def _launch(self, entry: Path, home: Path, terminals: list[dict[str, str]]) -> str:
        (home / ".claude").mkdir()
        (home / ".claude/settings.json").write_text("{}", encoding="utf-8")
        (self.scratch / "terminals").write_text(json.dumps({"terminals": terminals}), encoding="utf-8")
        result = subprocess.run(
            [str(entry)], cwd=self.user, env=self.env, capture_output=True, text=True, timeout=10, check=False
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(
            (self.scratch / "hub-args").read_text(encoding="utf-8").splitlines(),
            [str(self.root / "core/lib/hub.py"), str(home)],
        )
        attention = str(self.root / "core/bin/attention.py")
        self.assertEqual(
            (self.scratch / "attention").read_text(encoding="utf-8").splitlines(),
            [attention, "install-mod", attention, "install-layout"],
        )
        return result.stdout + result.stderr

    def _assert_space(self, home: Path, hub: Path | None = None) -> None:
        server = {
            "command": "python3",
            "args": [str(self.root / "core/bin/cos-mcp.py"), "--home", str(home), "--channel"],
        }
        if hub is not None:
            server["env"] = {"COS_HUB_DIR": str(hub)}
        config = json.dumps({"mcpServers": {"cos": server}}, separators=(",", ":"))
        spec = {
            "name": "👑 manager",
            "folder": str(home),
            "tab": "manager",
            "argv": ["claude", f"--mcp-config={config}", "--dangerously-load-development-channels=server:cos"],
            "task": "Load the session-start skill and follow it.",
        }
        self.assertEqual((self.scratch / "space").read_text(encoding="utf-8"), json.dumps(spec))

    def test_fork_space_and_links(self) -> None:
        """A worktree is a clone and gets the same argv and links as before."""
        (self.root / ".git").touch()
        self._launch(self.launcher, self.root, [])
        self._assert_space(self.root)
        self.assertEqual((self.user / ".local/bin/manager").readlink(), self.launcher)
        self.assertEqual((self.user / ".local/bin/cos").readlink(), self.root / "core/bin/cos.py")

    def test_split_space_and_links(self) -> None:
        """A package runs code from ROOT and opens the install, without linking cos."""
        home = self.scratch / "shop home"
        entry = home / "bin/manager"
        entry.parent.mkdir(parents=True)
        (home / ".cos").mkdir()
        (home / ".cos/root").symlink_to(self.root, target_is_directory=True)
        (home / "core").symlink_to(".cos/root/core", target_is_directory=True)
        (home / ".git").mkdir()
        (home / "manager.toml").write_text('[machine]\nkey = "shop"\n', encoding="utf-8")
        self._executable(
            entry,
            f'export MANAGER_HOME={quote(str(home))}\nexec "$MANAGER_HOME/.cos/root/bin/manager" "$@"\n',
        )
        terminals = [{"state": "live", "agent": "claude-code", "cwd": str(self.root), "address": "t1"}]
        self._launch(entry, home, terminals)
        self._assert_space(home, self.hub)
        self.assertEqual((self.user / ".local/bin/manager").readlink(), entry)
        self.assertFalse((self.user / ".local/bin/cos").is_symlink())

    def test_from_an_initiative_managers_shell_it_starts_the_manager_of_its_parent(self) -> None:
        """MANAGER_HOME there names the initiative's home: the manager is still its parent's."""
        (self.root / ".git").touch()
        shop = self.root / "initiatives/shop"
        (shop / ".claude").mkdir(parents=True)
        (shop / ".claude/settings.json").write_text("{}", encoding="utf-8")
        (shop / "manager.toml").write_text(
            f'[instance]\nkind = "initiative"\ninitiative = "shop"\nparent = "{self.root}"\n', encoding="utf-8"
        )
        (self.user / ".local/bin").mkdir(parents=True)
        (self.user / ".local/bin/manager").symlink_to(self.launcher)       # linked on an earlier run
        self.env["MANAGER_HOME"] = str(shop)
        out = self._launch(self.launcher, self.root, [])
        self._assert_space(self.root)
        self.assertIn(f"{shop} is an initiative manager's home; starting the manager of {self.root}", out)
        self.assertNotIn("is something else", out)
        self.assertEqual((self.user / ".local/bin/manager").readlink(), self.launcher)
