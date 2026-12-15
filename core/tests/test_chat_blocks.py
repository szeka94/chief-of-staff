"""The blocks `show` takes: each type accepted and cleaned, each limit refused by name, and the switch."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from chat import blocks, settings


def no_check(_: str) -> None:
    """A reader's check that accepts everything."""


def check(given: object) -> list[dict]:
    return blocks.validate(given, check_file=no_check, check_item=no_check)


def chart(**over: object) -> dict:
    return {"type": "chart", "kind": "bars", "title": "Orders", "data": [{"label": "Mon", "value": 3}], **over}


def table(**over: object) -> dict:
    return {
        "type": "table",
        "columns": [{"key": "name", "label": "Name"}, {"key": "n", "label": "Count", "num": True}],
        "rows": [{"name": "shop", "n": 4}],
        **over,
    }


class Accepted(unittest.TestCase):
    def test_every_type_is_accepted_and_normalized(self) -> None:
        seen: list[str] = []
        shown = blocks.validate(
            [
                {"type": "md", "text": "  **Sales** are up\n\n- shop\n"},
                chart(unit="EUR", kind="line"),
                table(title="Initiatives"),
                {"type": "file", "path": "/srv/report.md", "note": "the draft"},
                {"type": "attention", "id": "shop.pricing-page"},
            ],
            check_file=seen.append,
            check_item=seen.append,
        )
        self.assertEqual(seen, ["/srv/report.md", "shop.pricing-page"])
        self.assertEqual(
            shown,
            [
                {"type": "md", "text": "**Sales** are up\n\n- shop"},
                {
                    "type": "chart",
                    "kind": "line",
                    "title": "Orders",
                    "unit": "EUR",
                    "data": [{"label": "Mon", "value": 3}],
                },
                {
                    "type": "table",
                    "title": "Initiatives",
                    "columns": [
                        {"key": "name", "label": "Name", "num": False, "pill": False},
                        {"key": "n", "label": "Count", "num": True, "pill": False},
                    ],
                    "rows": [{"name": "shop", "n": 4}],
                },
                {"type": "file", "path": "/srv/report.md", "note": "the draft"},
                {"type": "attention", "id": "shop.pricing-page"},
            ],
        )

    def test_optional_fields_default_to_empty(self) -> None:
        shown = check([chart(), table(), {"type": "file", "path": "/srv/a.txt"}])
        self.assertEqual(shown[0]["unit"], "")
        self.assertEqual(shown[1]["title"], "")
        self.assertEqual(shown[2]["note"], "")

    def test_control_characters_are_stripped(self) -> None:
        shown = check(
            [
                {"type": "md", "text": "a\x1b[31mred\x07\n\tb\r"},
                chart(title="Or\x00ders\nby day", data=[{"label": "M\x7fon", "value": 1.5}]),
                table(rows=[{"name": "sh\x1bop", "n": -2}]),
            ]
        )
        self.assertEqual(shown[0]["text"], "a[31mred\n\tb")
        self.assertEqual(shown[1]["title"], "Orders by day")
        self.assertEqual(shown[1]["data"][0]["label"], "Mon")
        self.assertEqual(shown[2]["rows"][0]["name"], "shop")

    def test_lone_surrogates_and_bidi_overrides_are_stripped(self) -> None:
        # A lone surrogate can't be written as UTF-8: kept, it would make every read of the thread fail.
        shown = check([{"type": "md", "text": "Mugs \ud83d sold \u202eout"}, chart(title="Or\udc00ders\u2066")])
        self.assertEqual((shown[0]["text"], shown[1]["title"]), ("Mugs  sold out", "Orders"))
        "".join(str(b) for b in shown).encode("utf-8")

    def test_the_limits_themselves_are_allowed(self) -> None:
        points = [{"label": "x" * 40, "value": n} for n in range(60)]
        columns = [{"key": f"c{n}", "label": f"C{n}"} for n in range(8)]
        rows = [{"c0": "y" * 200} for _ in range(50)]
        shown = check(
            [{"type": "md", "text": "z" * 8000}, chart(title="t" * 120, unit="u" * 12, data=points)]
            + [table(columns=columns, rows=rows)] * 6
        )
        self.assertEqual(len(shown), 8)


class Refused(unittest.TestCase):
    def refused(self, given: object, *words: str) -> str:
        with self.assertRaises(ValueError) as caught:
            check(given)
        for word in words:
            self.assertIn(word, str(caught.exception))
        return str(caught.exception)

    def test_the_list_itself(self) -> None:
        for given in ([], [{"type": "md", "text": "a"}] * 9, "text", None, {"type": "md"}):
            with self.subTest(given=given):
                self.refused(given, "1 to 8 blocks")

    def test_an_unknown_or_missing_type(self) -> None:
        self.refused([{"type": "md", "text": "a"}, {"type": "video"}], "block 2", "md, chart, table")
        self.refused(["md"], "block 1")

    def test_unknown_and_missing_keys(self) -> None:
        self.refused([{"type": "md", "text": "a", "color": "red"}], "block 1 (md)", "unknown field(s): color")
        self.refused([chart(colour="red")], "block 1 (chart)", "unknown field(s): colour")
        self.refused([chart(data=[{"label": "a", "value": 1, "x": 2}])], "point 1: unknown field(s): x")
        self.refused([table(columns=[{"key": "a", "label": "A", "wide": True}])], "column 1: unknown field(s): wide")
        self.refused([{"type": "chart", "kind": "bars"}], "missing field(s): data, title")

    def test_every_limit_names_its_block(self) -> None:
        many_cols = [{"key": f"c{n}", "label": "C"} for n in range(9)]
        cases = [
            ({"type": "md", "text": " \n "}, "text is empty"),
            ({"type": "md", "text": "z" * 8001}, "text is 8001 characters; at most 8000"),
            ({"type": "md", "text": 5}, "text must be text"),
            (chart(kind="pie"), "kind must be bars or line"),
            (chart(title="t" * 121), "title is 121 characters; at most 120"),
            (chart(title=""), "title is empty"),
            (chart(unit="u" * 13), "unit is 13 characters; at most 12"),
            (chart(data=[]), "data has 0; it takes 1 to 60"),
            (chart(data=[{"label": "a", "value": 1}] * 61), "data has 61; it takes 1 to 60"),
            (chart(data="1,2"), "data is not a list"),
            (chart(data=[{"label": "a" * 41, "value": 1}]), "point 1 label is 41 characters; at most 40"),
            (chart(data=[{"label": "a", "value": float("nan")}]), "point 1 value must be a finite number"),
            (chart(data=[{"label": "a", "value": float("inf")}]), "point 1 value must be a finite number"),
            (chart(data=[{"label": "a", "value": True}]), "point 1 value must be a finite number"),
            (chart(data=[{"label": "a", "value": 10**400}]), "point 1 value must be a finite number"),  # no float
            (table(rows=[{"n": -(10**400)}]), "row 1 n must be a finite number"),
            (chart(data=[{"label": "a", "value": "3"}]), "point 1 value must be a finite number"),
            (chart(data=[5]), "point 1 must be an object"),
            (table(columns=[]), "columns has 0; it takes 1 to 8"),
            (table(columns=many_cols, rows=[{}]), "columns has 9; it takes 1 to 8"),
            (table(rows=[]), "rows has 0; it takes 1 to 50"),
            (table(rows=[{"n": 1}] * 51), "rows has 51; it takes 1 to 50"),
            (table(rows=[{"name": "y" * 201}]), "row 1 name is 201 characters; at most 200"),
            (table(rows=[{"name": ["a"]}]), "row 1 name must be text or a number"),
            (table(rows=[{"n": float("nan")}]), "row 1 n must be a finite number"),
            (table(rows=[{"other": 1}]), "row 1: other is not a column key"),
            (table(rows=["shop"]), "row 1 must be an object"),
            (table(title="t" * 121), "title is 121 characters; at most 120"),
            (table(columns=[{"key": "a", "label": "A"}] * 2), "two columns have the same key"),
            (table(columns=[{"key": "a", "label": "A", "num": "yes"}]), "column 1 num must be true or false"),
            ({"type": "file", "path": "notes.md"}, "path must be an absolute path"),
            ({"type": "file", "path": "~/notes.md"}, "path must be an absolute path"),
            ({"type": "file", "path": "/srv/a", "note": "n" * 201}, "note is 201 characters; at most 200"),
            ({"type": "attention", "id": "../etc/passwd"}, "is not an Attention item id"),
            ({"type": "attention", "id": ""}, "id is empty"),
        ]
        for block, words in cases:
            with self.subTest(words=words):
                kind = block["type"] if isinstance(block, dict) else ""
                said = self.refused([{"type": "md", "text": "first"}, block], words)
                self.assertTrue(said.startswith(f"block 2 ({kind}): "), said)

    def test_the_outside_checks_refuse_with_their_reason(self) -> None:
        def missing(path: str) -> None:
            raise ValueError(f"file {path} doesn't exist (or isn't a file)")

        def hidden(item: str) -> None:
            raise ValueError(f"{item} was raised by t9, not you")

        with self.assertRaisesRegex(ValueError, r"^block 1 \(file\): file /srv/gone doesn't exist"):
            blocks.validate([{"type": "file", "path": "/srv/gone"}], check_file=missing, check_item=no_check)
        with self.assertRaisesRegex(ValueError, r"^block 1 \(attention\): shop.a was raised by t9"):
            blocks.validate([{"type": "attention", "id": "shop.a"}], check_file=no_check, check_item=hidden)

    def test_existing_file_is_the_live_check(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "report.md"
            path.write_text("# report\n", encoding="utf-8")
            blocks.existing_file(str(path))
            for bad in (str(Path(folder) / "gone.md"), folder):
                with self.subTest(path=bad), self.assertRaisesRegex(ValueError, "doesn't exist"):
                    blocks.existing_file(bad)


class Schema(unittest.TestCase):
    """The schema the agent sees offers exactly what the validator takes."""

    def variants(self) -> dict[str, dict]:
        items = blocks.SCHEMA["properties"]["blocks"]["items"]
        return {v["properties"]["type"]["enum"][0]: v for v in items["anyOf"]}

    def test_one_variant_per_type_and_the_block_limits(self) -> None:
        self.assertEqual(list(self.variants()), list(blocks.TYPES))
        self.assertEqual(blocks.SCHEMA["required"], ["blocks"])
        self.assertIs(blocks.SCHEMA["additionalProperties"], False)
        outer = blocks.SCHEMA["properties"]["blocks"]
        self.assertEqual((outer["minItems"], outer["maxItems"]), (1, 8))

    def test_variants_match_the_validator(self) -> None:
        full = {
            "md": {"type": "md", "text": "a"},
            "chart": chart(unit="EUR"),
            "table": table(title="T"),
            "file": {"type": "file", "path": "/srv/a", "note": "n"},
            "attention": {"type": "attention", "id": "shop.a"},
        }
        for name, variant in self.variants().items():
            with self.subTest(type=name):
                self.assertIs(variant["additionalProperties"], False)
                self.assertEqual(set(variant["properties"]), set(full[name]))
                check([full[name]])
                bare = {k: v for k, v in full[name].items() if k in variant["required"]}
                check([bare])
                for key in variant["required"][1:]:  # the first is type
                    with self.assertRaisesRegex(ValueError, "missing field"):
                        check([{k: v for k, v in full[name].items() if k != key}])


class Switch(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)

    def write(self, text: str) -> None:
        (self.home / "manager.toml").write_text(text, encoding="utf-8")

    def test_off_unless_turned_on(self) -> None:
        self.assertFalse(settings.enabled(self.home))
        self.write('[instance]\nkind = "manager"\n')
        self.assertFalse(settings.enabled(self.home))
        self.write("[chat]\n")
        self.assertFalse(settings.enabled(self.home))
        self.write("[chat]\nenabled = false\n")
        self.assertFalse(settings.enabled(self.home))
        self.write("[chat]\nenabled = true\n")
        self.assertTrue(settings.enabled(self.home))

    def test_a_bad_setting_names_the_file(self) -> None:
        for text in ('[chat]\nenabled = "yes"\n', "[chat]\nenabled = 1\n", "chat = true\n", "[chat\n"):
            with self.subTest(text=text):
                self.write(text)
                with self.assertRaisesRegex(ValueError, "manager.toml"):
                    settings.enabled(self.home)


if __name__ == "__main__":
    unittest.main()
