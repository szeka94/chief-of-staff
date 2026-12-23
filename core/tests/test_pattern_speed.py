"""No pattern of ours takes long on a text made to be slow: agents, workers and logs write what we read.

Each pattern a module of core/lib keeps is run the way the code runs it: on a whole text where some
code searches with it, from the start only where every use is a match. A pattern written inside a
function isn't seen here: give it a name in its module.
"""

from __future__ import annotations

import importlib
import re
import signal
import sys
import unittest
from collections.abc import Iterator
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / "lib"
sys.path.insert(0, str(LIB))

LENGTH, SECONDS = 60_000, 1.0  # what grows with the length takes a millisecond; with its square, seconds
UNITS = (
    *("a", "A", "1", "_", "-", ".", "/", " ", "\t", "\n", "\r", "{", "[", "(", ",", ":", "=", '"', "'", "#", "<", "@"),
    *("\\", "\x1b[", "- ", "a.", "a-", "a1", "a1-", "a ", "a\n", " \n", "/a", '"a', "a=", "token=", "token", "name:"),
    *("-----BEGIN ", "-----END ", "---\n", "${", "\\x41", "\ufeff", "::", "--", "http:", "://a", ".md", "bearer "),
    "```a\n",
)
USE = re.compile(r"\b([A-Za-z_]\w*)(?:\[\w+\])?\.(search|findall|finditer|sub|subn|split|match|fullmatch)\b")


class TooSlowError(Exception):
    pass


def _stop(_signal: int, _frame: object) -> None:
    raise TooSlowError


def _patterns(value: object) -> Iterator[re.Pattern[str]]:
    if isinstance(value, re.Pattern) and isinstance(value.pattern, str):
        yield value
    elif isinstance(value, (list, tuple, set, frozenset)):
        for one in value:
            yield from _patterns(one)
    elif isinstance(value, dict):
        yield from _patterns(list(value.values()))


def _named() -> dict[re.Pattern[str], str]:
    found: dict[re.Pattern[str], str] = {}
    for path in sorted(LIB.rglob("*.py")):
        name = ".".join(path.relative_to(LIB).with_suffix("").parts)
        if path.name != "__init__.py" and not name.startswith("demo."):
            module = importlib.import_module(name)
            for key, value in vars(module).items():
                for pattern in _patterns(value):
                    found.setdefault(pattern, f"{name}.{key}")
    return found


class PatternSpeed(unittest.TestCase):
    def slow_on(self, pattern: re.Pattern[str], *, whole: bool) -> str:
        """The text it is slow on, as the unit it repeats; empty when there is none."""
        for unit in UNITS:
            text = unit * (LENGTH // len(unit)) + "\0"
            signal.setitimer(signal.ITIMER_REAL, SECONDS)
            try:
                if whole:
                    pattern.sub("", text)
                else:
                    pattern.match(text)
                    pattern.fullmatch(text)
            except TooSlowError:
                return unit
            finally:
                signal.setitimer(signal.ITIMER_REAL, 0)
        return ""

    def setUp(self) -> None:
        self.addCleanup(signal.signal, signal.SIGALRM, signal.signal(signal.SIGALRM, _stop))

    def test_every_pattern_as_it_is_used(self) -> None:
        uses: dict[str, set[str]] = {}
        for path in [*LIB.rglob("*.py"), *LIB.parent.glob("bin/*.py"), *LIB.parent.glob("sources/*.py")]:
            for name, how in USE.findall(path.read_text(encoding="utf-8")):
                uses.setdefault(name, set()).add(how)
        slow = []
        for pattern, name in _named().items():
            used = uses.get(name.rpartition(".")[2], {"search"})  # one in a list has no name of its own
            if unit := self.slow_on(pattern, whole=not used <= {"match", "fullmatch"}):
                slow.append(f"{name} on {unit!r}: {pattern.pattern[:80]}")
        self.assertEqual(slow, [])

    def test_a_slow_one_is_found(self) -> None:
        self.assertEqual(self.slow_on(re.compile(r"[ \n]*x"), whole=True), " ")


if __name__ == "__main__":
    unittest.main()
