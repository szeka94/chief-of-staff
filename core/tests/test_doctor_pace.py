"""Doctor runs on the owner's Claude subscription, never an API key, and paces itself: one run at a time,
spread over the hour, capped per day, and held without using up attempts when a usage limit hits
(core/lib/doctor_pace.py, core/lib/specialists/background.py, core/lib/hubtools/feedback_worker.py)."""

from __future__ import annotations

import json
import threading
from importlib import import_module
from unittest import mock

import pytest

from test_cos_mcp import ROOT

background = import_module("specialists.background")
manifest = import_module("specialists.manifest")
doctor_pace = import_module("doctor_pace")
feedback = import_module("feedback")
feedback_worker = import_module("hubtools.feedback_worker")

CAPS = doctor_pace.Caps(4, 24)


def test_the_run_gets_the_owners_login_and_never_an_api_key():
    env = background.environment(
        {
            "PATH": "/bin",
            "HOME": "/home/ann",
            "CLAUDE_CONFIG_DIR": "/home/ann/.claude",
            "ANTHROPIC_API_KEY": "not-a-key",
            "ANTHROPIC_BASE_URL": "https://proxy.example",
            "ANTHROPIC_AUTH_TOKEN": "not-a-token",
            "MANAGER_HOME": "/home/ann/manager",
        }
    )
    assert not [key for key in env if key.startswith("ANTHROPIC_")]
    assert env["HOME"] == "/home/ann" and env["CLAUDE_CONFIG_DIR"] == "/home/ann/.claude"
    assert "MANAGER_HOME" not in env
    assert env["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] == "1"


def test_the_run_keeps_the_login_in_safe_mode_not_bare():
    folder = ROOT / "core/examples/specialists/doctor"
    cls = manifest.load(folder).specialist
    argv = background._argv(background.Worker(folder, cls, "claude"), {"type": "object"})
    assert "--safe-mode" in argv and "--bare" not in argv  # --bare reads only an API key
    assert argv[argv.index("--tools") + 1] == ""
    assert argv[argv.index("--setting-sources") + 1] == ""
    assert "--no-session-persistence" in argv and "--strict-mcp-config" in argv


def test_a_report_is_read_from_the_result():
    out = background._outcome(0, json.dumps({"is_error": False, "structured_output": {"summary": "x"}}))
    assert out["structured_output"] == {"summary": "x"}


@pytest.mark.parametrize(
    ("result", "status", "resets"),
    [
        ("Claude AI usage limit reached|1767225600", None, 1767225600.0),
        ("You've hit your limit · resets 5pm", None, None),
        ("API Error", 429, None),
    ],
)
def test_a_usage_limit_is_told_apart_from_a_failure(result, status, resets):
    response = {"is_error": True, "result": result, "api_error_status": status}
    with pytest.raises(background.UsageLimitError) as raised:
        background._outcome(1, json.dumps(response))
    assert raised.value.resets_at == resets


@pytest.mark.parametrize("stdout", ["", "not json", json.dumps({"is_error": True, "result": "Invalid API key"})])
def test_any_other_failure_is_a_plain_failure(stdout):
    with pytest.raises(ValueError) as raised:
        background._outcome(1, stdout)
    assert not isinstance(raised.value, background.UsageLimitError)


def test_runs_are_spread_over_the_hour():
    state = doctor_pace.State(starts=(1000.0,))
    assert doctor_pace.next_start(doctor_pace.State(), CAPS, 1000.0) <= 1000.0
    assert doctor_pace.next_start(state, CAPS, 1001.0) == 1000.0 + 900


def test_the_days_cap_holds_until_the_oldest_run_is_a_day_old():
    starts = tuple(10_000.0 + i * 900 for i in range(24))
    now = starts[-1] + 900
    assert doctor_pace.next_start(doctor_pace.State(starts=starts), CAPS, now) == starts[0] + doctor_pace.DAY
    assert doctor_pace.today(doctor_pace.State(starts=starts), now) == 24


def test_a_usage_limit_backs_off_doubling_and_resets_after_a_run(tmp_path):
    first = doctor_pace.limited(tmp_path, 0.0, None)
    second = doctor_pace.limited(tmp_path, 0.0, None)
    assert (first, second) == (doctor_pace.LIMIT_PAUSE, 2 * doctor_pace.LIMIT_PAUSE)
    for _ in range(10):
        last = doctor_pace.limited(tmp_path, 0.0, None)
    assert last == doctor_pace.MAX_PAUSE
    assert doctor_pace.limited(tmp_path, 0.0, 7200.0) == 7200.0  # Claude Code said when it resets
    doctor_pace.finished(tmp_path)
    assert doctor_pace.read(tmp_path).limits == 0
    assert doctor_pace.limited(tmp_path, 0.0, None) == doctor_pace.LIMIT_PAUSE


def test_caps_come_from_manager_toml_or_the_defaults(tmp_path):
    assert doctor_pace.caps(tmp_path) == doctor_pace.Caps(doctor_pace.PER_HOUR, doctor_pace.PER_DAY)
    (tmp_path / "manager.toml").write_text("[specialists]\nbackground_per_hour = 2\nbackground_per_day = 0\n")
    assert doctor_pace.caps(tmp_path) == doctor_pace.Caps(2, doctor_pace.PER_DAY)


def _doctor(tmp_path, now):
    history = feedback.History(tmp_path, lambda: now[0])
    return feedback_worker.Doctor(history, tmp_path, background.Runtime(lambda: now[0], {}, threading.Event()))


def test_a_usage_limit_holds_the_queue_and_uses_up_no_attempt(tmp_path):
    now = [1000.0]
    doctor = _doctor(tmp_path, now)
    run = mock.Mock(side_effect=background.UsageLimitError(None))
    assert doctor._attempt("job", run) is False
    assert doctor.history.attempts("job") == {}
    held = doctor_pace.read(doctor.history.folder).held_until
    assert held == 1000.0 + doctor_pace.LIMIT_PAUSE
    assert doctor._attempt("job", run) is False
    assert run.call_count == 1  # held: not even tried
    now[0] = held
    run.side_effect = None
    assert doctor._attempt("job", run) is True
    assert run.call_count == 2


def test_one_pass_starts_one_run_and_leaves_the_backlog_for_later(tmp_path):
    now = [1000.0]
    doctor = _doctor(tmp_path, now)
    run = mock.Mock()
    assert doctor._attempt("first", run) is True
    assert doctor._attempt("second", run) is False
    assert run.call_count == 1
    now[0] += 3600 / doctor_pace.PER_HOUR
    assert doctor._attempt("second", run) is True
    assert run.call_count == 2
