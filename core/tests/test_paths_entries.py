"""Entry points choose a home in process without starting a session or touching a queue."""

from __future__ import annotations

import io
import os
import runpy
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from types import ModuleType
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]


class EntryPaths(unittest.TestCase):
    """Probe a checkout, a core link and overrides from that link."""

    def setUp(self) -> None:
        """Keep state and the process environment in a temp folder."""
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.linked = self.folder / "shop"
        self.override = self.folder / "blog"
        self.explicit = self.folder / "acme"
        for path in (self.linked, self.override, self.explicit):
            path.mkdir()
        (self.linked / "core").symlink_to(ROOT / "core", target_is_directory=True)
        env = mock.patch.dict(
            os.environ,
            {"HOME": temp.name, "XDG_RUNTIME_DIR": str(self.folder / "run"), "MANAGER_HOME": ""},
            clear=True,
        )
        env.start()
        self.addCleanup(env.stop)
        sys_path = mock.patch.object(sys, "path", sys.path.copy())
        sys_path.start()
        self.addCleanup(sys_path.stop)

    def loads(self, name: str, call_home: Path) -> ModuleType:
        """Load the script under a test name, keeping its lexical call path."""
        script = call_home / "core/bin" / f"{name}.py"
        spec = spec_from_file_location("paths_probe", script)
        assert spec and spec.loader
        module = module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def cases(self) -> tuple[tuple[Path, str, Path], ...]:
        """Give the call location, environment override, and expected home."""
        return ((ROOT, "", ROOT), (self.linked, "", self.linked), (self.linked, str(self.override), self.override))

    def test_cos(self) -> None:
        """Status targets the selected home, using code from the checkout."""
        for call_home, env_home, expected in self.cases():
            with self.subTest(home=expected), mock.patch.dict(os.environ, MANAGER_HOME=env_home):
                cli = self.loads("cos", call_home)
                with mock.patch.object(cli, "Cos") as cos:
                    cli.main(["status"])
                cos.assert_called_once_with(expected, me="")
                self.assertEqual(cli.CODE, ROOT)

    def test_attention(self) -> None:
        """The version report distinguishes the home and the code."""
        for call_home, env_home, expected in self.cases():
            with self.subTest(home=expected), mock.patch.dict(os.environ, MANAGER_HOME=env_home):
                cli = self.loads("attention", call_home)
                out = io.StringIO()
                with redirect_stdout(out):
                    self.assertEqual(cli.main(["version", "--json"]), 0)
                self.assertIn(f'"home": "{expected}"', out.getvalue())
                self.assertIn(f'"code": "{ROOT}"', out.getvalue())

    def test_ask(self) -> None:
        """Asks are listed in the selected home, with no core required at the override."""
        for call_home, env_home, expected in self.cases():
            with self.subTest(home=expected), mock.patch.dict(os.environ, MANAGER_HOME=env_home):
                cli = self.loads("ask", call_home)
                with mock.patch.object(cli.asks, "open_asks", return_value=[]) as read, redirect_stdout(io.StringIO()):
                    self.assertEqual(cli.main(["list"]), 0)
                read.assert_called_once_with(expected)

    def test_secret(self) -> None:
        """The entry script passes its selected home to the library, not a provider."""
        sys.path.insert(0, str(ROOT / "core/lib"))
        for call_home, env_home, expected in self.cases():
            script = call_home / "core/bin/secret.py"
            with (
                self.subTest(home=expected),
                mock.patch.dict(os.environ, MANAGER_HOME=env_home),
                mock.patch("secret.main", return_value=0) as read,
                self.assertRaises(SystemExit) as exit_status,
            ):
                runpy.run_path(str(script), run_name="__main__")
            self.assertEqual(exit_status.exception.code, 0)
            read.assert_called_once_with(home=expected)

    def test_archive(self) -> None:
        """The existing explicit argument wins over the environment and the link."""
        cases = (*self.cases(), (self.linked, str(self.override), self.explicit))
        for call_home, env_home, expected in cases:
            args = ["--home", str(expected)] if expected == self.explicit else []
            with self.subTest(home=expected), mock.patch.dict(os.environ, MANAGER_HOME=env_home):
                cli = self.loads("archive", call_home)
                with (
                    mock.patch.object(sys, "argv", ["archive.py", *args]),
                    mock.patch.object(cli, "tidy_todo") as tidy,
                    mock.patch.object(cli, "roll_journal") as roll,
                ):
                    cli.main()
                self.assertEqual(tidy.call_args.args[0], expected)
                self.assertEqual(roll.call_args.args[0], expected)

    def test_for_owner(self) -> None:
        """Even without a terminal the record goes to the chosen home."""
        cases = (*self.cases(), (self.linked, str(self.override), self.explicit))
        for call_home, env_home, expected in cases:
            args = [f"--home={expected}"] if expected == self.explicit else []
            with self.subTest(home=expected), mock.patch.dict(os.environ, MANAGER_HOME=env_home):
                cli = self.loads("for-owner", call_home)
                with (
                    mock.patch.object(cli.os, "open", side_effect=OSError("no terminal")),
                    mock.patch.object(cli.signal, "signal"),
                    mock.patch.object(cli, "write_record") as write,
                    mock.patch.object(cli, "drop") as drop,
                    redirect_stdout(io.StringIO()),
                ):
                    self.assertEqual(cli.main(["for-owner.py", *args, "true"]), 0)
                self.assertEqual(write.call_args.args[0].parent, expected / ".signals/for-owner")
                self.assertEqual(drop.call_args.args[0], expected / ".signals")

    def test_new_initiative_manager(self) -> None:
        """The scaffold's home is selected before it tries to set up an initiative."""
        for call_home, env_home, expected in self.cases():
            with self.subTest(home=expected), mock.patch.dict(os.environ, MANAGER_HOME=env_home):
                cli = self.loads("new-initiative-manager", call_home)
                self.assertEqual(cli.HOME, expected)
                with mock.patch.object(cli, "check", side_effect=cli.Refused) as check, self.assertRaises(cli.Refused):
                    cli.make("shop", self.folder, "Ann")
                check.assert_called_once_with("shop", self.folder, expected / "initiatives/shop")

    def test_signals(self) -> None:
        """The classic watch takes its default sources from ROOT and its state from HOME."""
        for call_home, env_home, expected in self.cases():
            with self.subTest(home=expected), mock.patch.dict(os.environ, MANAGER_HOME=env_home):
                cli = self.loads("signals", call_home)
                with (
                    mock.patch.object(sys, "argv", ["signals.py", "--list"]),
                    mock.patch.object(cli, "load_sources", return_value=[]) as sources,
                    mock.patch.object(cli, "Watch") as watch,
                    redirect_stdout(io.StringIO()),
                ):
                    self.assertEqual(cli.main(), 0)
                source_home = None if expected == ROOT else expected
                sources.assert_called_once_with(ROOT / "core/sources", expected / "sources", home=source_home)
                watch.assert_called_once_with([], expected / ".signals", scope="")

    def test_hub(self) -> None:
        """The shell entry obeys the call path; the server keeps its explicit argument."""
        for call_home, env_home, expected in self.cases():
            with self.subTest(home=expected), mock.patch.dict(os.environ, MANAGER_HOME=env_home):
                cli = self.loads("cos-mcp", call_home)
                with mock.patch.object(cli, "Hub") as hub, redirect_stdout(io.StringIO()):
                    self.assertEqual(cli.main(["agents"]), 0)
                hub.assert_called_once_with(expected, me="")
        with mock.patch.dict(os.environ, MANAGER_HOME=str(self.override)):
            cli = self.loads("cos-mcp", self.linked)
            with (
                mock.patch.object(cli.signal, "signal"),
                mock.patch.object(cli, "Hub") as hub,
                mock.patch.object(cli, "Server") as server,
            ):
                server.return_value.hub_signals = False
                self.assertEqual(cli.main(["--home", str(self.explicit)]), 0)
            hub.session.assert_called_once_with(self.explicit, False, me="", channel=False, opened_by="", initiative="")

    def test_hub_sources(self) -> None:
        """Load shipped defaults before local sources, except in a home without core sources."""
        cli = self.loads("cos-mcp", self.linked)
        defaults = (ROOT / "core/sources",)
        for home, shipped in ((ROOT, defaults), (self.linked, defaults), (self.override, ())):
            session = mock.Mock()
            session.inst.home = home
            with (
                self.subTest(home=home),
                mock.patch.dict(os.environ, COS_HUB_SIGNALS="1"),
                mock.patch.object(cli.Server, "wants_signal_watch", return_value=True),
                mock.patch("source_reload.HomeSources") as sources,
                mock.patch.object(cli.watch, "Watch") as watch,
            ):
                cli.Server(session).watch_signals(mock.Mock())
                self.assertEqual(sources.call_args.args, shipped)
                self.assertEqual(sources.call_args.kwargs["folder"], home / "sources")
                self.assertEqual(sources.call_args.kwargs["home"], home)
                self.assertEqual(watch.call_args.args[1], home / ".signals")
                self.assertEqual(watch.call_args.kwargs["reload"], sources.return_value.check)
