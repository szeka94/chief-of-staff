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
//
// Every face shows every item, in every space; the button counts them all. Below the heading of the
// tab and the panel, a row of the initiatives that have items filters to one when clicked (again:
// all). The filter is never set by itself, and each face remembers its own (localStorage). Each item
// carries its initiative as a badge in that initiative's space's sidebar colour (cos's mapping:
// initiative.toml `space`, else its name; shared "space.colors"), or a colour of its own from the name.
// Key commands (keys.json, "<key>": "attention:<command>", or `herdr-app do attention.<command>`):
// next, prev, discuss, drop, open (the tab), close (ends Discuss: the agent goes back to its tab).
//
// Discuss moves a running agent's terminal into this tab, right of the item (the CLI's `discuss
// --into`: park it, relabel it); switching items, answering, dropping, `close` or "End" sends it
// back to its own tab, with its name and place (`back --from`), and so does hiding the tab (another
// tab or space shown). The tab sends back any agent left in it when it starts (after a restart,
// say). Closing the tab, or the agent's pane, while it is here ends the agent, as closing its own
// tab would: Herdr ends the terminals before a mod's close() runs (tried), so nothing can stop it.
// The pane's name and the bar say so.
//
// The mod draws only: every read and write is core/bin/attention.py, found from where this mod's
// folder links to (bin/manager links ~/.config/herdr-app/mods/attention to the home's
// core/herdr/attention). If the queue can't be read it says "unknown", never "all clear".
//
// Failures are loud. Herdr runs this file from memory, so after a pull or a moved link without a
// reload it can be another release than the CLI: PROTOCOL below is checked against the CLI's
// (`attention.py version`) when it starts and whenever a call fails, and a mismatch says so in plain
// words. While it shows "unknown" (that, a failing CLI, an unreadable queue) it writes
// <home>/attention/.health.json, and "ok" again once it works, for the manager's watch
// (core/sources/attention_health.py). A face given {queue} is a trial and writes none.
import { View, div } from "gpui-kit";
import { v_flex, h_flex, InputState, Input, TextView, Editor, EditorState } from "gpui-base";
import { exec, appHome, props, theme, settings, spaces, panes, run, watchFolder, openOverlay,
  closeOverlay, window, checking, nextCommand, shared, setShared, layout, readTextFile,
  writeTextFile } from "herdr";

const PROTOCOL = 2;             // what this mod needs of the CLI: core/lib/attention.py PROTOCOL, raised together
const REFRESH_MS = 30000;
const GUARD_MS = 700;           // how often the tab looks whether it is still shown, while an agent is in it
const TAB_ROW = 35;             // the tab bar's tabs sit in its bottom 35 px (sheet-tabs): the button too
const MANAGER_SPACE = "👑 manager";
const PALETTE = ["ansi6", "ansi3", "ansi4", "ansi5", "ansi2", "ansi1"];   // the sidebar's space colours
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

function hash(text) {
  let h = 0;
  for (const c of text) h = (h * 31 + c.codePointAt(0)) >>> 0;
  return h;
}

function activeSpace() {
  return spaces().find((s) => s.active) || null;
}

// The shown tab of the shown space.
function shownTab() {
  return (activeSpace()?.tabs || []).find((t) => t.active)?.id || null;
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
    this.only = this.part === "button" ? "" : (this.remembered("only") || "");   // the filter: "" is all
    this.spaceNames = {};       // initiative → its space's name (from the CLI)
    this.reset();
    if (checking()) return;
    this.mine = null;           // the tab this copy is in: learnt while it is drawn (render)
    cx.spawn(async (cx) => {
      try {
        const r = await exec("readlink", ["-f", `${appHome()}/mods/attention`]);
        const dir = r.stdout.trim();
        if (!/\/core\/herdr\/attention$/.test(dir)) {
          throw new Error("this mod isn't linked from a chief-of-staff home (run core/bin/attention.py install-mod there)");
        }
        this.home = dir.replace(/\/core\/herdr\/attention$/, "");
        this.cli = `${this.home}/core/bin/attention.py`;
      } catch (e) {
        this.unknown = String(e?.message ?? e);
        cx.notify();
        return;
      }
      await this.versionProblem();          // the first refresh says it, if there is one
      await this.refresh(cx);
      if (this.selected) this.load(this.selected, cx);
    });
    cx.timer.every(REFRESH_MS, (cx) => { if (window()?.visible !== false) this.refresh(cx); });
    if (this.part === "tab") cx.timer.every(GUARD_MS, (cx) => this.guard(cx));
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

  remembered(name) {
    try { return localStorage.getItem(`${this.part}.${name}`); } catch { return null; }
  }

  // The items this face lists: all, or the filter's initiative's.
  visible() {
    const items = this.items || [];
    return this.only ? items.filter((i) => (where(i) || "other") === this.only) : items;
  }

  filter(name, cx) {
    this.only = this.only === name ? "" : name;
    try { this.only ? localStorage.setItem(`${this.part}.only`, this.only) : localStorage.removeItem(`${this.part}.only`); }
    catch { /* fine: not remembered */ }
    cx.notify();
  }

  command(c, cx) {
    if (c === "open") {            // every face hears it: one of them opens the tab
      if (this.part !== "panel" || !findNode(layout(), "attention-button")) this.openTab();
      return;
    }
    if (this.part !== "tab") return;
    const items = this.visible();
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
    if (r.code !== 0 || !out) {
      const differ = await this.versionProblem();       // a failed call: first, are we the same release?
      if (differ) throw Object.assign(new Error(differ), { plain: true });
      throw new Error(out?.error || r.stderr.trim().split("\n").pop() || `exit ${r.code}`);
    }
    return out;
  }

  // Whether this mod and the CLI are from different releases: the sentence to show, or null (they
  // agree, or the CLI can't say: then the failing call's own error is the better one). A CLI
  // without `version` is the first release, v1.
  async versionProblem() {
    if (!this.cli) return null;
    let v = null;
    try {
      const r = await exec("python3", [this.cli, "version", "--json"], { timeout: 30000 });
      try { v = JSON.parse(r.stdout)?.protocol ?? null; } catch { /* below */ }
      if (v === null && /invalid choice: '?version\b/.test(r.stderr)) v = 1;
    } catch { /* python3 can't run: the call's own error says so */ }
    if (v === null) return null;
    this.cliVersion = v;
    this.differ = v === PROTOCOL ? null : `The panel and ${this.home} differ (mod v${PROTOCOL}, CLI v${v}): `
      + `pull ${this.home}, then reload the mod (python3 ${this.home}/core/bin/attention.py install-mod).`;
    return this.differ;
  }

  // What this face shows, for the manager's watch: <home>/attention/.health.json, written when the
  // state or the reason changes (the episode keeps its `since`). Only in a manager's home (a
  // checkout to work on has no watch, and no file belongs there), never from a trial ({queue}).
  async report() {
    if (this.queueArgs.length || !this.home || checking()) return;
    const state = this.unknown ? "unknown" : "ok", reason = this.unknown || "";
    const key = `${state}\n${reason}\n${this.cliVersion ?? ""}`;
    if (key === this.reported) return;
    const folder = `${this.home}/attention`, path = `${folder}/.health.json`;
    try {
      if (await readTextFile(`${this.home}/manager.toml`) === null) { this.reported = key; return; }
      const before = await readTextFile(path);
      let old = null;
      try { old = JSON.parse(before); } catch { /* none yet, or not ours: replaced */ }
      if (old?.state === state && (old.reason || "") === reason && old.mod === PROTOCOL
        && old.cli === (this.cliVersion ?? null)) { this.reported = key; return; }
      const since = old?.state === state && old.since ? old.since : Math.floor(Date.now() / 1000);
      if (before === null) await exec("mkdir", ["-p", folder]);
      await writeTextFile(path, JSON.stringify({ state, reason, since, mod: PROTOCOL, cli: this.cliVersion ?? null,
        home: this.home }, null, 2) + "\n", before);
      this.reported = key;
    } catch { /* another face wrote first, or the disk refused: the next refresh tries again */ }
  }

  async refresh(cx) {
    if (this.reading) { this.again = true; return; }
    this.reading = true;
    try {
      if (this.differ && await this.versionProblem()) throw Object.assign(new Error(this.differ), { plain: true });
      const out = await this.cli_json(["list", "--json"]);
      this.items = out.items;
      this.spaceNames = out.spaces || {};
      this.unknown = null;
      if (out.queue && out.queue !== this.watching) this.watch(out.queue, cx);
      if (this.selected && !this.items.some((i) => i.id === this.selected)) {
        this.selected = null;
        this.detail = null;
        this.reset();
      }
    } catch (e) {
      this.unknown = e?.plain ? e.message : `the queue can't be read. ${String(e?.message ?? e)}`;
    } finally {
      this.reading = false;
      this.report();
      cx.notify();
      if (this.again) { this.again = false; this.refresh(cx); }
    }
  }

  watch(folder, cx) {
    this.watching = folder;
    cx.spawn(async (cx) => {
      while (this.watching === folder) {
        let changed;
        try { changed = await watchFolder(folder); } catch { return; }      // the timer still refreshes
        if (this.watching !== folder) return;
        if (changed?.length && changed.every((p) => String(p).endsWith(".health.json"))) continue;   // ours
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
      this.items = (this.items || []).filter((i) => i.id !== id);
      this.selected = null;
      this.detail = null;
      this.reset();
      const rest = this.visible();
      if (rest.length) this.select(rest[0].id, cx);
      this.refresh(cx);
    });
  }

  // The tab this copy is in, {space, tab}. Props carry no pane id, and Herdr draws only the shown
  // tab's panes: while render() runs, the shown tab is this copy's. Never asked anywhere else: with
  // two Attention tabs, a hidden copy would take the other one's.
  findMine() {
    const space = activeSpace(), tab = shownTab();
    if (!space || !tab || !panes().some((p) => p.tab === tab && p.mod === "attention" && !p.terminal)) return null;
    return { space: space.id, tab };
  }

  // This tab's space and tab ids ("space:tab"), for the CLI's --into and --from.
  here() {
    const m = this.mine;
    return m && spaces().some((s) => s.id === m.space && (s.tabs || []).some((t) => t.id === m.tab))
      ? `${m.space}:${m.tab}` : null;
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

  // While an agent is in this tab: hidden (another tab or space shown) sends it home. Timers run
  // in a hidden tab's copy (tried).
  guard(cx) {
    if (!this.mine || !this.cli) return;
    const terminals = panes().filter((p) => p.tab === this.mine.tab && p.terminal).map((p) => p.terminal);
    const key = terminals.join(" ");
    if (key !== this.terminalsKey) {           // which of them Discuss moved: their labels say
      this.terminalsKey = key;
      if (!terminals.length) this.visitors = [];
      else this.cli_json(["visitors", "--from", `${this.mine.space}:${this.mine.tab}`])
        .then((out) => { if (this.terminalsKey === key) this.visitors = out.visitors || []; }).catch(() => {});
    }
    const shown = shownTab() === this.mine.tab;
    if (shown || !(this.visitors?.length || this.discussing) || this.leaving) return;
    this.leaving = true;              // once per hiding: back only moves the ones Discuss moved
    this.sendBack(cx, !this.discussing).finally(() => { this.leaving = shownTab() !== this.mine?.tab; });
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

  // The Attention tab, in the manager's space: shown if it is open (on item `id`), else made.
  openTab(id) {
    const space = spaces().find((s) => s.name === MANAGER_SPACE);
    const ids = new Set((space?.tabs || []).map((t) => t.id));
    const tab = panes().find((p) => p.mod === "attention" && !p.terminal && (space ? ids.has(p.tab) : true));
    if (tab) {
      if (id) setShared("attention.select", { tab: tab.tab, id });
      if (space) run("space.select", { id: space.id });
      run("tab.select", { id: tab.tab });
      return;
    }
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
    const mine = this.findMine();
    if (mine && (mine.tab !== this.mine?.tab || mine.space !== this.mine?.space)) {
      const first = !this.mine;
      this.mine = mine;
      if (first && this.cli) {        // an agent left here (a restart): home
        cx.timer.after(0, (cx) => this.sendBack(cx, true));
      }
    }
    const asked = shared("attention.select");          // the panel asked this tab for an item
    if (asked && this.mine && asked.tab === this.mine.tab) {
      setShared("attention.select", null);
      if (asked.id !== this.selected) this.select(asked.id, cx);
    }
    return h_flex().id("attention").size_full().min_h(0).items_start().bg(t.background).text_color(t.foreground).text_size(13)
      .on_size_change((size, cx) => { this.size = size; })
      .on_mouse_move((e) => { if (e?.position && e?.local_position) {
        this.origin = { x: e.position.x - e.local_position.x, y: e.position.y - e.local_position.y }; } })
      .child(this.list(t))
      .child(v_flex().id("attention-item").flex_1().h_full().min_w(0).min_h(0).border_l(1).border_color(t.border)
        .child(this.item(t)));
  }

  // The colour of an initiative: its space's in the sidebar (shared "space.colors"), else one of the
  // same palette, from its name.
  color(initiative, t) {
    const name = initiative === "manager" ? MANAGER_SPACE : (this.spaceNames[initiative] || initiative);
    const space = spaces().find((s) => s.name === name);
    const picked = space && (shared("space.colors") || {})[space.id];
    if (typeof picked === "string" && /^#[0-9a-f]{6}$/i.test(picked)) return picked;
    return t[picked] ?? t[PALETTE[hash(initiative) % PALETTE.length]];
  }

  badge(item, t) {
    const name = where(item);
    if (!name) return null;
    const color = this.color(name, t);
    return h_flex().flex_none().max_w(150).h(18).px(6).gap(5).items_center().rounded(4).border_1()
      .border_color(color).text_size(10.5).font_medium().text_color(t.foreground)
      .child(div().flex_none().w(6).h(6).rounded(3).bg(color))
      .child(div().min_w(0).truncate().child(name));
  }

  // The badges of a row: kind, initiative; then `extra`, the age.
  badges(item, t, extra) {
    const b = this.badge(item, t);
    return h_flex().gap(6).items_center()
      .child(this.kind(item.kind, t))
      .when(Boolean(b), (el) => el.child(b))
      .child(div().flex_1().min_w(0).truncate().text_size(11).text_color(t.dim).child(extra || ""))
      .child(div().flex_none().text_size(11).text_color(t.dim).child(ago(item.updated)));
  }

  // The filter: one chip per initiative with items (and the filter's own, if it has none left),
  // with how many; a click shows only that initiative's, again shows all. Only when there is a choice.
  filters(t) {
    const counts = {};
    for (const i of this.items || []) { const w = where(i) || "other"; counts[w] = (counts[w] || 0) + 1; }
    if (this.only && !(this.only in counts)) counts[this.only] = 0;
    const names = Object.keys(counts).sort();
    if (names.length < 2 && !this.only) return null;
    return h_flex().id(`attention-filters-${this.part}`).flex_none().flex_wrap().px(10).py(6).gap(5)
      .border_b(1).border_color(t.border)
      .children(names.map((name) => {
        const on = this.only === name, color = this.color(name, t);
        return h_flex().id(`f-${name}`).flex_none().h(20).px(6).gap(5).items_center().rounded(4).border_1()
          .border_color(on ? color : t.border).when(on, (el) => el.bg(t.selected)).cursor_pointer()
          .text_size(10.5).text_color(on || !this.only ? t.foreground : t.muted).hover((s) => s.bg(t.hover))
          .tooltip(on ? "Show every initiative's items" : `Only ${name}'s items`)
          .on_click((_e, cx) => { cx.stop_propagation(); this.filter(name, cx); })
          .child(div().flex_none().w(6).h(6).rounded(3).bg(color))
          .child(div().min_w(0).truncate().child(name))
          .child(div().flex_none().text_color(t.dim).child(String(counts[name])));
      }));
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
        .tooltip(this.unknown ? `Attention is unknown: ${this.unknown}`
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
    const shown = this.visible();
    const head = this.unknown ? "unknown" : this.items === null ? "…" : String(items.length);
    return v_flex().id("attention-panel").size_full().min_h(0).bg(t.background).text_color(t.foreground).text_size(12.5)
      .child(h_flex().id("attention-panel-head").h(32).flex_none().px(12).gap(8).items_center().cursor_pointer()
        .hover((s) => s.bg(t.hover)).tooltip("Open the Attention tab").on_click(() => this.openTab())
        .child(div().flex_none().font_semibold().child("Attention"))
        .child(div().flex_none().px(5).rounded(4).border_1().border_color(this.unknown || items.length ? t.blocked : t.border)
          .text_size(10.5).text_color(this.unknown || items.length ? t.blocked : t.muted).child(head))
        .child(div().flex_1())
        .child(div().id("attention-panel-refresh").px(6).rounded(5).text_color(t.muted).cursor_pointer()
          .hover((s) => s.bg(t.hover)).tooltip("Read the queue again")
          .on_click((_e, cx) => { cx.stop_propagation(); this.refresh(cx); }).child("↻")))
      .when(Boolean(this.unknown), (el) => el.child(div().px(12).py(6).text_size(12).text_color(t.blocked)
        .child(`Unknown: ${this.unknown}`)))
      .when(!this.unknown && this.items !== null, (el) => { const f = this.filters(t); return f ? el.child(f) : el; })
      .child(v_flex().id("attention-panel-rows").flex_1().min_h(0).overflow_y_scrollbar().px(6).pb(6).gap(1)
        .when(this.items === null && !this.unknown, (el) => el.child(div().p(8).text_color(t.dim).child("Reading…")))
        .when(this.items !== null && !items.length && !this.unknown, (el) => el.child(div().p(8)
          .text_color(t.dim).child("Nothing needs you.")))
        .when(this.items !== null && items.length > 0 && !shown.length, (el) => el.child(div().p(8)
          .text_color(t.dim).child(`Nothing for ${this.only}.`)))
        .children(shown.map((i) => v_flex().id(`p-${i.id}`).flex_none().px(8).py(6).gap(3).rounded(6)
          .cursor_pointer().hover((s) => s.bg(t.hover)).tooltip(i.title || "")
          .on_click(() => this.openTab(i.id))
          .child(this.badges(i, t))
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
        .child(div().flex_none().font_semibold().child("Attention"))
        .when(this.items !== null && !this.unknown, (el) => el.child(div().flex_none().px(5).py(1).rounded(4).border_1()
          .border_color(t.border).text_size(10.5).text_color(t.muted).child(String(items.length))))
        .child(div().flex_1())
        .child(div().id("attention-refresh").px(6).rounded(5).text_color(t.muted).cursor_pointer()
          .hover((s) => s.bg(t.hover)).tooltip("Read the queue again")
          .on_click((_e, cx) => this.refresh(cx)).child("↻")))
      .when(Boolean(this.unknown), (el) => el.child(div().px(14).py(8).text_size(12).text_color(t.blocked)
        .child(`Unknown: ${this.unknown}`)))
      .when(!this.unknown && this.items !== null, (el) => { const f = this.filters(t); return f ? el.child(f) : el; })
      .child(v_flex().id("attention-rows").flex_1().min_h(0).overflow_y_scrollbar().p(6).gap(2)
        .when(this.items === null && !this.unknown, (el) => el.child(div().p(8).text_color(t.dim).child("Reading…")))
        .when(this.items !== null && !items.length && !this.unknown, (el) => el.child(div().p(8)
          .text_color(t.dim).child("Nothing needs you.")))
        .when(this.items !== null && items.length > 0 && !this.visible().length, (el) => el.child(div().p(8)
          .text_color(t.dim).child(`Nothing for ${this.only}.`)))
        .children(this.visible().map((i) => this.row(i, t))));
  }

  row(i, t) {
    const on = i.id === this.selected;
    const by = i.raised_by_desc && !i.raised_by_desc.startsWith("initiative manager") ? (i.raised_by || "") : "";
    return v_flex().id(`row-${i.id}`).flex_none().px(10).py(7).gap(4).rounded(7).cursor_pointer()
      .when(on, (el) => el.bg(t.selected))
      .hover((s) => s.bg(on ? t.selected : t.hover))
      .on_click((_e, cx) => this.select(i.id, cx))
      .child(this.badges(i, t, by))
      .child(div().truncate().font_medium().text_color(i.error ? t.blocked : t.foreground)
        .child(i.error ? `unreadable: ${i.error}` : i.title));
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
    const who = [d.raised_by_desc || d.raised_by, ago(d.created) && `raised ${ago(d.created)} ago`]
      .filter(Boolean).join(" · ");
    const badge = this.badge(d, t);
    return v_flex().size_full().min_h(0)
      .child(v_flex().id("attention-detail").flex_1().min_h(0).overflow_y_scrollbar().px(22).py(16)
       .child(v_flex().w_full().max_w(980).gap(14)
        .child(h_flex().gap(8).items_center()
          .child(this.kind(d.kind, t))
          .when(Boolean(badge), (el) => el.child(badge))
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
    if (pv.same_as_body) return box.child(div().text_size(12).text_color(t.dim).child("Its text is the body above."));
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
