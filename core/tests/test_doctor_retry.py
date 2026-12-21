"""Doctor may retry an unavailable model, but repeated failure must stop billing attempts."""

from __future__ import annotations

import shutil
import threading
from importlib import import_module
from types import SimpleNamespace
from unittest import mock

from test_cos_mcp import ROOT

assert (ROOT / "core").is_dir()

background = import_module("specialists.background")
feedback = import_module("feedback")
feedback_worker = import_module("hubtools.feedback_worker")


def test_failed_job_has_a_durable_attempt_limit(tmp_path):
    now = [1000.0]
    history = feedback.History(tmp_path, lambda: now[0])
    runtime = background.Runtime(lambda: now[0], {}, threading.Event())
    run = mock.Mock(side_effect=OSError("model unavailable"))
    for _ in range(5):
        worker = feedback_worker.Doctor(history, tmp_path, runtime)
        worker._attempt("test-job", run)
        now[0] += 3600  # past the retry delay and the subscription's pacing
    assert run.call_count == feedback_worker.MAX_ATTEMPTS
    assert history.attempts("test-job")["count"] == feedback_worker.MAX_ATTEMPTS


def test_background_pin_rejects_a_changed_manifest(tmp_path):
    approved = SimpleNamespace(output_schema="schema.json", harness="claude", lifetime="on-demand", class_sha="one")
    changed = SimpleNamespace(output_schema="schema.json", harness="claude", lifetime="on-demand", class_sha="two")
    with (
        mock.patch.object(background.registry, "availability", return_value=SimpleNamespace(ok=True)),
        mock.patch.object(
            background.manifest,
            "load",
            side_effect=[SimpleNamespace(specialist=approved), SimpleNamespace(specialist=changed)],
        ),
    ):
        assert background.configured(tmp_path, "doctor", "claude") is None


def test_bundled_doctor_onboarding_dry_run(tmp_path):
    classes = import_module("specialists.store")
    load = import_module("specialists.manifest")
    checker = import_module("specialists.interface")
    folder = classes.class_dir(tmp_path, "doctor")
    shutil.copytree(ROOT / "core/examples/specialists/doctor", folder)
    cls = load.load(folder).specialist
    assert cls
    sample = checker.sample(tmp_path, cls)
    result = checker.check(folder, cls, sample, classes.HomeRef.owner(), runner=checker.run_process)
    assert result.ok, result.output
