"""Images for the chat window's composer (core/lib/chat/images.py, `chat.py image`): the clipboard's
image or a dropped file kept under Herdr's home, the paths `say` accepts, and a pasted image in a
Claude Code record. No real clipboard is read: the clipboard tool is a stand-in."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from chat import images
from chat.timeline import Timeline

PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 32
WAYLAND = {"WAYLAND_DISPLAY": "wayland-0"}
NOW = time.time()


def clipboard(types: str, data: bytes):
    """A stand-in wl-paste: lists `types`, gives `data` for any one of them."""
    calls = []

    def run(argv, **_kw):
        calls.append(argv)
        out = types.encode() if "--list-types" in argv else data
        return subprocess.CompletedProcess(argv, 0, out, b"")

    return run, calls


class Images(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.herdr = Path(tmp.name) / "herdr"
        self.herdr.mkdir()
        which = mock.patch("chat.images.shutil.which", side_effect=lambda name: f"/usr/bin/{name}")
        which.start()
        self.addCleanup(which.stop)

    def test_the_clipboards_image_is_kept_under_herdrs_cache(self) -> None:
        run, calls = clipboard("text/html\nimage/png\n", PNG)
        path = images.clip(self.herdr, run=run, env=WAYLAND, now=NOW, platform="linux")
        self.assertEqual(path.parent, self.herdr / "cache" / "chat")
        self.assertEqual((path.suffix, path.read_bytes()), (".png", PNG))
        self.assertEqual(calls[-1], ["wl-paste", "--no-newline", "--type", "image/png"])

    def test_no_image_or_no_tool_says_so_and_keeps_nothing(self) -> None:
        run, _ = clipboard("text/plain\n", b"hello")
        with self.assertRaisesRegex(ValueError, "the clipboard holds no image"):
            images.clip(self.herdr, run=run, env=WAYLAND, now=NOW, platform="linux")
        with self.assertRaisesRegex(ValueError, "install wl-clipboard"):
            images.clip(self.herdr, run=run, env={}, now=NOW, platform="linux")
        self.assertFalse((self.herdr / "cache").exists())

    def test_an_image_over_the_limit_is_refused(self) -> None:
        run, _ = clipboard("image/png", b"x" * (images.MAX_BYTES + 1))
        with self.assertRaisesRegex(ValueError, "at most 5 MB"):
            images.clip(self.herdr, run=run, env=WAYLAND, now=NOW, platform="linux")

    def test_a_dropped_image_is_copied_and_anything_else_refused(self) -> None:
        src = self.herdr.parent / "shot.JPEG"
        src.write_bytes(b"jpeg")
        kept = images.add(self.herdr, src, now=NOW)
        self.assertEqual((kept.parent, kept.suffix, kept.read_bytes()), (images.folder(self.herdr), ".jpg", b"jpeg"))
        (self.herdr.parent / "notes.txt").write_text("x", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "not an image"):
            images.add(self.herdr, self.herdr.parent / "notes.txt", now=NOW)

    def test_old_images_go_when_another_is_kept(self) -> None:
        where = images.folder(self.herdr)
        where.mkdir(parents=True)
        old, other = where / "old.png", where / "notes.md"
        old.write_bytes(PNG)
        other.write_text("mine", encoding="utf-8")
        past = time.time() - (images.KEEP_DAYS + 1) * 86400
        os.utime(old, (past, past))
        os.utime(other, (past, past))
        run, _ = clipboard("image/png", PNG)
        images.clip(self.herdr, run=run, env=WAYLAND, now=NOW, platform="linux")
        self.assertFalse(old.exists())
        self.assertTrue(other.exists())

    def test_only_the_windows_own_images_may_be_sent(self) -> None:
        run, _ = clipboard("image/png", PNG)
        kept = images.clip(self.herdr, run=run, env=WAYLAND, now=NOW, platform="linux")
        self.assertEqual(images.checked(self.herdr, [str(kept)]), [str(kept)])
        elsewhere = self.herdr.parent / "x.png"
        elsewhere.write_bytes(PNG)
        where = images.folder(self.herdr)
        for bad in (str(elsewhere), str(where / "gone.png"), str(where / "../x.png")):
            with self.assertRaisesRegex(ValueError, "not an image the chat window kept"):
                images.checked(self.herdr, [bad])
        with self.assertRaisesRegex(ValueError, "at most 5"):
            images.checked(self.herdr, [str(kept)] * 6)


class Recorded(unittest.TestCase):
    def test_a_pasted_image_is_counted_on_the_owners_message(self) -> None:
        tl = Timeline("claude-code", check_item=lambda _id: None)
        tl.begin("k", "")
        tl.message(
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "[Image #1] look"},
                    {"type": "image", "source": {"type": "base64", "data": "x"}},
                ],
            }
        )
        tl.message({"role": "user", "content": [{"type": "image", "source": {"type": "base64", "data": "x"}}]})
        tl.message({"role": "user", "content": "no picture"})
        owners = [(e["text"], e.get("images")) for e in tl.events if e["type"] == "owner"]
        self.assertEqual(owners, [("[Image #1] look", 1), ("", 1), ("no picture", None)])


if __name__ == "__main__":
    unittest.main()
