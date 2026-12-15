"""Read beat files and verify their observations against one run."""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import IO

from bus.log import Log

from .model import Beat, name_token, object_data, parse_beat, string
from .play import scoped_path


@dataclass(frozen=True)
class CheckContext:
    """Observation folder and live queries shared by beat drivers."""

    log_dir: Path
    tabs: Callable[[str], list[str]]
    attention_items: Callable[[str], list[dict[str, object]]]
    unchanged_home: Callable[[], bool]
    guard_leaks: Callable[[], list[str]]


def load_beats(beats_dir: Path) -> list[Beat]:
    """Load one validated beat per file, in file-name order."""
    beats = [_load_beat(path) for path in sorted(beats_dir.glob("*.json"))]
    if not beats:
        raise ValueError(f"no beat files in {beats_dir}")
    return beats


def _load_beat(path: Path) -> Beat:
    try:
        return parse_beat(object_data(json.loads(path.read_text(encoding="utf-8"))), path.stem)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"beat {path.name}: {exc}") from exc


def _observations(ctx: CheckContext, role: object) -> list[dict[str, object]]:
    path = ctx.log_dir / f"{name_token(role)}.jsonl"
    if not path.is_file():
        return []
    return [object_data(json.loads(line)) for line in path.read_text(encoding="utf-8").splitlines()]


def _matches(kind: str, check: dict[str, object], row: dict[str, object]) -> bool:
    if row.get("type") != kind:
        return False
    if kind == "gate":
        return row.get("decision") == check["decision"]
    text = string(check["contains"])
    if kind == "result":
        output = str(row.get("text", ""))
        if check["tool"] == "status" and text not in output:
            # An idle bus adds counters to the summary, not to the D3 part list.
            output = output.replace(" · 0 messages waiting\n", "\n")
            output = output.replace(" · 0 waiting (0 urgent) · 0 open events\n", "\n")
        return row.get("tool") == check["tool"] and row.get("is_error") is check["is_error"] and text in output
    params = object_data(row.get("params", {}))
    meta = object_data(params.get("meta", {}))
    return meta.get("kind") == check["kind"] and text in str(params.get("content", ""))


def _satisfied(check: dict[str, object], ctx: CheckContext) -> bool:
    kind = string(check["check"])
    if kind == "tabs":
        return ctx.tabs(string(check["space"])) == check["names"]
    if kind == "attention_item":
        return any(
            string(check["contains"]) in string(item["title"]) for item in ctx.attention_items(string(check["state"]))
        )
    if kind == "unchanged_home":
        return ctx.unchanged_home()
    if kind == "guard_clean":
        return not ctx.guard_leaks()
    directory = ctx.log_dir.parent
    if kind == "file_exists":
        return scoped_path(directory, Path(string(check["path"]))).exists() is check["exists"]
    if kind == "log_entry":
        log = Log(scoped_path(directory, Path("home/.signals/bus/log")), lambda: 0)
        matches = [
            row
            for row in log.read()
            if row["type"] == check["entry_type"] and string(check["contains"]) in json.dumps(row, sort_keys=True)
        ]
    else:
        matches = [row for row in _observations(ctx, check["agent"]) if _matches(kind, check, row)]
    return len(matches) == check["count"] if "count" in check else bool(matches)


def verify_after(beat: Beat, ctx: CheckContext) -> list[str]:
    """Report every unmet after check, rather than stopping at the first."""
    return [
        f"unmet check: {json.dumps(check, ensure_ascii=False)}" for check in beat.after if not _satisfied(check, ctx)
    ]


def render_beats_table(beats: Sequence[Beat]) -> str:
    """Render the guide's beat table from the same data the drivers use."""
    rows = ["| Beat | What you see |", "|---|---|"]
    for beat in beats:
        title, see = (" ".join(text.split()).replace("|", r"\|") for text in (beat.title, beat.see))
        rows.append(f"| `{beat.id}` · {title} | {see} |")
    return "\n".join(rows) + "\n"


@dataclass(frozen=True)
class TourReport:
    """The ordered beat results and failure details."""

    passed: tuple[str, ...]
    failed: tuple[str, ...]

    @property
    def ok(self) -> bool:
        """Whether all selected beats passed."""
        return not self.failed


def play_beats(cue: Callable[[Beat], None], beats: list[Beat], ctx: CheckContext, out: IO[str]) -> TourReport:
    """Play and verify the selected beats in order, retaining each failure."""
    passed, failed = [], []
    for beat in beats:
        try:
            cue(beat)
            problems = verify_after(beat, ctx)
        except (OSError, RuntimeError, TypeError, ValueError, EOFError) as exc:
            problems = [str(exc)]
        if leaks := ctx.guard_leaks():
            problems.append(f"guard called: {', '.join(leaks)}")
        if problems:
            failed.append(beat.id)
            out.write(f"FAIL {beat.id}: {'; '.join(problems)}\n")
        else:
            passed.append(beat.id)
            out.write(f"PASS {beat.id}: {beat.see}\n")
    return TourReport(tuple(passed), tuple(failed))
