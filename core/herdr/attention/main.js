// Attention: the things that need the owner, from chief-of-staff's queue (docs/design/attention.md).
//
// Four faces, by props:
//   {part: "button"}    the top-right button (the `attention` layout, core/bin/attention.py
//                       install-layout): "Attention" and how many; shows or hides the panel
//   {part: "panel"}     the right column: the open items as compact rows, live; a row opens the
//                       Attention tab on that item
//   (none)              the Attention tab: the list on the left, the selected item on the right,
//                       answered with Submit, talked over with Discuss, put away with Drop
//   {part: "titlebar"}  the bar of the window Discuss falls back to when it can't move the agent
// {queue: "<folder>"} reads another queue (tests, trying it out); {select: "<id>"} opens on that item.
// Key commands (keys.json, "<key>": "attention:<command>", or `herdr-app do attention.<command>`):
// next, prev, discuss, drop, open (the tab), close (ends Discuss: the agent goes back to its tab).
//
// Discuss moves a running agent's terminal into this tab, right of the item (the CLI's `discuss
// --into`: park it, relabel it); switching items, answering, dropping, `close` or "End" sends it
// back to its own tab, with its name and place (`back --from`). The tab sends back any agent left
// in it when it starts (after a restart, say). Closing the tab, or the agent's pane, while it is
// here ends the agent, as closing its own tab would: the item's bar says so.
//
// The mod draws only: every read and write is core/bin/attention.py, found from where this mod's
// folder links to (bin/manager links ~/.config/herdr-app/mods/attention to the home's
// core/herdr/attention). If the queue can't be read it says "unknown", never "all clear".
import { View, div } from "gpui-kit";
import { v_flex, h_flex, InputState, Input, TextView, Editor, EditorState } from "gpui-base";
import { exec, appHome, props, theme, settings, spaces, panes, run, watchFolder, openOverlay,
  closeOverlay, window, checking, nextCommand, shared, setShared, layout } from "herdr";

const REFRESH_MS = 30000;
const TAB_ROW = 35;             // the tab bar's tabs sit in its bottom 35 px (sheet-tabs): the button too
const MANAGER_SPACE = "👑 manager";
const KIND_COLOR = { review: "ansi4", approve: "ansi2", merge: "ansi5", error: "blocked", question: "ansi3",
  decision: "accent" };

function ago(stamp) {
  const t = Date.parse(stamp);
  if (!stamp || Number.isNaN(t)) return "";
  const s = (Date.now() - t) / 1000;
  if (s >= 86400) return `${Math.floor(s / 86400)}d`;
  if (s >= 3600) return `${Math.floor(s / 3600)}h`;
  if (s >= 60) return `${Math.floor(s / 60)}m`;
  return "now";
}

function findNode(node, id) {
  if (!node || typeof node !== "object") return null;
  if (node.id === id) return node;
  for (const child of node.children || []) {
    const found = findNode(child, id);
    if (found) return found;
  }
  return null;
}

function where(item) {
  return item.initiative || (item.role === "manager" ? "manager" : "");
}

export default class Attention extends View {
  init(_props, cx) {
    const p = props() || {};
    this.part = p.part || "tab";
    this.queueArgs = p.queue ? ["--queue", p.queue] : [];
    if (this.part === "summary") this.part = "panel";    // the first version's name for it
    if (this.part === "titlebar") {            // `attention.close` closes the Discuss window too
      cx.spawn(async () => { for (;;) { if (await nextCommand() === "close") closeOverlay(p.overlay); } });
      return;
    }
    this.items = null;          // the open items; null until the first read
    this.unknown = null;        // why the queue can't be read
    this.cli = null;
    this.selected = this.part === "tab" ? (p.select || this.stored() || null) : null;
    this.detail = null;         // the selected item, from `show`
    this.flash = null;          // {text, error}
    this.busy = false;
    this.origin = null;         // the tab's top left, in window px (for the Discuss window)
    this.size = null;
    this.discussing = null;     // {terminal, item}: the agent moved beside the item
    this.reset();
    if (checking()) return;
    cx.spawn(async (cx) => {
      try {
        const r = await exec("readlink", ["-f", `${appHome()}/mods/attention`]);
        const dir = r.stdout.trim();
        if (!/\/core\/herdr\/attention$/.test(dir)) {
          throw new Error("this mod isn't linked from a chief-of-staff home (run core/bin/attention.py install-mod there)");
        }
        this.cli = dir.replace(/\/core\/herdr\/attention$/, "/core/bin/attention.py");
      } catch (e) {
        this.unknown = String(e?.message ?? e);
        cx.notify();
        return;
      }
      await this.refresh(cx);
      if (this.part === "tab") await this.sendBack(cx, true);      // an agent left here: home
      if (this.selected) this.load(this.selected, cx);
    });
    cx.timer.every(REFRESH_MS, (cx) => { if (window()?.visible !== false) this.refresh(cx); });
    cx.spawn(async (cx) => {
      for (;;) {
        const c = await nextCommand();
        this.command(c, cx);
        cx.notify();
      }
    });
  }

  stored() {
    try { return localStorage.getItem("selected"); } catch { return null; }
  }

  command(c, cx) {
    if (c === "open") {            // every face hears it: one of them opens the tab
      if (this.part !== "panel" || !findNode(layout(), "attention-button")) this.openTab();
      return;
    }
    if (this.part !== "tab") return;
    const items = this.items || [];
    const at = items.findIndex((i) => i.id === this.selected);
    if (c === "next" || c === "prev") {
      const n = items.length ? (at < 0 ? 0 : (at + (c === "next" ? 1 : items.length - 1)) % items.length) : -1;
      if (n >= 0) this.select(items[n].id, cx);
    } else if (c === "discuss") {
      this.discuss(cx);
    } else if (c === "drop") {
      this.submit(cx, true);
    } else if (c === "close") {
      this.sendBack(cx);
    }
  }

  reset() {
    this.choice = "";
    this.answers = {};
    this.note?.release?.();
    for (const s of Object.values(this.free || {})) s.release?.();
    this.code?.release?.();
    this.note = null;
    this.free = {};
    this.code = null;
  }

  async cli_json(args) {
    if (!this.cli) throw new Error(this.unknown || "starting");
    const r = await exec("python3", [this.cli, ...this.queueArgs, ...args], { timeout: 60000 });
    let out = null;
    try { out = JSON.parse(r.stdout); } catch { /* not JSON: the error is on stderr */ }
    if (r.code !== 0 || !out) throw new Error(out?.error || r.stderr.trim().split("\n").pop() || `exit ${r.code}`);
    return out;
  }

  async refresh(cx) {
    if (this.reading) { this.again = true; return; }
    this.reading = true;
    try {
      const out = await this.cli_json(["list", "--json"]);
      this.items = out.items;
      this.unknown = null;
      if (out.queue && out.queue !== this.watching) this.watch(out.queue, cx);
      if (this.selected && !this.items.some((i) => i.id === this.selected)) {
        this.selected = null;
        this.detail = null;
        this.reset();
      }
    } catch (e) {
      this.unknown = String(e?.message ?? e);
    } finally {
      this.reading = false;
      cx.notify();
      if (this.again) { this.again = false; this.refresh(cx); }
    }
  }

  watch(folder, cx) {
    this.watching = folder;
    cx.spawn(async (cx) => {
      while (this.watching === folder) {
        try { await watchFolder(folder); } catch { return; }      // the timer still refreshes
        if (this.watching !== folder) return;
        await this.refresh(cx);
      }
    });
  }

  load(id, cx) {
    cx.spawn(async (cx) => {
      try {
        const item = await this.cli_json(["show", id, "--json"]);
        if (this.selected !== id) return;
        this.reset();
        this.detail = item;
        this.note = InputState.new({ placeholder: (item.options?.length || item.questions?.length)
          ? "A note for the agent (optional)" : "Your answer" });
        for (const q of item.questions || []) {
          if (q.free) this.free[q.id] = InputState.new({ placeholder: q.options.length ? "…or type an answer" : "Your answer" });
        }
        const pv = item.preview || {};
        if (pv.type === "code" || pv.type === "html") {
          const t = theme();
          this.code = EditorState.new({ language: pv.language || "text", readonly: true, value: pv.text,
            syntax: { keyword: t.ansi5, string: t.ansi2, comment: t.dim, function: t.ansi4, type: t.ansi3,
              number: t.ansi1, constant: t.ansi6 } });
        }
      } catch (e) {
        this.flash = { text: String(e?.message ?? e), error: true };
      }
      cx.notify();
    });
  }

  select(id, cx) {
    if (this.discussing && this.discussing.item !== id) this.sendBack(cx);
    this.selected = id;
    this.flash = null;
    this.detail = null;
    try { id ? localStorage.setItem("selected", id) : localStorage.removeItem("selected"); } catch { /* fine */ }
    if (id) this.load(id, cx);
    cx.notify();
  }

  // --- acting --------------------------------------------------------------------------------------

  payload() {
    const answers = { ...this.answers };
    for (const [qid, state] of Object.entries(this.free)) {
      const typed = state.value().trim();
      if (typed) answers[qid] = typed;
    }
    return { choice: this.choice, answers, note: this.note ? this.note.value().trim() : "" };
  }

  act(label, args, cx, after) {
    if (this.busy) return;
    this.busy = true;
    this.flash = { text: `${label}…`, error: false };
    cx.notify();
    cx.spawn(async (cx) => {
      try {
        const out = await this.cli_json(args);
        this.flash = { text: out.ok || "done", error: false };
        if (after) after(out, cx);
      } catch (e) {
        this.flash = { text: String(e?.message ?? e), error: true };
      } finally {
        this.busy = false;
        cx.notify();
      }
    });
  }

  submit(cx, drop) {
    const id = this.selected;
    if (!id) return;
    const args = drop ? ["drop", id, "--note", this.note ? this.note.value().trim() : ""]
      : ["answer", id, "--data", JSON.stringify(this.payload())];
    this.act(drop ? "Dropping" : "Sending", args, cx, (_out, cx) => {
      if (this.discussing) this.sendBack(cx);
      const rest = (this.items || []).filter((i) => i.id !== id);
      this.items = rest;
      this.selected = null;
      this.detail = null;
      this.reset();
      if (rest.length) this.select(rest[0].id, cx);
      this.refresh(cx);
    });
  }

  // This tab's space and tab ids ("space:tab"), for the CLI's --into and --from.
  here() {
    const mine = panes().filter((p) => p.mod === "attention" && !p.terminal);
    const shown = new Set(spaces().flatMap((s) => (s.tabs || []).filter((t) => t.active).map((t) => t.id)));
    const pane = mine.find((p) => shown.has(p.tab)) || mine[0];
    const space = pane && spaces().find((s) => (s.tabs || []).some((t) => t.id === pane.tab));
    return space ? `${space.id}:${pane.tab}` : null;
  }

  // One move at a time: a quick switch of items must not park the same terminal twice.
  serial(job) {
    const run = (this.moving || Promise.resolve()).then(job, job);
    this.moving = run.catch(() => {});
    return run;
  }

  // Every agent Discuss moved into this tab, back to its own (quiet: at start, when nothing showed).
  async sendBack(cx, quiet) {
    const here = this.here();
    const was = this.discussing;
    this.discussing = null;
    if (!here || !this.cli) return;
    if (!quiet) { this.flash = { text: "Sending the agent back to its tab…", error: false }; cx.notify(); }
    try {
      const out = await this.serial(() => this.cli_json(["back", "--from", here]));
      if (!quiet || out.back?.length) {
        this.flash = { text: out.back?.length ? `${out.back.join(", ")} is back in its own tab.` : "", error: false };
      }
    } catch (e) {
      this.flash = { text: `Couldn't send ${was?.terminal || "the agent"} back: ${String(e?.message ?? e)}`, error: true };
    }
    cx.notify();
  }

  discuss(cx) {
    const id = this.selected;
    if (!id || this.busy) return;
    if (this.discussing?.item === id) { this.sendBack(cx); return; }        // the button reads "End"
    this.busy = true;
    this.flash = { text: "Opening the conversation…", error: false };
    cx.notify();
    cx.spawn(async (cx) => {
      try {
        const here = this.here();
        const r = await this.serial(() => exec("python3", [this.cli, ...this.queueArgs, "discuss", id,
          ...(here ? ["--into", here] : [])], { timeout: 60000 }));
        let out = null;
        try { out = JSON.parse(r.stdout); } catch { /* below */ }
        if (!out) throw new Error(r.stderr.trim().split("\n").pop() || `exit ${r.code}`);
        if (out.error) throw new Error(out.error);
        if (out.moved) {
          this.discussing = { terminal: out.moved, item: id };
          this.flash = { text: `${out.moved} (${out.space} / ${out.tab}) is on the right. End sends it back to its tab; closing its pane would end it.`, error: false };
        } else if (out.show) {
          this.showAgent(out);
          this.flash = { text: `${out.show} (${out.space} / ${out.tab}) is beside the item, in a window`
            + (out.why ? ` (it couldn't move: ${out.why})` : "") + ".", error: false };
        } else {
          this.flash = { text: `Resumed its conversation in ${out.opened || "a new pane"}, to the right.`, error: false };
        }
      } catch (e) {
        this.flash = { text: String(e?.message ?? e), error: true };
      } finally {
        this.busy = false;
        cx.notify();
      }
    });
  }

  // The running agent in a window over the right of this tab: its terminal stays where it is.
  showAgent(out) {
    const zoom = settings()?.zoom || 1;
    const w = this.size ? Math.round(this.size.width * zoom * 0.5) : 0.45;
    const h = this.size ? Math.round(this.size.height * zoom) - 8 : 0.85;
    const spec = { kind: "window", key: "attention-discuss", width: w, height: h,
      layout: { type: "column", children: [
        { type: "block", size: { px: 32 }, content: { mod: "attention", props: { part: "titlebar",
          title: out.title, terminal: out.show, where: `${out.space} / ${out.tab}` } } },
        { type: "block", content: { terminal: out.show } }] } };
    if (this.origin && this.size) {
      spec.at = { x: Math.round(this.origin.x + this.size.width * zoom - w - 4), y: Math.round(this.origin.y + 4) };
    }
    try {
      openOverlay(spec);
    } catch {
      run("agent.focus", { terminal: out.show });          // no window: go to its tab instead
    }
  }

  openTab(id) {
    if (id) setShared("attention.select", id);
    const tab = panes().find((p) => p.mod === "attention");
    if (tab) {
      const space = spaces().find((s) => (s.tabs || []).some((t) => t.id === tab.tab));
      if (space) run("space.select", { id: space.id });
      run("tab.select", { id: tab.tab });
      return;
    }
    const space = spaces().find((s) => s.name === MANAGER_SPACE);
    const p = props() || {};
    run("tab.new", { name: "Attention", mod: "attention", props: { ...(p.queue ? { queue: p.queue } : {}),
      ...(id ? { select: id } : {}) },
      ...(space ? { space: space.id } : {}) });
  }

  // --- drawing -------------------------------------------------------------------------------------

  render(cx) {
    const t = theme();
    if (this.part === "titlebar") return this.titlebar(t);
    if (this.part === "panel") return this.panel(t);
    if (this.part === "button") return this.button(t);
    const asked = shared("attention.select");          // the panel asked for an item
    if (asked) {
      setShared("attention.select", null);
      if (asked !== this.selected) this.select(asked, cx);
    }
    return h_flex().id("attention").size_full().min_h(0).items_start().bg(t.background).text_color(t.foreground).text_size(13)
      .on_size_change((size, cx) => { this.size = size; })
      .on_mouse_move((e) => { if (e?.position && e?.local_position) {
        this.origin = { x: e.position.x - e.local_position.x, y: e.position.y - e.local_position.y }; } })
      .child(this.list(t))
      .child(v_flex().id("attention-item").flex_1().h_full().min_w(0).min_h(0).border_l(1).border_color(t.border)
        .child(this.item(t)));
  }

  kind(kind, t) {
    const color = t[KIND_COLOR[kind]] ?? t.muted;
    return div().flex_none().px(6).py(1).rounded(4).border_1().border_color(color).text_color(color)
      .text_size(10.5).font_medium().child(kind || "?");
  }

  // The top-right button: the count, always; a click shows or hides the panel column.
  button(t) {
    const items = this.items || [];
    const n = this.unknown ? "?" : this.items === null ? "…" : String(items.length);
    const hot = this.unknown || items.length > 0;
    const column = findNode(layout(), "attention-panel");
    const open = column && !column.hidden;
    return h_flex().id("attention-button-row").size_full().items_end().justify_end().pr(10)
      .child(h_flex().h(TAB_ROW).flex_none().items_center().child(h_flex().id("attention-button").h(28).px(10).gap(7).flex_none().items_center().rounded(7)
        .text_size(12.5).cursor_pointer().when(Boolean(open), (el) => el.bg(t.selected))
        .text_color(open ? t.foreground : t.muted).hover((s) => s.bg(t.hover).text_color(t.foreground))
        .on_mouse_down("left", (_e, cx) => cx.stop_propagation())
        .tooltip(this.unknown ? `Attention: the queue can't be read (${this.unknown})`
          : column ? (open ? "Hide Attention" : "Show Attention") : "Open the Attention tab")
        .on_click(() => (column ? run("layout.toggle", { id: "attention-panel" }) : this.openTab()))
        .child(div().flex_none().w(7).h(7).rounded(4).bg(hot ? t.blocked : t.idle))
        .child("Attention")
        .child(div().flex_none().px(5).rounded(4).border_1().border_color(hot ? t.blocked : t.border)
          .text_size(11).text_color(hot ? t.blocked : t.muted).child(n))));
  }

  // The right column: every open item as a compact row; a click opens it in the Attention tab.
  panel(t) {
    const items = this.items || [];
    const head = this.unknown ? "unknown" : this.items === null ? "…" : String(items.length);
    return v_flex().id("attention-panel").size_full().min_h(0).bg(t.background).text_color(t.foreground).text_size(12.5)
      .child(h_flex().id("attention-panel-head").h(32).flex_none().px(12).gap(8).items_center().cursor_pointer()
        .hover((s) => s.bg(t.hover)).tooltip("Open the Attention tab").on_click(() => this.openTab())
        .child(div().font_semibold().child("Attention"))
        .child(div().px(5).rounded(4).border_1().border_color(this.unknown || items.length ? t.blocked : t.border)
          .text_size(10.5).text_color(this.unknown || items.length ? t.blocked : t.muted).child(head))
        .child(div().flex_1())
        .child(div().id("attention-panel-refresh").px(6).rounded(5).text_color(t.muted).cursor_pointer()
          .hover((s) => s.bg(t.hover)).tooltip("Read the queue again")
          .on_click((_e, cx) => { cx.stop_propagation(); this.refresh(cx); }).child("↻")))
      .when(Boolean(this.unknown), (el) => el.child(div().px(12).py(6).text_size(12).text_color(t.blocked)
        .child(`Unknown: the queue can't be read. ${this.unknown}`)))
      .child(v_flex().id("attention-panel-rows").flex_1().min_h(0).overflow_y_scrollbar().px(6).pb(6).gap(1)
        .when(this.items === null && !this.unknown, (el) => el.child(div().p(8).text_color(t.dim).child("Reading…")))
        .when(this.items !== null && !items.length && !this.unknown, (el) => el.child(div().p(8)
          .text_color(t.dim).child("Nothing needs you.")))
        .children(items.map((i) => v_flex().id(`p-${i.id}`).flex_none().px(8).py(6).gap(3).rounded(6)
          .cursor_pointer().hover((s) => s.bg(t.hover)).tooltip(i.title || "")
          .on_click(() => this.openTab(i.id))
          .child(h_flex().gap(6).items_center()
            .child(this.kind(i.kind, t))
            .child(div().flex_1().min_w(0).truncate().text_size(11.5).text_color(t.muted).child(where(i)))
            .child(div().flex_none().text_size(11).text_color(t.dim).child(ago(i.updated))))
          .child(div().truncate().text_color(i.error ? t.blocked : t.foreground)
            .child(i.error ? `unreadable: ${i.error}` : i.title)))));
  }

  titlebar(t) {
    const p = props() || {};
    const button = (id, label, tip, action) => div().id(id).h(22).px(8).flex_none().flex().items_center()
      .rounded(5).text_size(12).text_color(t.muted).cursor_pointer().hover((s) => s.bg(t.hover).text_color(t.foreground))
      .on_mouse_down("left", (_e, cx) => cx.stop_propagation())
      .tooltip(tip).on_click(action).child(label);
    return h_flex().id("attention-titlebar").size_full().px(10).gap(8).items_center().bg(t.chrome)
      .border_b(1).border_color(t.border).text_color(t.foreground).text_size(12.5)
      .child(div().flex_none().text_color(t.accent).child("Discuss"))
      .child(div().flex_1().min_w(0).truncate().font_medium().child(p.title || ""))
      .child(div().flex_none().text_size(11).text_color(t.dim).child(p.where || ""))
      .child(button("attention-go", "Its tab", "Show the agent's own tab", () => {
        run("agent.focus", { terminal: p.terminal });
        closeOverlay(p.overlay);
      }))
      .child(button("attention-close", "×", "Close (the agent keeps running)", () => closeOverlay(p.overlay)));
  }

  list(t) {
    const items = this.items || [];
    return v_flex().id("attention-list").w(380).h_full().flex_none().min_h(0).bg(t.background)
      .child(h_flex().h(42).flex_none().px(14).gap(8).items_center().border_b(1).border_color(t.border)
        .child(div().font_semibold().child("Attention"))
        .when(this.items !== null && !this.unknown, (el) => el.child(div().px(5).py(1).rounded(4).border_1()
          .border_color(t.border).text_size(10.5).text_color(t.muted).child(String(items.length))))
        .child(div().flex_1())
        .child(div().id("attention-refresh").px(6).rounded(5).text_color(t.muted).cursor_pointer()
          .hover((s) => s.bg(t.hover)).tooltip("Read the queue again")
          .on_click((_e, cx) => this.refresh(cx)).child("↻")))
      .when(Boolean(this.unknown), (el) => el.child(div().px(14).py(8).text_size(12).text_color(t.blocked)
        .child(`Unknown: the queue can't be read. ${this.unknown}`)))
      .child(v_flex().id("attention-rows").flex_1().min_h(0).overflow_y_scrollbar().p(6).gap(2)
        .when(this.items === null && !this.unknown, (el) => el.child(div().p(8).text_color(t.dim).child("Reading…")))
        .when(this.items !== null && !items.length && !this.unknown, (el) => el.child(div().p(8)
          .text_color(t.dim).child("Nothing needs you.")))
        .children(items.map((i) => this.row(i, t))));
  }

  row(i, t) {
    const on = i.id === this.selected;
    const meta = [where(i), i.raised_by_desc && !i.raised_by_desc.startsWith("initiative manager")
      ? (i.raised_by || "") : "", ago(i.updated)].filter(Boolean).join(" · ");
    return v_flex().id(`row-${i.id}`).flex_none().px(10).py(7).gap(3).rounded(7).cursor_pointer()
      .when(on, (el) => el.bg(t.selected))
      .hover((s) => s.bg(on ? t.selected : t.hover))
      .on_click((_e, cx) => this.select(i.id, cx))
      .child(h_flex().gap(7).items_center()
        .child(this.kind(i.kind, t))
        .child(div().flex_1().min_w(0).truncate().font_medium()
          .text_color(i.error ? t.blocked : t.foreground).child(i.title)))
      .child(div().text_size(11.5).text_color(t.dim).truncate()
        .child(i.error ? `unreadable: ${i.error}` : meta));
  }

  item(t) {
    if (!this.selected) {
      return div().p(24).text_color(t.dim).child((this.items || []).length ? "Pick an item on the left." : "");
    }
    const d = this.detail;
    if (!d) {
      return v_flex().p(24).gap(8).child(div().text_color(t.dim).child("Reading the item…"))
        .when(Boolean(this.flash?.error), (el) => el.child(div().text_color(t.blocked).child(this.flash.text)));
    }
    const who = [d.initiative, d.raised_by_desc || d.raised_by, ago(d.created) && `raised ${ago(d.created)} ago`]
      .filter(Boolean).join(" · ");
    return v_flex().size_full().min_h(0)
      .child(v_flex().id("attention-detail").flex_1().min_h(0).overflow_y_scrollbar().px(22).py(16)
       .child(v_flex().w_full().max_w(980).gap(14)
        .child(h_flex().gap(8).items_center()
          .child(this.kind(d.kind, t))
          .child(div().flex_1().min_w(0).truncate().text_size(12).text_color(t.dim).child(who)))
        .child(div().text_size(18).font_semibold().child(d.title))
        .child(this.section("About", d.about, t))
        .child(this.section("To decide", d.decide, t))
        .when(Boolean(d.recommendation), (el) => el.child(this.section("Recommendation", d.recommendation, t, true)))
        .child(this.controls(d, t))
        .when(Boolean(d.body), (el) => el.child(v_flex().gap(6).pt(6).border_t(1).border_color(t.border)
          .child(TextView.markdown(`body-${d.id}`, d.body).selectable(true))))
        .when(Boolean(d.preview?.path), (el) => el.child(this.preview(d.preview, t)))))
      .child(this.actions(t));
  }

  section(title, text, t, accent) {
    return v_flex().gap(4)
      .child(div().text_size(11.5).font_medium().text_color(accent ? t.accent : t.dim).child(title))
      .child(TextView.markdown(`s-${title}-${this.selected}`, text || "").selectable(true));
  }

  pill(id, label, on, t, action) {
    return div().id(id).h(28).px(12).flex_none().flex().items_center().rounded(14).border_1()
      .border_color(on ? t.accent : t.input).bg(on ? t.accent : t.background)
      .text_color(on ? t.accent_foreground : t.foreground).text_size(12.5).cursor_pointer()
      .hover((s) => s.bg(on ? t.accent : t.hover)).on_click(action).child(label);
  }

  field(state, t) {
    return div().h(32).px(10).flex().items_center().rounded(8).border_1().border_color(t.input).cursor_text()
      .child(Input.new(state).w_full().text_size(12.5).text_color(t.foreground));
  }

  controls(d, t) {
    const opts = d.options || [];
    return v_flex().gap(12).p(14).rounded(10).bg(t.surface).border_1().border_color(t.border)
      .when(opts.length > 0, (el) => el.child(v_flex().gap(6)
        .child(div().text_size(12).font_medium().child("Your answer"))
        .child(h_flex().flex_wrap().gap(6).children(opts.map((o, n) => this.pill(`opt-${n}`, o,
          this.choice === o, t, (_e, cx) => { this.choice = this.choice === o ? "" : o; cx.notify(); }))))))
      .children((d.questions || []).map((q) => v_flex().gap(6)
        .child(div().text_size(12).font_medium().child(q.text))
        .when(q.options.length > 0, (el) => el.child(h_flex().flex_wrap().gap(6).children(q.options.map((o, n) =>
          this.pill(`q-${q.id}-${n}`, o, this.answers[q.id] === o, t, (_e, cx) => {
            if (this.answers[q.id] === o) delete this.answers[q.id]; else this.answers[q.id] = o;
            cx.notify();
          })))))
        .when(Boolean(this.free[q.id]), (el) => el.child(this.field(this.free[q.id], t)))))
      .when(Boolean(this.note), (el) => el.child(this.field(this.note, t)));
  }

  actions(t) {
    const button = (id, label, solid, tip, action) => div().id(id).h(32).px(14).flex_none().flex().items_center()
      .rounded(8).text_size(12.5).font_medium().cursor_pointer()
      .when(solid, (el) => el.bg(t.solid).text_color(t.solid_foreground).hover((s) => s.opacity(0.9)))
      .when(!solid, (el) => el.border_1().border_color(t.input).text_color(t.foreground).hover((s) => s.bg(t.hover)))
      .when(this.busy, (el) => el.opacity(0.5))
      .tooltip(tip).on_click(action).child(label);
    return h_flex().flex_none().px(22).py(10).gap(8).items_center().border_t(1).border_color(t.border).bg(t.chrome)
      .child(button("attention-submit", "Submit", true, "Send the answer to the agent that raised it",
        (_e, cx) => this.submit(cx, false)))
      .child(this.discussing?.item === this.selected
        ? button("attention-discuss", "End", false, "Send the agent back to its own tab (closing its pane here would end it)",
          (_e, cx) => this.discuss(cx))
        : button("attention-discuss", "Discuss", false, "Talk it over with the agent that raised it, beside the item",
          (_e, cx) => this.discuss(cx)))
      .child(button("attention-drop", "Drop", false, "Take it off the list; the agent is told",
        (_e, cx) => this.submit(cx, true)))
      .child(div().flex_1().min_w(0).truncate().text_size(12)
        .text_color(this.flash?.error ? t.blocked : t.muted).child(this.flash?.text || ""));
  }

  preview(pv, t) {
    const head = h_flex().gap(8).items_center()
      .child(div().text_size(11.5).font_medium().text_color(t.dim).child("File"))
      .child(div().flex_1().min_w(0).truncate().text_size(11.5).text_color(t.muted).child(pv.path))
      .child(div().id("attention-open-file").text_size(11.5).text_color(t.accent).cursor_pointer()
        .hover((s) => s.underline()).tooltip("Open it in its own app")
        .on_click(() => { exec("xdg-open", [pv.path]).catch(() => {}); }).child("open ↗"));
    const box = v_flex().gap(6).pt(6).border_t(1).border_color(t.border).child(head);
    if (pv.type === "missing" || pv.type === "binary") {
      return box.child(div().text_size(12).text_color(t.dim).child(pv.type === "missing" ? "It isn't there any more." : "A binary file: no preview."));
    }
    if (pv.type === "markdown") return box.child(TextView.markdown(`file-${this.selected}`, pv.text).selectable(true));
    if (pv.type === "log") {
      const marks = new Set(pv.marks || []);
      return box.child(v_flex().p(8).rounded(8).bg(t.surface).font_family(settings()?.font_family)
        .text_size(11.5).children(pv.text.split("\n").map((line, n) => div().px(4).truncate()
          .when(marks.has(n), (el) => el.bg(t.selection).text_color(t.blocked))
          .when(!marks.has(n), (el) => el.text_color(t.muted)).child(line || " "))));
    }
    if (this.code) {
      return box.child(div().h(420).rounded(8).overflow_hidden().border_1().border_color(t.border)
        .child(Editor.new(this.code).font_family(settings()?.font_family).text_size(12).size_full()));
    }
    return box.child(div().p(8).rounded(8).bg(t.surface).font_family(settings()?.font_family).text_size(12)
      .text_color(t.muted).child(pv.text));
  }
}
