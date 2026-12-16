// Voice in the live chat: the composer's microphone, and short replies read aloud. A Herdr mod can't
// use a microphone or a speaker, so the chat CLI does both (`chat.py voice`, core/lib/chat/voice.py);
// this only asks it, through the live source's `chat` call.
//
// Off unless `version` says voice is on ([chat] voice = true in manager.toml). Recording starts only
// when the owner clicks the microphone or presses Alt+V, never on its own. Alt+V or the check ends it:
// the words land in the box for a glance and Enter, or are sent at once with [chat] voice_send = true.
// Esc or the x discards it. Read-aloud is the owner's toggle, off until they turn it on, kept by the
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
    this.state = null;          // {phase: starting | recording | transcribing, since, run, max}
    this.runs = 0;
    this.aloud = false;
    this.spoken = new Set();    // reply rows read aloud, or there before read-aloud was on
    try { this.aloud = localStorage.getItem(ALOUD) === "on"; } catch { /* off */ }
  }

  configure(voice) {
    this.on = voice?.enabled === true;
    this.send = voice?.send === true;
  }

  note(text, error = false) {
    this.live.note = text ? { text, error } : null;
  }

  // --- the microphone ------------------------------------------------------------------------------

  start(cx) {
    if (!this.on || this.state) return;
    const run = ++this.runs;
    this.state = { phase: "starting", since: Date.now(), run, max: 0, then: null };
    this.note(null);
    cx.spawn(async (cx) => {
      try {
        const out = await this.live.chat(["voice", "start", "--json"]);
        const then = this.state?.run === run ? this.state.then : "cancel";
        this.state = { phase: "recording", since: Date.now(), run, max: Number(out.max_seconds) || 0, then: null };
        this.tick(run, cx);
        if (then) this.stop(then === "send", cx);
      } catch (e) {
        if (this.state?.run === run) this.state = null;
        this.note(`No recording: ${why(e)}`, true);
      }
      cx.notify();
    });
  }

  // Redraw each second for the clock, and end it at the CLI's limit.
  tick(run, cx) {
    cx.timer.after(1000, (cx) => {
      if (this.state?.run !== run) return;
      if (this.state.phase === "recording" && this.state.max && Date.now() - this.state.since >= this.state.max * 1000) {
        this.stop(true, cx);
      }
      this.tick(run, cx);
      cx.notify();
    });
  }

  // `send`: transcribe it (into the box, or sent); otherwise discard it.
  stop(send, cx) {
    const st = this.state;
    if (!st || st.phase === "transcribing") return;
    if (st.phase === "starting") { st.then = send ? "send" : "cancel"; return; }
    if (!send) {
      this.state = null;
      this.note(null);
      cx.spawn(async (cx) => {
        try { await this.live.chat(["voice", "cancel", "--json"]); } catch (e) { this.note(`Not discarded: ${why(e)}`, true); }
        cx.notify();
      });
      return;
    }
    this.state = { ...st, phase: "transcribing", since: Date.now() };
    cx.spawn(async (cx) => {
      try {
        const out = await this.live.chat(["voice", "stop", "--json"]);
        const text = String(out.text ?? "").trim();
        if (!text) throw new Error("nothing was heard");
        const took = `heard ${out.seconds} s, transcribed in ${(Number(out.latency_ms) / 1000).toFixed(1)} s`;
        if (out.send === true || this.send) {
          this.note(null);
          this.live.deliver(text, [], cx, () => {});
        } else {
          const input = this.live.view.input;
          const draft = input.value().replace(/\s+$/, "");
          input.set_value(draft ? `${draft} ${text}` : text);
          input.focus();
          this.note(`${took[0].toUpperCase()}${took.slice(1)}: Enter sends it.`);
        }
      } catch (e) {
        this.note(`Not transcribed: ${why(e)}`, true);
      } finally {
        if (this.state?.run === st.run) this.state = null;
        cx.notify();
      }
    });
  }

  // --- reading aloud -------------------------------------------------------------------------------

  toggleAloud(cx) {
    this.aloud = !this.aloud;
    try { localStorage.setItem(ALOUD, this.aloud ? "on" : "off"); } catch { /* this session only */ }
    if (this.aloud) this.passOver();
    else cx.spawn(async () => { try { await this.live.chat(["voice", "hush", "--json"]); } catch { /* nothing played */ } });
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
        await this.live.chat(["voice", "speak", `--text=${text}`, "--json"]);
      } catch (e) {
        this.note(`Not read aloud: ${why(e)}`, true);
        cx.notify();
      }
    });
  }
}
