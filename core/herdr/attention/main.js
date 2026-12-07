// Attention: the things that need the owner, from chief-of-staff's queue (docs/design/attention.md).
//
// Three faces, by props:
//   {part: "sidebar"}   the sidebar's Attention section (the `attention` layout, core/bin/attention.py
//                       install-layout): "Attention" and how many, then the items grouped by
//                       initiative (each group folds, remembered); a click shows that item in the
//                       Attention pane
//   (none)              the Attention pane: one item, answered with Submit, talked over with
//                       Discuss, put away with Drop. It opens in the tab shown, right of the focused
//                       pane; never a tab of its own, and one at a time: one open in another tab is
//                       closed first. A click on another item switches it (shared SHOWN). When the
//                       item leaves the list (answered here or elsewhere) it moves on to the next,
//                       and closes when none is left, unless something typed would be lost
//   {part: "titlebar"}  the bar of the window Discuss shows the agent in
// {queue: "<folder>"} reads another queue (tests, trying it out). Earlier releases' faces,
// {part: "button"}, {part: "panel"} (or "summary"), draw nothing: install-layout takes them out.
//
// Every item, in every space; the section counts them all. Each item's group is its initiative, in
// that initiative's space's sidebar colour (cos's mapping: initiative.toml `space`, else its name;
// shared "space.colors"), or a colour of its own from the name.
// Key commands (keys.json, "<key>": "attention:<command>", or `herdr-app do attention.<command>`):
// toggle (the palette's entry: the pane on the newest item, or closed), open, next, prev, discuss,
// drop, close (ends Discuss).
//
// Discuss points at the agent; it never moves one (2026-12-07). The CLI's `discuss` names a live
// agent to talk the item over with, and the pane shows its terminal in a Herdr window over the
// bottom of the item ({kind: "window"}, a titlebar face and the terminal), while the terminal stays
// in its own tab and space. A click in the window gives it the keyboard. An agent already in the pane's
// own tab is focused instead. An ended one is resumed in a new tab of its initiative's space, and
// with nothing to resume an assistant briefed on the item starts there (the CLI's `assistant`): End
// closes that tab (`end`), and the next Discuss resumes the assistant. An item whose initiative
// manager raised it, while that is down: the CLI starts it light in the background and answers
// {starting}; the pane says so and asks again every STARTING_MS until it can show it (or the CLI
// gives up); End leaves it running in its tab. "End", `close`, another item shown, or closing the
// pane close the window and end the discussion. The window goes with the pane's tab: shown another
// tab or space, it closes, and it opens again when the pane's tab is shown (DISCUSS, shared, says
// which window is open and why it closed). Its × only closes the window. While Discuss is open the
// agent may raise the item again with the same key: the queue is watched, and the item shown is
// read again, keeping what was picked and typed. An earlier release moved the agent below the
// item; a pane sends home whatever that left in its tab, once, when it starts (`back --from`).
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
import { View, div, svg } from "gpui-kit";
import { v_flex, h_flex, InputState, Input, TextView, Editor, EditorState } from "gpui-base";
import { exec, appHome, props, theme, settings, spaces, panes, run, watchFolder, openOverlay,
  closeOverlay, window, checking, nextCommand, shared, setShared, layout, readTextFile,
  writeTextFile, focused } from "herdr";

const PROTOCOL = 6;             // what this mod needs of the CLI: core/lib/attention.py PROTOCOL, raised together
const NAME = "attention";       // this mod's folder in mods/ (a trial copy under another name says its own)
const SHOWN = `${NAME}.shown`;  // shared: the id of the item the pane shows
const DISCUSS = `${NAME}.discuss`;   // shared: Discuss's window, {item, terminal, tab, pane, overlay, open, hidden}
const WINDOW = "attention-discuss";  // its key: one at a time, and Herdr remembers where it was dropped
const SECTION = "attention-section";   // the sidebar block's id in the layout (install-layout)
const REFRESH_MS = 30000;
const STARTING_MS = 2000;       // Discuss asks again this often while an initiative manager starts
const HIDE_MS = 250;            // Discuss's window looks this often whether its pane's tab is still shown
const WIDTH = 0.45;             // a new pane's share of the pane it split (then resizable)
const FRESH_MS = 15000;         // a pane opened this recently is new: it sizes itself
const NARROW = 160;             // a sidebar narrower than this is a rail (sheet-side)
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

// The space a tab is in.
function spaceOf(tab) {
  return spaces().find((s) => (s.tabs || []).some((t) => t.id === tab))?.id || null;
}

// Every Attention pane (one at most, but an earlier release's Attention tab may still be open).
function attentionPanes() {
  return panes().filter((p) => p.mod === NAME && !p.terminal);
}

// The item to show once `gone` has left the list: the next one after it in the order the list had
// (`before`, ids; the CLI lists them in the sidebar's order) that is still open, else the first;
// null when nothing is left.
function following(before, gone, items) {
  const open = new Set(items.map((i) => i.id));
  const at = gone ? before.indexOf(gone) : -1;
  return (at < 0 ? [] : before.slice(at + 1)).find((id) => open.has(id)) ?? items[0]?.id ?? null;
}

function stored(key) {
  try { return JSON.parse(localStorage.getItem(key)); } catch { return null; }
}

function store(key, value) {
  try { localStorage.setItem(key, JSON.stringify(value)); } catch { /* fine: not remembered */ }
}

export default class Attention extends View {
  init(_props, cx) {
    const p = props() || {};
    this.part = p.part || "pane";
    this.queueArgs = p.queue ? ["--queue", p.queue] : [];
    if (!["pane", "sidebar", "titlebar"].includes(this.part)) return;     // a retired face: nothing to do
    if (this.part === "titlebar") {            // `attention.close` closes the Discuss window too
      cx.spawn(async () => { for (;;) { if (await nextCommand() === "close") this.closeWindow(false); } });
      // Herdr doesn't draw a window's face again when another tab is shown: it looks for itself.
      cx.timer.every(HIDE_MS, () => this.followTab());
      return;
    }
    this.items = null;          // the open items; null until the first read
    this.unknown = null;        // why the queue can't be read
    this.cli = null;
    this.selected = null;       // the pane: the item shown
    this.followed = undefined;  // the pane: the last SHOWN it followed
    this.detail = null;         // the selected item, from `show`
    this.flash = null;          // {text, error}
    this.busy = false;
    this.origin = null;         // the pane's top left, in window px (for the Discuss window)
    this.size = null;
    this.discussing = null;     // {item, terminal, ends, here, out}: the agent Discuss shows (out: the CLI's answer)
    this.starting = null;       // the item whose initiative manager Discuss is starting (it asks again)
    this.folded = new Set(this.part === "sidebar" ? (stored("sidebar.folded") || []) : []);
    this.spaceNames = {};       // initiative → its space's name (from the CLI)
    this.fresh = Date.now() - (Number(p.opened) || 0) < FRESH_MS;     // just opened, not restarted
    this.reset();
    let found;
    // Every CLI call waits for this: the CLI is found (or why not) only after a readlink, and a pane
    // opened from the section asks for its item at once.
    this.ready = new Promise((resolve) => { found = resolve; });
    if (checking()) { found(); return; }
    this.mine = null;           // the pane: {space, tab, pane} it is, learnt while it is drawn (render)
    cx.spawn(async (cx) => {
      try {
        const r = await exec("readlink", ["-f", `${appHome()}/mods/${NAME}`]);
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
      } finally {
        found();
      }
      await this.versionProblem();          // the first refresh says it, if there is one
      await this.refresh(cx);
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

  // The pane closes (its × or Herdr's): the discussion ends, its window with it. The window's own
  // face closing (×, its terminal ended, a tab switch) says the window is shut.
  async close(_cx) {
    if (this.part === "titlebar") {
      const w = shared(DISCUSS), p = props() || {};
      if (w?.overlay === p.overlay && w.open) setShared(DISCUSS, { ...w, open: false });
      return;
    }
    if (this.part !== "pane" || !this.mine) return;
    await this.endDiscussion(null, true);
  }

  command(c, cx) {
    // The section answers the palette when the layout has it; else the pane in the tab shown closes.
    const sectionHere = Boolean(findNode(layout(), SECTION));
    if (c === "toggle" || c === "open") {
      if (this.part === "sidebar" && sectionHere) this.toggle(c === "open");
      else if (this.part === "pane" && !sectionHere && c === "toggle" && this.mine?.tab === shownTab()) this.closePane(cx);
      return;
    }
    if (this.part !== "pane") return;
    const items = this.items || [];
    const at = items.findIndex((i) => i.id === (shared(SHOWN) ?? this.selected));
    if (c === "next" || c === "prev") {
      const n = items.length ? (at < 0 ? 0 : (at + (c === "next" ? 1 : items.length - 1)) % items.length) : -1;
      if (n >= 0) {
        this.show(items[n].id);
        if (items[n].id !== this.selected) this.select(items[n].id, cx);   // not only when drawn (follow)
      }
    } else if (c === "discuss") {
      this.discuss(cx);
    } else if (c === "drop") {
      this.submit(cx, true);
    } else if (c === "close") {
      this.endDiscussion(cx);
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
    await this.ready;
    if (!this.cli) throw new Error(this.unknown || "the CLI wasn't found");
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

  // The list again; `changed`: the queue changed (the watch), so the pane reads its item again too.
  async refresh(cx, changed) {
    if (this.reading) { this.again = true; this.againChanged = this.againChanged || Boolean(changed); return; }
    this.reading = true;
    try {
      if (this.differ && await this.versionProblem()) throw Object.assign(new Error(this.differ), { plain: true });
      const out = await this.cli_json(["list", "--json"]);
      const before = (this.items || []).map((i) => i.id);
      this.items = out.items;
      this.spaceNames = out.spaces || {};
      this.unknown = null;
      if (out.queue && out.queue !== this.watching) this.watch(out.queue, cx);
      if (this.part === "pane") this.settle(before, changed, cx);
    } catch (e) {
      this.unknown = e?.plain ? e.message : `the queue can't be read. ${String(e?.message ?? e)}`;
    } finally {
      this.reading = false;
      this.report();
      cx.notify();
      if (this.again) {
        const c = this.againChanged;
        this.again = this.againChanged = false;
        this.refresh(cx, c);
      }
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
        await this.refresh(cx, true);
      }
    });
  }

  // Read an item for the pane. `keep`: the same item again (it changed): what was picked stays where
  // it still fits, and the boxes being typed in stay.
  load(id, cx, keep) {
    cx.spawn(async (cx) => {
      try {
        const item = await this.cli_json(["show", id, "--json"]);
        if (this.selected !== id) return;
        if (this.flash?.error) this.flash = null;       // an error is about the last attempt: this one worked
        const again = Boolean(keep && this.detail?.id === id);
        // Nothing new: Discuss recording the item's assistant on it is bookkeeping, not a change.
        const plain = (i) => JSON.stringify({ ...i, assistant: 0, assistant_session: 0, assistant_brief: 0 });
        if (again && plain(item) === plain(this.detail)) { this.detail = item; return; }
        const was = again ? { choice: this.choice, answers: this.answers, note: this.note, free: this.free } : null;
        if (again) {                            // keep the boxes from reset(); release the ones it lost
          for (const [qid, s] of Object.entries(this.free)) {
            if (!(item.questions || []).some((q) => q.id === qid && q.free)) s.release?.();
          }
          this.note = null;
          this.free = {};
        }
        this.reset();
        this.detail = item;
        const choices = item.options?.length || item.questions?.length;
        this.note = was?.note || InputState.new({ placeholder: choices ? "A note for the agent (optional)" : "Your answer" });
        for (const q of item.questions || []) {
          if (q.free) this.free[q.id] = was?.free[q.id] || InputState.new({ placeholder: q.options.length ? "…or type an answer" : "Your answer" });
          if (was && q.options.includes(was.answers[q.id])) this.answers[q.id] = was.answers[q.id];
        }
        if (was && (item.options || []).includes(was.choice)) this.choice = was.choice;
        const pv = item.preview || {};
        if (pv.type === "code" || pv.type === "html") {
          const t = theme();
          this.code = EditorState.new({ language: pv.language || "text", readonly: true, value: pv.text,
            syntax: { keyword: t.ansi5, string: t.ansi2, comment: t.dim, function: t.ansi4, type: t.ansi3,
              number: t.ansi1, constant: t.ansi6 } });
        }
        if (again) this.flash = { text: "The item changed: this is the new version.", error: false };
      } catch (e) {
        this.flash = { text: String(e?.message ?? e), error: true };
      }
      cx.notify();
    });
  }

  // The pane: show this item (it follows SHOWN). Another item ends the discussion of the one before.
  select(id, cx) {
    if (this.discussing && this.discussing.item !== id) this.endDiscussion(cx, true);
    this.selected = id;
    this.gone = null;
    this.flash = null;
    this.detail = null;
    this.reset();
    if (id) this.load(id, cx);
    cx.notify();
  }

  // Any face: the item the pane shows, for every copy (the pane follows it, the section marks it).
  show(id) {
    setShared(SHOWN, id || null);
  }

  // The pane, before it acts: SHOWN is the item the owner sees, and render() follows it only while
  // Herdr draws the window. A hidden one (behind another, minimized, on another workspace) isn't
  // drawn, so a command or a key binding sent to it (next, prev, open) can have moved SHOWN on
  // without the pane: it catches up first, never acting on the item shown before. Whether it had to.
  follow(cx) {
    const want = shared(SHOWN) ?? null;
    if (want === this.selected) return false;
    this.select(want, cx);
    return true;
  }

  // The pane after a read. The item shown is still open: read again if it changed. It left the list
  // (answered in chat, dropped elsewhere, decided by the dispatcher), or none is shown: on to the
  // next one, or the pane closes when nothing is left. Not while an answer is on its way (Submit
  // and Drop move on themselves), and never over something typed: the item stays, marked closed.
  settle(before, changed, cx) {
    if (!this.items || this.unknown || this.closing) return;
    const id = shared(SHOWN) ?? this.selected ?? null;    // a click the pane hasn't followed yet wins
    const listed = id && this.items.find((i) => i.id === id);
    if (listed) {
      if (id !== this.selected) { this.select(id, cx); return; }    // just opened, or clicked: drawn or not
      const failed = !this.detail && this.flash?.error;    // its read failed: try again
      if (this.gone?.id === id || changed || failed || (this.detail && listed.updated !== this.detail.updated)) {
        this.gone = null;
        this.load(id, cx, true);                          // updated in place, raised again, or unread: read it
      }
      return;
    }
    if (this.busy || (id && this.gone?.id === id)) return;
    if (id && id === this.selected && this.typed()) {
      this.gone = { id, before };
      this.flash = { text: "Answered elsewhere: this item is closed, and what you typed wasn't sent. "
        + "Copy it if you need it, then move on.", error: false };
      return;
    }
    this.moveOn(id, before, cx);
  }

  // Whether something typed would be lost: the note, or a typed answer to a question.
  typed() {
    return [this.note, ...Object.values(this.free)].some((s) => s && s.value().trim());
  }

  // On from `gone` (answered, dropped, closed elsewhere): the next item in the list's order, else
  // the first; nothing left, the pane closes as its × would (the discussion ends first).
  moveOn(gone, before, cx) {
    const next = following(before, gone, this.items || []);
    if (!next) {
      if (this.mine) { this.closing = true; this.closePane(cx); }   // not drawn yet: drawing settles it
      return;
    }
    this.show(next);
    this.select(next, cx);
  }

  // --- the pane: where it is, opening and closing ----------------------------------------------------

  // The pane this copy is, {space, tab, pane}. Props carry no pane id, and Herdr draws only the shown
  // tab's panes: while render() runs, the shown tab is this copy's, and it has one Attention pane.
  findMine() {
    const space = activeSpace(), tab = shownTab();
    const pane = tab && attentionPanes().find((p) => p.tab === tab);
    return space && pane ? { space: space.id, tab, pane: pane.pane } : null;
  }

  // This pane's space and tab ids ("space:tab"), for the CLI's --into and --from. Not drawn yet (opened
  // in a hidden window), the only Attention pane there is must be this one.
  here() {
    if (!this.mine) {
      const all = attentionPanes(), space = all.length === 1 ? spaceOf(all[0].tab) : null;
      if (space) this.mine = { space, tab: all[0].tab, pane: all[0].pane };
    }
    const m = this.mine;
    return m && spaces().some((s) => s.id === m.space && (s.tabs || []).some((t) => t.id === m.tab))
      ? `${m.space}:${m.tab}` : null;
  }

  // Close an Attention pane, its discussion first: Herdr calls no close() for a pane in a tab not
  // shown, so its window and what Discuss opened for it are closed from here.
  async closeOne(pane) {
    const w = shared(DISCUSS);
    if (w?.pane === pane.pane) {
      setShared(DISCUSS, null);
      if (w.overlay) { try { closeOverlay(w.overlay); } catch { /* gone already */ } }
      if (w.terminal) { try { await this.cli_json(["end", w.terminal]); } catch { /* closed all the same */ } }
    }
    run("pane.close", { pane: pane.pane });
  }

  // The section (or the palette): the pane in the tab shown, on this item; any other one closed
  // first. Open there already: it shows the item.
  async openPane(id) {
    if (id !== undefined) this.show(id);
    const tab = shownTab();
    if (!tab) return;
    const open = attentionPanes();
    if (open.some((p) => p.tab === tab)) return;
    for (const p of open) await this.closeOne(p);
    const f = focused();
    const target = (f && f.tab === tab && f.pane) || panes().find((p) => p.tab === tab && p.terminal)?.pane
      || panes().find((p) => p.tab === tab)?.pane;
    const q = props() || {};
    run("pane.split", { direction: "right", ...(target ? { pane: target } : {}), mod: NAME,
      props: { ...(q.queue ? { queue: q.queue } : {}), opened: Date.now() } });
  }

  // The palette's toggle: the pane in this tab closes; else it opens, on the item shown last if it
  // is still open, else the newest. `open`: never closes.
  toggle(open) {
    const here = attentionPanes().find((p) => p.tab === shownTab());
    if (here) { if (!open) this.closeOne(here); return; }
    const items = this.items || [];
    if (this.items && !items.length && !this.unknown) return;     // nothing needs you: no empty pane
    const last = shared(SHOWN);
    this.openPane(items.some((i) => i.id === last) ? last : (items[0]?.id ?? null));
  }

  // The pane's ×.
  async closePane(cx) {
    if (!this.mine) return;
    await this.endDiscussion(cx, true);
    run("pane.close", { pane: this.mine.pane });
  }

  // A pane just opened is WIDTH of what it split (Herdr splits in half), once: its left border moves
  // right by the difference.
  fit(size) {
    if (this.fitted || !this.fresh || !this.mine) return;
    this.fitted = true;
    const px = Math.round(size.width * 2 * (0.5 - WIDTH));
    if (px > 0) run("pane.resize", { direction: "right", pane: this.mine.pane, px });
  }

  // --- the pane: Discuss -----------------------------------------------------------------------------

  // One CLI call about Discuss at a time: a quick switch of items must not end and open out of order.
  serial(job) {
    const run = (this.moving || Promise.resolve()).then(job, job);
    this.moving = run.catch(() => {});
    return run;
  }

  // An earlier release moved agents into the pane's tab: whatever it left here goes home, once, when
  // the pane starts.
  async legacyBack() {
    const here = this.here();
    if (!here) return;
    await this.ready;
    if (!this.cli) return;
    try { await this.serial(() => this.cli_json(["back", "--from", here])); } catch { /* nothing more to do */ }
  }

  // Whether Discuss's window is open on the agent this pane discusses.
  windowOpen() {
    const w = shared(DISCUSS), d = this.discussing;
    return Boolean(d && !d.here && w?.open && w.terminal === d.terminal && w.pane === this.mine?.pane);
  }

  // The discussion is over (End, `close`, another item, the pane closing): its window closes, and a
  // tab Discuss opened for it is closed (the CLI's `end`); an agent that runs on its own keeps
  // running in its tab. Quiet: when nobody asked. `cx` may be null (the pane's close()).
  async endDiscussion(cx, quiet) {
    const was = this.discussing;
    this.discussing = null;
    this.starting = null;
    const w = shared(DISCUSS);
    if (w && (!this.mine || w.pane === this.mine.pane)) {
      setShared(DISCUSS, null);
      if (w.overlay) { try { closeOverlay(w.overlay); } catch { /* gone already */ } }
    }
    if (!was?.terminal) return;
    try {
      const out = await this.serial(() => this.cli_json(["end", was.terminal]));
      if (!quiet) {
        this.flash = { text: out.closed ? (was.out?.assistant ? "Closed the assistant: Discuss resumes it."
          : "Closed the conversation Discuss opened.")
          : `${was.out?.who || was.terminal} keeps running in its tab.`, error: false };
      }
    } catch (e) {
      if (!quiet) this.flash = { text: `Couldn't end the discussion with ${was.terminal}: ${String(e?.message ?? e)}`, error: true };
    }
    cx?.notify();
  }

  // `again`: the pane asking once more while an initiative manager starts (the owner didn't click).
  discuss(cx, again) {
    if (!again) this.follow(cx);
    const id = this.selected;
    if (again && this.starting !== id) return;          // the owner moved on, or it was answered
    this.starting = null;
    if (!id || this.busy || this.gone?.id === id) return;
    if (this.discussing?.item === id && this.windowOpen()) { this.endDiscussion(cx); return; }   // the button reads "End"
    this.busy = true;
    if (!again) this.flash = { text: "Opening the conversation…", error: false };
    cx.notify();
    cx.spawn(async (cx) => {
      try {
        await this.ready;
        if (!this.cli) throw new Error(this.unknown || "the CLI wasn't found");
        const r = await this.serial(() => exec("python3", [this.cli, ...this.queueArgs, "discuss", id], { timeout: 60000 }));
        let out = null;
        try { out = JSON.parse(r.stdout); } catch { /* below */ }
        if (!out) throw new Error(r.stderr.trim().split("\n").pop() || `exit ${r.code}`);
        if (out.error) throw new Error(out.error);
        if (this.selected !== id) {                         // the owner moved on meanwhile: nothing left open
          if (out.ends && out.show) await this.serial(() => this.cli_json(["end", out.show])).catch(() => {});
          return;
        }
        if (out.starting) {                                   // started light, in the background: ask again
          this.starting = id;
          this.flash = { text: out.services
            ? `Starting ${out.starting}'s services (${out.services}) and its manager… it shows here when it's ready.`
            : `Starting ${out.starting}'s manager… it shows here when it's ready.`, error: false };
          cx.timer.after(STARTING_MS, (cx) => this.discuss(cx, true));
          return;
        }
        if (!out.show) throw new Error("the CLI named no agent to show");
        this.here();                                          // where the pane is, drawn or not: the window's tab
        if (this.discussing && this.discussing.terminal !== out.show) await this.endDiscussion(cx, true);
        const why = out.why ? ` (${out.why})` : "";
        if (this.mine && panes().some((p) => p.tab === this.mine.tab && p.terminal === out.show)) {
          this.discussing = { item: id, terminal: out.show, ends: Boolean(out.ends), here: true, out };
          run("pane.focus", { terminal: out.show });
          this.flash = { text: `${out.who || out.show} is in this tab already: focused.`, error: false };
          return;
        }
        this.discussing = { item: id, terminal: out.show, ends: Boolean(out.ends), out };
        const shown = this.openWindow(out);
        const where = `${out.space} / ${out.tab}`;
        this.flash = { text: !shown ? `Herdr wouldn't open a window: this is ${out.who || out.show}'s tab (${where}).`
          : out.assistant === "new"
            ? `Nobody that raised it can be reached, so an assistant in ${out.initiative} (${where}) is in the window, briefed on this item${why}. End closes it; Discuss again resumes it.`
          : out.assistant === "resumed" ? `The item's assistant is resumed (${where})${why}. End closes it.`
          : out.assistant ? `The item's assistant (${where}) is in the window. End closes it; Discuss again resumes it.`
          : out.opened ? `Its conversation is resumed in ${where}${why}. End closes it.`
          : out.ends ? `The conversation Discuss opened (${where}) is in the window. End closes it.`
          : `${out.who || out.show} (${where}) is in the window; it stays in its tab. Click in it to type; End closes the window.`,
          error: false };
      } catch (e) {
        this.flash = { text: String(e?.message ?? e), error: true };
      } finally {
        this.busy = false;
        cx.notify();
      }
    });
  }

  // The agent's terminal in a window over the bottom of this pane, with a bar to drag it by: the
  // terminal stays where it is. Whether it opened (else its tab is shown instead).
  openWindow(out) {
    const zoom = settings()?.zoom || 1;
    const w = this.size ? Math.round(this.size.width * zoom) - 8 : 0.45;
    const h = this.size ? Math.round(this.size.height * zoom * 0.55) : 0.55;
    const title = `${out.who || out.show} · from ${out.space} / ${out.tab}`;
    const spec = { kind: "window", key: WINDOW, width: w, height: h,
      layout: { type: "column", children: [
        { type: "block", size: { px: 32 }, content: { mod: NAME, props: { part: "titlebar", title,
          item: out.title, terminal: out.show, tab: this.mine?.tab, pane: this.mine?.pane } } },
        { type: "block", content: { terminal: out.show } }] } };
    if (this.origin && this.size) {
      spec.at = { x: Math.round(this.origin.x + 4), y: Math.round(this.origin.y + this.size.height * zoom - h - 4) };
    }
    let overlay;
    try {
      overlay = openOverlay(spec);
    } catch {
      run("agent.focus", { terminal: out.show });          // no window: go to its tab instead
      return false;
    }
    setShared(DISCUSS, { item: this.discussing?.item ?? null, terminal: out.show, tab: this.mine?.tab ?? null,
      pane: this.mine?.pane ?? null, overlay: overlay ?? null, open: true, hidden: false });
    // Not focused: Herdr's pane.focus {terminal} picks the agent's own pane, in its own tab, and a
    // window's terminal takes the keyboard only from a click in it.
    return true;
  }

  // The window's face: shut the window once the pane's tab isn't shown (it opens again when it is),
  // or the pane is gone.
  followTab() {
    const p = props() || {};
    if (!p.tab || this.hiding) return;
    const pane = attentionPanes().some((x) => x.pane === p.pane);
    if (pane && shownTab() === p.tab) return;
    this.hiding = true;
    this.closeWindow(pane);
  }

  // The window's own face: shut it. `hidden`: because the pane's tab isn't shown (it opens again
  // when it is), not because the owner closed it.
  closeWindow(hidden) {
    const p = props() || {}, w = shared(DISCUSS);
    if (w?.overlay === p.overlay) setShared(DISCUSS, { ...w, open: false, hidden });
    closeOverlay(p.overlay);
  }

  // --- the pane: answering ---------------------------------------------------------------------------

  payload() {
    const answers = { ...this.answers };
    for (const [qid, state] of Object.entries(this.free)) {
      const typed = state.value().trim();
      if (typed) answers[qid] = typed;
    }
    return { choice: this.choice, answers, note: this.note ? this.note.value().trim() : "" };
  }

  // Send what `args()` makes (an answer, a drop) to the CLI, one at a time. All of it runs in a
  // task, whoever's cx started it: busy is set there and cleared whatever throws.
  act(label, args, cx, after) {
    cx.spawn(async (cx) => {
      if (this.busy) return;
      this.busy = true;
      try {
        this.flash = { text: `${label}…`, error: false };
        cx.notify();
        const out = await this.cli_json(await args());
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

  // The panel's token (attention.py TOKEN, in Herdr's home): it shows the CLI that the owner clicked
  // here, which a relayed permission prompt needs. Made by install-mod; `token` makes it if missing.
  async token() {
    const path = `${appHome()}/cos-panel-token`;
    let text = await readTextFile(path);
    if (text === null && this.cli) {
      try { await this.cli_json(["token"]); } catch { /* the answer says what is missing */ }
      text = await readTextFile(path);
    }
    return (text || "").trim();
  }

  submit(cx, drop) {
    if (this.follow(cx) && !drop && this.selected) {       // what was picked was for another item
      this.flash = { text: "This is the item shown now: nothing was sent. Pick its answer, then Submit.", error: false };   // load() keeps it
      return;
    }
    const id = this.selected;
    if (!id || this.busy || this.gone?.id === id) return;
    const args = drop ? ["drop", id, "--note", this.note ? this.note.value().trim() : ""]     // as shown at the click
      : ["answer", id, "--data", JSON.stringify(this.payload())];
    this.act(drop ? "Dropping" : "Sending", async () => {
      let token = "";
      try { token = await this.token(); } catch { /* without it, an ordinary item is answered all the same */ }
      return token ? [...args, "--panel-token", token] : args;
    }, cx, (_out, cx) => {
      const before = (this.items || []).map((i) => i.id), said = this.flash;
      this.items = (this.items || []).filter((i) => i.id !== id);
      this.moveOn(id, before, cx);
      this.flash = said;                                  // what became of it, under the next one
      this.refresh(cx);
    });
  }

  // --- drawing -------------------------------------------------------------------------------------

  render(cx) {
    const t = theme();
    if (this.part === "titlebar") return this.titlebar(t);
    if (this.part === "sidebar") return this.sidebar(t);
    if (this.part !== "pane") return div();
    const mine = this.findMine();
    if (mine && (mine.pane !== this.mine?.pane || mine.tab !== this.mine?.tab || mine.space !== this.mine?.space)) {
      const first = !this.mine;
      this.mine = mine;
      if (first) {
        cx.timer.after(0, () => this.legacyBack());       // an earlier release's agent left below it goes home
        cx.timer.after(0, (cx) => this.settle([], false, cx));   // nothing left: it closes
      }
    }
    const w = shared(DISCUSS);                 // its tab is shown again: the window it hid comes back
    if (mine && this.discussing && !this.discussing.here && w?.hidden && !w.open && w.pane === mine.pane
      && w.terminal === this.discussing.terminal) {
      setShared(DISCUSS, { ...w, hidden: false });
      const out = this.discussing.out;
      cx.timer.after(0, () => this.openWindow(out));
    }
    const want = shared(SHOWN) ?? null;
    if (want !== this.followed) {              // a click in the section, next, prev, an answer
      this.followed = want;
      if (want !== this.selected) cx.timer.after(0, (cx) => this.select(want, cx));
    }
    return v_flex().id("attention").size_full().min_h(0).bg(t.background).text_color(t.foreground).text_size(13)
      .on_size_change((size) => { this.size = size; this.fit(size); })
      .on_mouse_move((e) => { if (e?.position && e?.local_position) {
        this.origin = { x: e.position.x - e.local_position.x, y: e.position.y - e.local_position.y }; } })
      .child(this.bar(t))
      .child(v_flex().id("attention-item").flex_1().min_h(0).child(this.item(t)));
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

  kind(kind, t, small) {
    const color = t[KIND_COLOR[kind]] ?? t.muted;
    return div().flex_none().px(small ? 4 : 6).py(small ? 0 : 1).rounded(4).border_1().border_color(color)
      .text_color(color).text_size(small ? 10 : 10.5).font_medium().child(kind || "?");
  }

  // A click's cx is good only until its handler returns: kept past an await, it throws (Herdr's
  // stale context), and nothing reports it. So a button's action runs in a task, on the task's cx,
  // and may await (send an answer, send an agent back, close the pane).
  clicked(action) {
    return (_e, cx) => { cx.spawn((cx) => action(cx)); };
  }

  icon(t, id, glyph, tip, action) {
    const click = this.clicked(action);
    return h_flex().id(id).size(24).flex_none().items_center().justify_center().rounded(6).text_color(t.dim)
      .cursor_pointer().hover((s) => s.bg(t.hover).text_color(t.foreground)).tooltip(tip)
      .on_mouse_down("left", (_e, cx) => cx.stop_propagation())
      .on_click((e, cx) => { cx.stop_propagation(); click(e, cx); }).child(glyph);
  }

  // --- the sidebar section --------------------------------------------------------------------------

  // "Attention 3", red while any are open, then the items by initiative (the group with the newest
  // item first), each group folding like Agents' sections. Narrow (a rail): the dot and the count.
  sidebar(t) {
    const items = this.items || [];
    const n = this.unknown ? "?" : this.items === null ? "…" : String(items.length);
    const hot = Boolean(this.unknown) || items.length > 0;
    const width = findNode(layout(), "sidebar")?.size?.px ?? 268;
    const dot = div().flex_none().size(7).rounded_full().bg(hot ? t.blocked : t.idle);
    if (width < NARROW) {
      return h_flex().id("attention-rail").size_full().justify_center().items_start().pt(8)
        .child(h_flex().id("attention-rail-button").h(26).px(6).gap(5).rounded(6).items_center().cursor_pointer()
          .hover((s) => s.bg(t.hover)).tooltip(this.unknown ? `Attention is unknown: ${this.unknown}` : "Attention")
          .on_click(() => this.toggle(false))
          .child(dot).child(div().text_size(11.5).text_color(hot ? t.blocked : t.dim).child(n)));
    }
    const heading = h_flex().h(30).flex_none().mx(8).mt(6).px(8).gap(6).items_center()
      .text_size(11.5).font_medium().text_color(t.dim)
      .tooltip(this.unknown ? `Attention is unknown: ${this.unknown}` : "What needs you: click one to open it beside this tab")
      .child(dot).child("Attention")
      .child(div().text_color(hot ? t.blocked : t.dim).opacity(hot ? 1 : 0.8).child(n))
      .child(div().flex_1())
      .child(this.icon(t, "attention-refresh", "↻", "Read the queue again", (cx) => this.refresh(cx)));
    const section = v_flex().id("attention-section").size_full().min_h(0).text_size(13).child(heading);
    if (this.unknown) {
      return section.child(div().px(16).text_size(12).line_height("18px").text_color(t.blocked).child(`Unknown: ${this.unknown}`));
    }
    if (this.items !== null && !items.length) {
      return section.child(div().px(16).text_size(12).text_color(t.dim).child("Nothing needs you."));
    }
    const groups = [];
    for (const i of items) {
      const name = where(i) || "other";
      const g = groups.find((g) => g.name === name);
      if (g) g.items.push(i); else groups.push({ name, items: [i] });
    }
    const showing = attentionPanes().length ? shared(SHOWN) : null;
    return section.child(v_flex().id("attention-rows").flex_1().min_h(0).px(8).overflow_y_scrollbar().mode("hover")
      .children(groups.flatMap((g) => this.group(g, showing, t))));
  }

  group(g, showing, t) {
    const open = !this.folded.has(g.name);
    const color = this.color(g.name, t);
    const header = h_flex().id(`attention-group-${g.name}`).mt(4).h(26).px(8).gap(7).flex_none().items_center()
      .rounded(7).text_size(11.5).text_color(t.dim).hover((s) => s.bg(t.hover)).cursor_pointer()
      .on_click((_e, cx) => {
        if (open) this.folded.add(g.name); else this.folded.delete(g.name);
        store("sidebar.folded", [...this.folded]);
        cx.notify();
      })
      .child(div().flex_none().size(7).rounded_full().bg(color))
      .child(div().min_w(0).font_medium().truncate().child(g.name))
      .when(!open, (el) => el.child(div().child(String(g.items.length))))
      .child(div().flex_1())
      .child(svg(`mods/workspace-chrome/chevron-${open ? "down" : "right"}.svg`).size(13).text_color(t.dim));
    return [header, ...(open ? g.items.map((i) => this.row(i, showing, t)) : [])];
  }

  row(i, showing, t) {
    const on = i.id === showing;
    return h_flex().id(`row-${i.id}`).h(30).px(8).gap(7).flex_none().items_center().rounded(7).cursor_pointer()
      .when(on, (el) => el.bg(t.selected)).hover((s) => s.bg(on ? t.selected : t.hover))
      .tooltip([i.title, i.raised_by_desc].filter(Boolean).join(" · "))
      .on_click(() => this.openPane(i.id))
      .child(this.kind(i.kind, t, true))
      .child(div().flex_1().min_w(0).truncate().text_color(i.error ? t.blocked : t.foreground)
        .child(i.error ? `unreadable: ${i.error}` : i.title))
      .child(div().flex_none().text_size(11.5).text_color(t.dim).child(ago(i.updated)));
  }

  // --- the pane --------------------------------------------------------------------------------------

  // Its top: which of how many, back and forth, and × (closes it; an agent below goes home).
  bar(t) {
    const items = this.items || [];
    const at = items.findIndex((i) => i.id === this.selected);
    const count = this.unknown ? "unknown" : this.items === null ? "…" : this.gone ? "answered elsewhere"
      : !items.length ? "nothing needs you" : at < 0 ? `${items.length} open` : `${at + 1} of ${items.length}`;
    return h_flex().h(34).flex_none().px(10).gap(4).items_center().border_b(1).border_color(t.border).bg(t.chrome)
      .child(div().flex_none().font_semibold().text_size(12.5).child("Attention"))
      .child(div().flex_none().pl(4).text_size(11.5).text_color(this.unknown ? t.blocked : t.dim).child(count))
      .child(div().flex_1())
      .when(items.length > 1, (el) => el
        .child(this.icon(t, "attention-prev", "‹", "The item before", (cx) => this.command("prev", cx)))
        .child(this.icon(t, "attention-next", "›", "The next item", (cx) => this.command("next", cx))))
      .child(this.icon(t, "attention-close", "×", this.discussing
        ? "Close Attention (and its discussion)" : "Close Attention", (cx) => this.closePane(cx)));
  }

  item(t) {
    if (this.unknown) return div().p(24).text_color(t.blocked).child(`Unknown: ${this.unknown}`);
    if (!this.selected) {
      return div().p(24).text_color(t.dim).child((this.items || []).length ? "Pick an item in the sidebar." : "Nothing needs you.");
    }
    const d = this.detail;
    if (!d) {
      return v_flex().p(24).gap(8).child(div().text_color(t.dim).child("Reading the item…"))
        .when(Boolean(this.flash?.error), (el) => el.child(div().text_color(t.blocked).child(this.flash.text)));
    }
    const who = [d.raised_by_desc || d.raised_by, ago(d.created) && `raised ${ago(d.created)} ago`]
      .filter(Boolean).join(" · ");
    const badge = this.badge(d, t);
    const v = d.updated || "";
    return v_flex().size_full().min_h(0)
      .child(v_flex().id("attention-detail").flex_1().min_h(0).overflow_y_scrollbar().px(22).py(16)
       .child(v_flex().w_full().max_w(980).gap(14)
        .child(h_flex().gap(8).items_center()
          .child(this.kind(d.kind, t))
          .when(Boolean(badge), (el) => el.child(badge))
          .child(div().flex_1().min_w(0).truncate().text_size(12).text_color(t.dim).child(who)))
        .child(div().text_size(18).font_semibold().child(d.title))
        .child(this.section("About", d.about, t, false, v))
        .child(this.section("To decide", d.decide, t, false, v))
        .when(Boolean(d.recommendation), (el) => el.child(this.section("Recommendation", d.recommendation, t, true, v)))
        .child(this.controls(d, t))
        .when(Boolean(d.body), (el) => el.child(v_flex().gap(6).pt(6).border_t(1).border_color(t.border)
          .child(this.markdown(`body-${d.id}-${v}`, d.body))))
        .when(Boolean(d.preview?.path), (el) => el.child(this.preview(d.preview, t)))))
      .child(this.actions(t));
  }

  // The item's Markdown, selectable, its links live: a web address opens in the browser (with
  // TextView's own opening, a click did nothing); anything else, a file path say, does nothing. The
  // CLI's `show` has made bare addresses links already. The ids carry the item's version: a view
  // keeps its text by id, so a changed item gets new ones.
  markdown(id, text) {
    return TextView.markdown(id, text).selectable(true).on_link_click((url, cx) => {
      if (!/^https?:\/\/[^/\s]/i.test(url)) return;
      try { cx.open_url(url); } catch { /* refused: nothing to do */ }
    });
  }

  section(title, text, t, accent, version) {
    return v_flex().gap(4)
      .child(div().text_size(11.5).font_medium().text_color(accent ? t.accent : t.dim).child(title))
      .child(this.markdown(`s-${title}-${this.selected}-${version}`, text || ""));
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
      .tooltip(tip).on_click(this.clicked(action)).child(label);
    const d = this.discussing;
    const on = Boolean(d && !d.here && d.item === this.selected);   // a discussion of this item, in a window
    const open = on && this.windowOpen();
    const row = h_flex().px(22).pt(10).pb(this.flash?.text ? 4 : 10).gap(8).items_center().flex_wrap();
    const gone = this.gone;                 // closed elsewhere, kept for what was typed: one way on
    const more = Boolean(gone && this.items?.length);
    const buttons = gone
      ? row.child(button("attention-move-on", more ? "Next item" : "Close", true,
        `${more ? "On to the next item" : "Close Attention"}: what you typed here goes`,
        (cx) => this.moveOn(gone.id, gone.before, cx)))
      : row
        .child(button("attention-submit", "Submit", true, "Send the answer to its initiative manager (or the manager), which relays it",
          (cx) => this.submit(cx, false)))
        .child(open
          ? button("attention-discuss", "End", false, d.ends ? "End the discussion: close the window and the tab Discuss opened"
            + (d.out?.assistant ? " (Discuss resumes the assistant)" : "")
            : "End the discussion: close the window (the agent keeps running in its tab)", (cx) => this.discuss(cx))
          : button("attention-discuss", "Discuss", false, on ? "Show the agent's window again"
            : "Talk it over with the agent that raised it (or an assistant in its initiative), in a window over the item",
            (cx) => this.discuss(cx)))
        .child(button("attention-drop", "Drop", false, "Take it off the list; the agent is told",
          (cx) => this.submit(cx, true)))
        .when(on && !open, (el) => el.child(button("attention-end", "End discussion", false,
          d.ends ? "Close the tab Discuss opened" : "End the discussion (the agent keeps running in its tab)",
          (cx) => this.endDiscussion(cx))));
    return v_flex().flex_none().border_t(1).border_color(t.border).bg(t.chrome)
      .child(buttons)
      .when(Boolean(this.flash?.text), (el) => el.child(div().px(22).pb(10).text_size(12)
        .text_color(this.flash.error ? t.blocked : t.muted).child(this.flash.text)));
  }

  // The bar of Discuss's window: who it is and where it runs, its tab, ×. The window belongs to the
  // pane's tab: shown another tab or space, or the pane gone, it closes (followTab; the pane opens
  // it again when its tab is shown).
  titlebar(t) {
    const p = props() || {};
    const button = (id, label, tip, action) => div().id(id).h(22).px(8).flex_none().flex().items_center()
      .rounded(5).text_size(12).text_color(t.muted).cursor_pointer().hover((s) => s.bg(t.hover).text_color(t.foreground))
      .on_mouse_down("left", (_e, cx) => cx.stop_propagation())
      .tooltip(tip).on_click(action).child(label);
    return h_flex().id("attention-titlebar").size_full().px(10).gap(8).items_center().bg(t.chrome)
      .border_b(1).border_color(t.border).text_color(t.foreground).text_size(12.5)
      .child(div().flex_none().text_color(t.accent).child("Discuss"))
      .child(div().flex_1().min_w(0).truncate().font_medium().tooltip(p.item || "").child(p.title || ""))
      .child(button("attention-go", "Its tab", "Show the agent's own tab", () => {
        run("agent.focus", { terminal: p.terminal });
        this.closeWindow(true);
      }))
      .child(button("attention-close", "×", "Close the window (the agent keeps running)", () => this.closeWindow(false)));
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
    if (pv.type === "markdown") return box.child(this.markdown(`file-${this.selected}-${this.detail?.updated || ""}`, pv.text));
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
