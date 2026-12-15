"""Check the demo seed's real sources, hashes and fixture tree together."""

from __future__ import annotations

import fcntl
import json
import sys
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from runpy import run_path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from bus import fixtures, lookup, source_spec, tree_loader
from bus.levels import BusSettings
from demo.beats import load_beats
from demo.model import derive_key
from demo.seed import SeedPaths, materialize
from demo.window import _bus_unlocked


class BusSeedTest(unittest.TestCase):
    def test_approved_sources_and_fixture_tree(self) -> None:
        root = Path(__file__).resolve().parents[2]
        with TemporaryDirectory() as directory:
            demo = Path(directory).resolve()
            materialize(SeedPaths(root, demo), derive_key(demo))
            home = demo / "home"
            folder = home / ".signals/bus"
            specs = source_spec.load_all(home, root, folder)
            self.assertEqual(
                {spec.name for spec in specs},
                {
                    "feed_events", "orders", "inbox_mail", "weekly_review", "skip_review", "shop_health",
                    "shop.worker_loop",
                },
            )
            for spec in specs:
                self.assertEqual(spec.sha256, spec.approved_sha)
            self.assertEqual(set(lookup.load_lookups(home, folder)), {"in_books"})
            tree, problem = tree_loader.load(root / "core/demo/seed/home/signals/tree.py")
            self.assertFalse(problem)
            cases = fixtures.load(home / "signals/fixtures")
            results = fixtures.run(
                tree, cases, known_listeners={"manager", "im.blog", "im.shop"}, settings=BusSettings()
            )
            self.assertEqual(len(results), 8)
            self.assertFalse([result for result in results if result.problems])
            beats = load_beats(root / "core/demo/tour/beats")
            self.assertEqual([int(beat.id[:3]) for beat in beats if beat.phase == "TB"], list(range(110, 221, 10)))

    def test_released_foreground_lock_may_still_exist(self) -> None:
        with TemporaryDirectory() as directory:
            lock = Path(directory).resolve() / "service.lock"
            self.assertTrue(_bus_unlocked(lock))
            with lock.open("wb") as stream:
                fcntl.flock(stream, fcntl.LOCK_EX)
                self.assertFalse(_bus_unlocked(lock))
            self.assertTrue(lock.is_file())
            self.assertTrue(_bus_unlocked(lock))

    def test_scripted_seed_programs_speak_the_source_and_lookup_wires(self) -> None:
        root = Path(__file__).resolve().parents[2]
        seed = root / "core/demo/seed/home"
        with TemporaryDirectory() as directory:
            demo = Path(directory).resolve()
            materialize(SeedPaths(root, demo), derive_key(demo))
            (demo / "feed/cursor.json").write_text('{"released":[0,7,8]}')
            home = demo / "home"
            for name, key in (("orders", "checkout"), ("inbox_mail", "branch"), ("feed_events", "root")):
                rows = self.poll(root, seed, home, name)
                self.assertEqual(rows[0]["key"], key)
                self.assertIn("bookmark", rows[-1])
            for name in ("weekly_review", "skip_review"):
                self.assertEqual(self.poll(root, seed, home, name)[0]["text"], f"Review from {name}")
            self.assertEqual(self.poll(root, seed, home, "shop_health"), [])
            (demo / "feed/health.json").write_text('{"fail":true}')
            with self.assertRaises(SystemExit) as down:
                self.poll(root, seed, home, "shop_health")
            self.assertEqual(down.exception.code, 1)
            output = StringIO()
            lookup_script = seed / "signals/lookups/in_books.py"
            with patch("sys.stdin", StringIO('{"facts":{"statement":"stmt-2030-03"}}')), redirect_stdout(output):
                run_path(str(lookup_script), run_name="__main__")
            self.assertEqual(json.loads(output.getvalue()), {"answer": "yes"})

    def poll(self, root: Path, seed: Path, home: Path, name: str) -> list[dict[str, object]]:
        """Execute the checked-in script with a wire request pointing into the temp home."""
        request = {"bookmark": None, "config": {"name": name, "manager_home": str(home)}}
        output = StringIO()
        with (
            patch.dict("os.environ", {"COS_ROOT": str(root)}, clear=True),
            patch("sys.stdin", StringIO(json.dumps(request))),
            redirect_stdout(output),
        ):
            try:
                run_path(str(seed / "sources" / f"{name}.py"), run_name="__main__")
            except SystemExit as exc:
                if exc.code != 0:
                    raise
        return [json.loads(line) for line in output.getvalue().splitlines()]
