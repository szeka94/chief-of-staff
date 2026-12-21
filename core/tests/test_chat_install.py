"""`chat.py install-mod`: link the chat window into a Herdr home (a temporary one), by the Attention
panel's rules: never replace a link or folder that isn't ours, nor a pointer naming another home."""

from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import attention
from chat import install, owner

ROOT = Path(__file__).resolve().parents[2]
_spec = spec_from_file_location("chat_cli_install", ROOT / "core" / "bin" / "chat.py")
assert _spec is not None and _spec.loader is not None
chat_cli = module_from_spec(_spec)
_spec.loader.exec_module(chat_cli)


class Home(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.home, self.herdr = self.root / "home", self.root / "herdr"
        self.mod = self.home / "core" / "herdr" / "chat"
        self.mod.mkdir(parents=True)
        self.herdr.mkdir()
        (self.home / "manager.toml").write_text("[chat]\nenabled = true\n", encoding="utf-8")
        self.link = self.herdr / "mods" / "chat"
        self.pointer = self.herdr / attention.MOD_POINTER
        self.token = self.herdr / attention.TOKEN
        self.read_token = self.herdr / owner.READ_FILE
        self.record = self.home / owner.RECORD

    def state(self) -> tuple[object, ...]:
        """Everything install may touch, to show a refusal changed nothing."""
        link = os.readlink(self.link) if self.link.is_symlink() else self.link.is_dir()
        pointer = self.pointer.read_text(encoding="utf-8") if self.pointer.exists() else None
        recorded = self.record.read_text(encoding="utf-8") if self.record.exists() else None
        return link, pointer, self.token.exists(), self.read_token.exists(), recorded

    def refused(self, why: str) -> None:
        before = self.state()
        with self.assertRaisesRegex(ValueError, why):
            install.install(self.home, self.herdr)
        self.assertEqual(self.state(), before)


class Install(Home):
    def test_the_viewer_and_the_view_header_are_linked_and_their_keys_added_never_replacing_one(self) -> None:
        for name in ("doc", "space-view", "todo"):
            (self.home / "core" / "herdr" / name).mkdir(parents=True)
        (self.home / "core/herdr/space-view/keys.json").write_text(
            '{"layout:attention": {"ctrl-`": "space-view.toggle", "ctrl-k": "space-view.chat"}}', encoding="utf-8")
        keys = self.herdr / "keys.json"
        keys.write_text('{"global": {"ctrl-`": "mod.open:chat-toggle"}, "layout:attention": {"ctrl-k": "mine"}}',
                        encoding="utf-8")
        done = install.install(self.home, self.herdr)
        self.assertEqual((self.herdr / "mods/doc").readlink(), self.home / "core/herdr/doc")
        self.assertEqual((self.herdr / "mods/space-view").readlink(), self.home / "core/herdr/space-view")
        self.assertEqual((self.herdr / "mods/todo").readlink(), self.home / "core/herdr/todo")
        self.assertIn(f"{keys}: layout:attention ctrl-`", done["also"])
        self.assertEqual(json.loads(keys.read_text(encoding="utf-8")), {
            "global": {"ctrl-`": "mod.open:chat-toggle"},
            "layout:attention": {"ctrl-k": "mine", "ctrl-`": "space-view.toggle"}})
        self.assertEqual(install.install(self.home, self.herdr)["also"], [])     # again: nothing to do

    def test_a_viewer_link_to_something_else_stops_it_before_anything_is_written(self) -> None:
        (self.home / "core/herdr/doc").mkdir(parents=True)
        (self.herdr / "mods").mkdir()
        (self.herdr / "mods/doc").symlink_to(self.root)
        self.refused("links to .*, not this mod")

    def test_it_links_the_mod_writes_the_pointer_and_makes_the_tokens(self) -> None:
        done = install.install(self.home, self.herdr)
        self.assertEqual(done, {"link": str(self.link), "target": str(self.mod), "changed": True, "also": []})
        self.assertEqual(self.link.readlink(), self.mod)
        self.assertEqual(self.pointer.read_text(encoding="utf-8"), f"{self.home}\n")
        self.assertTrue(self.token.is_file())
        self.assertEqual(self.token.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.read_token.stat().st_mode & 0o777, 0o600)
        self.assertNotEqual(self.read_token.read_text(encoding="utf-8"), self.token.read_text(encoding="utf-8"))
        self.assertEqual(self.record.read_text(encoding="utf-8"), f"{self.herdr.resolve()}\n")  # the window's

    def test_it_is_idempotent(self) -> None:
        install.install(self.home, self.herdr)
        before = self.state(), self.token.stat().st_mtime_ns, self.read_token.stat().st_mtime_ns
        done = install.install(self.home, self.herdr)
        self.assertFalse(done["changed"])
        self.assertEqual((self.state(), self.token.stat().st_mtime_ns, self.read_token.stat().st_mtime_ns), before)

    def test_another_checkouts_chat_mod_is_replaced(self) -> None:
        self.link.parent.mkdir()
        self.link.symlink_to(self.root / "old" / "core" / "herdr" / "chat")
        self.assertTrue(install.install(self.home, self.herdr)["changed"])
        self.assertEqual(self.link.readlink(), self.mod)

    def test_a_foreign_link_or_folder_is_left_alone(self) -> None:
        self.link.parent.mkdir()
        self.link.symlink_to(self.root / "someone" / "else")
        self.refused("links to .*someone/else, not a chat mod: left it alone")
        self.link.unlink()
        self.link.mkdir()
        (self.link / "main.js").write_text("// theirs\n", encoding="utf-8")
        self.refused("is a folder of its own: left it alone")
        self.assertEqual((self.link / "main.js").read_text(encoding="utf-8"), "// theirs\n")

    def test_a_pointer_to_another_home_is_left_alone(self) -> None:
        self.pointer.write_text(f"{self.root / 'other'}\n", encoding="utf-8")
        self.refused("points to .*other, not this home.*the Attention panel reads it too, so it was left alone")

    def test_a_pointer_through_a_link_to_this_home_is_this_home(self) -> None:
        alias = self.root / "alias"
        alias.symlink_to(self.home)
        self.pointer.write_text(f"{alias}\n", encoding="utf-8")
        self.assertTrue(install.install(self.home, self.herdr)["changed"])
        self.assertEqual(self.pointer.read_text(encoding="utf-8"), f"{alias}\n")   # the owner's spelling stays

    def test_an_attention_panel_of_another_home_is_not_moved(self) -> None:
        (self.herdr / "mods").mkdir()
        (self.herdr / "mods" / "attention").symlink_to(self.root / "other" / "core" / "herdr" / "attention")
        self.refused("the Attention panel .* runs from .*other.*not this home")
        mine = self.home / attention.MOD_FOLDER
        mine.mkdir(parents=True)
        (self.herdr / "mods" / "attention").unlink()
        (self.herdr / "mods" / "attention").symlink_to(mine)
        self.assertTrue(install.install(self.home, self.herdr)["changed"])
        self.assertEqual(self.pointer.read_text(encoding="utf-8"), f"{self.home}\n")

    def test_the_recorded_herdr_home_is_never_moved(self) -> None:
        install.install(self.home, self.herdr)
        mine = self.state(), self.token.read_text(encoding="utf-8"), self.read_token.read_text(encoding="utf-8")
        other = self.root / "other-herdr"
        other.mkdir()
        (other / owner.READ_FILE).write_text("made-up\n", encoding="utf-8")  # a caller's own token file
        with self.assertRaisesRegex(ValueError, "is recorded for the Herdr home .*herdr, not .*other-herdr: nothing"):
            install.install(self.home, other)
        # nothing of the owner's moved, and nothing was written in the other folder
        self.assertEqual(
            (self.state(), self.token.read_text(encoding="utf-8"), self.read_token.read_text(encoding="utf-8")), mine
        )
        self.assertEqual(sorted(p.name for p in other.iterdir()), [owner.READ_FILE])
        self.assertFalse(owner.may_read(self.home, other, "made-up"))
        self.assertTrue(owner.may_read(self.home, self.herdr, self.read_token.read_text(encoding="utf-8")))
        self.assertEqual(install.check(self.home, other)["ok"], False)
        self.assertEqual(install.check(self.home, self.herdr)["owner_problem"], "")

    def test_the_owner_moves_the_window_by_deleting_the_record(self) -> None:
        install.install(self.home, self.herdr)
        other = self.root / "other-herdr"
        other.mkdir()
        self.record.unlink()
        install.install(self.home, other)
        self.assertEqual(self.record.read_text(encoding="utf-8"), f"{other.resolve()}\n")
        self.assertTrue((other / owner.READ_FILE).is_file())
        with self.assertRaisesRegex(ValueError, "nothing was changed"):  # and the old one no longer installs
            install.install(self.home, self.herdr)

    def test_a_record_that_cant_be_understood_stops_the_install(self) -> None:
        self.record.parent.mkdir(parents=True)
        for bad in ("", "relative/folder\n", "/one\n/two\n"):
            self.record.write_text(bad, encoding="utf-8")
            self.refused("doesn't name one absolute folder: delete it yourself")
            self.assertEqual(self.record.read_text(encoding="utf-8"), bad)

    def test_only_a_managers_home_with_the_mod_and_herdr(self) -> None:
        (self.home / "manager.toml").write_text(
            f'[instance]\nkind = "initiative"\ninitiative = "shop"\nparent = "{self.root}"\n', encoding="utf-8"
        )
        self.refused("is an initiative manager's home")
        (self.home / "manager.toml").unlink()
        self.refused("is not a manager's home")
        (self.home / "manager.toml").write_text("", encoding="utf-8")
        self.mod.rmdir()
        self.refused("there is no chat mod at")
        self.mod.mkdir()
        self.herdr.rmdir()
        with self.assertRaisesRegex(ValueError, "there is no Herdr home at"):
            install.install(self.home, self.herdr)
        self.assertFalse(self.herdr.exists())

    def test_check_changes_nothing_and_says_how_it_is(self) -> None:
        before = install.check(self.home, self.herdr)
        self.assertEqual((before["installed"], before["ours"], before["ok"]), (False, False, False))
        self.assertEqual(self.state(), (False, None, False, False, None))
        install.install(self.home, self.herdr)
        self.assertEqual(
            install.check(self.home, self.herdr),
            {
                "link": str(self.link),
                "target": str(self.mod),
                "installed": True,
                "ours": True,
                "pointer_problem": "",
                "owner_problem": "",
                "enabled": True,
                "ok": True,
            },
        )
        self.read_token.unlink()
        self.assertEqual(
            install.check(self.home, self.herdr)["owner_problem"],
            "the window's read token is missing: run core/bin/chat.py install-mod",
        )
        other = self.root / "other-herdr"
        other.mkdir()
        found = install.check(self.home, other)
        self.assertIn(f"this runs for the Herdr home {other}, not the chat window's", found["owner_problem"])
        self.assertFalse(found["ok"])
        install.install(self.home, self.herdr)
        (self.home / "manager.toml").write_text("", encoding="utf-8")
        self.assertEqual(install.check(self.home, self.herdr)["ok"], False)


class Command(Home):
    def chat(self, *argv: str) -> tuple[int, str]:
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"HERDR_APP_HOME": str(self.herdr)}), redirect_stdout(out):
            code = chat_cli.main(["--home", str(self.home), *argv])
        return code, out.getvalue()

    def test_the_command_installs_and_checks(self) -> None:
        code, said = self.chat("install-mod", "--check", "--json")
        self.assertEqual((code, json.loads(said)["ok"]), (1, False))
        code, said = self.chat("install-mod", "--json")
        linked = {"link": str(self.link), "target": str(self.mod), "changed": True, "also": []}
        self.assertEqual((code, json.loads(said)), (0, linked))
        self.assertEqual(self.chat("install-mod"), (0, f"already linked {self.link} -> {self.mod}; reloaded\n"))
        code, said = self.chat("install-mod", "--check")
        self.assertEqual((code, said), (0, f"link:     {self.link} -> {self.mod}\nchat:     on\n"))

    def test_a_refusal_is_an_error_record(self) -> None:
        self.link.parent.mkdir()
        self.link.symlink_to(self.root / "someone" / "else")
        code, said = self.chat("install-mod", "--json")
        self.assertEqual(code, 1)
        self.assertEqual(list(json.loads(said)), ["error"])


if __name__ == "__main__":
    unittest.main()
