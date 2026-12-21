"""Feedback waits and Doctor is silent: `cos status` says so, and `cos hub-check` raises one Attention
item that closes once Doctor runs again (core/lib/doctor_silence.py)."""

from __future__ import annotations

import datetime
import io
import json
from argparse import Namespace
from importlib import import_module
from pathlib import Path
from unittest import mock

from test_cos_mcp import ROOT

assert (ROOT / "core").is_dir()  # importing it puts core/lib on the path

attention = import_module("attention")
doctor_pace = import_module("doctor_pace")
doctor_silence = import_module("doctor_silence")
feedback = import_module("feedback")
hub_check = import_module("commands.hub_check")
registry = import_module("specialists.registry")

START = datetime.datetime(2030, 3, 12, 9, 0, tzinfo=datetime.timezone.utc).timestamp()
HOUR = 3600.0
READY = registry.Availability(True, "", "", "")
NOT_READY = registry.Availability(False, "pending class approval", "", "")


def _home(tmp_path: Path, *, runner: bool = True) -> Path:
    (tmp_path / "manager.toml").write_text(
        '[instance]\nkind = "manager"\n' + ('[specialists]\nbackground_claude = "claude"\n' if runner else "")
    )
    return tmp_path


def _report(home: Path, at: float) -> str:
    history = feedback.History(home, lambda: at)
    return history.capture({"id": "w1"}, "The review tab was idle.", related=[], references=[])["id"]


def _investigate(home: Path, report_id: str, at: float) -> None:
    feedback.History(home, lambda: at).complete(report_id, {"summary": "x"}, home / "job.json")


def _find(home: Path, now: float, ready=READY):
    with mock.patch.object(doctor_silence.registry, "availability", return_value=ready):
        return doctor_silence.find(home, now)


def test_nothing_waiting_is_never_silent(tmp_path):
    assert _find(_home(tmp_path, runner=False), START, NOT_READY) is None


def test_no_runner_configured_is_silent_at_once(tmp_path):
    home = _home(tmp_path, runner=False)
    _report(home, START)
    silence = _find(home, START + 60)
    assert silence is not None and silence.waiting == 1
    assert "background_claude" in silence.why


def test_no_ready_doctor_is_silent_at_once(tmp_path):
    home = _home(tmp_path)
    _report(home, START)
    silence = _find(home, START + 60, NOT_READY)
    assert silence is not None
    assert "pending class approval" in silence.why
    assert "specialist.py check doctor owner" in silence.fix


def test_a_ready_doctor_is_silent_only_after_the_hours_pass(tmp_path):
    home = _home(tmp_path)
    first = _report(home, START)
    _report(home, START + HOUR)
    _investigate(home, first, START + 2 * HOUR)
    assert _find(home, START + (2 + doctor_silence.SILENT_HOURS) * HOUR - 60) is None
    silence = _find(home, START + (2 + doctor_silence.SILENT_HOURS) * HOUR)
    assert silence is not None and silence.waiting == 1
    assert f"in {doctor_silence.SILENT_HOURS} hours" in silence.why


def test_a_new_report_after_a_long_quiet_waits_its_own_hours(tmp_path):
    home = _home(tmp_path)
    _investigate(home, _report(home, START), START)
    later = START + 3 * 24 * HOUR
    _report(home, later)
    assert _find(home, later + HOUR) is None


def test_the_days_cap_is_pacing_not_silence(tmp_path):
    home = _home(tmp_path)
    first = _report(home, START)
    _report(home, START)
    _investigate(home, first, START + HOUR)
    now = START + (1 + doctor_silence.SILENT_HOURS) * HOUR
    folder = feedback.History(home, lambda: now).folder
    for i in range(doctor_pace.PER_DAY):
        doctor_pace.started(folder, START + i * 60)
    assert _find(home, now) is None


def test_the_line_says_a_usage_limit_and_reports_stopped_after_their_attempts(tmp_path):
    home = _home(tmp_path)
    waiting = _report(home, START)
    now = START + (doctor_silence.SILENT_HOURS + 1) * HOUR
    history = feedback.History(home, lambda: now)
    for _ in range(feedback.MAX_ATTEMPTS):
        history.record_failure(waiting, delay=60)
    doctor_pace.limited(history.folder, now, now + HOUR)
    silence = _find(home, now)
    assert silence is not None
    assert "usage limit" in silence.why
    assert f"1 stopped after {feedback.MAX_ATTEMPTS} failed attempts" in silence.why
    assert silence.line().startswith("doctor: 1 feedback report(s) wait and Doctor is silent: ")


def _hub_check(home: Path, now: float, ready=READY, dry_run: bool = False):
    out, err = io.StringIO(), io.StringIO()
    herdr = mock.Mock()
    herdr.available.return_value = False
    with (
        mock.patch.object(doctor_silence.registry, "availability", return_value=ready),
        mock.patch.object(hub_check.clock, "now", return_value=now),
        mock.patch.object(hub_check, "Herdr", return_value=herdr),
    ):
        code = hub_check.run(Namespace(dry_run=dry_run, json=True), home, home, out, err=err)
    return code, json.loads(out.getvalue())


def test_hub_check_raises_one_item_and_closes_it_once_doctor_runs(tmp_path):
    home = _home(tmp_path)
    waiting = _report(home, START)
    queue = attention.queue_dir(home)

    code, record = _hub_check(home, START + 60, NOT_READY, dry_run=True)
    assert record["doctor"]["waiting"] == 1 and record["raised"] == []
    assert code == 2  # no Herdr: the hubs weren't checked, Doctor was

    _, record = _hub_check(home, START + 60, NOT_READY)
    [ident] = record["raised"]
    item, _ = attention.load(queue, ident)
    assert item["key"] == doctor_silence.KEY and item["kind"] == "error"
    assert "Doctor is silent" in item["title"]

    _, record = _hub_check(home, START + 120, NOT_READY)
    assert record["raised"] == [] and record["closed"] == []  # raised once

    _investigate(home, waiting, START + 180)
    _, record = _hub_check(home, START + 240)
    assert record["doctor"] is None and record["closed"] == [ident]
    assert not attention.path_of(queue, ident).is_file()


def test_hub_check_leaves_an_item_of_someone_else_under_the_key(tmp_path):
    home = _home(tmp_path)
    raiser = {**doctor_silence._raiser(home), "source": "manager"}
    fields = {**doctor_silence._fields(doctor_silence.Silence(1, "why", "fix")), "key": doctor_silence.KEY}
    attention.raise_item(
        attention.queue_dir(home),
        fields,
        raiser,
        datetime.datetime(2030, 3, 12, 9, 0, tzinfo=datetime.timezone.utc).replace(tzinfo=None),
    )
    _, record = _hub_check(home, START)
    assert record["closed"] == []
