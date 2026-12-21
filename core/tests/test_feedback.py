"""Feedback, Doctor's two entry points, scoped evidence, and manager delivery."""

from __future__ import annotations

import io
import json
import os
import re
import shutil
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from importlib import import_module
from pathlib import Path
from unittest import mock
from uuid import UUID

from test_cos_mcp import ROOT, Base, cos_mcp, hub

shell = import_module("hubtools.shell")

feedback = import_module("feedback")
feedback_evidence = import_module("feedback_evidence")
feedback_tools = import_module("hubtools.feedback_tools")
feedback_worker = import_module("hubtools.feedback_worker")
background = import_module("specialists.background")
interface = import_module("specialists.interface")
manifest = import_module("specialists.manifest")
store = import_module("specialists.store")

SESSION = "b0000000-0000-4000-8000-000000000001"
OBSERVATION = "  The worker had completed a turn.\n\nThe review stayed queued.\n"
DIRECT = "2030-03-12-review"


class FeedbackBase(Base):
    def rpc(self, server, method, **params):
        reply = server.handle({"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
        self.assertNotIn("error", reply)
        return reply["result"]

    def invoke(self, server, name, **args):
        reply = self.rpc(server, "tools/call", name=name, arguments=args)
        self.assertFalse(reply["isError"], reply)
        return reply["content"][0]["text"]

    def worker(self, *, pi=False):
        self.herdr.spaces[1]["tabs"][1]["argv"] = ["pi" if pi else "claude"]
        self.herdr.cwd["t3"] = str(self.folder)
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": SESSION}):
            if pi:
                del os.environ["CLAUDE_CODE_SESSION_ID"]
                os.environ["COS_HARNESS"] = "pi"
            worker = self.hub(self.shop, "t3", agent=True, opened_by="t2")
        if pi:
            hub.save_session(self.spool.root, "t3", SESSION, hub.PI_SESSIONS)
            snapshot = self.herdr.snapshot

            def pi_snapshot():
                live = snapshot()
                live.live["t3"]["agent"] = "pi"
                return live

            patch = mock.patch.object(self.herdr, "snapshot", side_effect=pi_snapshot)
            patch.start()
            self.addCleanup(patch.stop)
        worker.register()
        return worker

    def codex_worker(self):
        self.term("shop", "review", app="codex")
        self.herdr.cwd["t3"] = str(self.folder)
        snapshot = self.herdr.snapshot

        def codex_snapshot():
            state = snapshot()
            state.live["t3"]["agent"] = "codex"
            return state

        patch = mock.patch.object(self.herdr, "snapshot", side_effect=codex_snapshot)
        patch.start()
        self.addCleanup(patch.stop)
        with mock.patch.dict(os.environ):
            os.environ.pop("CLAUDE_CODE_SESSION_ID", None)
            os.environ.pop("COS_HARNESS", None)
            worker = self.hub(self.shop, "t3", agent=True, channel=False)
        worker.register()
        return worker


class Feedback(FeedbackBase):
    def test_wire_discovery_and_verbatim_submission(self):
        for name, connect in (
            ("discovered ticket worker", lambda: self.shell("t3")),
            ("portfolio manager", lambda: self.hub(self.home, "t1")),
            ("Codex manager without channel or hooks", lambda: self.hub(self.home, "t1", channel=False)),
            ("initiative manager", lambda: self.hub(self.shop, "t2")),
            ("ad hoc worker", lambda: self.hub(self.home, "t6", agent=True)),
            ("claude worker", self.worker),
            ("Pi worker", lambda: self.worker(pi=True)),
        ):
            with self.subTest(name=name):
                peer = connect()
                server = cos_mcp.Server(peer, out=io.StringIO())
                self.assertIn(feedback.STARTUP, self.rpc(server, "initialize")["instructions"])
                tools = {t["name"] for t in self.rpc(server, "tools/list")["tools"]}
                self.assertTrue({"feedback", "feedback_guide"} <= tools)
                self.assertEqual("feedback_history" in tools, peer.role == hub.MANAGER)
                self.assertEqual("feedback_triage" in tools, peer.role == hub.MANAGER)
                self.assertIn("real observation", self.invoke(server, "feedback_guide"))
                key = self.invoke(server, "feedback", text=OBSERVATION).split()[0]
                row = feedback_tools.history(peer).report(key)
                self.assertEqual(row["reporter"]["role"], peer.role or hub.TICKET_AGENT)
                self.assertEqual(row["text"], OBSERVATION)
                if name in ("claude worker", "Pi worker"):
                    self.assertEqual(row["reporter"]["session"], SESSION)
                    self.assertTrue(row["reporter"]["verified"])

    def test_supplied_session_cannot_override_trusted_provenance(self):
        server = cos_mcp.Server(self.worker(), out=io.StringIO())
        reply = self.rpc(server, "tools/call", name="feedback", arguments={"text": OBSERVATION, "session": "other"})
        self.assertTrue(reply["isError"])
        self.assertIn("does not match", str(reply))

    def test_stale_pid_captures_account_without_evidence_lookup(self):
        worker = self.worker()
        self.herdr.label("t3", {"cos.pid": str(worker.pid + 1)})
        server = cos_mcp.Server(worker, out=io.StringIO())
        key = self.invoke(server, "feedback", text=OBSERVATION, session=SESSION, harness="claude-code").split()[0]
        row = feedback_tools.history(worker).report(key)
        self.assertFalse(row["reporter"]["verified"])
        self.assertEqual(row["reporter"]["cwd"], "")
        with (
            mock.patch.object(feedback_evidence, "_transcript") as transcript,
            mock.patch.object(feedback_evidence, "_traces") as traces,
        ):
            packet = feedback_evidence.packet(row, self.folder)
        transcript.assert_not_called()
        traces.assert_not_called()
        self.assertEqual(packet["original_account"], OBSERVATION)

    def test_registration_left_on_shell_does_not_verify_conversation(self):
        worker = self.worker()
        self.herdr.shell.add(self.tab_id("review"))
        server = cos_mcp.Server(worker, out=io.StringIO())
        key = self.invoke(server, "feedback", text=OBSERVATION).split()[0]
        row = feedback_tools.history(worker).report(key)
        self.assertFalse(row["reporter"]["verified"])
        self.assertEqual(row["reporter"]["session"], "")
        self.assertEqual(row["text"], OBSERVATION)

    def test_fresh_claude_binding_takes_precedence_over_registration(self):
        worker = self.worker()
        current = "b0000000-0000-4000-8000-000000000002"
        hub.save_session(self.spool.root, "t3", current, hub.CLAUDE_SESSIONS)
        server = cos_mcp.Server(worker, out=io.StringIO())
        key = self.invoke(server, "feedback", text=OBSERVATION, session=current).split()[0]
        reporter = feedback_tools.history(worker).report(key)["reporter"]
        self.assertTrue(reporter["verified"])
        self.assertEqual(reporter["session"], current)

    def test_codex_feedback_waits_for_pi_label_and_cache_to_agree(self):
        worker = self.codex_worker()
        hub.save_session(self.spool.root, "t3", SESSION, hub.PI_SESSIONS)
        server = cos_mcp.Server(worker, out=io.StringIO())
        history = feedback_tools.history(worker)
        label = self.herdr.label
        label_written, finish_refresh, submission_waiting = (threading.Event() for _ in range(3))
        lock = worker.session_lock

        def pause_refresh(address, labels):
            label(address, labels)
            label_written.set()
            self.assertTrue(finish_refresh.wait(5))

        def observe_lock():
            if label_written.is_set():
                submission_waiting.set()
            lock.acquire()

        def submit():
            try:
                return self.invoke(server, "feedback", text=OBSERVATION).split()[0]
            finally:
                submission_waiting.set()  # Without the lock, the submission finishes during refresh.

        observed_lock = mock.MagicMock()
        observed_lock.__enter__.side_effect = observe_lock
        observed_lock.__exit__.side_effect = lock.__exit__
        with (
            mock.patch.object(worker, "session_lock", observed_lock),
            mock.patch.object(self.herdr, "label", side_effect=pause_refresh),
            ThreadPoolExecutor(max_workers=2) as pool,
        ):
            refresh = pool.submit(worker.refresh_session)
            try:
                self.assertTrue(label_written.wait(5))
                submission = pool.submit(submit)
                self.assertTrue(submission_waiting.wait(5))
            finally:
                finish_refresh.set()
            refresh.result(timeout=5)
            reporter = history.report(submission.result(timeout=5))["reporter"]
        self.assertFalse(reporter["verified"])
        self.assertEqual(reporter["session"], "")

    def test_codex_feedback_verifies_native_binding(self):
        worker = self.codex_worker()
        server = cos_mcp.Server(worker, out=io.StringIO())
        self.herdr.label("t3", {"cos.session": SESSION})
        key = self.invoke(server, "feedback", text=OBSERVATION, session=SESSION).split()[0]
        reporter = feedback_tools.history(worker).report(key)["reporter"]
        self.assertTrue(reporter["verified"])
        self.assertEqual(reporter["harness"], "codex")
        self.assertEqual(reporter["session"], SESSION)

    def test_malformed_notification_keeps_shared_delivery_running(self):
        self.herdr.spaces[0]["tabs"][0]["argv"] = ["claude"]
        holder = self.hub(self.home, "t1", channel=False)
        holder.register()
        manager = cos_mcp.Server(holder, out=io.StringIO())
        self.rpc(manager, "tools/list")
        self.invoke(manager, "feedback_guide")
        notice = feedback_tools.history(holder).folder / "direct" / "job-doctor-test.json"
        notice.parent.mkdir(parents=True)
        for row in ({}, {"id": "job-doctor-test", "created": "2030-03-12", "job": "/example/job", "report": []}):
            with self.subTest(row=row), mock.patch.object(manager, "_dispatch_messages") as dispatch:
                notice.write_text(json.dumps(row))
                manager.watch(mock.Mock(**{"wait.side_effect": [False, True]}))
                dispatch.assert_called_once_with()
        self.assertFalse(self.herdr.sent)

    def test_delivery_waits_for_manager_and_retries_after_restart(self):
        worker = cos_mcp.Server(self.worker(), out=io.StringIO())
        key = self.invoke(worker, "feedback", text=OBSERVATION).split()[0]
        self.assertFalse(self.herdr.sent)
        history = feedback_tools.history(worker.hub)
        self.herdr.spaces[0]["tabs"][0]["argv"] = ["claude"]
        holder = self.hub(self.home, "t1", channel=False)
        holder.register()
        manager = cos_mcp.Server(holder, out=io.StringIO())
        self.rpc(manager, "tools/list")
        self.invoke(manager, "feedback_guide")
        manager.watch(mock.Mock(**{"wait.side_effect": [False, True]}))
        self.assertFalse(self.herdr.sent)  # Only completed investigations wake the manager.
        history.complete(key, {"classification": "both", "proposed_fix": "Retry while idle"}, self.folder / "job.json")
        self.herdr.blocked.add("t1")
        self.herdr.statuses["t1"] = "working"
        with mock.patch.object(self.herdr, "send", wraps=self.herdr.send) as send:
            manager.watch(mock.Mock(**{"wait.side_effect": [False, True]}))
            send.assert_not_called()
        self.herdr.statuses["t1"] = "idle"
        manager.watch(mock.Mock(**{"wait.side_effect": [False, True]}))
        self.assertFalse(self.herdr.sent)
        self.herdr.blocked.clear()

        restarted = self.hub(self.home, "t1", channel=False)
        restarted.register()
        fresh = cos_mcp.Server(restarted, out=io.StringIO())
        self.rpc(fresh, "tools/list")
        self.invoke(fresh, "feedback_guide")
        fresh.watch(mock.Mock(**{"wait.side_effect": [False, False, True]}))
        [(to, notice)] = self.herdr.sent
        self.assertEqual(to, "t1")
        self.assertIn(key, notice)
        self.assertIn(str(history.investigation_path(key)), notice)

    def test_retains_observations_and_links_real_task_and_outcome(self):
        worker = cos_mcp.Server(self.worker(), out=io.StringIO())
        first = self.invoke(worker, "feedback", text=OBSERVATION).split()[0]
        follow = self.invoke(worker, "feedback", text=OBSERVATION, related=[first]).split()[0]
        manager = cos_mcp.Server(self.hub(self.home, "t1"), out=io.StringIO())
        listing = json.loads(self.invoke(manager, "feedback_history", query="queued WORKER", limit=1))
        more = json.loads(
            self.invoke(manager, "feedback_history", query="queued WORKER", before=listing["next_before"])
        )
        self.assertEqual({listing["reports"][0]["id"], more["reports"][0]["id"]}, {first, follow})
        self.assertFalse(list((self.shop / "inbox").glob("*.md")))
        self.invoke(
            manager,
            "send",
            to="shop",
            kind="task",
            title="Fix delayed review",
            body=f"Sources: {first}, {follow}\nImpact: review delay. Fix: retry when idle. Verify: send while busy.",
        )
        (task,) = (self.shop / "inbox").glob("*.md")
        self.assertIn(first, task.read_text())
        self.invoke(
            manager,
            "feedback_triage",
            sources=[first, follow],
            action="task",
            summary="Fix delayed review",
            reference=str(task),
        )
        self.invoke(
            manager,
            "feedback_triage",
            sources=[first, follow],
            action="outcome",
            summary="Verified with idle retry",
            reference="example PR #1",
        )
        result = json.loads(self.invoke(manager, "feedback_history", id=first))
        self.assertEqual(result["report"]["text"], OBSERVATION)
        self.assertEqual(result["follow_ups"], [follow])
        self.assertEqual({row["action"] for row in result["triage"]}, {"task", "outcome"})
        self.assertEqual(len(list((self.home / ".signals/feedback/reports").glob("*.json"))), 2)


class HubGone(FeedbackBase):
    """Feedback from a shell when a session's hub is gone, and filed by a manager for an agent."""

    def gone_worker(self):
        """t3 ran with the hub, which then ended; its SessionStart hook's record stays."""
        self.worker().unregister()
        hub.save_session(self.spool.root, "t3", SESSION, hub.CLAUDE_SESSIONS)

    def from_shell(self, me, *args, session=SESSION):
        env = {"HC_TERMINAL_ID": me, **({"CLAUDE_CODE_SESSION_ID": session} if session else {})}
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, env), mock.patch("sys.stdout", out), mock.patch("sys.stderr", err):
            code = shell.cli(
                ["feedback", *args], str(self.home / "core" / "bin" / "cos-mcp.py"), lambda home, me: self.shell(me)
            )
        return code, out.getvalue() + err.getvalue()

    def row(self, said):
        return feedback.History(self.home, lambda: self.t[0]).report(re.search(r"fb-[0-9a-f]{32}", said).group())

    def relay(self, peer, **args):
        server = cos_mcp.Server(peer, out=io.StringIO())
        return self.rpc(server, "tools/call", name="feedback", arguments={"text": OBSERVATION, **args})

    def test_shell_files_with_the_same_record_and_checks_when_the_hub_is_gone(self):
        self.gone_worker()
        code, said = self.from_shell("t3", "The hub died.", "--initiative", "shop")
        self.assertEqual(code, 0, said)
        row = self.row(said)
        self.assertEqual(row["text"], "The hub died.")
        self.assertNotIn("relayed_by", row)
        reporter = row["reporter"]
        self.assertEqual((reporter["role"], reporter["initiative"]), ("ticket-agent", "shop"))
        self.assertEqual(reporter["terminal"], "t3")
        self.assertEqual((reporter["harness"], reporter["session"]), ("claude-code", SESSION))
        self.assertTrue(reporter["verified"])
        self.assertEqual(feedback_tools.history(self.shell("t3")).pending()[0]["id"], row["id"])
        code, said = self.from_shell("t3", "Again.", "--initiative", "blog")
        self.assertEqual(code, 1)
        self.assertIn("initiative does not match the submitting session", said)

    def test_shell_session_unlike_the_terminals_record_is_kept_unverified(self):
        self.gone_worker()
        other = "b0000000-0000-4000-8000-000000000009"
        code, said = self.from_shell("t3", "The hub died.", session=other)
        self.assertEqual(code, 0, said)
        reporter = self.row(said)["reporter"]
        self.assertEqual(reporter["session"], other)
        self.assertFalse(reporter["verified"])

    def test_manager_files_for_an_agent_whose_hub_is_gone(self):
        self.gone_worker()
        manager = self.hub(self.home, "t1")
        reply = self.relay(manager, on_behalf_of="t3", session=SESSION, initiative="shop")
        self.assertFalse(reply["isError"], reply)
        row = self.row(reply["content"][0]["text"])
        self.assertIn("relayed by t1", reply["content"][0]["text"])
        reporter = row["reporter"]
        self.assertEqual((reporter["terminal"], reporter["initiative"], reporter["session"]), ("t3", "shop", SESSION))
        self.assertTrue(reporter["verified"])
        self.assertEqual((row["relayed_by"]["terminal"], row["relayed_by"]["role"]), ("t1", hub.MANAGER))
        with (
            mock.patch.object(feedback_evidence, "_transcript", return_value="worker transcript"),
            mock.patch.object(feedback_evidence, "_traces", return_value=[]),
        ):
            packet = feedback_evidence.packet(row, self.folder)
        self.assertEqual(packet["provenance"]["relayed_by"], hub.MANAGER)
        self.assertEqual(packet["transcript"], "worker transcript")
        unlike = self.row(self.relay(manager, on_behalf_of="t3", session="other")["content"][0]["text"])
        self.assertFalse(unlike["reporter"]["verified"])
        code, said = self.from_shell("t1", "From the manager's shell.", "--on-behalf-of", "t3", session="")
        self.assertEqual(code, 0, said)
        row = self.row(said)
        self.assertEqual((row["reporter"]["session"], row["relayed_by"]["role"]), (SESSION, hub.MANAGER))
        self.assertTrue(row["reporter"]["verified"])

    def test_initiative_manager_files_only_for_its_own_agents(self):
        self.gone_worker()
        im = self.hub(self.shop, "t2")
        row = self.row(self.relay(im, on_behalf_of="t3")["content"][0]["text"])
        self.assertEqual((row["reporter"]["initiative"], row["relayed_by"]["initiative"]), ("shop", "shop"))
        ended = self.row(self.relay(im, on_behalf_of="t99")["content"][0]["text"])
        self.assertEqual((ended["reporter"]["initiative"], ended["reporter"]["verified"]), ("shop", False))
        for target, args in (("t5", {}), ("t1", {}), ("t6", {}), ("t99", {"initiative": "blog"})):
            with self.subTest(target=target):
                reply = self.relay(im, on_behalf_of=target, **args)
                self.assertTrue(reply["isError"])
                self.assertIn("its own initiative's agents", str(reply))

    def test_an_agent_cannot_file_as_another(self):
        worker = self.worker()
        for target in ("t5", "t2"):
            reply = self.relay(worker, on_behalf_of=target)
            self.assertTrue(reply["isError"])
            self.assertIn("only the manager", str(reply))
        code, said = self.from_shell("t3", "As the manager.", "--on-behalf-of", "t1")
        self.assertEqual(code, 1)
        self.assertIn("only the manager", said)
        reply = self.relay(self.hub(self.home, "t1"), on_behalf_of="t1")
        self.assertIn("leave on_behalf_of out", str(reply))
        reply = self.relay(self.hub(self.home, "t1"), on_behalf_of="t3", initiative="blog")
        self.assertIn("does not match agent t3", str(reply))


class DoctorTests(FeedbackBase):
    def approve(self):
        owner = store.HomeRef.owner()
        cls_folder = store.class_dir(self.home, "doctor")
        shutil.copytree(ROOT / "core/examples/specialists/doctor", cls_folder)
        cls = manifest.load(cls_folder).specialist
        approval = {"by": "owner", "at": "2030-03-12", "attention": "doctor"}
        record = {"version": 1, "class": "doctor", "state": "onboarded", "approved": approval}
        store.class_onboarding(self.home, "doctor").write_text(json.dumps({**record, "class_sha": cls.class_sha}))
        folder = store.interface_dir(self.home, owner, "doctor")
        folder.mkdir(parents=True)
        checked = interface.load(self.home, owner, cls)
        self.assertFalse(checked.problems, checked.problems)
        store.instance_onboarding(self.home, owner, "doctor").write_text(
            json.dumps(
                {
                    **record,
                    "home": owner.label,
                    "check": {"ok": True, "class_sha": cls.class_sha, "interface_sha": checked.interface_sha},
                }
            )
        )
        runner = self.folder / "doctor-runner"
        runner.write_text(f"#!{sys.executable}\n" + RUNNER)
        runner.chmod(0o700)
        (self.home / "manager.toml").write_text(
            f'[instance]\nkind = "manager"\n[specialists]\nbackground_claude = "{runner}"\n'
        )
        return owner

    def test_async_intake_and_direct_run_use_same_class(self):
        owner = self.approve()
        reporter = self.worker()
        server = cos_mcp.Server(reporter, out=io.StringIO())
        key = self.invoke(server, "feedback", text=OBSERVATION).split()[0]
        history = feedback_tools.history(reporter)
        self.assertIsNone(history.investigation(key))
        manager = cos_mcp.Server(self.hub(self.home, "t1"), out=io.StringIO())
        folder = store.job_dir(self.home, owner, "doctor", DIRECT)
        folder.mkdir(parents=True)
        (folder / "brief.md").write_text("Investigate the checked runtime configuration.")
        (folder / "inputs.toml").write_text('[inputs]\nevidence = "inputs.json"\n')
        (folder / "inputs.json").write_text('{"direct": true, "trace": "owner configuration"}')
        out = self.invoke(manager, "open_agent", specialist="doctor", job=DIRECT)
        self.assertIn("Queued doctor job", out)
        self.assertFalse(self.herdr.calls)
        self.assertFalse((folder / "job.json").exists())
        self.process(history)
        investigation = history.investigation(key)
        self.assertEqual(investigation["report"]["classification"], "both")
        self.assertEqual(investigation["report"]["gaps"], ["trace unavailable"])
        self.assertTrue(Path(investigation["job"]).is_file())
        direct = json.loads((folder / "job.json").read_text())
        self.assertEqual(direct["result"]["classification"], "installation")
        self.assertEqual(direct["state"], "closed")
        self.assertEqual(set(direct["result"]), set(investigation["report"]))
        self.assertEqual(history.report(key)["text"], OBSERVATION)

    def test_restart_recovers_a_completed_job_without_a_second_model_call(self):
        self.approve()
        reporter = self.worker()
        server = cos_mcp.Server(reporter, out=io.StringIO())
        key = self.invoke(server, "feedback", text=OBSERVATION).split()[0]
        history = feedback_tools.history(reporter)
        with mock.patch.object(history, "complete", side_effect=OSError("interrupted publication")):
            self.process(history)
        self.assertIsNone(history.investigation(key))
        with mock.patch.object(background, "_run", side_effect=AssertionError("ran Doctor again")):
            self.process(history)
        self.assertEqual(history.investigation(key)["report"]["classification"], "both")

    def process(self, history):
        home = Path(self.tmp.name) / "person"
        home.mkdir(exist_ok=True)
        path = transcript_fixture(home, self.folder, SESSION, "claude-code")
        self.assertTrue(path.is_file())
        # Pacing the subscription has its own tests (test_doctor_pace.py): here every run may start.
        with (
            mock.patch.dict(os.environ, {"HOME": str(home)}),
            mock.patch.object(feedback_worker.doctor_pace, "next_start", return_value=0.0),
        ):
            worker = feedback_worker.Doctor(
                history, self.home, background.Runtime(self.clock, os.environ, threading.Event())
            )
            worker.pass_once()
            worker.pass_once()  # Consult only saved results on retry; no duplicate jobs.


RUNNER = """import json, os, sys
args = sys.argv
assert args[args.index("--tools") + 1] == ""
assert json.loads(args[args.index("--mcp-config") + 1]) == {"mcpServers": {}}
assert "Investigate feedback" in args[args.index("--system-prompt") + 1]
assert os.listdir(".") == []
packet = json.loads(json.load(sys.stdin)["evidence_packet"])
if not packet.get("direct"):
    assert packet["original_account"].startswith("  ")
    assert "transcript evidence" in packet["transcript"], packet
    assert "trace unavailable" in packet["gaps"]
result = {
    "summary": "Review waited", "expected": "Arrival", "actual": "Pending", "impact": "Delay",
    "evidence": ["Observation"], "gaps": ["trace unavailable"],
    "classification": "installation" if packet.get("direct") else "both",
    "basis": "Configuration and shared dispatch", "proposed_fix": "Match receiver readiness",
    "verification": "Try a follow-up when the receiver finishes"
}
print(json.dumps({"structured_output": result}))
"""


def transcript_fixture(home, cwd, session, harness):
    if harness == "claude-code":
        folder = home / ".claude/projects" / re.sub(r"[^a-zA-Z0-9-]", "-", str(cwd))
        path = folder / f"{session}.jsonl"
        rows = [{"type": "user", "sessionId": session, "cwd": str(cwd), "message": {"content": "transcript evidence"}}]
    elif harness == "pi":
        folder = home / ".pi/agent/sessions" / ("--" + str(cwd)[1:].replace("/", "-") + "--")
        path = folder / f"snapshot_{session}.jsonl"
        rows = [
            {"type": "session", "id": session, "cwd": str(cwd)},
            {
                "type": "message",
                "id": "turn",
                "parentId": None,
                "message": {"role": "user", "content": "transcript evidence"},
            },
        ]
    else:
        folder = home / ".codex/sessions/2030/03/12"
        path = folder / f"rollout-2030-03-12T00-00-00-{session}.jsonl"
        rows = [
            {"type": "session_meta", "payload": {"id": session, "cwd": str(cwd)}},
            {
                "type": "event_msg",
                "payload": {
                    "type": "item_completed",
                    "item": {"type": "UserMessage", "content": [{"type": "text", "text": "transcript evidence"}]},
                },
            },
        ]
    folder.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))
    return path


def test_evidence_is_scoped_to_its_verified_session(tmp_path):
    time = datetime(2030, 3, 12, 12, tzinfo=timezone.utc)
    codex_id = str(UUID(int=(int(time.timestamp() * 1000) << 80) | (7 << 76) | (2 << 62) | 1))
    cwd = tmp_path / "shop"
    for harness in ("pi", "claude-code", "codex"):
        session = codex_id if harness == "codex" else SESSION
        home = tmp_path / harness
        transcript_fixture(home, cwd, session, harness)
        row = {
            "id": "test",
            "created": time.isoformat(),
            "text": OBSERVATION,
            "reporter": {
                "harness": harness,
                "session": session,
                "terminal": "t3",
                "cwd": str(cwd),
                "verified": True,
            },
        }
        traces = home / "trace"
        traces.mkdir()
        (traces / f"agents-{time.astimezone().date()}.jsonl").write_text(
            json.dumps({"sid": "other", "term": "t3", "tool": "Other tool"})
            + "\n"
            + json.dumps({"sid": session, "term": "t3", "tool": "cos.send"})
            + "\n"
        )
        packet = feedback_evidence.packet(row, home, traces)
        assert "transcript evidence" in packet["transcript"]
        assert packet["trace_events"] == [{"tool": "cos.send"}]
        row["reporter"]["verified"] = False
        restricted = feedback_evidence.packet(row, home, traces)
        assert not restricted["transcript"] and not restricted["trace_events"]
