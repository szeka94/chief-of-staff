// Voice in the live chat: the composer's microphone, and short replies read aloud. A Herdr mod can't
// use a microphone or a speaker, so the chat CLI's voice helper does both (`chat.py voice`,
// core/lib/chat/voice/); this asks it through the live source's `chat` call.
//
// Off unless `version` says voice is on ([chat] voice = true in manager.toml). When it is, the
// helper is started at once, so a press records without waiting for the key. Recording starts only
// when the owner clicks the microphone or presses Ctrl+I, never on its own, and is shown the moment
// they do. The words come in while they talk; Ctrl+I or the check ends it, and the last words stream
// into the box for a glance and Enter, or are sent at once with [chat] voice_send = true. Esc or
// the x discards it. Read-aloud is the owner's toggle, off until they turn it on, kept by the
// window; it reads only a reply that ended while its thread is shown, and a new recording stops it.
const SETTLE_MS = 4000;              // a reply unchanged this long has ended: it is read aloud then
const ALOUD = "chat.readAloud";      // where the window keeps the toggle

function why(e) {
  return String(e?.message ?? e);
}

export class Voice {
  constructor(live) {
    this.live = live;
    this.on = false;            // [chat] voice, from `version`
    this.send = false;          // [chat] voice_send
    this.python = "python3";    // the CLI's own interpreter, from `version`: no launcher in between
    this.state = null;          // {phase: recording | transcribing, since, run, max, text, started, then}
    this.runs = 0;
    this.version = -1;          // the helper's state the window has seen
    this.base = "";             // the box before the words went in
    this.filled = null;         // what the window last put in the box (null: the owner typed since)
    this.aloud = false;
    this.spoken = new Set();    // reply rows read aloud, or there before read-aloud was on
    try { this.aloud = localStorage.getItem(ALOUD) === "on"; } catch { /* off */ }
  }

  // From `version`, at connect and again every slow tick: a changed setting applies without a reload.
  configure(voice) {
    const was = this.on;
    this.on = voice?.enabled === true;
    this.send = voice?.send === true;
    if (typeof voice?.python === "string" && voice.python.startsWith("/")) this.python = voice.python;
    // On: the helper starts and fetches the key. Off: the same call ends it, and the key with it.
    if (this.on !== was) this.call(["serve"]).catch(() => { /* a press says what is wrong */ });
  }

  call(args) {
    return this.live.chat(["voice", ...args, "--json"], undefined, this.python);
  }

  note(text, error = false) {
    this.live.note = text ? { text, error } : null;
  }

  // The recording as the composer shows it (only while recording: the box is back once it ends).
  get shown() {
    return this.state?.phase === "recording" ? this.state : null;
  }

  // --- the microphone ------------------------------------------------------------------------------

  start(cx) {
    if (!this.on || this.state) return;
    const run = ++this.runs;
    this.state = { phase: "recording", since: Date.now(), run, max: 0, text: "", started: false, then: null };
    this.note(null);
    cx.notify();
    cx.spawn(async (cx) => {
      try {
        const out = await this.call(["start"]);
        const st = this.state;
        if (st?.run !== run) { await this.call(["cancel"]); return; }
        Object.assign(st, { started: true, max: Number(out.max_seconds) || 0 });
        this.version = Number(out.version) || 0;
        this.tick(run, cx);
        this.follow(run, cx);
        if (st.then) this.stop(st.then === "send", cx);
      } catch (e) {
        if (this.state?.run === run) this.state = null;
        this.note(`No recording: ${why(e)}`, true);
      }
      cx.notify();
    });
  }

  // Redraw each second for the clock while it records.
  tick(run, cx) {
    cx.timer.after(1000, (cx) => {
      if (this.state?.run !== run || this.state.phase !== "recording") return;
      this.tick(run, cx);
      cx.notify();
    });
  }

  // `send`: its words go in the box (or are sent); otherwise it is discarded.
  stop(send, cx) {
    const st = this.state;
    if (!st || st.phase !== "recording") return;
    if (!st.started) { st.then = send ? "send" : "cancel"; return; }
    if (!send) {
      this.state = null;
      this.note(null);
      cx.spawn(async (cx) => {
        try { await this.call(["cancel"]); } catch (e) { this.note(`Not discarded: ${why(e)}`, true); }
        cx.notify();
      });
      return;
    }
    Object.assign(st, { phase: "transcribing", stopped: Date.now() });
    const input = this.live.view.input;
    this.base = input.value().replace(/\s+$/, "");
    this.filled = input.value();
    if (!this.send) { this.fill(st.text, false); input.focus(); }
    this.note("Transcribing the last words…");
    cx.spawn(async (cx) => {
      try { await this.call(["stop"]); } catch (e) { this.failed(st.run, e); }
      cx.notify();
    });
  }

  // The helper's state, each time it changes, until the run ends.
  follow(run, cx) {
    cx.spawn(async (cx) => {
      while (this.state?.run === run) {
        let out;
        try {
          out = await this.call(["wait", `--after=${this.version}`]);
        } catch (e) {
          this.failed(run, e);
          break;
        }
        if (this.state?.run !== run) break;
        this.version = Number(out.version) || this.version;
        this.apply(out, cx);
        cx.notify();
      }
    });
  }

  apply(out, cx) {
    const st = this.state;
    const text = String(out.text ?? "").trim();
    if (out.phase === "recording" || out.phase === "transcribing") {
      st.text = text;
      if (st.phase === "transcribing" && !this.send) this.fill(text, false);
      if (out.phase === "transcribing" && st.phase === "recording") this.stop(true, cx);  // its time ran out
    } else if (out.phase === "done") {
      this.state = null;
      const took = `heard ${out.seconds} s, all in ${(Number(out.latency_ms) / 1000).toFixed(1)} s after you stopped`;
      if (this.send) {
        this.note(null);
        this.live.deliver(text, [], cx, () => {});
      } else {
        this.fill(text, true);
        this.note(`${took[0].toUpperCase()}${took.slice(1)}: Enter sends it.`);
      }
    } else if (out.phase === "error") {
      this.failed(st.run, out.error);
    } else {
      this.state = null;   // idle: it was dropped elsewhere
    }
  }

  failed(run, e) {
    if (this.state?.run !== run) return;
    this.state = null;
    this.note(`Not transcribed: ${why(e)}`, true);
  }

  // The box: what was there, then the words so far. Once the owner types in it, it is left alone
  // until the end, when the words go after what they typed.
  fill(text, final) {
    const input = this.live.view.input;
    if (this.filled !== null && input.value() !== this.filled) this.filled = null;
    if (this.filled === null) {
      if (final && text) {
        const typed = input.value().replace(/\s+$/, "");
        input.set_value(typed ? `${typed} ${text}` : text);
      }
      return;
    }
    const value = this.base && text ? `${this.base} ${text}` : this.base || text;
    input.set_value(value);
    this.filled = value;
  }

  // --- reading aloud -------------------------------------------------------------------------------

  toggleAloud(cx) {
    this.aloud = !this.aloud;
    try { localStorage.setItem(ALOUD, this.aloud ? "on" : "off"); } catch { /* this session only */ }
    if (this.aloud) this.passOver();
    else cx.spawn(async () => { try { await this.call(["hush"]); } catch { /* nothing played */ } });
  }

  // What is there already is not read: only replies that come after.
  passOver() {
    for (const r of Object.values(this.live.reads)) for (const row of r.timeline.rows) this.spoken.add(row.id);
  }

  // After a read of thread `id` (`first`: its first): the newest reply, once it has settled.
  heard(id, first, cx) {
    const rows = this.live.reads[id]?.timeline.rows || [];
    if (first || !this.aloud) { for (const row of rows) this.spoken.add(row.id); return; }
    const last = rows[rows.length - 1];
    if (!this.on || last?.from !== "reply" || this.spoken.has(last.id) || !last.text.trim()) return;
    const seen = `${last.text.length}/${last.trace.steps.length}`;
    cx.timer.after(SETTLE_MS, (cx) => {
      const now = this.live.reads[id]?.timeline.rows || [];
      if (now[now.length - 1] !== last || `${last.text.length}/${last.trace.steps.length}` !== seen) return;
      if (this.spoken.has(last.id) || last.trace.steps.some((s) => !s.done)) return;
      if (!this.aloud || this.state || id !== this.live.selected || !this.live.view.visible()) return;
      this.spoken.add(last.id);
      this.speak(last.text, cx);
    });
  }

  speak(text, cx) {
    cx.spawn(async (cx) => {
      try {
        await this.call(["speak", `--text=${text}`]);
      } catch (e) {
        this.note(`Not read aloud: ${why(e)}`, true);
        cx.notify();
      }
    });
  }
}
