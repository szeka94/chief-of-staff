"""Schedule Doctor's private feedback jobs from a running portfolio MCP hub."""

from __future__ import annotations

import fcntl
import json
import logging
import threading
from collections.abc import Callable, Mapping
from functools import partial
from pathlib import Path

import doctor_pace
import feedback
import feedback_evidence
import paths
from hub import MANAGER
from specialists import background, job, registry, store

from .base import HubBase
from .feedback_tools import history

POLL = 5
RETRY = 60
MAX_ATTEMPTS = feedback.MAX_ATTEMPTS
_OWNER = store.HomeRef.owner()


def _job_name(row: feedback.Record) -> str:
    return f"{row['created'][:10]}-feedback-{row['id']}"


def _prepare(home: Path, worker: background.Worker, row: feedback.Record, user_home: Path) -> job.Job:
    name = _job_name(row)
    cls = worker.specialist
    prepared = job.locate(home, _OWNER, cls.name, name)
    if not prepared.record.exists():
        prepared.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        packet = feedback_evidence.packet(row, user_home)
        packet["references"] = row.get("references", [])
        prepared.brief.write_text(
            "Investigate the attached evidence packet and return Doctor's report.\n", encoding="utf-8"
        )
        inputs = prepared.folder / "inputs.toml"
        inputs.write_text('[inputs]\nevidence = "evidence.json"\n', encoding="utf-8")
        evidence = prepared.folder / "evidence.json"
        evidence.write_text(json.dumps(packet, ensure_ascii=False), encoding="utf-8")
        return job.load(home, _OWNER, cls, name)
    return prepared


class Doctor:
    """One installation's background queue and retry schedule."""

    def __init__(self, store_history: feedback.History, home: Path, runtime: background.Runtime) -> None:
        self.history = store_history
        self.home = home
        self.runtime = runtime
        self.caps = doctor_pace.caps(home)

    def _run(self, command: str) -> None:
        for _, name in registry.enabled_instances(self.home, _OWNER):
            if self.runtime.stop.is_set():
                return
            jobs = store.jobs_dir(self.home, _OWNER, name)
            direct = sorted(jobs.glob("*/queued"))
            pending = self.history.pending() if name == "doctor" else []
            if not direct and not pending:
                continue
            worker = background.configured(self.home, name, command)
            if worker is not None:
                self._dispatch(worker, direct, pending)

    def _dispatch(self, worker: background.Worker, direct: list[Path], pending: list[feedback.Record]) -> None:
        for marker in direct:
            key = f"{worker.specialist.name}/{marker.parent.name}"
            if self.runtime.stop.is_set() or not self._attempt(key, partial(self._direct, worker, marker)):
                return
        for row in pending:
            prepared = job.locate(self.home, _OWNER, worker.specialist.name, _job_name(row))
            run = partial(self._feedback, worker, row)
            if self.runtime.stop.is_set() or not self._attempt(row["id"], run, saved=prepared.record.is_file()):
                return

    def _attempt(self, key: str, run: Callable[[], None], *, saved: bool = False) -> bool:
        """Run one job if its retries and the subscription's pace allow; False holds the rest of the queue.

        A saved result is only published again, so it spends nothing and is not paced.
        """
        attempted = self.history.attempts(key)
        now = self.history.now()
        if not saved and (attempted.get("count", 0) >= MAX_ATTEMPTS or now < attempted.get("retry_at", 0)):
            return True
        if not saved:
            if now < doctor_pace.next_start(doctor_pace.read(self.history.folder), self.caps, now):
                return False
            doctor_pace.started(self.history.folder, now)
        try:
            run()
        except background.UsageLimitError as exc:
            until = doctor_pace.limited(self.history.folder, self.history.now(), exc.resets_at)
            logging.getLogger(__name__).debug("Doctor holds its queue for a usage limit until %s", until)
            return False
        except (OSError, ValueError, TypeError, KeyError) as exc:
            if not self.runtime.stop.is_set():
                self.history.record_failure(key, delay=RETRY)
            logging.getLogger(__name__).debug("Doctor job still pending (%s): %s", key, exc)
            return True
        if not saved:
            doctor_pace.finished(self.history.folder)
        return True

    def _direct(self, worker: background.Worker, marker: Path) -> None:
        prepared = job.load(self.home, _OWNER, worker.specialist, marker.parent.name)
        report = background.run(worker, prepared, at=self.history.timestamp(), runtime=self.runtime)
        self.history.direct_ready(prepared.record, report)
        marker.unlink(missing_ok=True)

    def _feedback(self, worker: background.Worker, row: feedback.Record) -> None:
        prepared = _prepare(self.home, worker, row, paths.user_home(self.runtime.env))
        report = background.run(worker, prepared, at=self.history.timestamp(), runtime=self.runtime)
        self.history.complete(row["id"], report, prepared.record)

    def pass_once(self) -> None:
        """Run pending jobs with one exclusive worker per installation."""
        command = background.executable(self.home)
        if not command:
            return
        self.caps = doctor_pace.caps(self.home)  # read each pass: a change in manager.toml needs no restart
        self.history.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        with (self.history.folder / "doctor.lock").open("ab") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return
            self._run(command)


def watch(session: HubBase, stop: threading.Event, env: Mapping[str, str]) -> None:
    """Consume feedback and direct Doctor jobs without blocking tools or Herdr delivery."""
    if session.role != MANAGER or session.manager_home is None:
        return
    doctor = Doctor(history(session), session.manager_home, background.Runtime(session.clock, env, stop))
    while not stop.wait(POLL):
        _tick(doctor)


def _tick(doctor: Doctor) -> None:
    try:
        doctor.pass_once()
    except (OSError, ValueError) as exc:
        logging.getLogger(__name__).debug("Doctor queue still pending: %s", exc)
