"""The suite never reaches the owner's live Herdr home, state, hub spool or manager home (conftest.py).

Named test__ so `unittest discover` imports it before any other test module: importing it isolates
the run (pytest has already done so through conftest.py).
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import conftest

SANDBOX = conftest.isolate()


class SuiteIsolated(unittest.TestCase):
    def test_the_owner_places_point_into_the_sandbox(self) -> None:
        import attention
        import place

        for value in (
            os.environ["HERDR_APP_HOME"],
            os.environ["XDG_STATE_HOME"],
            os.environ["XDG_RUNTIME_DIR"],
            os.environ["CLAUDE_CONFIG_DIR"],
            attention.herdr_home(),
            place.ambient_hub(),
        ):
            self.assertTrue(Path(value).resolve().is_relative_to(SANDBOX), value)
        with tempfile.TemporaryDirectory() as home:
            at = place.current(Path(home))
            self.assertTrue(at.herdr_home.resolve().is_relative_to(SANDBOX))
            self.assertTrue(at.hub_dir.resolve().is_relative_to(SANDBOX))

    def test_no_session_variable_leaks_in(self) -> None:
        ours = ("HERDR_APP_HOME", "CLAUDE_CONFIG_DIR")
        leaked = [k for k in os.environ if conftest._SESSION.match(k) and k not in ours]
        self.assertEqual(leaked, [])

    def test_the_goldens_can_still_be_rewritten(self) -> None:
        self.assertIsNone(conftest._SESSION.match("COS_GOLDEN_WRITE"))
        self.assertIsNone(conftest._SESSION.match("COS_TEST_PI_ADAPTER"))
        self.assertIsNotNone(conftest._SESSION.match("COS_HUB_DIR"))

    def test_the_real_places_are_guarded(self) -> None:
        for default in (Path.home() / ".config" / "herdr-app", Path.home() / ".local" / "state"):
            self.assertIn(Path(os.path.abspath(default)), conftest.PROTECTED)
        named = conftest.real_roots({"HERDR_APP_HOME": "/srv/herdr"}, Path("/home/ann"))
        self.assertIn(Path("/srv/herdr"), named)
        self.assertIn(Path("/home/ann/.config/herdr-app"), named)

    def test_a_write_under_a_real_place_is_refused(self) -> None:
        live = Path.home() / ".config" / "herdr-app" / "cos-views.json"
        with self.assertRaises(PermissionError):
            live.write_text("{}", encoding="utf-8")
        with self.assertRaises(PermissionError):
            os.open(live, os.O_WRONLY | os.O_CREAT)
        with self.assertRaises(PermissionError):
            os.replace(SANDBOX / "nothing", live)

    def test_reads_and_the_sandbox_stay_open(self) -> None:
        live = Path.home() / ".config" / "herdr-app"
        if live.is_dir():
            list(live.iterdir())
        (SANDBOX / "herdr-app" / "cos-views.json").write_text("{}", encoding="utf-8")
        self.assertIsNone(conftest.protected(SANDBOX / "herdr-app" / "x"))

    def test_a_keyed_hub_spool_is_guarded_too(self) -> None:
        hub = next(r for r in conftest.PROTECTED if r.name == "cos-hub")
        self.assertIsNotNone(conftest.protected(hub.parent / "cos-hub-shop" / "msg.json"))
        beside = hub.parent / "other" / "msg.json"
        if not any(beside.is_relative_to(root) for root in conftest.PROTECTED):  # runtime inside state: guarded
            self.assertIsNone(conftest.protected(beside))


if __name__ == "__main__":
    unittest.main()
