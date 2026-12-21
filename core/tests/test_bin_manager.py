"""Run copies of the launcher with stand-ins instead of a live manager or Herdr."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from shlex import quote

ROOT = Path(__file__).resolve().parents[2]


class BinManagerTest(unittest.TestCase):
    """Only a split install starts the manager."""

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
        shutil.copy2(ROOT / "core/bin/cos.py", self.root / "core/bin/cos.py")
        shutil.copytree(ROOT / ".claude/skills/migrate-install", self.root / ".claude/skills/migrate-install")
        self.user = self.scratch / "user"
        self.user.mkdir()
        self.tools = self.scratch / "tools"
        self.tools.mkdir()
        self.herdr = self.scratch / "herdr"
        (self.herdr / "layouts").mkdir(parents=True)
        (self.herdr / "layouts/attention.json").touch()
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
            '  "") touch "$RECORDS/window";;\n'
            "  status) exit 0;;\n"
            '  "do space.new "*) printf "%s" "$3" >"$RECORDS/space"; echo \'{}\';;\n'
            "  *) exit 93;;\nesac\n",
        )
        self._executable(
            self.tools / "python3",
            'case "$1" in\n'
            '  */attention.py) printf "%s\\n" "$1" "$2" >>"$RECORDS/attention"; exit 0;;\n'
            '  */hub.py) [ "$2" = args ]; printf "%s\\n" "$1" "$3" >"$RECORDS/hub-args";;\n'
            f'  */cos.py) if [ "$2" = layout ]; then exec {quote(sys.executable)} "$@"; fi; '
            'printf "%s | %s\\n" "$MANAGER_HOME" "$*" >>"$RECORDS/cos"; exit 0;;\n'
            "  -c) :;;\n"
            "  *) exit 94;;\nesac\n"
            f'exec {quote(sys.executable)} "$@"\n',
        )

    def _launch(self, entry: Path, home: Path, terminals: list[dict[str, str]]) -> str:
        (home / ".claude").mkdir(exist_ok=True)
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

    def _assert_space(self, home: Path) -> None:
        """No manager ran: the launcher handed the start to cos (core/lib/manager_start.py)."""
        calls = (self.scratch / "cos").read_text(encoding="utf-8").splitlines()
        self.assertIn(f"{home} | {self.root / 'core/bin/cos.py'} start --manager", calls)
        self.assertFalse((self.scratch / "space").exists())  # cos opens the space, not the launcher

    def test_clean_checkout_and_combined_install_never_run_the_interview(self) -> None:
        self._executable(self.tools / "claude", 'printf "%s\\n" "$@" >"$RECORDS/args"')
        result = subprocess.run([self.launcher], env=self.env, capture_output=True, text=True, check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("install --home", result.stderr)
        self.assertFalse((self.scratch / "args").exists())
        (self.root / ".claude/settings.json").write_text("{}")
        sandbox = self.scratch / "sandbox"
        rehearsal = subprocess.run(
            [self.launcher],
            env={**self.env, "DEBUG": "1", "CHIEF_OF_STAFF_SANDBOX": str(sandbox)},
            capture_output=True,
            check=False,
        )
        self.assertNotEqual(rehearsal.returncode, 0)
        self.assertFalse(sandbox.exists())
        subprocess.run([self.launcher], env=self.env, capture_output=True, check=True)
        args = (self.scratch / "args").read_text()
        self.assertIn("migrate-install/SKILL.md", args)
        self.assertNotIn("/install", args)
        self.assertFalse((self.user / ".local").exists())
        self.assertFalse((self.scratch / "attention").exists())

    def _stamp(self, home: Path) -> None:
        (home / ".cos").mkdir(parents=True)
        (home / ".cos/root").symlink_to(self.root, target_is_directory=True)
        (home / "core").symlink_to(".cos/root/core", target_is_directory=True)
        (home / ".cos/version.toml").write_text(
            'version = "0.1.0"\nprevious = ""\ninstalled = "2030-03-10"\nupdated = "2030-03-10"\nlayout = 2\n'
        )

    def test_split_space_and_links(self) -> None:
        """A package runs code from ROOT and opens the install, without linking cos."""
        home = self.scratch / "shop home"
        entry = home / "bin/manager"
        entry.parent.mkdir(parents=True)
        self._stamp(home)
        (home / ".git").mkdir()
        (home / "manager.toml").write_text('[machine]\nkey = "shop"\n', encoding="utf-8")
        self._executable(
            entry,
            f'export MANAGER_HOME={quote(str(home))}\nexec "$MANAGER_HOME/.cos/root/bin/manager" "$@"\n',
        )
        terminals = [{"state": "live", "agent": "claude-code", "cwd": str(self.root), "address": "t1"}]
        self._launch(entry, home, terminals)
        self._assert_space(home)
        self.assertEqual((self.user / ".local/bin/manager").readlink(), entry)
        self.assertFalse((self.user / ".local/bin/cos").is_symlink())

    def _window_started(self) -> None:
        for _ in range(50):  # the launcher starts the window in the background
            if (self.scratch / "window").exists():
                return
            time.sleep(0.1)
        self.fail("the window was not started")

    def test_the_window_gets_a_scope_of_its_own_under_systemd(self) -> None:
        """Started from a unit, the window must not be in the unit's cgroup: systemd stops it with the unit."""
        self._executable(self.tools / "systemctl", '[ "$*" = "--user show-environment" ]\n')
        self._executable(
            self.tools / "systemd-run",
            'printf "%s\\n" "$@" >"$RECORDS/systemd-run"\n'
            'while [ "${1#-}" != "$1" ]; do shift; done\nexec "$@"\n',
        )
        (self.root / ".git").touch()
        home = self.scratch / "home"
        self._stamp(home)
        self.env["MANAGER_HOME"] = str(home)
        self._launch(self.launcher, home, [])
        self._window_started()
        argv = (self.scratch / "systemd-run").read_text(encoding="utf-8").splitlines()
        self.assertEqual(argv[:4], ["--user", "--scope", "--collect", "--quiet"])
        self.assertTrue(argv[4].startswith("--unit=herdr-app-window-"), argv)
        self.assertEqual(argv[5:], ["herdr-app"])

    def test_without_a_user_systemd_the_window_starts_directly(self) -> None:
        self._executable(self.tools / "systemctl", "exit 1\n")
        self._executable(self.tools / "systemd-run", 'touch "$RECORDS/systemd-run"\n')
        (self.root / ".git").touch()
        home = self.scratch / "home"
        self._stamp(home)
        self.env["MANAGER_HOME"] = str(home)
        self._launch(self.launcher, home, [])
        self._window_started()
        self.assertFalse((self.scratch / "systemd-run").exists())

    def test_from_an_initiative_managers_shell_it_starts_the_manager_of_its_parent(self) -> None:
        """MANAGER_HOME there names the initiative's home: the manager is still its parent's."""
        (self.root / ".git").touch()
        home = self.scratch / "home"
        self._stamp(home)
        (home / "bin").mkdir()
        self._executable(home / "bin/cos", "exit 1")
        shop = home / "initiatives/shop"
        (shop / ".claude").mkdir(parents=True)
        (shop / ".claude/settings.json").write_text("{}", encoding="utf-8")
        (shop / "manager.toml").write_text(
            f'[instance]\nkind = "initiative"\ninitiative = "shop"\nparent = "{home}"\n', encoding="utf-8"
        )
        self.env["MANAGER_HOME"] = str(shop)
        out = self._launch(self.launcher, home, [])
        self._assert_space(home)
        self.assertIn(f"{shop} is an initiative manager's home; starting the manager of {home}", out)
        self.assertNotIn("is something else", out)
        self.assertEqual((self.user / ".local/bin/manager").readlink(), home / "bin/manager")
        self.assertEqual((self.user / ".local/bin/cos").readlink(), home / "bin/cos")
