"""Run approved read-only lookup programs on facts, never event text."""

from __future__ import annotations

import json
import re
import sys
from collections.abc import Mapping
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from bus import proc, source_spec
from bus.event import FactValue
from flat_toml import loads


@dataclass(frozen=True)
class LookupSpec:
    """An approved program and its read-only process declaration."""

    program: Path
    sha256: str
    secrets: tuple[str, ...] = ()
    timeout: int = 10


def _declaration(path: Path) -> Mapping[str, object]:
    with suppress(FileNotFoundError):
        return cast(Mapping[str, object], loads(path.read_text(encoding="utf-8")))
    return {}


def _spec(program: Path, folder: Path, sha: str) -> LookupSpec | None:
    sidecar = program.with_suffix(".toml")
    if not all(path.resolve().is_relative_to(folder) for path in (program, sidecar)):
        return None
    if source_spec.spec_sha256(program) != sha:
        return None
    raw = _declaration(sidecar)
    if raw.keys() - {"access", "secrets", "timeout"} or raw.get("access", "read") != "read":
        return None
    timeout, secrets = raw.get("timeout", 10), raw.get("secrets", [])
    if type(timeout) is not int or timeout <= 0:
        return None
    if not isinstance(secrets, list) or not all(
        isinstance(name, str) and re.fullmatch(r"[a-zA-Z_][a-zA-Z_0-9]*", name) for name in secrets
    ):
        return None
    return LookupSpec(program, sha, tuple(cast(list[str], secrets)), timeout)


def load_lookups(home: Path, bus_dir: Path) -> dict[str, LookupSpec]:
    """Load only approved, valid declarations under the manager's lookup folder."""
    folder = home / "signals" / "lookups"
    specs: dict[str, LookupSpec] = {}
    with suppress(OSError, RuntimeError, ValueError):
        approved = source_spec.load_approved(bus_dir)
        if not folder.resolve().is_relative_to(home.resolve()):
            return specs
        for program in sorted(folder.glob("*.py")):
            sha = approved.get(program.relative_to(home).as_posix())
            if sha and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]*", program.stem):
                with suppress(OSError, RuntimeError, ValueError):
                    if spec := _spec(program, folder.resolve(), sha):
                        specs[program.stem] = spec
    return specs


class Lookups:
    """Share lookup results, including failures, across nodes of the current event."""

    def __init__(
        self,
        specs: Mapping[str, LookupSpec],
        *,
        env: Mapping[str, str],
        cwd: Path,
        run_proc: proc.ProcRunner = proc.run,
    ) -> None:
        self._specs, self._env, self._cwd, self._run = specs, env, cwd, run_proc
        self._event: str | None = None
        self._answers: dict[str, str | None] = {}

    def ask(self, name: str, event_id: str, facts: Mapping[str, FactValue]) -> str | None:
        """Return a program's answer, or None when it could not be obtained."""
        if event_id != self._event:
            self._answers.clear()
            self._event = event_id
        if name not in self._answers:
            self._answers[name] = self._ask(name, facts)
        return self._answers[name]

    def _ask(self, name: str, facts: Mapping[str, FactValue]) -> str | None:
        if (spec := self._specs.get(name)) is None:
            return None
        with suppress(OSError, RuntimeError, ValueError):
            if source_spec.spec_sha256(spec.program) != spec.sha256:
                return None
            result = self._run(
                (sys.executable, str(spec.program)),
                {"facts": dict(facts)},
                env=proc.build_env(self._env, spec.secrets),
                timeout=spec.timeout,
                cwd=self._cwd,
            )
            if not result.timed_out and result.returncode == 0:
                reply: object = json.loads(result.stdout)
                if isinstance(reply, dict) and isinstance(answer := reply.get("answer"), str) and answer.strip():
                    return answer
        return None
