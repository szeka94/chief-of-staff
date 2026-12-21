"""The hub's signal watch, with a stand-in home, spool, clock and channel."""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import textwrap
import threading
import unittest
from unittest import mock

from test_cos_mcp import Base, ROOT, cos_mcp

import hub
import source_reload
import watch


class Stop:
    """The worker's stop event, advancing the clock instead of sleeping."""

    def __init__(self, clock, waits, after_wait=None):
        self.clock, self.waits, self.after_wait = clock, waits, after_wait
        self.delays = []

    def is_set(self):
        return len(self.delays) >= self.waits

    def wait(self, delay):
        self.delays.append(delay)
        self.clock[0] += delay
        if self.after_wait is not None:
            self.after_wait()
        return self.is_set()


class HubSignals(Base):
    def setUp(self):
        super().setUp()
        self.t[0] = 10_000
        self.state = self.home / ".signals"
        self.out = io.StringIO()
        self.err = io.StringIO()
        self.enter(contextlib.redirect_stderr(self.err))
        self.enter(mock.patch.dict(os.environ, {"COS_HUB_SIGNALS": "1", "MANAGER_HOME": str(self.home)}))

    def enter(self, cm):
        result = cm.__enter__()
        self.addCleanup(cm.__exit__, None, None, None)
        return result

    def server(self, started=True, **kw):
        """A server whose startup turn is over, unless `started` is False."""
        srv = cos_mcp.Server(self.hub(self.home, "t1", **kw), out=self.out)
        srv.startup_over = started
        return srv

    def source(self, name, body, home=None):
        folder = (home or self.home) / "sources"
        folder.mkdir(exist_ok=True)
        (folder / f"{name}.py").write_text(textwrap.dedent(body), encoding="utf-8")

    def pending(self):
        return json.loads((self.state / "state.json").read_text(encoding="utf-8"))["pending"]

    def test_takes_over_and_pushes_each_batch_once_before_flushing(self):
        srv = self.server()
        self.source("check", """\
            from watch import INFO, URGENT, Signal, Source

            class Check(Source):
                every = 60
                def poll(self, memory):
                    count = memory.get('count', 0)
                    memory['count'] = count + 1
                    if count == 0:
                        return [Signal('note', 'done', level=INFO)]
                    if count in (1, 2):
                        return [Signal('outage', str(count), level=URGENT)]
                    return []
            """)
        pushed = []

        def push(content, meta):
            with watch.watch_lock(self.state) as held:
                self.assertFalse(held)
            self.assertEqual((self.state / "watch.lock").read_text().strip(), str(os.getpid()))
            pending = self.pending()  # the channel hasn't been written yet
            self.assertEqual(len(pending), 2 if not pushed else 1)
            pushed.append((content, meta))

        srv.channel = push
        with contextlib.ExitStack() as classic:
            self.assertTrue(classic.enter_context(watch.watch_lock(self.state)))

            def release_classic():
                if len(stop.delays) == 1:
                    self.assertFalse((self.state / "state.json").exists())
                if len(stop.delays) == 2:
                    classic.close()

            stop = Stop(self.t, 6, release_classic)
            srv.watch_signals(stop)
        self.assertEqual(stop.delays, [60] * 6)
        meta = {"sender": "signals", "kind": "signals"}
        self.assertEqual(pushed, [("URGENT outage: 1\nINFO note: done", meta), ("URGENT outage: 2", meta)])
        self.assertEqual(self.pending(), [])
        self.assertEqual(len((self.state / "log.jsonl").read_text().splitlines()), 3)
        with watch.watch_lock(self.state) as held:
            self.assertTrue(held)
        self.assertEqual(self.err.getvalue(), "")

    def test_the_first_batch_waits_for_the_startup_turn_to_end(self):
        """A batch pushed mid-turn joins it as a queued command: a wake is a turn of its own."""
        self.source("once", """\
            from watch import Signal, Source, INFO

            class Once(Source):
                name = 'once'
                def poll(self, memory):
                    if memory.get('sent'):
                        return []
                    memory['sent'] = True
                    return [Signal('test', 'marker-1', level=INFO, within=0)]
            """)
        srv = self.server(started=False)
        pushed = []
        srv.channel = lambda content, meta: pushed.append(content)
        seen = []

        def step():
            # 1: idle before the launch prompt; 2-3: the startup turn works; 4: it ends.
            n = len(stop.delays)
            seen.append(list(pushed))
            if n == 1:
                srv.feedback_started.set()  # its first hub tool call
                self.herdr.statuses["t1"] = "working"
            elif n == 3:
                self.herdr.statuses["t1"] = "done"

        stop = Stop(self.t, 5, after_wait=step)
        srv.watch_signals(stop)
        self.assertEqual(seen[:3], [[], [], []])
        self.assertEqual(pushed, ["INFO test: marker-1"])
        self.assertEqual(self.pending(), [])
        self.herdr.statuses["t1"] = "working"
        self.assertTrue(srv.startup_turn_over())  # later batches go in as before

    def test_the_startup_hold_gives_way_after_its_limit_or_outside_herdr(self):
        server_module = sys.modules[cos_mcp.Server.__module__]
        srv = self.server(started=False)
        self.herdr.statuses["t1"] = "working"
        srv.feedback_started.set()
        self.assertFalse(srv.startup_turn_over())
        # The limit counts from the session's start, not from the first batch.
        with mock.patch.object(server_module.time, "monotonic", return_value=srv.startup_since + 301):
            self.assertTrue(srv.startup_turn_over())
        srv = self.server(started=False)
        self.herdr.statuses["t1"] = "idle"  # at rest, but its startup prompt has not come yet
        self.assertFalse(srv.startup_turn_over())
        srv.hub.me = "t99"  # not a terminal Herdr runs: nothing to wait for
        self.assertTrue(srv.startup_turn_over())
        self.assertTrue(self.server(started=False, channel=False).startup_turn_over())  # typed: per batch

    def test_a_herdr_error_is_not_known_yet(self):
        server_module = sys.modules[cos_mcp.Server.__module__]
        srv = self.server(started=False)
        srv.feedback_started.set()
        with mock.patch.object(self.herdr, "snapshot", side_effect=server_module.HerdrError("down")):
            self.assertFalse(srv.startup_turn_over())
            with mock.patch.object(server_module.time, "monotonic", return_value=srv.startup_since + 301):
                self.assertTrue(srv.startup_turn_over())
        srv = self.server(started=False)
        srv.feedback_started.set()
        with mock.patch.object(self.herdr, "snapshot", side_effect=server_module.HerdrError("down")):
            self.assertFalse(srv.startup_turn_over())
        self.herdr.statuses["t1"] = "done"
        self.assertTrue(srv.startup_turn_over())  # asked again once Herdr answers

    def test_a_first_turn_without_hub_tools_ends_the_hold_when_it_rests(self):
        """A resumed session may start with no hub tool call: a turn seen working then at rest is enough."""
        srv = self.server(started=False)
        self.herdr.statuses["t1"] = "working"
        self.assertFalse(srv.startup_turn_over())
        self.herdr.statuses["t1"] = "idle"
        self.assertTrue(srv.startup_turn_over())

    def test_push_that_fails_leaves_the_batch_for_a_briefing(self):
        srv = self.server()
        watch.drop(self.state, watch.Signal("outage", "down", level=watch.URGENT))
        srv.channel = mock.Mock(side_effect=BrokenPipeError("channel closed"))
        srv.watch_signals(Stop(self.t, 2))
        srv.channel.assert_called_once()
        self.assertEqual(len(self.pending()), 1)
        self.assertEqual(watch.Watch([], self.state).flush(), ["URGENT outage: down"])
        self.assertEqual(self.pending(), [])
        self.assertIn("channel closed", self.err.getvalue())
        with watch.watch_lock(self.state) as held:
            self.assertTrue(held)

    def test_the_hub_watch_reloads_a_changed_home_source(self):
        body = """\
            from watch import INFO, Signal, Source

            class Shop(Source):
                every = 1
                def poll(self, memory):
                    memory["n"] = memory.get("n", 0) + 1
                    return [Signal("tick", "{label} " + str(memory["n"]), level=INFO)]
            """
        self.source("shop", body.replace("{label}", "v1"))
        path = self.home / "sources" / "shop.py"

        def edit_once():
            if path.read_text(encoding="utf-8").count("v1"):
                self.source("shop", body.replace("{label}", "v2"))
                os.utime(path, ns=(path.stat().st_mtime_ns + 10**9,) * 2)

        self.server().watch_signals(Stop(self.t, 2, edit_once))
        log = (self.state / "log.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual([json.loads(line)["text"] for line in log], ["v1 1", "v2 2"])
        self.assertIn("[signals] reloaded shop from sources/shop.py", self.err.getvalue())

    def test_codex_wake_survives_busy_prompt_and_hub_recovery(self):
        self.source("check", """\
            from watch import Signal, Source, URGENT

            class Check(Source):
                every = 1
                def poll(self, memory):
                    if not memory:
                        memory["seen"] = True
                        return [Signal("note", "harmless check", level=URGENT)]
                    return []
            """)
        self.source("broken", """\
            from watch import Source

            class Broken(Source):
                every = 1
                def poll(self, memory):
                    raise OSError("read unavailable")
            """)
        snapshot = self.herdr.snapshot

        def codex_snapshot():
            state = snapshot()
            state.live["t1"]["agent"] = "codex"
            return state

        with mock.patch.dict(os.environ, {"COS_HUB_SIGNALS": "typed"}), \
                mock.patch.object(self.herdr, "snapshot", side_effect=codex_snapshot):
            srv = self.server(channel=False)
            self.assertIn("when it is idle", srv.instructions())
            self.herdr.statuses["t1"] = "working"
            srv.watch_signals(Stop(self.t, watch.DOWN_AFTER))
            self.assertEqual(self.herdr.sent, [])
            self.assertEqual({row["kind"] for row in self.pending()}, {"note", "source_down"})
            health = subprocess.check_output(
                [sys.executable, str(ROOT / "core/bin/signals.py"), "--list"], text=True
            )
            self.assertRegex(health, r"broken +every +1 s · down")

            self.herdr.statuses["t1"] = "idle"
            with mock.patch.object(self.herdr, "labels_of", return_value={"cos.pid": "0"}):
                self.assertFalse(srv.type_signals(["private signal"]))
                self.assertEqual(self.herdr.sent, [])
            self.herdr.held.add("t1")
            restarted = self.server(channel=False)

            def clear_draft():
                self.herdr.held.discard("t1")

            restarted.watch_signals(Stop(self.t, 3, clear_draft))
            self.assertEqual(self.pending(), [])
            self.assertIn("typed signals still pending", self.err.getvalue())

        (terminal, prompt), = self.herdr.sent
        self.assertEqual(terminal, "t1")
        self.assertTrue(prompt.startswith("[cos hub] signals from signals"))
        self.assertIn("URGENT note: harmless check", prompt)
        self.assertIn("IMPORTANT source_down: signal source broken failing", prompt)
        self.assertEqual(self.out.getvalue(), "")

    def test_codex_watch_waits_for_the_first_tool_call(self):
        with mock.patch.dict(os.environ, {"COS_HUB_SIGNALS": "typed"}):
            srv = self.server(channel=False)
        srv._start_signal_worker = mock.Mock()

        def requests():
            yield '{"id":1,"method":"initialize"}'
            yield '{"method":"notifications/initialized"}'
            yield '{"id":2,"method":"tools/list"}'
            srv._start_signal_worker.assert_not_called()
            yield '{"id":3,"method":"tools/call","params":{"name":"list_agents","arguments":{}}}'
            srv._start_signal_worker.assert_called_once()

        srv.serve(requests())

    def test_bad_sources_do_not_stop_the_worker_in_the_initiative_home(self):
        self.source("a_bad_file", 'raise RuntimeError("cannot load")', self.shop)
        self.source("b_bad_poll", """\
            from watch import Source
            class Broken(Source):
                every = 60
                def poll(self, memory):
                    raise RuntimeError('cannot poll')
            """, self.shop)
        self.source("b_exit_poll", """\
            import sys
            from watch import Source
            class Exiting(Source):
                every = 60
                def poll(self, memory):
                    sys.exit('unavailable')
            """, self.shop)
        self.source("c_good_poll", """\
            from watch import Signal, Source, URGENT
            class Good(Source):
                every = 60
                home = None
                def poll(self, memory):
                    return [Signal('note', self.home.name, tag=tag, level=URGENT) for tag in ('shop', 'blog')]
            """, self.shop)
        with mock.patch.dict(os.environ, {"MANAGER_HOME": str(self.shop)}):
            srv = cos_mcp.Server(self.hub(self.shop, "t2"), out=self.out)
            srv.startup_over = True
        srv.watch_signals(Stop(self.t, 2))
        messages = [json.loads(line) for line in self.out.getvalue().splitlines()]
        self.assertEqual([msg["params"]["content"] for msg in messages], ["URGENT [shop] note: shop"] * 2)
        self.assertEqual(self.err.getvalue().count("cannot poll"), 2)
        self.assertEqual(self.err.getvalue().count("SystemExit('unavailable')"), 2)
        self.assertIn("cannot load", self.err.getvalue())
        self.assertFalse(self.state.exists())

    def test_source_stdout_stays_off_the_mcp_stream(self):
        self.source("check", """\
            from watch import Signal, Source, URGENT

            class Broken(Source):
                name = 'broken'
                def poll(self, memory):
                    print('checking...', end='', flush=True)
                    raise RuntimeError('cannot poll')

            class Good(Source):
                name = 'good'
                def poll(self, memory):
                    return [Signal('note', 'done', level=URGENT)]
            """)
        pushed = threading.Event()
        channel = cos_mcp.Server.channel

        def push(server, content, meta):
            channel(server, content, meta)
            pushed.set()

        def requests():
            yield '{"method":"notifications/initialized"}'
            self.assertTrue(pushed.wait(5))

        stdout, stderr = self.home / "stdout", self.home / "stderr"
        with stdout.open("w") as out, stderr.open("w") as err, \
                mock.patch.object(cos_mcp.Hub, "session", return_value=self.hub(self.home, "t1")), \
                mock.patch.object(cos_mcp.signal, "signal"), mock.patch.object(cos_mcp.Server, "channel", push), \
                mock.patch.object(cos_mcp.Server, "startup_turn_over", return_value=True), \
                mock.patch.object(sys, "stdin", requests()), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(cos_mcp.main(["--home", str(self.home), "--channel"]), 0)
        message = json.loads(stdout.read_text())
        self.assertEqual(message["params"]["content"], "URGENT note: done")
        self.assertIn("checking...", stderr.read_text())
        self.assertIn("cannot poll", stderr.read_text())

    def test_queue_is_default_and_only_own_managers_can_listen(self):
        def assert_no_worker(srv):
            srv.watch_signals = mock.Mock()
            self.assertNotIn("runs in the hub", srv.instructions())
            srv.serve([])
            srv.watch_signals.assert_not_called()
            self.assertFalse(self.state.exists())

        with mock.patch.dict(os.environ):
            del os.environ["COS_HUB_SIGNALS"]
            self.assertTrue(self.server().hub_signals)
        self.assertEqual(self.err.getvalue(), "")
        self.assertTrue(self.server(channel=False).typed_signals)
        assert_no_worker(self.server(agent=True))
        for role in (hub.TICKET_AGENT, hub.OTHER):
            h = self.hub(self.home, "t1")
            h.role = role
            assert_no_worker(cos_mcp.Server(h, out=self.out))
        with mock.patch.dict(os.environ, {"MANAGER_HOME": str(self.shop)}):
            assert_no_worker(self.server())
        lines = self.err.getvalue().splitlines()
        self.assertEqual(len(lines), 1)
        self.assertTrue(all("not watching signals:" in line for line in lines))
        self.assertIn("not the home's own session", lines[-1])

    def test_serve_starts_a_separate_worker_and_writes_the_channel_message(self):
        srv = self.server()
        polled, resume, pushed, ended = (threading.Event() for _ in range(4))
        result = []
        serve_thread = threading.get_ident()

        class Slow(watch.Source):
            name = "slow"

            def poll(self, memory):
                result.append(threading.get_ident())
                polled.set()
                if resume.wait(5):
                    return [watch.Signal("outage", "down", level=watch.URGENT)]
                return []

        run, channel = srv.watch_signals, srv.channel

        def worker(stop):
            try:
                run(stop)
            finally:
                ended.set()

        def push(content, meta):
            channel(content, meta)
            pushed.set()

        srv.watch_signals, srv.channel = worker, push

        def requests():
            yield '{"id":1,"method":"initialize"}'
            self.assertIn("Your signal watch runs in the hub", self.out.getvalue())
            self.assertFalse(polled.is_set())
            yield '{"method":"notifications/initialized"}'
            self.assertTrue(polled.wait(5))
            yield '{"id":2,"method":"ping"}'
            self.assertEqual(json.loads(self.out.getvalue().splitlines()[-1])["id"], 2)
            resume.set()
            self.assertTrue(pushed.wait(5))

        with mock.patch.object(source_reload.HomeSources, "load", return_value=[Slow()]):
            try:
                srv.serve(requests())
            finally:
                resume.set()
                self.assertTrue(ended.wait(5))
        self.assertEqual(len(result), 1)
        self.assertNotEqual(result[0], serve_thread)
        self.assertEqual(json.loads(self.out.getvalue().splitlines()[-1]), {
            "jsonrpc": "2.0", "method": "notifications/claude/channel",
            "params": {"content": "URGENT outage: down", "meta": {"sender": "signals", "kind": "signals"}},
        })
        with watch.watch_lock(self.state) as held:
            self.assertTrue(held)

    def test_eof_does_not_wait_for_a_briefing_poll(self):
        srv = self.server()
        srv.channel = mock.Mock()
        watch.drop(self.state, watch.Signal("outage", "down", level=watch.URGENT))
        checked, polling, flushing, resume, ended = (threading.Event() for _ in range(5))
        serve_thread = threading.get_ident()
        due, transaction, run = watch.Watch.due, watch.Watch._transaction, srv.watch_signals

        class Slow(watch.Source):
            name = "slow"

            def poll(self, memory):
                polling.set()
                resume.wait()
                return []

        briefing = watch.Watch([Slow()], self.state, clock=srv.hub.now)
        brief_thread = threading.Thread(target=briefing.poll, daemon=True)

        def pause_after_due(w):
            result = due(w)
            checked.set()
            self.assertTrue(polling.wait(5))
            return result

        def take_state_lock(w):
            if w is not briefing and checked.is_set():
                flushing.set()
            return transaction(w)

        def worker(stop):
            try:
                run(stop)
            finally:
                ended.set()

        gate = srv.signal_delivery

        def enter_delivery():
            if threading.get_ident() == serve_thread:
                # The briefing won't release the state lock until serve returns.
                self.assertFalse(gate.locked(), "EOF is waiting for a briefing poll")
            gate.acquire()

        srv.signal_delivery = mock.MagicMock()
        srv.signal_delivery.__enter__.side_effect = enter_delivery
        srv.signal_delivery.__exit__.side_effect = lambda *_: gate.release()
        srv.watch_signals = worker

        def requests():
            yield '{"method":"notifications/initialized"}'
            self.assertTrue(checked.wait(5))
            brief_thread.start()
            self.assertTrue(flushing.wait(5))

        with mock.patch.object(watch.Watch, "due", pause_after_due), \
                mock.patch.object(watch.Watch, "_transaction", take_state_lock):
            try:
                srv.serve(requests())
            finally:
                resume.set()
                if brief_thread.ident is not None:
                    brief_thread.join(5)
                self.assertTrue(ended.wait(5))
        srv.channel.assert_not_called()
        self.assertEqual(len(self.pending()), 1)
        with watch.watch_lock(self.state) as held:
            self.assertTrue(held)

    def test_eof_waits_for_a_written_batch_to_be_saved(self):
        srv = self.server()
        watch.drop(self.state, watch.Signal("outage", "down", level=watch.URGENT))
        saving, resume, ended = (threading.Event() for _ in range(3))
        serve_thread = threading.get_ident()
        save, run = watch.Watch.save, srv.watch_signals
        gate = threading.Lock()

        class Delivery:
            def __enter__(self):
                if threading.get_ident() == serve_thread:
                    resume.set()  # EOF is waiting for the flush; let the save finish
                gate.acquire()

            def __exit__(self, *exc):
                gate.release()

        def hold_save(w):
            if not w.data["pending"] and self.out.getvalue():
                saving.set()
                self.assertTrue(resume.wait(5))
            save(w)

        def worker(stop):
            try:
                run(stop)
            finally:
                ended.set()

        def requests():
            yield '{"method":"notifications/initialized"}'
            self.assertTrue(saving.wait(5))
            self.assertEqual(len(self.pending()), 1)

        srv.signal_delivery, srv.watch_signals = Delivery(), worker
        with mock.patch.object(watch.Watch, "save", hold_save):
            try:
                srv.serve(requests())
                self.assertEqual(self.pending(), [])
            finally:
                resume.set()
                self.assertTrue(ended.wait(5))
        self.server().watch_signals(Stop(self.t, 1))
        messages = [json.loads(line) for line in self.out.getvalue().splitlines()]
        self.assertEqual([msg["params"]["content"] for msg in messages], ["URGENT outage: down"])

    def test_restart_leaves_the_hub_with_its_session(self):
        cli = cos_mcp.cos_cli
        out = io.StringIO()
        c = cli.Cos(self.home, herdr=self.herdr, out=out)
        with watch.watch_lock(self.state) as held:
            self.assertTrue(held)
            with mock.patch.object(cli.subprocess, "run", return_value=mock.Mock(
                    stdout="python3 core/bin/cos-mcp.py --home home --channel\n")) as ps, \
                    mock.patch.object(cli.os, "kill") as kill:
                c.end_old_watch(self.home, "shop manager")
            ps.assert_called_once()
            kill.assert_not_called()
        self.assertEqual(out.getvalue(), "")

    def test_timer_only_runs_in_the_home_that_copies_and_enables_it(self):
        shipped = ROOT / "core" / "sources" / "timer.py"
        core = self.home / "core" / "sources"
        core.mkdir(parents=True)
        (core / shipped.name).write_bytes(shipped.read_bytes())
        self.assertEqual(watch.load_sources(core), [])
        self.source("timer", shipped.read_text().replace("MINUTES = 0", "MINUTES = 2"))
        timer, = watch.load_sources(core, self.home / "sources")
        w = watch.Watch([timer], self.state, clock=lambda: self.t[0])
        self.assertEqual(w.poll(), [])
        self.t[0] += 119
        self.assertEqual(w.poll(), [])
        self.t[0] += 1
        record, = w.poll()
        self.assertEqual(record["kind"], "timer")
        self.assertTrue(w.due())
        self.assertEqual(w.poll(), [])
        self.t[0] += 1200  # no catch-up burst after time away
        self.assertEqual(len(w.poll()), 1)


if __name__ == "__main__":
    unittest.main()
