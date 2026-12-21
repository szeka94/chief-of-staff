// Chat: the owner's conversations with the manager and each initiative manager, in Herdr, without a
// terminal (docs/design/chat.md). A second face of each agent's own session, not a new messaging
// system.
//
// One view, two sources:
//   live.js   (the default) the real threads, read from each agent's session through the chat CLI
//             (core/bin/chat.py): the thread list, the timeline with its tool trace, hub rows and
//             `show` blocks, the Attention cards it raised, the composer (typed into the agent's
//             terminal as the owner's message), and a side panel with the team, the inbox and the
//             hub's traffic. Off unless the home's manager.toml has [chat] enabled = true; it never
//             shows made-up data: what is missing is said in one sentence.
//   demo.js   props {source: "demo"}: the scripted preview (the demo tour's button), labelled as a
//             demo. Every reply is canned; nothing is sent anywhere.
// blocks.js draws what both show: traces, charts, tables, files, decision cards, the team.
//
// Docked: each thread's space has a tab whose only pane is this mod, with props {thread: <id>}
// (`core/bin/chat.py dock`, run when the manager or an initiative manager starts). It shows that
// thread only; Open terminal selects the agent's own tab beside it. Without a thread it lists every
// thread. The scripted one opens with props, through openOverlay({mod: "chat", props: {source:
// "demo"}, kind: "window", key: "chat"}). Its icons are found under mods/chat, so link it by that
// name (core/bin/chat.py install-mod).
import { View, div, image } from "gpui-kit";
import { v_flex, h_flex, TextareaState, Textarea, ScrollHandle } from "gpui-base";
import { props, theme, closeOverlay, checking, pickFolder, exec, window, focused, spaces, panes, shared, nextCommand } from "herdr";
import { writeFile, exists } from "fs/promises";
import { platform } from "os";
import { SUGGESTIONS, Scripted } from "./demo.js";
import { Live } from "./live.js";
import { BLOCKS, icon, markdown, linkActions, trace, teamGraph, trafficRow, kbd, pill, initiativeColor, decision, viewFile } from "./blocks.js";

const COLUMN = 760;             // the conversation's widest, so a full-screen window still reads well
const PANEL = 330;              // the side panel's width
const WIDE = 820;               // narrower than this, the side panel takes the whole window
const LIST = 640;               // this wide or more, the threads are a column; narrower, a row of chips
const CONTEXT = "Chat";
const PREVIEW_LINES = 4;        // a hub message shows this many lines of its body until it is opened…
const PREVIEW_CHARS = 320;      // …and at most this much of them
const KEYS = [
  ["ctrl-i", "voice"], ["alt-t", "team"], ["ctrl-e", "traces"], ["ctrl-l", "clear"], ["ctrl-/", "keys"],
  ["escape", "escape"],
];
// The composer's list of what the thread's agent can run (its commands and skills, from chat.py
// slash): its keys are bound only inside the box while the list is open, so they win over the
// box's own (a later binding at the same depth wins) and leave them alone otherwise.
const PICKER = "ChatPicker";
const PICK_KEYS = [["up", "up"], ["down", "down"], ["tab", "complete"], ["escape", "close"]];
const PICK_SHOWN = 8;           // rows of the list shown at once
const STATUS = { working: "working", blocked: "blocked", idle: "idle", done: "done", unknown: "unknown" };

// True when `after` is `before` with one line break (and the indent after it) put in somewhere.
function newline(before, after) {
  if (after.length <= before.length) return false;
  let p = 0;
  while (p < before.length && before[p] === after[p]) p++;
  const rest = before.length - p;
  return after.slice(after.length - rest) === before.slice(p) && /^\n[ \t]*$/.test(after.slice(p, after.length - rest));
}

// The first lines of a message's body, cut at a word with "…", and whether there is more than that.
function preview(body) {
  let text = body.split("\n").slice(0, PREVIEW_LINES).join("\n");
  if (text.length > PREVIEW_CHARS) text = text.slice(0, PREVIEW_CHARS).replace(/\s+\S*$/, "");
  return text.length < body.length ? { text: `${text.trimEnd()}…`, more: true } : { text: body, more: false };
}

function clock(ms) {
  if (!ms) return "";
  const d = new Date(ms);
  return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
}

function ago(ms) {
  if (!ms) return "";
  const s = Math.round((Date.now() - ms) / 1000);
  return s < 5 ? "now" : s < 60 ? `${s}s` : s < 3600 ? `${Math.floor(s / 60)}m` : `${Math.floor(s / 3600)}h`;
}

const FACE = "space-view.face";   // core/herdr/space-view: {space, face} of the space on screen
const TEAM = "space-view.team";   // core/herdr/space-view: {thread, n}, its team button over this chat
const END_SLACK = 24;   // px from the log's end that still count as at the end (follow)

export default class Chat extends View {
  init(_props, cx) {
    const p = props() || {};
    if (typeof p.linkUrl === "string" && p.overlay) {
      this.linkMenu = { url: p.linkUrl, overlay: p.overlay };
      return;
    }
    this.overlay = p.overlay || null;      // set when it is a floating window (the demo's)
    this.pinned = typeof p.thread === "string" && p.thread ? p.thread : null;   // docked: this thread only
    this.dockTab = p.dockTab;
    this.dockSpace = p.dockSpace;
    this.face = Boolean(p.face && this.pinned);   // the chat face of its space's view (core/herdr/space-view)
    this.teamN = this.face ? shared(TEAM)?.n : undefined;   // a press before this copy started isn't for it
    this.source = p.source === "demo" ? new Scripted(this) : new Live(this);
    this.panel = false;         // the side panel: the team (and, live, the inbox and the traffic)
    this.width = 0;
    this.scroll = ScrollHandle.new();
    this.unseen = false;      // something came in while the owner was scrolled up (follow)
    // The composer grows with what is typed, one line to eight, then scrolls inside.
    this.input = TextareaState.new({ placeholder: this.source.placeholder, rows: 1 });
    this.input.set_auto_grow(1, 8);
    this.paneKeys = cx.focus_handle();
    this.input.on("focus", () => {
      this.inComposer = true;
      this.watchFront?.cancel();
      this.watchFront = null;
    });
    this.input.on("blur", (_e, cx) => {
      this.inComposer = false;
      // Herdr retains hidden views without rendering them. While the reply owns the keyboard,
      // watch for leaving the tab so a return can still focus the composer.
      if (this.pinned && this.shown && !this.watchFront) {
        this.watchFront = cx.timer.every(40, () => {
          if (this.isFront()) return;
          this.shown = false;
          this.watchFront?.cancel();
          this.watchFront = null;
        });
      }
    });
    this.typed = { before: "", now: "", at: 0 };   // the last edit, so Enter can tell its own newline
    // Hidden mod panes are retained but are not rendered on the way out of a tab: check once at once,
    // and the blur watch above keeps checking while the reply owns the keyboard.
    this.input.on("blur", (_e, cx) => cx.timer.after(0, () => {
      if (!this.isFront()) this.shown = false;
    }));
    this.input.on("submit", (e, cx) => this.pressEnter(e, cx));
    this.input.on("change", (_e, cx) => {   // the Send button and the command list follow it
      this.typed = { before: this.typed.now, now: this.input.value(), at: Date.now() };
      this.typing(cx);
      cx.notify();
    });
    this.pick = { n: 0, closed: null };   // the list's highlighted row, and the text Esc closed it at
    this.input.on("paste_other", (_e, cx) => this.source.pasteImage?.(cx));   // Ctrl+V found no text: an image?
    this.images = [];           // what the composer will send with the text: {path, image} (chat.py image)
    if (checking()) return;
    this.bind(cx);
    if (this.pinned && !this.face) cx.spawn(async (cx) => {
      for (;;) {
        const command = await nextCommand();
        if (command === "focus" && !this.linkMenu && !this.source.voice && !this.source.problem)
          this.input.focus();
      }
    });
    if (!this.pinned && !p.nativeManager) cx.timer.after(0, () => this.input.focus());
    this.source.start(cx);
  }

  // Enter sends, Shift+Enter starts a new line. A textarea may put the newline in itself before it
  // reports the key (the edit just before, within the same keypress): Enter takes it out again,
  // Shift+Enter keeps it, and adds one when the textarea didn't.
  pressEnter(e, cx) {
    const now = this.input.value();
    const t = this.typed;
    const own = t.now === now && Date.now() - t.at < 100 && newline(t.before, now);
    if (e?.shift) {
      if (!own) this.input.replace("\n");
      cx.notify();
      return;
    }
    if (own) this.input.set_value(t.before);
    const text = own ? t.before : now;
    // With the list open, Enter completes the highlighted name; on a name already complete it sends.
    const hits = this.picks(text);
    const c = hits?.[Math.min(this.pick.n, hits.length - 1)];
    if (c && c.name !== text.trim()) {
      this.complete(c);
      cx.notify();
      return;
    }
    this.source.submit(text, cx);
  }

  // --- the list of commands and skills ("/" in the composer) -----------------------------------------

  // A box that starts holding "/" asks the source again for the list (the last one shows meanwhile);
  // an edit moves the highlight back to the top.
  typing(cx) {
    const { before, now } = this.typed;
    if (now.startsWith("/") && !before.startsWith("/")) this.source.loadSlash?.(cx);
    if (!now.startsWith("/")) this.pick.closed = null;
    if (now !== before) this.pick.n = 0;
  }

  // The list's rows while the box holds only "/" and a name being typed, until Esc: names that start
  // with what was typed, then names that hold it (a plugin's skill by its own name). Null: closed.
  picks(text = this.input.value()) {
    const typed = /^\/(\S*)$/.exec(text);
    if (!typed || this.source.voice || text === this.pick.closed) return null;
    const q = typed[1].toLowerCase();
    const starts = [], holds = [];
    for (const c of this.source.slashList?.() || []) {
      const name = c.name.slice(1).toLowerCase();
      if (name.startsWith(q)) starts.push(c);
      else if (q && name.includes(q)) holds.push(c);
    }
    const hits = starts.concat(holds);
    return hits.length ? hits : null;
  }

  // The name in the box with a space after it, for an argument or Enter; the list closes. The box's
  // text is selected and replaced, as typing would, so the cursor ends after it (set_value leaves
  // it at the start).
  complete(c) {
    const text = `${c.name} `;
    this.input.set_selected_range({ start: 0, end: this.input.value().length });
    this.input.replace(text);
    this.typed = { before: this.typed.now, now: this.input.value(), at: Date.now() };
    this.pick.n = 0;
    this.input.focus();
  }

  pickKey(name, cx) {
    const hits = this.picks();
    if (!hits) return;
    const n = Math.min(this.pick.n, hits.length - 1);
    if (name === "up") this.pick.n = (n - 1 + hits.length) % hits.length;
    else if (name === "down") this.pick.n = (n + 1) % hits.length;
    else if (name === "complete") this.complete(hits[n]);
    else if (name === "close") this.pick.closed = this.input.value();
    cx.notify();
  }

  pickList(hits, t) {
    const n = Math.min(this.pick.n, hits.length - 1);
    const first = Math.max(0, Math.min(n - PICK_SHOWN + 1, hits.length - PICK_SHOWN));
    const menu = v_flex().id("chat-picker").p(4).rounded(10).border_1().border_color(t.border).bg(t.surface);
    hits.slice(first, first + PICK_SHOWN).forEach((c, k) => {
      const on = first + k === n;
      menu.child(h_flex().id(`pick-${c.name}`).h(30).px(10).gap(10).items_center().rounded(6).cursor_pointer()
        .when(on, (el) => el.bg(t.hover)).hover((st) => st.bg(t.hover))
        .on_click((_e, cx) => { this.complete(c); cx.notify(); })
        .child(div().flex_none().max_w(280).truncate().text_size(12.5).font_medium()
          .text_color(on ? t.foreground : t.accent).child(c.name))
        .child(div().flex_1().min_w(0).truncate().text_size(12).text_color(t.muted).child(c.about))
        .when(c.kind === "skill", (el) => el.child(div().flex_none().text_size(10.5).text_color(t.dim).child("skill"))));
    });
    const more = hits.length - PICK_SHOWN;
    return menu.child(h_flex().px(10).pt(4).pb(2).gap(12).text_size(10.5).text_color(t.dim)
      .child(div().flex_1().child("↑ ↓ move · Tab or Enter completes · Esc closes"))
      .when(more > 0, (el) => el.child(div().child(`${more} more: keep typing`))));
  }

  // The shortcuts, while the keyboard is in this view, and the list's, in the box while it is open.
  // One bad chord leaves the others bound.
  bind(cx) {
    const keys = [...KEYS.map(([keystroke, name]) => ({ keystroke, action: `chat_${name}`, context: CONTEXT })),
      ...PICK_KEYS.map(([keystroke, name]) => ({ keystroke, action: `chat_pick_${name}`, context: `${PICKER} > Input` }))];
    for (const key of keys) {
      try { cx.bind_keys([key]); } catch { /* skipped */ }
    }
  }

  action(name, cx) {
    const s = this.source;
    if (name === "escape" && this.cardField) this.leaveCard(cx);
    else if (name === "team") this.togglePanel(cx);
    else if (name === "traces") {
      const traced = s.rows().filter((m) => m.trace?.steps.length);
      const open = !traced.some((m) => m.trace.open);
      for (const m of traced) m.trace.open = open;
    } else if (name === "voice" && (s.demo || s.voiceOn?.())) s.voice ? s.endVoice(true, cx) : s.startVoice(cx);
    else if (name === "escape" && s.voice) s.endVoice(false, cx);
    else if (!s.demo) return;
    else if (name === "clear") s.clear(cx);
    else if (name === "keys") s.submit("/keys", cx);
    else if (name === "escape" && s.working()) s.stop(cx);
    cx.notify();
  }

  visible() {
    return window()?.visible !== false;
  }

  // Keep the newest row in view, but only while the owner is at the end of the log: scrolled up to
  // read, their place stays and the "New messages" pill says something came. `force` (their own
  // send, another thread picked, the pill clicked) goes to the end whatever.
  follow(force = false) {
    if (!force && !this.atEnd()) { this.unseen = true; return; }
    this.unseen = false;
    const n = this.source.rows().length + this.source.cards().length;
    if (n) this.scroll.scroll_to_item(n);   // the end marker log() puts after the last row
  }

  // Whether the log shows its end, give or take END_SLACK px; before its first layout it does.
  atEnd() {
    try {
      const at = this.scroll.offset().y + this.scroll.viewport_size().height;
      const all = this.scroll.content_size().height;
      return !(all > 0) || at >= all - END_SLACK;
    } catch {
      return true;
    }
  }

  togglePanel(cx) {
    if (this.panel && this.source.work?.length) {
      this.lastWork = new Map(this.source.work.slice(0, 10).map((w) => [w.id, w.seq]));
    }
    this.panel = !this.panel;
    if (this.panel && this.source.demo && !this.source.feed.length) this.source.play(cx);
    if (this.panel && !this.source.demo) this.source.loadTraffic(cx);
    cx.notify();
  }

  // --- what the blocks' buttons do ------------------------------------------------------------------

  copy(b, cx) {
    cx.write_to_clipboard(b.content ?? b.path ?? b.text ?? "");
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

  opener() {
    return platform() === "darwin" ? "open" : "xdg-open";
  }

  openFile(b) {
    exec(this.opener(), [b.saved]).catch(() => {});
  }

  // A file an agent pointed at: its folder opens, never the file itself.
  openFolder(path) {
    exec(this.opener(), [path.slice(0, path.lastIndexOf("/")) || "/"]).catch(() => {});
  }

  answer(b, option, cx) {
    this.source.answer(b, option, cx);
  }

  // --- drawing -------------------------------------------------------------------------------------

  // A docked chat puts the keyboard in its composer each time it comes to the front: in a space's view,
  // when the header (core/herdr/space-view) shows its chat face; docked as a tab, when its tab is shown.
  // focused(), spaces(), panes() and shared() are live: reading them here re-renders on a switch.
  isFront() {
    if (!this.pinned || checking() || window()?.active === false) return false;
    const f = focused();
    if (!f) return false;
    const all = spaces();
    if (this.dockTab && this.dockSpace) {
      const dock = all.find((sp) => sp.id === this.dockSpace);
      return Boolean(dock?.tabs.some((tb) => tb.id === f.tab && tb.name === this.dockTab)
        && panes().some((p) => p.pane === f.pane && p.mod === "chat"));
    }
    const th = (this.source.list || []).find((x) => x.id === this.pinned);
    const space = th ? all.find((sp) => th.space_id ? sp.id === th.space_id : sp.name === th.space) : null;
    if (!space || (f.space !== space.id && f.space !== space.name)) return false;
    const front = shared(FACE);
    return this.face ? front?.space === space.name && front?.face === "chat"
      : panes().some((p) => p.pane === f.pane && p.mod === "chat");
  }

  autoFocus(cx) {
    const shown = this.canType() && this.isFront();
    if (shown && !this.shown) cx.timer.after(0, () => {
      if (this.isFront() && this.canType()) this.input.focus();
    });
    this.shown = shown;
  }

  // In a view the team button is in the row over the chat (core/herdr/space-view): a press opens the panel.
  teamPressed(cx) {
    const press = this.face ? shared(TEAM) : null;
    if (!press || press.thread !== this.pinned || press.n === this.teamN) return;
    this.teamN = press.n;
    this.togglePanel(cx);
  }

  canType() {
    return !this.source.voice && !this.source.problem && (this.source.demo || !this.source.connecting)
      && (!this.panel || this.width >= WIDE);
  }

  // Keys that reach the pane with no box of its own taking them go to the composer. A card's box
  // keeps its own (live.js field): Esc there goes back to the composer, and the rest are its.
  typeInComposer(event, cx) {
    if (this.cardField && !this.source.openField?.(this.cardField)) this.cardField = null;   // its card went
    if (this.cardField) {
      if (event.keystroke === "escape") this.leaveCard(cx);
      return;
    }
    const { control, alt, platform, function: fn } = event.modifiers;
    const text = event.key_char;
    if (this.inComposer || !this.canType() || control || alt || platform || fn
      || !text || /[\u0000-\u001f\u007f]/u.test(text)) return;
    // The native text input did not receive this key. Insert it once at the saved selection.
    this.input.focus();
    this.input.replace(text);
    cx.stop_propagation();
  }

  leaveCard(cx) {
    this.cardField = null;
    this.input.focus();
    cx.stop_propagation();
    cx.notify();
  }

  render(cx) {
    const t = theme();
    if (this.linkMenu) return linkActions(this.linkMenu, t);
    this.autoFocus(cx);
    let root = v_flex().id("chat").size_full().min_h(0).bg(t.background).text_color(t.foreground)
      .text_size(13.5).key_context(CONTEXT)
      .when(!this.overlay, (el) => el.track_focus(this.paneKeys)
        .on_key_down((event, cx) => this.typeInComposer(event, cx)))
      .on_size_change((size) => { this.width = size.width; })
      .when(!this.face, (el) => el.child(this.header(t)));   // in a view, the row over it is the header
    this.teamPressed(cx);
    for (const [, name] of KEYS) root = root.on_action(`chat_${name}`, (_e, cx) => this.action(name, cx));
    for (const [, name] of PICK_KEYS) root = root.on_action(`chat_pick_${name}`, (_e, cx) => this.pickKey(name, cx));
    const s = this.source;
    if (s.problem || (!s.demo && s.connecting)) {
      return root.child(v_flex().flex_1().min_h(0).items_center().justify_center().px(32)
        .child(div().id("chat-problem").max_w(520).text_center().text_size(13.5).line_height("21px")
          .text_color(s.problem ? t.foreground : t.dim).child(s.problem || "Connecting…")));
    }
    const wide = this.width >= WIDE;
    const many = s.threads().length > 0 && !this.pinned;
    const list = many && this.width >= LIST && (!this.panel || wide);
    // Let TextView see the press in docked chat. A floating preview treats the same
    // press as a window drag, so keep its body from dragging the window.
    const body = h_flex().flex_1().min_h(0).items_start()
      .when(Boolean(this.overlay), (el) => el.on_mouse_down("left", (_e, cx) => cx.stop_propagation()));
    if (list) body.child(this.threadList(t));
    if (!this.panel || wide) {
      body.child(v_flex().flex_1().min_w(0).h_full()
        .when(many && !list, (el) => el.child(this.threadChips(t)))
        .child(this.banner(t)).child(this.logArea(t, cx)).child(this.composer(t)));
    }
    if (this.panel) body.child(this.sidePanel(t, wide));
    return root.child(body);
  }

  iconButton(t, id, glyph, tip, onClick, on = false) {
    return h_flex().id(id).size(30).flex_none().items_center().justify_center().rounded(7).cursor_pointer()
      .text_color(on ? t.accent : t.dim).when(on, (el) => el.bg(t.hover))
      .hover((s) => s.bg(t.hover).text_color(t.foreground)).tooltip(tip)
      .on_mouse_down("left", (_e, cx) => cx.stop_propagation())
      .on_click((_e, cx) => { onClick(cx); cx.notify(); }).child(icon(glyph, 16));
  }

  header(t) {
    const s = this.source;
    return h_flex().flex_none().h(54).px(16).gap(6).items_center().bg(t.chrome).border_b(1).border_color(t.border)
      .child(div().flex_none().size(28).rounded_full().bg(t.accent).flex().items_center().justify_center()
        .text_color(t.accent_foreground).child(icon("spark", 15)))
      .child(v_flex().flex_1().min_w(0).pl(4)
        .child(div().text_size(14).font_semibold().truncate().child(s.title()))
        .child(div().text_size(11.5).text_color(t.dim).truncate().child(s.subtitle())))
      .when(Boolean(!s.demo && s.terminal?.()), (el) => el.child(this.iconButton(t, "chat-terminal", "terminal",
        "Terminal (Ctrl `): the agent's own tab, for its prompts and dialogs. Ctrl ` or the chat tab comes back",
        (cx) => s.terminal()(cx))))
      .when(!s.problem, (el) => el.child(this.iconButton(t, "chat-team", "users",
        s.demo ? "The team on the hub (Alt T)" : "The team, the inbox and the hub's traffic (Alt T)",
        (cx) => this.togglePanel(cx), this.panel)))
      .when(s.demo, (el) => el.child(this.iconButton(t, "chat-keys", "keyboard", "Keyboard shortcuts (Ctrl /)",
        (cx) => s.submit("/keys", cx))))
      .when(s.demo && s.rows().length > 0, (el) => el.child(this.iconButton(t, "chat-clear", "x",
        "New conversation (Ctrl L)", (cx) => s.clear(cx))))
      .when(Boolean(this.overlay), (el) => el.child(div().w(1).h(20).mx(4).bg(t.border))
        .child(this.iconButton(t, "chat-close", "x",
          s.demo ? "Close the window (the conversation is not kept)" : "Close the window",
          () => closeOverlay(this.overlay))));
  }

  // --- the threads: the manager and each initiative manager ----------------------------------------

  statusColor(th, t) {
    return th.running ? t[STATUS[th.status] || "unknown"] : t.dim;
  }

  threadList(t) {
    const col = v_flex().id("chat-threads").flex_none().w(200).h_full().py(8).gap(2).bg(t.chrome)
      .border_r(1).border_color(t.border).overflow_y_scroll();
    for (const th of this.source.threads()) {
      const on = th.id === this.source.selected;
      col.child(h_flex().id(`thread-${th.id}`).mx(8).h(40).px(10).gap(8).items_center().rounded(8).cursor_pointer()
        .when(on, (el) => el.bg(t.selected)).hover((s) => s.bg(t.hover))
        .on_click((_e, cx) => { this.source.select(th.id, cx); cx.notify(); })
        .child(div().flex_none().size(8).rounded_full().when(th.running, (el) => el.bg(this.statusColor(th, t)))
          .when(!th.running, (el) => el.border_1().border_color(t.dim)))
        .child(v_flex().flex_1().min_w(0)
          .child(div().truncate().text_size(12.5).font_medium().child(th.title))
          .child(div().truncate().text_size(10.5).text_color(t.dim).child(th.running ? (th.status || "running") : "not running")))
        .when(th.open > 0, (el) => el.child(pill(t, String(th.open), t.blocked).tooltip("Open Attention items it raised"))));
    }
    return col;
  }

  threadChips(t) {
    const row = h_flex().id("chat-thread-chips").flex_none().w_full().px(12).py(8).gap(6).flex_wrap()
      .border_b(1).border_color(t.border).bg(t.chrome);
    for (const th of this.source.threads()) {
      const on = th.id === this.source.selected;
      row.child(h_flex().id(`thread-${th.id}`).h(26).px(10).gap(6).items_center().rounded(13).border_1()
        .border_color(on ? t.accent : t.border).cursor_pointer().text_size(12)
        .on_click((_e, cx) => { this.source.select(th.id, cx); cx.notify(); })
        .child(div().size(7).rounded_full().bg(this.statusColor(th, t))).child(th.title)
        .when(th.open > 0, (el) => el.child(div().text_color(t.blocked).child(String(th.open)))));
    }
    return row;
  }

  // What the owner must know about the thread shown: not running, waiting on a prompt, unreadable.
  banner(t) {
    const b = this.source.banner();
    if (!b) return div();
    return h_flex().id("chat-banner").flex_none().w_full().px(16).py(8).gap(10).items_center()
      .bg(b.error ? `${t.blocked}22` : t.surface).border_b(1).border_color(t.border)
      .child(div().flex_1().min_w(0).text_size(12.5).text_color(b.error ? t.blocked : t.foreground).child(b.text))
      .when(Boolean(b.button), (el) => el.child(h_flex().id(b.button.id).flex_none().h(28).px(10).items_center()
        .rounded(7).bg(t.solid).text_color(t.solid_foreground).text_size(12).cursor_pointer()
        .on_click(() => b.button.click()).child(b.button.label)));
  }

  // --- the timeline ----------------------------------------------------------------------------------

  // Rows that arrive while the log is shown fade and slide in: drawn once at opacity 0, a few px low,
  // then at rest on the next frame, and the native transition does the rest (no timer per frame).
  // A thread's history, read when it is opened, is just there.
  entering(rows, cards, cx) {
    const ids = rows.map((m) => `msg-${m.id}`).concat(cards.map((c) => `card-${c.id}`));
    const key = this.source.selected ?? "";
    if (this.seenFor !== key || !this.seen) {
      if (!this.source.loaded()) return new Set();
      this.seen = new Set(ids);
      this.seenFor = key;
      return new Set();
    }
    const fresh = new Set(ids.filter((id) => !this.seen.has(id)));
    if (fresh.size) {
      for (const id of fresh) this.seen.add(id);
      if (cx?.timer) cx.timer.after(16, (cx) => cx.notify());
    }
    return fresh;
  }

  enter(el, fresh) {
    const ease = { duration: 260, easing: "ease-out" };
    return el.relative().top(fresh ? 10 : 0).opacity(fresh ? 0 : 1)
      .transition("opacity", ease).transition("top", ease);
  }

  // The log, and over its foot the "New messages" pill while something came in out of view; scrolled
  // back to the end by hand, the pill goes (the wheel redraws, so the end is checked again).
  logArea(t, cx) {
    if (this.unseen && this.atEnd()) this.unseen = false;
    return v_flex().relative().flex_1().min_h(0).w_full()
      .on_scroll_wheel((_e, cx) => { if (this.unseen) cx.notify(); })
      .child(this.log(t, cx))
      .when(Boolean(this.unseen), (el) => el.child(h_flex().absolute().bottom(12).left(0).w_full().justify_center()
        .child(h_flex().id("chat-new-messages").h(28).px(12).gap(6).items_center().rounded_full().cursor_pointer()
          .bg(t.accent).text_color(t.accent_foreground).text_size(12).font_medium().shadow_md()
          .hover((s) => s.opacity(0.9))
          .on_mouse_down("left", (_e, cx) => cx.stop_propagation())
          .on_click((_e, cx) => { this.follow(true); cx.notify(); })
          .child("New messages").child(icon("chevron-down", 13)))));
  }

  log(t, cx) {
    const list = v_flex().id("chat-log").flex_1().min_h(0).w_full().px(16).py(18).gap(18).items_center()
      .overflow_y_scroll().track_scroll(this.scroll);
    const rows = this.source.rows(), cards = this.source.cards();
    if (!rows.length && !cards.length) {
      if (this.source.demo) return list.justify_center().child(this.welcome(t));
      return list.justify_center().child(div().text_size(12.5).text_color(t.dim)
        .child(this.source.loaded() ? "Nothing in this session yet." : "Reading…"));
    }
    const fresh = this.entering(rows, cards, cx);
    // An item the agent already placed in a reply (`show`) is drawn there, with its buttons, not twice.
    const shown = new Set(rows.flatMap((m) => (m.blocks || []).filter((b) => b.type === "attention").map((b) => b.id)));
    // The rest stand at their raise time (the source gives them oldest first): before the first row
    // that began after it, so one raised during a reply comes after that reply. One with no time
    // goes last.
    const due = cards.filter((c) => !shown.has(c.id)).map((c) => ({ c, at: Date.parse(c.created || c.updated || "") || 0 }));
    const timed = due.filter((d) => d.at).sort((a, b) => a.at - b.at);
    const place = (c) => list.child(this.enter(v_flex().id(`card-${c.id}`).w_full().max_w(COLUMN)
      .child(decision(this, c, t, `card-${c.id}`)), fresh.has(`card-${c.id}`)));
    let n = 0;
    for (const m of rows) {
      const began = m.began || m.at;
      while (began && n < timed.length && timed[n].at < began) place(timed[n++].c);
      list.child(this.enter(this.row(m, t), fresh.has(`msg-${m.id}`)));
    }
    for (const d of timed.slice(n).concat(due.filter((d) => !d.at))) place(d.c);
    // The end of the log, for follow(): a row that is partly on screen (a reply still growing) isn't
    // scrolled to, so the newest content is reached through this marker below it.
    return list.child(div().id("chat-end").w_full().h(1));
  }

  row(m, t) {
    if (m.from === "you") return this.mine(m, t);
    if (m.from === "agent" || m.from === "out") return this.hub(m, t);
    if (m.from === "notice") return this.notice(m, t);
    return this.theirs(m, t);
  }

  // A notice: the session's own events (a compaction) centred; one the harness wrote into the
  // conversation (a task ended, a terminal exited) a quiet line with its time, opened for details.
  notice(m, t) {
    if (!m.kind) {
      return div().id(`msg-${m.id}`).w_full().max_w(COLUMN).text_center().text_size(11.5).text_color(t.dim).child(m.text);
    }
    return v_flex().id(`msg-${m.id}`).w_full().max_w(COLUMN).gap(3).pl(34).text_size(11.5).text_color(t.dim)
      .child(h_flex().id(`notice-${m.id}`).gap(7).items_center()
        .when(Boolean(m.detail), (el) => el.cursor_pointer().hover((s) => s.text_color(t.muted))
          .on_click((_e, cx) => { m.open = !m.open; cx.notify(); }))
        .child(icon(m.detail ? (m.open ? "chevron-down" : "chevron-right") : "tool", 11))
        .child(div().flex_1().min_w(0).truncate().child(m.text))
        .child(div().flex_none().text_size(10.5).child(clock(m.at))))
      .when(Boolean(m.detail && m.open), (el) => el.child(div().pl(18).text_size(11).line_height("17px")
        .text_color(t.muted).child(m.detail)));
  }

  welcome(t) {
    const chips = h_flex().flex_wrap().justify_center().gap(8).pt(10).max_w(560);
    SUGGESTIONS.forEach((s, n) => chips.child(div().id(`chat-suggest-${n}`).h(32).px(13).flex().items_center()
      .rounded(16).border_1().border_color(t.border).bg(t.surface).text_size(12.5).text_color(t.muted).cursor_pointer()
      .hover((st) => st.bg(t.hover).text_color(t.foreground))
      .on_click((_e, cx) => { this.source.submit(s.text, cx); cx.notify(); })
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
    const pulse = (el) => el.transition("opacity", { duration: 300, easing: "ease-out" })
      .when(m.pending && !m.lost, (e) => e.loop("opacity", { from: 0.4, to: 0.75, period: 1400 }))
      .when(Boolean(m.lost), (e) => e.opacity(0.55));
    let status = "";
    if (m.sending) status = m.held ? "held · unfinished draft in the terminal" : "sending";
    else if (m.pending) status = "waiting for the agent";
    return v_flex().id(`msg-${m.id}`).w_full().max_w(COLUMN).gap(4).items_end()
      .when(Boolean(m.images?.length), (el) => el.child(pulse(this.pictures(m, t))))
      .when(Boolean(m.text), (el) => el.child(pulse(div().max_w("80%").px(13).py(9).rounded(14).line_height("20px")
        .bg(t.accent).text_color(t.accent_foreground).child(m.text))))
      .child(m.lost ? this.lost(m, t)
        : div().text_size(10.5).text_color(t.dim).child(status ? `${clock(m.at)} · ${status}`
          : m.recorded ? `${clock(m.at)} · recorded` : clock(m.at)));
  }

  // A sent message the agent never took in: said so, with Resend (typed in again) and a dismiss.
  lost(m, t) {
    const s = this.source;
    return h_flex().gap(8).items_center().text_size(10.5)
      .child(div().text_color(t.blocked).child(m.failure || `${clock(m.at)} · receipt unconfirmed`))
      .child(h_flex().id(`resend-${m.id}`).h(20).px(8).gap(4).items_center().rounded(10).border_1().border_color(t.border)
        .text_color(t.foreground).cursor_pointer().hover((st) => st.bg(t.hover)).tooltip("Check the terminal first. Sending again could repeat the action.")
        .on_click((_e, cx) => { s.resend(m, cx); cx.notify(); }).child(icon("send", 11)).child("Resend"))
      .child(h_flex().id(`dismiss-${m.id}`).size(20).items_center().justify_center().rounded_full().text_color(t.dim)
        .cursor_pointer().hover((st) => st.bg(t.hover).text_color(t.foreground)).tooltip("Dismiss")
        .on_click((_e, cx) => { s.dismiss(m); cx.notify(); }).child(icon("x", 11)));
  }

  // A hub message, in or out: one card either way, in the other end's initiative colour. In (↓): from
  // its sender, under their initial. Out (↑, this agent's `send`, or a session it messaged or
  // started): to whom, under theirs in outline, saying so when it wasn't sent. Its title and first
  // lines; a long one opens to its whole body on a click and folds on another. A folded one (a
  // report, a session's "finished") shows only its title until opened.
  hub(m, t) {
    const out = m.from === "out";
    const who = this.source.describe(out ? { agent: m.to, team: m.team } : m);
    const color = initiativeColor(who.initiative, t);
    const title = String(m.title ?? "");
    const body = String(m.body ?? (m.title === undefined ? m.text ?? "" : ""));   // the demo's rows have only text
    const cut = preview(body);
    const opens = m.fold ? Boolean(body) : cut.more;
    const shown = m.fold ? (m.open ? body : "") : m.open ? body : cut.text;
    const toggle = (_e, cx) => { m.open = !m.open; cx.notify(); };
    const name = out ? `${m.kind === "started" ? "started" : "to"} ${who.name}` : who.name;
    const initial = div().flex_none().size(24).mt(1).rounded_full().flex().items_center().justify_center().text_size(11)
      .font_semibold().child((who.name[0] || "?").toUpperCase());
    return h_flex().id(`msg-${m.id}`).w_full().max_w(COLUMN).gap(10).items_start()
      .child(out ? initial.border_1().border_color(color).text_color(color) : initial.bg(color).text_color(t.background))
      .child(v_flex().flex_1().min_w(0).gap(5)
        .child(h_flex().gap(6).items_center().text_size(12)
          .child(div().id(`${out ? "sent" : "received"}-${m.id}`).flex_none().text_color(color)
            .tooltip(out ? "Sent by this agent" : "Received by this agent").child(icon(out ? "send" : "arrow-down", 11)))
          .child(div().font_semibold().text_color(color).child(name))
          .child(div().text_color(t.dim).child(who.role))
          .when(Boolean(m.kind) && !(out && m.team), (el) => el.child(pill(t, m.kind, color)))
          .when(Boolean(m.fresh), (el) => el.child(div().text_size(10.5).font_medium().text_color(color).child("new"))))
        .child(v_flex().id(`agent-text-${m.id}`).max_w("85%").gap(4).px(13).py(9).rounded(12).border_l(3)
          .border_color(color).bg(m.fresh ? `${color}2e` : out ? `${color}0d` : `${color}17`).line_height("20px")
          .when(opens, (el) => el.cursor_pointer().on_click(toggle))
          .when(Boolean(title) && !(m.fold && m.open), (el) => el.child(h_flex().gap(6).items_start()
            .when(Boolean(m.fold), (row) => row.child(div().mt(4).child(icon("chevron-right", 12))))
            .child(div().flex_1().min_w(0).font_semibold().child(title))))
          .when(Boolean(shown), (el) => el.child(div().text_color(t.foreground).child(shown))))
        .child(h_flex().gap(10).items_center().text_size(10.5).text_color(t.dim)
          .child(div().child(`${m.team ? "between sessions" : "via the hub"} · ${clock(m.at)}`))
          .when(Boolean(m.failed), (el) => el.child(div().text_color(t.blocked).child(m.failed)))
          .when(opens, (el) => el.child(h_flex().id(`more-${m.id}`).gap(3).items_center().cursor_pointer()
            .hover((s) => s.text_color(t.foreground)).on_click(toggle)
            .child(icon(m.open ? "chevron-down" : "chevron-right", 11)).child(m.open ? "Show less" : "Show all")))
          .when(this.source.demo && !out, (el) => el.child(div().id(`reply-${m.id}`).cursor_pointer()
            .hover((s) => s.text_color(t.foreground))
            .on_click((_e, cx) => { this.input.set_value(`@${m.agent} `); this.input.focus(); cx.notify(); })
            .child("Reply")))));
  }

  theirs(m, t) {
    const col = v_flex().flex_1().min_w(0).gap(10);
    if (m.trace?.steps.length) col.child(trace(this, m, t));
    m.blocks.forEach((b, n) => col.child(this.block(b, t, `b-${m.id}-${n}`)));
    if (m.status === "done") {
      col.child(h_flex().gap(8).items_center().text_size(10.5).text_color(t.dim)
        .child(div().child(`${this.source.demo ? "Demo reply · " : ""}${clock(m.at)}`))
        .when(Boolean(m.text), (el) => el.child(div().id(`copy-${m.id}`).flex().items_center().gap(4).cursor_pointer()
          .hover((s) => s.text_color(t.foreground)).on_click((_e, cx) => this.copy(m, cx))
          .child(icon(m.copied ? "check" : "copy", 11)).child(m.copied ? "Copied" : "Copy"))));
    } else if (!m.trace?.steps.length && !m.blocks.length) {
      col.child(div().text_color(t.dim).child("…"));
    }
    return h_flex().id(`msg-${m.id}`).w_full().max_w(COLUMN).gap(10).items_start()
      .child(div().flex_none().size(24).mt(1).rounded_full().bg(t.surface).border_1().border_color(t.border)
        .flex().items_center().justify_center().text_color(t.accent).child(icon("spark", 12)))
      .child(col);
  }

  // One block; one that can't be drawn says so, and the rest of the reply still shows.
  block(b, t, key) {
    try {
      if (b.type === "md") return markdown(key, b.text, t);
      if (BLOCKS[b.type]) return BLOCKS[b.type](this, b, t, key);
    } catch { /* below */ }
    return div().text_size(12).text_color(t.dim).child(`(a ${String(b?.type || "")} block this window can't draw)`);
  }

  // --- the composer ----------------------------------------------------------------------------------

  composer(t) {
    const s = this.source;
    const area = v_flex().w_full().max_w(COLUMN).gap(8);
    const hits = this.picks();
    if (hits) area.child(this.pickList(hits, t));
    if (s.note) {
      area.child(div().id("chat-note").text_size(12).text_color(s.note.error ? t.blocked : t.dim).child(s.note.text));
    }
    if (this.images.length) area.child(this.attachments(t));
    area.child(!s.voice ? this.inputRow(t, Boolean(hits)) : s.demo ? this.voiceBar(t) : this.recordingBar(t));
    if (s.demo) {
      area.child(h_flex().justify_center().gap(14).text_size(10.5).text_color(t.dim)
        .child(h_flex().gap(5).items_center().child(kbd(t, "Enter")).child("send"))
        .child(h_flex().gap(5).items_center().child(kbd(t, "/")).child("commands"))
        .child(h_flex().gap(5).items_center().child(kbd(t, "Ctrl + I")).child("voice"))
        .child(h_flex().gap(5).items_center().child(kbd(t, "Ctrl + /")).child("shortcuts")));
    } else if (s.hint()) {
      area.child(div().text_center().text_size(10.5).text_color(t.dim).child(s.hint()));
    }
    return h_flex().flex_none().w_full().justify_center().px(16).pt(10).pb(10).border_t(1).border_color(t.border)
      .bg(t.chrome).when(Boolean(s.dropImages), (el) => el.on_drop((e, cx) => s.dropImages(e.paths, cx)))
      .child(area);
  }

  // The images the next message carries, each with a button that takes it off.
  attachments(t) {
    const row = h_flex().id("chat-attachments").w_full().gap(8).flex_wrap();
    this.images.forEach((img, n) => row.child(div().id(`chat-attached-${n}`).relative().size(64).rounded(8)
      .overflow_hidden().border_1().border_color(t.border).bg(t.surface)
      .child(image(img.image).size(64))
      .child(h_flex().id(`chat-unattach-${n}`).absolute().top(3).right(3).size(18).items_center().justify_center()
        .rounded_full().bg(t.solid).text_color(t.solid_foreground).cursor_pointer().tooltip("Remove")
        .on_click((_e, cx) => { this.images.splice(n, 1); cx.notify(); }).child(icon("x", 11)))));
    return row;
  }

  // Images in a message: thumbnails of those this window kept (a click shows it large, in the doc
  // viewer beside the chat), else a chip for each.
  pictures(m, t) {
    const row = h_flex().gap(6).flex_wrap().justify_end();
    m.images.forEach((img, n) => {
      row.child(img.image ? div().id(`pic-${m.id}-${n}`).size(96).rounded(10).overflow_hidden().border_1().border_color(t.border)
        .when(Boolean(img.path), (el) => el.cursor_pointer().tooltip("Show it large")
          .hover((st) => st.border_color(t.accent)).on_click(() => viewFile(img.path, this)))
        .child(image(img.image).size(96))
        : h_flex().h(24).px(9).gap(5).items_center().rounded(12).bg(t.surface).border_1().border_color(t.border)
          .text_size(11.5).text_color(t.dim).child(icon("image", 12)).child("image"));
    });
    return row;
  }

  inputRow(t, picking) {
    const s = this.source;
    const working = s.demo && Boolean(s.working());
    const ready = Boolean(this.input.value().trim() || this.images.length) && s.canSend();
    const round = (id, glyph, tip, style, onClick) => style(h_flex().id(id).size(34).flex_none().items_center()
      .justify_center().rounded_full().cursor_pointer().tooltip(tip).on_click((_e, cx) => { onClick(cx); cx.notify(); })
      .child(icon(glyph, 16)));
    const action = working
      ? round("chat-stop", "stop", "Stop the reply (Esc)", (el) => el.bg(t.solid).text_color(t.solid_foreground), (cx) => s.stop(cx))
      : round("chat-send", "send", "Send (Enter)", (el) => ready ? el.bg(t.solid).text_color(t.solid_foreground)
        : el.bg(t.hover).text_color(t.dim), (cx) => s.submit(this.input.value(), cx));
    const mic = s.demo || Boolean(s.voiceOn?.());
    const quiet = (st) => st.text_color(t.dim).hover((h) => h.bg(t.hover).text_color(t.foreground));
    return h_flex().w_full().min_h(46).pl(mic ? 6 : 16).pr(6).py(5).gap(6).items_end().rounded(23).border_1().border_color(t.input)
      .bg(t.background)
      .when(mic, (el) => el.child(round("chat-mic", "mic", s.demo ? "Voice mode (Ctrl I): a demo, nothing is recorded"
        : "Talk (Ctrl I): records until you press it again", quiet, (cx) => s.startVoice(cx))))
      .when(mic && !s.demo, (el) => el.child(round("chat-read-aloud", "volume", s.readAloud() ? "Reading replies aloud: click to stop"
        : "Read short replies aloud", (st) => s.readAloud() ? st.text_color(t.accent).bg(t.hover) : quiet(st),
        (cx) => s.toggleReadAloud(cx))))
      .child(div().flex_1().min_w(0).min_h(34).py(7).flex().items_center().cursor_text()
        .when(picking, (el) => el.key_context(PICKER))
        .child(Textarea.new(this.input).w_full().text_size(13.5).text_color(t.foreground)))
      .child(action);
  }

  // Live voice (voice.js): recording until Ctrl+I or the check, its words so far beside the clock;
  // Esc or the x discards it. Once it ends the box is back, and the last words stream into it.
  recordingBar(t) {
    const s = this.source, v = s.voice;
    const secs = Math.max(0, Math.floor((Date.now() - v.since) / 1000));
    const clock = `${Math.floor(secs / 60)}:${String(secs % 60).padStart(2, "0")}`;
    const words = v.text ? `…${v.text.slice(-120)}` : "Ctrl I or ✓ when done · Esc to discard";
    return h_flex().id("chat-recording").w_full().h(46).pl(16).pr(6).gap(10).items_center().rounded(23).border_1()
      .border_color(t.blocked).bg(t.background)
      .child(div().size(9).rounded_full().bg(t.blocked).loop("opacity", { from: 0.25, to: 1, period: 1100 }))
      .child(div().flex_none().text_size(12.5).font_medium().child(`Recording ${clock}`))
      .child(div().id("chat-recording-words").flex_1().min_w(0).truncate().text_size(11.5)
        .text_color(v.text ? t.muted : t.dim).child(words))
      .child(this.iconButton(t, "voice-discard", "x", "Discard it (Esc)", (cx) => s.endVoice(false, cx)))
      .child(h_flex().id("voice-done").size(34).flex_none().items_center().justify_center().rounded_full().cursor_pointer()
        .bg(t.solid).text_color(t.solid_foreground).tooltip("Done: the words go in the box (Ctrl I)")
        .on_click((_e, cx) => { s.endVoice(true, cx); cx.notify(); }).child(icon("check", 16)));
  }

  voiceBar(t) {
    const bars = h_flex().h(28).gap(3).items_center();
    for (let n = 0; n < 28; n++) {
      const peak = 8 + ((n * 37) % 19);
      bars.child(div().w(3).rounded(2).bg(t.accent).h(4).loop("height", { from: 4, to: peak, period: 420 + ((n * 53) % 480) }));
    }
    const s = this.source;
    const heard = s.voice.heard;
    return v_flex().w_full().gap(8).p(12).rounded(18).border_1().border_color(t.accent).bg(t.background)
      .child(h_flex().gap(10).items_center()
        .child(div().size(9).rounded_full().bg(t.blocked).loop("opacity", { from: 0.25, to: 1, period: 1100 }))
        .child(div().text_size(12.5).font_medium().child(heard ? "Listening…" : "Listening… say something"))
        .child(div().flex_1().text_size(11).text_color(t.dim).child("Demo: nothing is recorded"))
        .child(this.iconButton(t, "voice-cancel", "x", "Leave voice mode (Esc)", (cx) => s.endVoice(false, cx)))
        .child(h_flex().id("voice-send").h(30).px(12).gap(6).items_center().rounded(15).cursor_pointer()
          .bg(t.solid).text_color(t.solid_foreground).text_size(12).tooltip("Send what was heard (Ctrl I)")
          .on_click((_e, cx) => s.endVoice(true, cx)).child(icon("send", 13)).child("Send")))
      .child(h_flex().justify_center().child(bars))
      .child(div().min_h(20).text_size(13.5).text_color(heard ? t.foreground : t.dim).text_center()
        .child(heard || " "));
  }

  // --- the side panel ------------------------------------------------------------------------------

  sidePanel(t, wide) {
    const s = this.source;
    const scroll = v_flex().id("team-scroll").flex_1().min_h(0).overflow_y_scroll();
    if (s.demo) {
      const feed = v_flex().px(14).pb(12);
      s.feed.forEach((m, n) => feed.child(div().when(n > 0, (el) => el.border_t(1).border_color(t.border))
        .child(trafficRow(t, m, `feed-${m.n}`, ago(m.at)))));
      const w = wide ? PANEL - 28 : Math.min(this.width - 28, 520);
      scroll.child(h_flex().justify_center().py(12).child(teamGraph(t, w, 230, "panel", s.flow)))
        .child(this.railHead(t, "Latest messages")).child(feed);
    } else {
      const timing = s.readTiming();
      if (timing) scroll.child(this.railText(t, timing));
      if (s.workError) scroll.child(this.railText(t, s.workError));
      if (s.work?.length) {
        scroll.child(this.railHead(t, "Recent work"));
        for (const w of s.work.slice(0, 10)) {
          const fresh = this.lastWork && this.lastWork.get(w.id) !== w.seq;
          const open = this.workId === w.id;
          const summary = !open && w.summary.length > 120 ? w.summary.slice(0, 117) + "…" : w.summary;
          scroll.child(v_flex().id(`work-${w.id}`).px(14).py(6).gap(3).text_size(12).cursor_pointer()
            .hover((el) => el.bg(t.hover)).on_click((_e, cx) => { this.workId = open ? null : w.id; cx.notify(); })
            .child(div().font_medium().child(`${w.initiative || "manager"} · ${w.state}${fresh ? " · new" : ""}`))
            .child(div().child(summary))
            .when(Boolean(w.next_step), (el) => el.child(div().text_color(t.dim).child(w.next_step)))
            .child(div().text_color(t.dim).child(`${w.reporter} · ${ago(Date.parse(w.at))} · ${open ? "Less" : "Details"}`))
            .when(open, (el) => el.child(div().text_color(t.dim).child(w.at)).child(div().child(w.id))));
        }
      }
      scroll.child(this.railHead(t, "Team on the hub")).child(this.teamRail(t))
        .child(this.railHead(t, "Needs you")).child(this.inboxRail(t))
        .child(this.railHead(t, "Hub traffic")).child(this.trafficRail(t));
    }
    return v_flex().flex_none().h_full().min_h(0).when(wide, (el) => el.w(PANEL).border_l(1).border_color(t.border))
      .when(!wide, (el) => el.flex_1()).bg(t.chrome)
      .child(h_flex().h(40).px(14).gap(8).items_center().border_b(1).border_color(t.border)
        .child(div().text_color(t.dim).child(icon("users", 14)))
        .child(div().flex_1().text_size(12.5).font_medium().child(s.demo ? "Team on the hub" : "The hub"))
        .when(s.demo, (el) => el.child(div().text_size(10.5).text_color(t.dim).child("demo traffic")))
        .child(this.iconButton(t, "team-close", "x", "Close the panel (Alt T)", (cx) => this.togglePanel(cx))))
      .child(scroll);
  }

  railHead(t, title) {
    return div().px(14).pt(12).pb(4).text_size(11).font_medium().text_color(t.dim).child(title);
  }

  railText(t, text, error) {
    return div().px(14).pb(6).text_size(12).text_color(error ? t.blocked : t.dim).child(text);
  }

  teamRail(t) {
    const team = this.source.team;
    if (!team.length) return this.railText(t, "Nobody is on the hub.");
    const col = v_flex().px(14).gap(4);
    for (const a of team) {
      const who = this.source.describe({ agent: a.id });
      col.child(h_flex().id(`team-${a.id}`).h(26).gap(8).items_center().text_size(12)
        .child(div().flex_none().size(7).rounded_full().bg(t[STATUS[a.status] || "unknown"]))
        .child(div().flex_none().font_medium().text_color(initiativeColor(who.initiative, t)).child(who.name))
        .child(div().flex_1().min_w(0).truncate().text_color(t.dim).child(who.role))
        .child(div().flex_none().text_size(10.5).text_color(t.dim).child(a.chat_unavailable || a.status || ""))
        .when(Boolean(a.thread), (el) => el.cursor_pointer().tooltip("Open this agent’s chat")
          .hover((st) => st.bg(t.hover)).on_click((_e, cx) => this.source.select(a.thread, cx))));
    }
    return col;
  }

  inboxRail(t) {
    const s = this.source;
    if (s.inboxError) return this.railText(t, s.inboxError, true);
    if (s.inbox === null) return this.railText(t, "Reading…");
    if (!s.inbox.length) return this.railText(t, "Nothing needs you.");
    const col = v_flex().px(14).gap(2);
    for (const i of s.inbox) {
      const thread = i.initiative || (i.role === "manager" ? "manager" : "");
      col.child(h_flex().id(`inbox-${i.id}`).h(28).gap(8).items_center().text_size(12).rounded(6).cursor_pointer()
        .hover((st) => st.bg(t.hover)).tooltip(thread ? `Show the ${thread} thread` : i.title || "")
        .on_click((_e, cx) => { if (thread) s.select(thread, cx); cx.notify(); })
        .child(pill(t, i.kind || "item", t.accent))
        .child(div().flex_1().min_w(0).truncate().child(i.title || i.id))
        .when(Boolean(thread), (el) => el.child(div().flex_none().text_size(10.5).text_color(t.dim).child(thread))));
    }
    return col;
  }

  trafficRail(t) {
    const s = this.source;
    if (!s.traffic) return this.railText(t, s.trafficReason || "Reading…", Boolean(s.trafficReason));
    if (!s.traffic.length) return this.railText(t, "No messages yet.");
    const col = v_flex().px(14).pb(12);
    const who = { name: (id) => s.describe({ agent: id }).name,
      color: (id, t) => initiativeColor(s.describe({ agent: id }).initiative, t) };
    s.traffic.forEach((m, n) => col.child(div().when(n > 0, (el) => el.border_t(1).border_color(t.border))
      .child(trafficRow(t, m, `traffic-${m.seq}`, ago(Date.parse(m.at || "") || 0), who))));
    return col;
  }
}
