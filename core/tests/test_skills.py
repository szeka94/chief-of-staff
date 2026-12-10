"""Check the core skills' simple frontmatter without a YAML library."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def check_skill(path: Path) -> None:
    lines = path.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0] != "---" or "---" not in lines[1:]:
        raise ValueError("missing frontmatter")
    front = lines[1:lines.index("---", 1)]
    names = [line[5:].strip() for line in front if line.startswith("name:")]
    descriptions = [i for i, line in enumerate(front) if line.startswith("description:")]
    if names != [path.parent.name]:
        raise ValueError("name must match the folder")
    if len(descriptions) != 1:
        raise ValueError("one description is required")
    i = descriptions[0]
    raw_value = front[i][len("description:"):]
    value = raw_value.strip()
    following = next((line for line in front[i + 1:] if line.strip()), "")
    if not value or value.startswith("#") or following.startswith((" ", "\t")):
        raise ValueError("description must be one line")
    if value[0] in "\"'":
        if len(value) < 2 or value[-1] != value[0]:
            raise ValueError("description quote is not closed")
    elif value.startswith(("|", ">")) or ": " in raw_value or " #" in raw_value:
        raise ValueError("description must be quoted")


class SkillsTest(unittest.TestCase):
    def test_core_skills(self) -> None:
        paths = sorted((ROOT / ".claude" / "skills").glob("*/SKILL.md"))
        self.assertTrue(paths)
        for path in paths:
            with self.subTest(skill=path.parent.name):
                check_skill(path)

    def test_the_check(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "shop" / "SKILL.md"
            path.parent.mkdir()
            for description in ("plain words", '"a: b # c"', "'a: b # c'"):
                path.write_text(f"---\nname: shop\ndescription: {description}\n---\n")
                check_skill(path)
            for text in ("no frontmatter", "---\nname: shop\ndescription: words\n",
                         "---\nname: blog\ndescription: words\n---\n",
                         "---\nname: shop\n---\n", "---\nname: shop\ndescription: a: b\n---\n",
                         "---\nname: shop\ndescription: a # b\n---\n",
                         "---\nname: shop\ndescription: words: \n---\n",
                         "---\nname: shop\ndescription: # comment\n---\n",
                         "---\nname: shop\ndescription: |\n  words\n---\n",
                         "---\nname: shop\ndescription: >-\n---\n",
                         "---\nname: shop\ndescription: words\n\n  more\n---\n",
                         '---\nname: shop\ndescription: "open\n---\n'):
                with self.subTest(text=text):
                    path.write_text(text)
                    with self.assertRaises(ValueError):
                        check_skill(path)
