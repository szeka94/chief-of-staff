"""Check the core skills' simple frontmatter without a YAML library."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import test_cos

check_skill = test_cos.cos.harness.check_skill
ROOT = Path(__file__).resolve().parents[2]


class SkillsTest(unittest.TestCase):
    def test_core_skills(self) -> None:
        paths = sorted((ROOT / ".claude" / "skills").glob("*/SKILL.md"))
        self.assertTrue(paths)
        for path in paths:
            with self.subTest(skill=path.parent.name):
                check_skill(path)

    def test_specialist_example_skills(self) -> None:
        paths = sorted((ROOT / "core" / "examples" / "specialists").glob("*/skills/*/SKILL.md"))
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
