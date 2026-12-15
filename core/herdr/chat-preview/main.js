// Chat preview: what talking to an assistant could look like in Herdr, without a terminal.
//
// A prototype. It connects to nothing: no agent, no model, no network. Every reply is a scripted demo
// (demo.js), labelled as one, so the conversation and its richer parts can be tried: a live thinking
// trace of cos tool calls, charts, sortable tables, files to download, a decision answered in the chat,
// the team's hub traffic, messages arriving from initiative managers and workers (each in its
// initiative's colour), a voice mode (nothing is recorded), slash commands and key shortcuts.
// Messages live in memory and are gone when the window closes. The one write is a file the owner
// saves, into the folder they pick.
//
// Open it as a floating window (mod.json's overlay): `herdr-app do mod.open --name chat-preview`
// (again closes it). It also draws as a tab or pane (`herdr-app do tab.new '{"mod": "chat-preview"}'`), or as
// a whole window: a layout whose only block is this mod, in a Herdr home of its own (HERDR_APP_HOME).
import { View, div } from "gpui-kit";
import { v_flex, h_flex, InputState, Input, ScrollHandle } from "gpui-base";
import { props, theme, closeOverlay, checking, pickFolder, exec, window } from "herdr";
import { writeFile, exists } from "fs/promises";
import { platform } from "os";
import { COMMANDS, SUGGESTIONS, TRAFFIC, INBOX, VOICE_LINE, replyFor } from "./demo.js";
import { BLOCKS, icon, markdown, trace, teamGraph, trafficRow, kbd, pill, initiativeColor } from "./blocks.js";

const COLUMN = 760;             // the conversation's widest, so a full-screen window still reads well
const PANEL = 330;              // the team panel's width
const WIDE = 820;               // narrower than this, the team panel takes the whole window
const TICK_MS = 3500;           // the team panel plays a message this often
const ARRIVE_MS = 20000;        // a message from the team arrives this often, on its own…
const ARRIVE_MAX = 4;           // …this many times in a session, so the demo doesn't nag
const CONTEXT = "ChatPreview";
const KEYS = [
  ["alt-v", "voice"], ["alt-t", "team"], ["ctrl-e", "traces"], ["ctrl-l", "clear"], ["ctrl-/", "keys"],
  ["escape", "escape"],
];

function clock(ms) {
  const d = new Date(ms);
  return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
}

function ago(ms) {
  const s = Math.round((Date.now() - ms) / 1000);
  return s < 5 ? "now" : s < 60 ? `${s}s` : `${Math.floor(s / 60)}m`;
}

export default class ChatPreview extends View {
  init(_props, cx) {
    this.overlay = (props() || {}).overlay || null;    // set when it is the floating window
    this.messages = [];         // {id, from: "you", text, at} or {id, from: "demo", at, status, trace, blocks}
    this.next = 1;              // message ids
    this.turn = 0;
    this.run = 0;               // the reply being written; a new one, Stop or Clear makes the old one's timers moot
    this.voice = null;          // {heard, run}: voice mode is on
    this.panel = false;         // the team panel
    this.flow = null;           // the hub message the team panel shows on its way
    this.feed = [];             // what the team panel has played, newest first
    this.played = 0;
    this.arrived = 0;           // messages from the team so far (the next one is INBOX[arrived])
    this.unprompted = 0;        // of those, how many came on their own
    this.width = 0;
    this.scroll = ScrollHandle.new();
    this.input = InputState.new({ placeholder: "Message the assistant, or type / for commands" });
    this.input.on("submit", (_e, cx) => this.send(this.input.value(), cx));
    this.input.on("change", (_e, cx) => cx.notify());   // the Send button and the command list follow it
    if (checking()) return;
    this.bind(cx);
    cx.timer.after(0, () => this.input.focus());
    cx.timer.every(TICK_MS, (cx) => {
      if (!this.panel || window()?.visible === false) return;
      this.play(cx);
    });
    const unprompted = (cx) => {
      if (this.unprompted >= ARRIVE_MAX || this.working() || this.voice || window()?.visible === false) return;
      this.unprompted++;
      this.arrive(cx);
    };
    cx.timer.after(8000, unprompted);
    cx.timer.every(ARRIVE_MS, unprompted);
  }

  // The shortcuts, while the keyboard is in this view. One bad chord leaves the others bound.
  bind(cx) {
    for (const [keystroke, name] of KEYS) {
      try { cx.bind_keys([{ keystroke, action: `chat_preview_${name}`, context: CONTEXT }]); } catch { /* skipped */ }
    }
  }

  action(name, cx) {
    if (name === "voice") this.voice ? this.endVoice(true, cx) : this.startVoice(cx);
    else if (name === "team") this.togglePanel(cx);
    else if (name === "traces") {
      const traced = this.messages.filter((m) => m.trace?.steps.length);
      const open = !traced.some((m) => m.trace.open);
      for (const m of traced) m.trace.open = open;
    } else if (name === "clear") this.clear(cx);
    else if (name === "keys") this.send("/keys", cx);
    else if (name === "escape") {
      if (this.voice) this.endVoice(false, cx);
      else if (this.working()) this.stop(cx);
    }
    cx.notify();
  }

  // --- the conversation --------------------------------------------------------------------------

  working() {
    return this.messages.find((m) => m.status === "working") || null;
  }

  send(raw, cx) {
    const text = raw.trim();
    if (!text || this.working()) return;
    this.input.set_value("");
    this.messages.push({ id: this.next++, from: "you", text, at: Date.now() });
    this.reply(replyFor(text, this.turn++), cx);
    this.input.focus();
  }

  // Play a scripted reply: its steps appear one by one in the trace, then its blocks.
  reply(script, cx) {
    const run = ++this.run;
    const m = { id: this.next++, from: "demo", at: Date.now(), status: "working", blocks: script.blocks,
      trace: { steps: script.steps.map((s) => ({ ...s })), shown: 0, started: Date.now(), ended: 0, open: false } };
    this.messages.push(m);
    const step = (n, cx) => {
      if (this.run !== run || m.status !== "working") return;
      if (n > 0) m.trace.steps[n - 1].done = true;
      if (n < m.trace.steps.length) {
        m.trace.shown = n + 1;
        cx.timer.after(m.trace.steps[n].ms, (cx) => step(n + 1, cx));
      } else {
        cx.timer.after(350, (cx) => {
          if (this.run !== run) return;
          m.status = "done";
          for (let n = 0; n < (script.then?.inbox || 0); n++) {
            cx.timer.after(900 + n * 1300, (cx) => { if (this.run === run) this.arrive(cx); });
          }
          m.text = m.blocks.filter((b) => b.type === "md").map((b) => b.text).join("\n\n");   // what Copy copies
          m.trace.ended = Date.now();
          m.at = Date.now();
          this.follow();
          cx.notify();
        });
      }
      this.follow();
      cx.notify();
    };
    cx.timer.after(250, (cx) => step(0, cx));
    this.follow();
    cx.notify();
  }

  // A message from an initiative manager or a worker reaches the owner.
  arrive(cx) {
    const m = INBOX[this.arrived++ % INBOX.length];
    const msg = { ...m, id: this.next++, from: "agent", at: Date.now(), fresh: true };
    this.messages.push(msg);
    cx.timer.after(2500, (cx) => { msg.fresh = false; cx.notify(); });
    this.follow();
    cx.notify();
  }

  stop(cx) {
    const m = this.working();
    if (!m) return;
    this.run++;
    m.status = "stopped";
    m.trace.ended = Date.now();
    m.blocks = [];
    cx.notify();
  }

  clear(cx) {
    this.run++;
    this.messages = [];
    this.turn = 0;
    if (this.voice) this.endVoice(false, cx);
    this.input.focus();
    cx.notify();
  }

  // Keep the newest message in view.
  follow() {
    if (this.messages.length) this.scroll.scroll_to_item(this.messages.length - 1);
  }

  // --- what the blocks' buttons do ------------------------------------------------------------------

  copy(b, cx) {
    cx.write_to_clipboard(b.content ?? b.text ?? "");
    b.copied = true;
    cx.timer.after(1500, (cx) => { b.copied = false; cx.notify(); });
    cx.notify();
  }

  // A download: the owner picks the folder; an existing file there is never replaced.
  save(b, cx) {
    cx.spawn(async (cx) => {
      try {
        const dir = await pickFolder({ prompt: "Save here" });
        if (!dir) return;
        const dot = b.name.lastIndexOf(".");
        let path = `${dir}/${b.name}`;
        for (let n = 2; await exists(path); n++) path = `${dir}/${b.name.slice(0, dot)} (${n})${b.name.slice(dot)}`;
        await writeFile(path, b.content);
        b.saved = path;
        b.error = null;
      } catch (e) {
        b.error = `Not saved: ${String(e?.message ?? e)}`;
      }
      cx.notify();
    });
  }

  openFile(b) {
    exec(platform() === "darwin" ? "open" : "xdg-open", [b.saved]).catch(() => {});
  }

  answer(b, option, cx) {
    if (this.working()) return;
    b.answered = option;
    this.reply({
      steps: [{ kind: "tool", name: "cos.answer", args: `{"id": "shop-12", "choice": "${option}"}`,
        result: "recorded; the manager relays it to shop (demo: nothing was sent)", ms: 700 }],
      blocks: [{ type: "md", text: `Done. shop will hear **“${option}”** through the manager, and the item leaves your Attention list.` }],
    }, cx);
  }

  // --- voice mode: a demo; nothing listens and nothing is recorded ---------------------------------

  startVoice(cx) {
    if (this.working()) return;
    const run = ++this.run;
    this.voice = { heard: "", run };
    const words = VOICE_LINE.split(" ");
    const say = (n, cx) => {
      if (this.voice?.run !== run) return;
      if (n < words.length) {
        this.voice.heard = words.slice(0, n + 1).join(" ");
        cx.timer.after(170, (cx) => say(n + 1, cx));
      } else {
        cx.timer.after(800, (cx) => { if (this.voice?.run === run) this.endVoice(true, cx); });
      }
      cx.notify();
    };
    cx.timer.after(1300, (cx) => say(0, cx));
    cx.notify();
  }

  endVoice(send, cx) {
    const heard = this.voice?.heard || "";
    this.voice = null;
    this.run++;
    if (send && heard) this.send(heard, cx);
    cx.notify();
  }

  // --- the team panel ------------------------------------------------------------------------------

  togglePanel(cx) {
    this.panel = !this.panel;
    if (this.panel && !this.feed.length) this.play(cx);
    cx.notify();
  }

  // The next hub message: it shows at its sender, then slides to its receiver.
  play(cx) {
    const m = TRAFFIC[this.played % TRAFFIC.length];
    this.flow = { ...m, n: this.played++, arrived: false };
    this.feed.unshift({ ...m, at: Date.now(), n: this.flow.n });
    this.feed.length = Math.min(this.feed.length, 12);
    cx.timer.after(60, (cx) => { if (this.flow) { this.flow.arrived = true; cx.notify(); } });
    cx.notify();
  }

  // --- drawing -------------------------------------------------------------------------------------

  render(_cx) {
    const t = theme();
    const wide = this.width >= WIDE;
    const body = h_flex().flex_1().min_h(0).items_start()
      .on_mouse_down("left", (_e, cx) => cx.stop_propagation());     // only the header drags the window
    if (!this.panel || wide) body.child(v_flex().flex_1().min_w(0).h_full().child(this.log(t)).child(this.composer(t)));
    if (this.panel) body.child(this.teamPanel(t, wide));
    let root = v_flex().id("chat-preview").size_full().min_h(0).bg(t.background).text_color(t.foreground)
      .text_size(13.5).key_context(CONTEXT)
      .on_size_change((size) => { this.width = size.width; })
      .child(this.header(t)).child(body);
    for (const [, name] of KEYS) root = root.on_action(`chat_preview_${name}`, (_e, cx) => this.action(name, cx));
    return root;
  }

  iconButton(t, id, glyph, tip, onClick, on = false) {
    return h_flex().id(id).size(30).flex_none().items_center().justify_center().rounded(7).cursor_pointer()
      .text_color(on ? t.accent : t.dim).when(on, (el) => el.bg(t.hover))
      .hover((s) => s.bg(t.hover).text_color(t.foreground)).tooltip(tip)
      .on_mouse_down("left", (_e, cx) => cx.stop_propagation())
      .on_click((_e, cx) => { onClick(cx); cx.notify(); }).child(icon(glyph, 16));
  }

  header(t) {
    return h_flex().flex_none().h(54).px(16).gap(6).items_center().bg(t.chrome).border_b(1).border_color(t.border)
      .child(div().flex_none().size(28).rounded_full().bg(t.accent).flex().items_center().justify_center()
        .text_color(t.accent_foreground).child(icon("spark", 15)))
      .child(v_flex().flex_1().min_w(0).pl(4)
        .child(div().text_size(14).font_semibold().child("Assistant"))
        .child(div().text_size(11.5).text_color(t.dim).truncate().child("Preview · demo replies, not connected")))
      .child(this.iconButton(t, "chat-team", "users", "The team on the hub (Alt T)", (cx) => this.togglePanel(cx), this.panel))
      .child(this.iconButton(t, "chat-keys", "keyboard", "Keyboard shortcuts (Ctrl /)", (cx) => this.send("/keys", cx)))
      .when(this.messages.length > 0, (el) => el.child(this.iconButton(t, "chat-clear", "x", "New conversation (Ctrl L)",
        (cx) => this.clear(cx))))
      .when(Boolean(this.overlay), (el) => el.child(div().w(1).h(20).mx(4).bg(t.border))
        .child(this.iconButton(t, "chat-close", "x", "Close the window (the conversation is not kept)",
          () => closeOverlay(this.overlay))));
  }

  log(t) {
    const list = v_flex().id("chat-log").flex_1().min_h(0).w_full().px(16).py(18).gap(18).items_center()
      .overflow_y_scroll().track_scroll(this.scroll);
    if (!this.messages.length) return list.justify_center().child(this.welcome(t));
    for (const m of this.messages) {
      list.child(m.from === "you" ? this.mine(m, t) : m.from === "agent" ? this.agent(m, t) : this.theirs(m, t));
    }
    return list;
  }

  welcome(t) {
    const chips = h_flex().flex_wrap().justify_center().gap(8).pt(10).max_w(560);
    SUGGESTIONS.forEach((s, n) => chips.child(div().id(`chat-suggest-${n}`).h(32).px(13).flex().items_center()
      .rounded(16).border_1().border_color(t.border).bg(t.surface).text_size(12.5).text_color(t.muted).cursor_pointer()
      .hover((st) => st.bg(t.hover).text_color(t.foreground)).on_click((_e, cx) => { this.send(s.text, cx); cx.notify(); })
      .child(s.label)));
    return v_flex().w_full().max_w(COLUMN).items_center().gap(6).px(24)
      .child(div().size(44).rounded_full().bg(t.accent).flex().items_center().justify_center().mb(6)
        .text_color(t.accent_foreground).child(icon("spark", 22)))
      .child(div().text_size(17).font_semibold().child("How can I help?"))
      .child(div().text_size(12.5).text_color(t.dim).text_center()
        .child("A preview: replies are demos, and nothing you write leaves this window."))
      .child(chips);
  }

  mine(m, t) {
    return v_flex().id(`msg-${m.id}`).w_full().max_w(COLUMN).gap(4).items_end()
      .child(div().max_w("80%").px(13).py(9).rounded(14).line_height("20px").bg(t.accent).text_color(t.accent_foreground)
        .child(m.text))
      .child(div().text_size(10.5).text_color(t.dim).child(clock(m.at)));
  }

  // A message from the team, in its initiative's colour: who, what kind, and Reply.
  agent(m, t) {
    const color = initiativeColor(m.initiative, t);
    return h_flex().id(`msg-${m.id}`).w_full().max_w(COLUMN).gap(10).items_start()
      .child(div().flex_none().size(24).mt(1).rounded_full().bg(color).flex().items_center().justify_center()
        .text_size(11).font_semibold().text_color(t.background).child(m.agent[0].toUpperCase()))
      .child(v_flex().flex_1().min_w(0).gap(5)
        .child(h_flex().gap(6).items_center().text_size(12)
          .child(div().font_semibold().text_color(color).child(m.agent))
          .child(div().text_color(t.dim).child(m.role === "worker" ? `worker in ${m.initiative}` : "initiative manager"))
          .child(pill(t, m.kind, color))
          .when(m.fresh, (el) => el.child(div().text_size(10.5).font_medium().text_color(color).child("new"))))
        .child(div().max_w("85%").px(13).py(9).rounded(12).border_l(3).border_color(color)
          .bg(m.fresh ? `${color}2e` : `${color}17`).line_height("20px").child(m.text))
        .child(h_flex().gap(10).items_center().text_size(10.5).text_color(t.dim)
          .child(div().child(`via the hub · ${clock(m.at)}`))
          .child(div().id(`reply-${m.id}`).cursor_pointer().hover((s) => s.text_color(t.foreground))
            .on_click((_e, cx) => { this.input.set_value(`@${m.agent} `); this.input.focus(); cx.notify(); })
            .child("Reply"))));
  }

  theirs(m, t) {
    const col = v_flex().flex_1().min_w(0).gap(10);
    if (m.trace.steps.length) col.child(trace(this, m, t));
    if (m.status === "done") {
      m.blocks.forEach((b, n) => {
        const key = `b-${m.id}-${n}`;
        col.child(b.type === "md" ? markdown(key, b.text, t) : BLOCKS[b.type](this, b, t, key));
      });
      const text = m.text;
      col.child(h_flex().gap(8).items_center().text_size(10.5).text_color(t.dim)
        .child(div().child(`Demo reply · ${clock(m.at)}`))
        .when(Boolean(text), (el) => el.child(div().id(`copy-${m.id}`).flex().items_center().gap(4).cursor_pointer()
          .hover((s) => s.text_color(t.foreground)).on_click((_e, cx) => this.copy(m, cx))
          .child(icon(m.copied ? "check" : "copy", 11)).child(m.copied ? "Copied" : "Copy"))));
    } else if (!m.trace.steps.length) {
      col.child(div().text_color(t.dim).child("…"));
    }
    return h_flex().id(`msg-${m.id}`).w_full().max_w(COLUMN).gap(10).items_start()
      .child(div().flex_none().size(24).mt(1).rounded_full().bg(t.surface).border_1().border_color(t.border)
        .flex().items_center().justify_center().text_color(t.accent).child(icon("spark", 12)))
      .child(col);
  }

  // --- the composer: commands, voice, send ---------------------------------------------------------

  composer(t) {
    const area = v_flex().w_full().max_w(COLUMN).gap(8);
    const typed = this.input.value();
    if (!this.voice && /^\/\S*$/.test(typed)) {
      const hits = COMMANDS.filter((c) => c.cmd.startsWith(typed.toLowerCase()));
      if (hits.length) {
        const menu = v_flex().p(4).rounded(10).border_1().border_color(t.border).bg(t.surface);
        hits.forEach((c) => menu.child(h_flex().id(`cmd-${c.cmd}`).h(30).px(10).gap(10).items_center().rounded(6)
          .cursor_pointer().hover((s) => s.bg(t.hover)).on_click((_e, cx) => { this.send(c.cmd, cx); cx.notify(); })
          .child(div().w(64).flex_none().text_size(12.5).font_medium().text_color(t.accent).child(c.cmd))
          .child(div().flex_1().min_w(0).truncate().text_size(12).text_color(t.muted).child(c.about))));
        area.child(menu);
      }
    }
    area.child(this.voice ? this.voiceBar(t) : this.inputRow(t));
    area.child(h_flex().justify_center().gap(14).text_size(10.5).text_color(t.dim)
      .child(h_flex().gap(5).items_center().child(kbd(t, "Enter")).child("send"))
      .child(h_flex().gap(5).items_center().child(kbd(t, "/")).child("commands"))
      .child(h_flex().gap(5).items_center().child(kbd(t, "Alt + V")).child("voice"))
      .child(h_flex().gap(5).items_center().child(kbd(t, "Ctrl + /")).child("shortcuts")));
    return h_flex().flex_none().w_full().justify_center().px(16).pt(10).pb(10).border_t(1).border_color(t.border)
      .bg(t.chrome).child(area);
  }

  inputRow(t) {
    const working = Boolean(this.working());
    const ready = Boolean(this.input.value().trim()) && !working;
    const round = (id, glyph, tip, style, onClick) => style(h_flex().id(id).size(34).flex_none().items_center()
      .justify_center().rounded_full().cursor_pointer().tooltip(tip).on_click((_e, cx) => { onClick(cx); cx.notify(); })
      .child(icon(glyph, 16)));
    const action = working
      ? round("chat-stop", "stop", "Stop the reply (Esc)", (el) => el.bg(t.solid).text_color(t.solid_foreground), (cx) => this.stop(cx))
      : round("chat-send", "send", "Send (Enter)", (el) => ready ? el.bg(t.solid).text_color(t.solid_foreground)
        : el.bg(t.hover).text_color(t.dim), (cx) => this.send(this.input.value(), cx));
    return h_flex().w_full().h(46).pl(6).pr(6).gap(6).items_center().rounded(23).border_1().border_color(t.input)
      .bg(t.background)
      .child(round("chat-mic", "mic", "Voice mode (Alt V): a demo, nothing is recorded",
        (el) => el.text_color(t.dim).hover((s) => s.bg(t.hover).text_color(t.foreground)), (cx) => this.startVoice(cx)))
      .child(div().flex_1().min_w(0).cursor_text().child(Input.new(this.input).w_full().text_size(13.5).text_color(t.foreground)))
      .child(action);
  }

  voiceBar(t) {
    const bars = h_flex().h(28).gap(3).items_center();
    for (let n = 0; n < 28; n++) {
      const peak = 8 + ((n * 37) % 19);
      bars.child(div().w(3).rounded(2).bg(t.accent).h(4).loop("height", { from: 4, to: peak, period: 420 + ((n * 53) % 480) }));
    }
    const heard = this.voice.heard;
    return v_flex().w_full().gap(8).p(12).rounded(18).border_1().border_color(t.accent).bg(t.background)
      .child(h_flex().gap(10).items_center()
        .child(div().size(9).rounded_full().bg(t.blocked).loop("opacity", { from: 0.25, to: 1, period: 1100 }))
        .child(div().text_size(12.5).font_medium().child(heard ? "Listening…" : "Listening… say something"))
        .child(div().flex_1().text_size(11).text_color(t.dim).child("Demo: nothing is recorded"))
        .child(this.iconButton(t, "voice-cancel", "x", "Leave voice mode (Esc)", (cx) => this.endVoice(false, cx)))
        .child(h_flex().id("voice-send").h(30).px(12).gap(6).items_center().rounded(15).cursor_pointer()
          .bg(t.solid).text_color(t.solid_foreground).text_size(12).tooltip("Send what was heard (Alt V)")
          .on_click((_e, cx) => this.endVoice(true, cx)).child(icon("send", 13)).child("Send")))
      .child(h_flex().justify_center().child(bars))
      .child(div().min_h(20).text_size(13.5).text_color(heard ? t.foreground : t.dim).text_center()
        .child(heard || " "));
  }

  // --- the team panel: who talks to whom, played live (demo traffic) -------------------------------

  teamPanel(t, wide) {
    const feed = v_flex().px(14).pb(12);
    this.feed.forEach((m, n) => feed.child(div().when(n > 0, (el) => el.border_t(1).border_color(t.border))
      .child(trafficRow(t, m, `feed-${m.n}`, ago(m.at)))));
    const w = wide ? PANEL - 28 : Math.min(this.width - 28, 520);
    return v_flex().flex_none().h_full().min_h(0).when(wide, (el) => el.w(PANEL).border_l(1).border_color(t.border))
      .when(!wide, (el) => el.flex_1()).bg(t.chrome)
      .child(h_flex().h(40).px(14).gap(8).items_center().border_b(1).border_color(t.border)
        .child(div().text_color(t.dim).child(icon("users", 14)))
        .child(div().flex_1().text_size(12.5).font_medium().child("Team on the hub"))
        .child(div().text_size(10.5).text_color(t.dim).child("demo traffic"))
        .child(this.iconButton(t, "team-close", "x", "Close the panel (Alt T)", (cx) => this.togglePanel(cx))))
      .child(v_flex().id("team-scroll").flex_1().min_h(0).overflow_y_scroll()
        .child(h_flex().justify_center().py(12).child(teamGraph(t, w, 230, "panel", this.flow)))
        .child(div().px(14).pb(2).text_size(11).font_medium().text_color(t.dim).child("Latest messages"))
        .child(feed));
  }
}
