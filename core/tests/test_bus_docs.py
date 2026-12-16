"""Check the opt-in bus reading paths and the shipped completion check."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

CORE = Path(__file__).resolve().parents[1]
ROOT = CORE.parent
sys.path.insert(0, str(CORE / "lib"))

import asks
from flat_toml import loads
from release.version import Stamp, write_stamp
from watch import load_sources


class BusDocsTests(unittest.TestCase):
    """Keep bus advice out of the default skill text."""

    def test_bus_advice_is_linked_from_the_opt_in_guide_and_news(self) -> None:
        """The owner and both audiences can find the same conditional advice."""
        guide = (ROOT / "docs/GUIDE.md").read_text(encoding="utf-8")
        section = guide.split("### With the bus\n", 1)[1].split("\n## ", 1)[0]
        note = (CORE / "news/2026-12-13-signals-bus.md").read_text(encoding="utf-8")
        for skill in ("signals", "session-start", "initiative-manager"):
            with self.subTest(skill=skill):
                path = f".claude/skills/{skill}/BUS.md"
                self.assertIn(f"](../{path})", section)
                self.assertIn(f"](../../{path})", note)
                advice = (ROOT / path).read_text(encoding="utf-8").strip()
                self.assertTrue(advice.startswith("If the hub's instructions"))
                self.assertEqual(len(advice.splitlines()), 1)
                self.assertIn("`signals.py --wait`", advice)
                self.assertIn("`resolve` for events you own", advice)
                if skill == "initiative-manager":
                    self.assertIn("`send` to ask the manager for tree or listener changes", advice)
                default = (ROOT / path).with_name("SKILL.md").read_text(encoding="utf-8")
                self.assertNotIn(advice, default)
        self.assertIn('default is still `engine = "watch"`', section)
        self.assertIn("](../core/recommendations/2026-12-13-signals-bus.toml)", section)

    def test_shipped_completion_check_reads_engine_line(self) -> None:
        """Missing settings and watch mode are not completed opt-ins."""
        path = CORE / "recommendations/2026-12-13-signals-bus.toml"
        offer = loads(path.read_text(encoding="utf-8"))
        with TemporaryDirectory() as directory:
            home = Path(directory)
            self.assertFalse(asks.done_passes(home, offer))
            config = home / "manager.toml"
            config.write_text('[signals]\nengine = "watch"\n', encoding="utf-8")
            self.assertFalse(asks.done_passes(home, offer))
            config.write_text('[signals]\nengine = "bus"\n', encoding="utf-8")
            self.assertTrue(asks.done_passes(home, offer))

    def test_signals_bus_news_waits_for_opt_in_and_inherits_to_initiatives(self) -> None:
        """News skips the bus-only notes until the home's effective engine is bus."""
        for name in ("2026-12-13-signals-bus.md", "2026-12-16-bus-signals-tool.md"):
            with self.subTest(note=name):
                self.bus_only_note_waits(name, name[11:-3])

    def bus_only_note_waits(self, name: str, ident: str) -> None:
        news_src = next(s for s in load_sources(CORE / "sources") if s.name == "news")
        with TemporaryDirectory() as directory:
            root = Path(directory)
            news_src.folder = root / "news"
            news_src.folder.mkdir()
            note = CORE / "news" / name
            (news_src.folder / note.name).symlink_to(note)
            manager = root / "manager"
            initiative = manager / "initiatives" / "shop"
            initiative.mkdir(parents=True)
            (manager / "manager.toml").write_text('[signals]\nengine = "watch"\n', encoding="utf-8")
            (initiative / "manager.toml").write_text(
                f'[instance]\nkind = "initiative"\ninitiative = "shop"\nparent = "{manager}"\n',
                encoding="utf-8",
            )
            for home in (manager, initiative):
                news_src.home = home
                memory: dict = {}
                self.assertEqual(news_src.poll(memory), [])
                self.assertNotIn(ident, memory["had"])
                (manager / "manager.toml").write_text('[signals]\nengine = "bus"\n', encoding="utf-8")
                signals = news_src.poll(memory)
                self.assertEqual(len(signals), 1)
                self.assertIn(name, signals[0].action)
                self.assertIn(ident, memory["had"])
                self.assertEqual(news_src.poll(memory), [])
                (manager / "manager.toml").write_text('[signals]\nengine = "watch"\n', encoding="utf-8")

    def test_first_news_poll_in_bus_mode_delivers_bus_advice(self) -> None:
        """A fresh bus home gets the opt-in note but not other old notes."""
        news_src = next(s for s in load_sources(CORE / "sources") if s.name == "news")
        with TemporaryDirectory() as directory:
            home = Path(directory)
            news_src.home = home
            news_src.folder = home / "news"
            news_src.folder.mkdir()
            for name in ("2026-12-13-bus-connector.md", "2026-12-13-signals-bus.md"):
                (news_src.folder / name).symlink_to(CORE / "news" / name)
            write_stamp(home, Stamp("0.1.0", "", "2026-12-14", "2026-12-14", 2))
            (home / "manager.toml").write_text('[signals]\nengine = "bus"\n', encoding="utf-8")
            memory: dict = {}
            signals = news_src.poll(memory)
            self.assertEqual(len(signals), 1)
            self.assertIn("2026-12-13-signals-bus.md", signals[0].action)
            self.assertEqual(memory["had"], ["bus-connector", "signals-bus"])
            self.assertEqual(news_src.poll(memory), [])

    def test_recommend_skips_automatic_ask_for_signals_bus(self) -> None:
        """Recommend never creates an automatic ask for signals-bus."""
        rec_src = next(s for s in load_sources(CORE / "sources") if s.name == "recommend")
        with TemporaryDirectory() as directory:
            tmp = Path(directory)
            home = tmp / "manager"
            home.mkdir()
            releases = tmp / "recommendations"
            releases.mkdir()
            src = CORE / "recommendations" / "2026-12-13-signals-bus.toml"
            (releases / src.name).write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
            rec_src.home = home
            rec_src.releases = releases
            rec_src.root = tmp   # no core/migrations: only the signals-bus file is shipped
            self.assertEqual(rec_src.poll({}), [])
            self.assertEqual(asks.open_asks(home), [])
            self.assertFalse(asks.exists(home, "signals-bus"))
