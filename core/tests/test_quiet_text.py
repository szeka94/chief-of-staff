"""No name in a pull request's text is notified, and code that is code beyond doubt stays as it is."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from quiet_text import closes_elsewhere, quiet, unbroken


class QuietText(unittest.TestCase):
    def test_code_keeps_its_at_signs(self) -> None:
        for text in (
            "Run `npm i @acme/x`, then `@app.get` works",
            "```\nnpm i @acme/x\n```\nand `<div>` too",
            "```sh\n@ann ` ~~~ <pre>\n```\n",
            "```\n@ann\n    ```\n@ann\n  ```\nIt costs $5",
            "mail a@b.co",
            "a @ b",
        ):
            with self.subTest(text):
                self.assertEqual(quiet(text), text)

    def test_a_name_is_broken_wherever_markdown_shows_it(self) -> None:
        for text in (
            "@ann",
            "_@ann_ and .@ann and /@ann",
            "&#64;ann &#x40;ann &commat;ann",
            "@&#97;nn",
            r"\`@ann\`",
            "` @ann ``",
            "` a\n` @ann `",
            "a ``` b\n\n@ann\n\n```",
            "~~~\n```\n~~~\n@ann\n```",
            "- a\n  ```\n@ann\n  ```",
            "    ```\n\n@ann\n\n    ```",
            "```\n ```\n@ann\n```",
            "```\n   ````\n@ann\n```",
            "$`@ann`$",
            "$$\n`@ann`\n$$",
            "| a | b |\n|---|---|\n| `a | @ann` |",
            "<pre>\n`@ann`\n</pre>",
            "<pre>\n```\n@ann\n```\n</pre>",
            "```\ncode\n```\n\\`@ann\\`",
        ):
            with self.subTest(text):
                said = quiet(text)
                self.assertNotRegex(said, r"@(?!\u200b)|&#(?:64|x40);|&commat")
                self.assertEqual(quiet(said), said)
                self.assertNotIn("\u200b", unbroken(said))

    def test_what_a_merge_would_close_in_another_repository_is_found(self) -> None:
        for text in (
            "Closes other/repo#5",
            "fixed: other/repo#5",
            "This RESOLVES\nhttps://github.com/other/repo/issues/5",
            "Close <https://www.github.com/other/repo/pull/5>",
            "Fix [it](https://github.com/other/repo/issues/5)",
            "Fixes [other/repo#5](https://example.com)",
            "**Closes** other/repo&#35;5",
            "Clo<b></b>ses <!-- a: b --> other/repo\\#5",
            "_Closes_ other/repo#5",
            "Closes acme/shop#4, closes other/repo#5",
        ):
            with self.subTest(text):
                self.assertIn("other/repo", closes_elsewhere(text, "acme/shop"))
        for text in (
            "Closes #5",
            "Closes Acme/Shop#5 and https://github.com/acme/shop/issues/6",
            "See other/repo#5",
            "It encloses other/repo#5",
            "Fixes the crash that other/repo#5 describes",
            "Fixes src/app/page.tsx",
            "fix: flake described in [issue](https://github.com/other/repo/issues/5)",
            "fix /api/v1#2",
            "Fixed. other/repo#5 has more",
        ):
            with self.subTest(text):
                self.assertEqual(closes_elsewhere(text, "acme/shop"), "")


if __name__ == "__main__":
    unittest.main()
