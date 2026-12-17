"""A commit message may have line breaks; nothing else hides a command behind a quote."""

from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from shell_split import COMMIT_PLAIN, PLAIN, split

# Every program is a stand-in that prints its name and arguments, so bash runs nothing real.
LOG = """PATH=/nonexistent
log() { printf '%s\\0' "$#" "$@"; }
git() { log git "$@"; }; touch() { log touch "$@"; }
command_not_found_handle() { log "$@"; }
"""


def ran(command: str) -> list[list[str]]:
    """The commands bash runs for a line, each as its words."""
    out = subprocess.run(["bash", "-c", LOG + command], capture_output=True, check=False).stdout.decode()
    words = iter(out.split("\0")[:-1])
    return [[next(words) for _ in range(int(count))] for count in words]


class CommitMessages(unittest.TestCase):
    ALLOWED = (
        'git commit -m "Fix the total\n\nCo-Authored-By: Ann <ann@shop.example>"',
        "git commit -m 'Fix the total\n\nCo-Authored-By: Ann <ann@shop.example>'",
        "git commit -am 'Fix a & b; c | d'",
        "git commit --message='One\nTwo' -- a.txt",
        "git commit -m'One\nTwo'",
        "git -C ../shop commit -q -m 'One\nTwo'",
        'git commit -m "It\'s done\nand \\"quoted\\""',
        "git commit -m 'Fix #12\n# not a comment'",
        "git add a.txt && git commit -m 'One\nTwo' && git status",
        "git commit -m 'One\nTwo'\ngit status",
    )

    def test_a_line_break_in_a_message_is_one_word_as_in_bash(self) -> None:
        for command in self.ALLOWED:
            with self.subTest(command=command):
                parts = split(command)
                self.assertEqual([words for _, words in parts], ran(command))
                self.assertTrue(all(text in command for text, _ in parts))

    def test_a_command_never_hides_in_a_message(self) -> None:
        for command in (
            "git commit -m 'One'\ntouch x",
            "git commit -m 'One\nTwo'; touch x",
            'git commit -m "One\nTwo" && touch x',
            "git commit -m 'One' # it's\ntouch x # '",
            "git commit -m One\\'\ntouch x\\'",
            "git commit -m $'\\''\ntouch x #'",
        ):
            with self.subTest(command=command):
                self.assertIn("touch", [words[0] for words in ran(command)])
                try:
                    parts = split(command)
                except ValueError:
                    continue
                self.assertIn("touch", [words[0] for _, words in parts])

    def test_a_refused_message_says_what_works(self) -> None:
        for command in (
            "git commit -m \"$(cat <<'EOT'\nOne\nEOT\n)\"",
            "git commit -m $'One\\nTwo\nThree'",
            'git commit -m "${A:-x}\nTwo"',
            "git commit -F 'a\nb'",
            "git commit -m 'One\nTwo'\r",
            "git commit -m 'One\nTwo",
        ):
            with self.subTest(command=command), self.assertRaises(ValueError) as refused:
                split(command)
            self.assertEqual(str(refused.exception), COMMIT_PLAIN)
        self.assertIn("second -m", COMMIT_PLAIN)

    def test_elsewhere_a_quoted_separator_is_still_refused(self) -> None:
        for command in (
            "bash -c 'git status\ntouch x'",
            "python3 -c 'import os\nprint(1)'",
            "grep 'a;b' notes.md",
            "git tag -m 'One\nTwo' v1",
            "git log --grep 'a|b'",
            "echo 'git commit -m\nx'",
        ):
            with self.subTest(command=command), self.assertRaises(ValueError) as refused:
                split(command)
            self.assertTrue(str(refused.exception).startswith(PLAIN))


if __name__ == "__main__":
    unittest.main()
