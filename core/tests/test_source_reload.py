"""Tests for core/lib/source_reload.py: a home's source reloads when its file changes, with its memory."""

from __future__ import annotations

import os
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core" / "lib"))

import code_stamp
from source_reload import HomeSources
from watch import Watch

# A source that counts its polls in memory and says which copy of the code is running.
COUNTER = """
from watch import INFO, Signal, Source

class {cls}(Source):
    every = 60

    def poll(self, memory):
        memory["n"] = memory.get("n", 0) + 1
        return [Signal("tick", "{label} " + str(memory["n"]), level=INFO)]
"""


class Clock:
    def __init__(self) -> None:
        self.now = 1_000_000.0

    def __call__(self) -> float:
        return self.now


class SourceReloadTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.core = base / "core_sources"  # stands in for core/sources/
        self.home = base / "home"
        self.folder = self.home / "sources"
        self.core.mkdir()
        self.folder.mkdir(parents=True)
        self.lines: list[str] = []
        self.clock = Clock()
        self.bump = 0
        self.modules = set(sys.modules)
        self.path = list(sys.path)

    def tearDown(self) -> None:
        for name in set(sys.modules) - self.modules:  # helpers the sources imported
            del sys.modules[name]
        sys.path[:] = self.path
        self.tmp.cleanup()

    # --- helpers --------------------------------------------------------------------------------
    def write(self, path: Path, text: str) -> None:
        """Write the file with a later mtime than any before, as an editor would."""
        path.write_text(textwrap.dedent(text), encoding="utf-8")
        self.bump += 1
        stamp = 2_000_000_000 * 10**9 + self.bump * 10**9
        os.utime(path, ns=(stamp, stamp))

    def counter(self, name: str, label: str, folder: Path | None = None) -> None:
        self.write((folder or self.folder) / f"{name}.py", COUNTER.format(cls=name.title(), label=label))

    def start(self) -> tuple[HomeSources, Watch]:
        sources = HomeSources(self.core, folder=self.folder, home=self.home, log=self.lines.append)
        watch = Watch(
            sources.load(), self.home / ".signals", clock=self.clock, log=self.lines.append, reload=sources.check
        )
        return sources, watch

    def round(self, watch: Watch) -> list[str]:
        """One poll round a minute after the last: the lines it queued, as `kind: text`."""
        self.clock.now += 60
        return [f"{r['kind']}: {r['text']}" for r in watch.poll()]

    # --- the cases ------------------------------------------------------------------------------
    def test_a_changed_source_runs_its_new_code_with_its_memory(self) -> None:
        self.counter("shop", "v1")
        _, watch = self.start()
        self.assertEqual(self.round(watch), ["tick: v1 1"])
        self.counter("shop", "v2")
        self.assertEqual(self.round(watch), ["tick: v2 2"])  # the new copy, same memory
        self.assertIn("[signals] reloaded shop from sources/shop.py", self.lines)
        self.assertEqual(self.round(watch), ["tick: v2 3"])  # loaded once, not every round
        self.assertEqual(sum("reloaded" in line for line in self.lines), 1)

    def test_a_reload_keeps_memory_and_never_repeats_a_line(self) -> None:
        # A baseline source: the first poll records what exists, later polls send only what's new.
        once = """
        from watch import Signal, Source

        class Orders(Source):
            every = 60

            def poll(self, memory):
                first = "seen" not in memory
                seen = memory.setdefault("seen", [])
                new = [o for o in ("o1", "o2") if o not in seen]
                seen.extend(new)
                return [] if first else [Signal("order", "{label} " + o) for o in new]
        """
        self.write(self.folder / "orders.py", once.replace("{label}", "v1"))
        _, watch = self.start()
        self.assertEqual(self.round(watch), [])  # the baseline
        self.write(self.folder / "orders.py", once.replace("{label}", "v2"))
        self.assertEqual(self.round(watch), [])  # the new copy sees what the old one passed on: nothing again
        self.assertEqual(watch.data["sources"]["orders"]["memory"], {"seen": ["o1", "o2"]})

    def test_a_reload_does_not_poll_early(self) -> None:
        self.counter("shop", "v1")
        _, watch = self.start()
        self.round(watch)
        self.counter("shop", "v2")
        self.clock.now += 10  # the source isn't due for another 50 seconds
        self.assertEqual(watch.poll(), [])
        self.assertIn("[signals] reloaded shop from sources/shop.py", self.lines)

    def test_a_broken_change_keeps_the_old_copy_and_says_so_once(self) -> None:
        self.counter("shop", "v1")
        _, watch = self.start()
        self.round(watch)
        self.write(self.folder / "shop.py", "def broken(:\n")
        lines = self.round(watch)
        self.assertEqual(len(lines), 2)
        self.assertTrue(lines[0].startswith("source_reload_failed: sources/shop.py changed but won't load"))
        self.assertIn("SyntaxError", lines[0])
        self.assertEqual(lines[1], "tick: v1 2")  # the old copy still polls
        self.assertEqual(self.round(watch), ["tick: v1 3"])  # unchanged since: nothing more
        self.write(self.folder / "shop.py", "import no_such_module_anywhere\n")
        self.assertEqual(self.round(watch), ["tick: v1 4"])  # still the same failure: told once

    def test_a_class_that_wont_build_keeps_the_old_copy(self) -> None:
        self.counter("shop", "v1")
        _, watch = self.start()
        self.round(watch)
        self.write(
            self.folder / "shop.py",
            """
        from watch import Source

        class Shop(Source):
            def __init__(self):
                raise RuntimeError("no config")
        """,
        )
        lines = self.round(watch)
        self.assertIn("RuntimeError('no config')", lines[0])
        self.assertEqual(lines[1], "tick: v1 2")

    def test_recovery_after_a_broken_change(self) -> None:
        self.counter("shop", "v1")
        _, watch = self.start()
        self.round(watch)
        self.write(self.folder / "shop.py", "def broken(:\n")
        self.round(watch)
        self.counter("shop", "v3")
        self.assertEqual(
            self.round(watch),
            ["source_reloaded: sources/shop.py loads again; the watch runs its new copy", "tick: v3 3"],
        )
        self.write(self.folder / "shop.py", "def broken(:\n")  # a new failure is told again
        self.assertTrue(self.round(watch)[0].startswith("source_reload_failed:"))

    def test_a_new_file_is_loaded(self) -> None:
        self.counter("shop", "v1")
        _, watch = self.start()
        self.round(watch)
        self.counter("blog", "b1")
        self.assertEqual(sorted(self.round(watch)), ["tick: b1 1", "tick: v1 2"])
        self.assertIn("[signals] loaded blog from sources/blog.py", self.lines)

    def test_a_new_file_that_wont_load_is_told_once(self) -> None:
        self.counter("shop", "v1")
        _, watch = self.start()
        self.round(watch)
        self.write(self.folder / "blog.py", "def broken(:\n")
        lines = self.round(watch)
        self.assertTrue(
            lines[0].startswith("source_reload_failed: sources/blog.py changed but won't load: SyntaxError")
        )
        self.assertEqual(lines[1:], ["tick: v1 2"])
        self.counter("blog", "b1")
        self.assertEqual(
            sorted(self.round(watch))[0], "source_reloaded: sources/blog.py loads again; the watch runs its new copy"
        )

    def test_a_new_file_named_like_another_source_is_refused(self) -> None:
        self.counter("shop", "v1")
        _, watch = self.start()
        self.round(watch)
        self.write(
            self.folder / "copy.py",
            COUNTER.format(cls="Copy", label="c").replace("every = 60", "every = 60\n    name = 'shop'"),
        )
        lines = self.round(watch)
        self.assertIn("two sources share a name: ['shop']", lines[0])
        self.assertEqual(lines[1], "tick: v1 2")

    def test_a_deleted_file_is_dropped(self) -> None:
        self.counter("shop", "v1")
        self.counter("blog", "b1")
        _, watch = self.start()
        self.round(watch)
        (self.folder / "blog.py").unlink()
        self.assertEqual(self.round(watch), ["tick: v1 2"])
        self.assertIn("[signals] dropped blog: sources/blog.py was removed", self.lines)

    def test_core_sources_are_not_reloaded(self) -> None:
        self.counter("acme", "c1", folder=self.core)
        _, watch = self.start()
        self.assertEqual(self.round(watch), ["tick: c1 1"])
        self.counter("acme", "c2", folder=self.core)
        self.assertEqual(self.round(watch), ["tick: c1 2"])  # waits for the hub's restart
        self.assertFalse(any("loaded" in line for line in self.lines))

    def test_a_folder_inside_the_framework_is_never_reloaded(self) -> None:
        sources = HomeSources(folder=ROOT / "core" / "sources", log=self.lines.append)
        self.assertFalse(sources.live)
        self.assertEqual(sources.check(), (None, []))

    def test_a_home_file_replaces_a_core_default_and_its_removal_waits_for_a_restart(self) -> None:
        self.counter("acme", "core", folder=self.core)
        _, watch = self.start()
        self.assertEqual(self.round(watch), ["tick: core 1"])
        self.counter("acme", "home")
        self.assertEqual(self.round(watch), ["tick: home 2"])
        (self.folder / "acme.py").unlink()
        self.assertEqual(self.round(watch), [])
        self.assertIn(
            "[signals] dropped acme: sources/acme.py was removed (the core default comes back at the next hub start)",
            self.lines,
        )

    def test_a_changed_helper_reloads_the_sources_that_import_it(self) -> None:
        self.write(self.folder / "_shopapi.py", "LABEL = 'h1'\n")
        uses_helper = """
        import sys
        from pathlib import Path

        sys.path.insert(0, str(Path(__file__).resolve().parent))

        import _shopapi
        from watch import INFO, Signal, Source

        class Shop(Source):
            every = 60

            def poll(self, memory):
                return [Signal("tick", _shopapi.LABEL, level=INFO)]
        """
        self.write(self.folder / "shop.py", uses_helper)
        _, watch = self.start()
        self.assertEqual(self.round(watch), ["tick: h1"])
        self.write(self.folder / "_shopapi.py", "LABEL = 'helper two'\n")
        self.assertEqual(self.round(watch), ["tick: helper two"])

    def test_a_changed_config_reloads_its_source(self) -> None:
        self.write(self.folder / "shop.toml", 'label = "t1"\n')
        reads_config = """
        from pathlib import Path

        from watch import INFO, Signal, Source

        class Shop(Source):
            every = 60

            def __init__(self):
                self.label = (Path(__file__).with_suffix(".toml")).read_text().split('"')[1]

            def poll(self, memory):
                return [Signal("tick", self.label, level=INFO)]
        """
        self.write(self.folder / "shop.py", reads_config)
        _, watch = self.start()
        self.assertEqual(self.round(watch), ["tick: t1"])
        self.write(self.folder / "shop.toml", 'label = "t2"\n')
        self.assertEqual(self.round(watch), ["tick: t2"])

    def test_a_reload_cannot_import_framework_code_new_to_the_hub(self) -> None:
        code = Path(self.tmp.name) / "checkout"
        lib = code / "core" / "lib"
        lib.mkdir(parents=True)
        (lib / "cos_old_part.py").write_text("X = 1\n", encoding="utf-8")
        stamp = code_stamp.Stamp.take(code)
        sys.path.insert(0, str(lib))
        code_stamp.guard(stamp, "restart the hub")
        try:
            self.counter("shop", "v1")
            _, watch = self.start()
            self.round(watch)
            (lib / "cos_new_part.py").write_text("X = 2\n", encoding="utf-8")  # the checkout moved
            self.write(self.folder / "shop.py", "import cos_new_part\n" + COUNTER.format(cls="Shop", label="v2"))
            lines = self.round(watch)
        finally:
            sys.meta_path[:] = [f for f in sys.meta_path if type(f).__name__ != "_Guard"]
        self.assertIn("UpdatedUnderItError", lines[0])
        self.assertEqual(lines[1], "tick: v1 2")
        self.assertNotIn("cos_new_part", sys.modules)


if __name__ == "__main__":
    unittest.main()
