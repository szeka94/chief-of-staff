// The header row of an agent space's one view (core/lib/views/, docs/design/views.md): the agent's
// name and status, a [Chat | Terminal] switch at the right end, and, while an agent shows a file on
// top, that file's name (click: show it again) with an x (close it).
//
// Under it is the layout's stack, window-wide. Its children are the tab block ("terminal": Herdr's
// own view of the shown tab, the agent's terminal and anything split beside it), the overlay (the doc
// viewer following this header) and one child per declared view, each holding a space's base panes.
// This mod selects the child for the shown space and remembers each space's face while the window is
// open; after a restart every space opens on its front face (its [view] front, the chat by default).
//
//   a space with no view, or another tab than the agent's shown   → the terminal (plain Herdr)
//   the agent's tab                                               → its face: chat, terminal or overlay
//
// The terminal comes up by itself when the agent needs the owner (status "blocked": a permission
// prompt, a question), and when a pane is added to its tab (Attention's discussion beside it).
// Commands (keys.json, palette, `herdr-app do space-view.<command>`, other mods): toggle, chat,
// terminal, overlay, close, sync (re-read the overlays file, which chat.py view --overlay writes).
import { View, div, svg } from "gpui-kit";
import { h_flex } from "gpui-base";
import { props, theme, spaces, agents, run, readTextFile, writeTextFile, setShared, nextCommand, checking } from "herdr";

export const SHOWN = "space-view.shown";      // shared: {space, path} of the overlay on screen, for the doc viewer
export const FACE = "space-view.face";        // shared: {space, face} on screen, for the chat's composer
const POLL_MS = 2000;                          // the overlays file is re-read this often (and on `sync`)

// The view of the shown space, the shown tab, and whether that tab is the agent's: {space, tab, view, home}.
export function where(list, views) {
  const space = list.find((s) => s.active) || null;
  const tab = space?.tabs.find((tb) => tb.active) || null;
  const view = space ? views.find((v) => v.space === space.name) || null : null;
  return { space, tab, view, home: Boolean(view && tab && tab.name === view.tab) };
}

// The face a space shows: what the owner chose last, else its front; an overlay only while there is one.
export function face(faces, view, overlays) {
  const f = faces[view.space] || view.front || "chat";
  return f === "overlay" && !overlays[view.space] ? (view.front || "chat") : f;
}

// The stack child to show for where we are.
export function child(at, faces, overlays, ids) {
  if (!at.home) return ids.terminal;
  const f = face(faces, at.view, overlays);
  return f === "overlay" ? ids.overlay : f === "chat" ? at.view.child : ids.terminal;
}

// What changed since the last look that brings a space's terminal up by itself: its agent went from
// anything to blocked, or its tab gained a pane. `before` and the result: {space: {status, panes}}.
export function noticed(list, agentList, views, before) {
  const now = {}, up = [];
  for (const v of views) {
    const space = list.find((s) => s.name === v.space);
    const tab = space?.tabs.find((tb) => tb.name === v.tab);
    if (!tab) continue;
    const agent = agentList.find((a) => a.tab === tab.id);
    now[v.space] = { status: agent?.status || null, panes: tab.panes || 0 };
    const was = before[v.space];
    if (!was) continue;
    if (now[v.space].status === "blocked" && was.status !== "blocked") up.push(v.space);
    else if (now[v.space].panes > was.panes) up.push(v.space);
  }
  return { now, up };
}

export default class SpaceView extends View {
  init(_props, cx) {
    const p = props() || {};
    this.ids = { stack: p.stack || "space-view", terminal: p.terminal || "main", overlay: p.overlay || "space-view-overlay" };
    this.views = Array.isArray(p.views) ? p.views : [];
    this.file = typeof p.overlays === "string" ? p.overlays : "";
    this.faces = {};          // space name -> "chat" | "terminal" | "overlay", while the window is open
    this.under = {};          // space name -> the face an overlay covers, to go back to
    this.overlays = {};       // space name -> {path, title, at}, as the file says
    this.seen = {};           // space name -> the overlay's `at` already brought up
    this.text = null;         // the overlays file as last read (writeTextFile's expected)
    this.watch = {};          // noticed()'s memory
    this.selected = null;
    if (checking()) return;
    cx.spawn(async (cx) => { for (;;) { const c = await nextCommand(); await this.command(c, cx); cx.notify(); } });
    cx.timer.every(POLL_MS, (cx) => this.read(cx));
    cx.timer.after(0, (cx) => this.read(cx));
  }

  async read(cx) {
    if (!this.file) return;
    const text = await readTextFile(this.file);
    this.text = text;
    let data = {};
    try { data = text ? JSON.parse(text) : {}; } catch { data = {}; }
    this.overlays = data && typeof data === "object" ? data : {};
    for (const [space, o] of Object.entries(this.overlays)) {
      if (this.seen[space] === o.at) continue;
      this.seen[space] = o.at;                 // a new one comes up on top (now, or when its space is shown)
      if (this.faces[space] !== "overlay") this.under[space] = this.faces[space];
      this.faces[space] = "overlay";
    }
    for (const space of Object.keys(this.faces)) {   // closed elsewhere (chat.py view --overlay --close)
      if (this.faces[space] === "overlay" && !this.overlays[space]) {
        this.faces[space] = this.under[space] || null;
        delete this.under[space];
      }
    }
    cx.notify();
  }

  at() { return where(spaces(), this.views); }

  set(space, f) {
    if (f === "overlay" && this.faces[space] !== "overlay") this.under[space] = this.faces[space];
    this.faces[space] = f;
  }

  async command(c, cx) {
    const at = this.at();
    if (c === "sync") return this.read(cx);
    if (!at.view) return;
    const space = at.view.space;
    if (!at.home) {                            // from another tab of the space: its agent's tab, then the face
      const tab = at.space.tabs.find((tb) => tb.name === at.view.tab);
      if (tab) run("tab.select", { id: tab.id });
    }
    const now = face(this.faces, at.view, this.overlays);
    if (c === "toggle") this.set(space, now === "chat" ? "terminal" : now === "terminal" ? "chat" : (this.under[space] === "chat" ? "terminal" : "chat"));
    else if (c === "chat" || c === "terminal") this.set(space, c);
    else if (c === "overlay" && this.overlays[space]) this.set(space, "overlay");
    else if (c === "close") await this.close(space, cx);
  }

  // Take the space's overlay away (the file too, so it doesn't come back) and show what it covered.
  async close(space, cx) {
    const rest = { ...this.overlays };
    delete rest[space];
    try {
      if (this.file && this.overlays[space]) await writeTextFile(this.file, JSON.stringify(rest, null, 2) + "\n", this.text);
    } catch { await this.read(cx); return this.close(space, cx); }   // changed meanwhile: read it again, once more
    this.overlays = rest;
    this.text = JSON.stringify(rest, null, 2) + "\n";
    this.faces[space] = this.under[space] || null;
    delete this.under[space];
  }

  // Keep the stack on the child for where we are, and the doc viewer on this space's overlay.
  sync(at) {
    const { now, up } = noticed(spaces(), agents(), this.views, this.watch);
    this.watch = now;
    for (const space of up) if (this.faces[space] !== "terminal") this.set(space, "terminal");
    const want = child(at, this.faces, this.overlays, this.ids);
    if (want !== this.selected) {
      this.selected = want;
      run("layout.select", { stack: this.ids.stack, child: want });
      // The keyboard goes with the face: Claude Code's pane on the terminal (the chat's composer takes
      // it by itself when the chat comes up).
      // Not in a zoomed tab: a pane.focus there would change what the zoom shows.
      const agent = at.home && want === this.ids.terminal && !at.tab.zoomed ? agents().find((a) => a.tab === at.tab.id) : null;
      if (agent?.pane) run("pane.focus", { pane: agent.pane });
    }
    const f = at.view ? { space: at.view.space, face: at.home ? face(this.faces, at.view, this.overlays) : "terminal" } : null;
    const fk = f ? `${f.space}\n${f.face}` : "";
    if (fk !== this.faceKey) {
      this.faceKey = fk;
      setShared(FACE, f);
    }
    const o = at.view ? this.overlays[at.view.space] : null;
    const shown = o ? `${at.view.space}\n${o.path}` : "";
    if (shown !== this.shownKey) {
      this.shownKey = shown;
      setShared(SHOWN, o ? { space: at.view.space, path: o.path } : null);
    }
  }

  render(cx) {
    const t = theme();
    const at = this.at();
    if (!checking()) cx.timer.after(0, () => this.sync(at));
    const bar = h_flex().id("space-view").size_full().px(14).gap(10).items_center().bg(t.background)
      .border_b_1().border_color(t.border);
    if (!at.view) return bar.child(div().text_color(t.dim).child(at.space?.name || ""));
    const agent = agents().find((a) => a.tab === at.space.tabs.find((tb) => tb.name === at.view.tab)?.id);
    const now = at.home ? face(this.faces, at.view, this.overlays) : "terminal";
    const o = this.overlays[at.view.space];
    const seg = (id, label, tip) => div().id(`sv-${id}`).px(10).h(22).flex().items_center().rounded(5)
      .text_size(12).cursor_pointer().tooltip(tip)
      .bg(now === id ? t.selected : t.chrome).text_color(now === id ? t.foreground : t.muted)
      .on_click((_e, cx) => { cx.stop_propagation(); this.command(id, cx).then(() => cx.notify()); })
      .child(label);
    return bar
      .child(div().font_medium().text_color(t.foreground).child(at.space.name))
      .child(div().text_color(agent?.status === "blocked" ? t.warning || t.accent : t.dim)
        .child(agent ? (agent.status === "blocked" ? "needs you" : agent.status) : "not running"))
      .child(div().flex_1())
      .when(Boolean(o), (el) => el.child(h_flex().id("sv-overlay").gap(6).px(8).h(22).items_center().rounded(5)
        .bg(now === "overlay" ? t.selected : t.chrome).cursor_pointer().tooltip("Show it again")
        .on_click((_e, cx) => { cx.stop_propagation(); this.command("overlay", cx).then(() => cx.notify()); })
        .child(div().text_size(12).text_color(t.foreground).truncate().max_w(260).child(o.title || o.path))
        .child(div().id("sv-close").cursor_pointer().tooltip("Close it: back to the view under it")
          .on_click((_e, cx) => { cx.stop_propagation(); this.command("close", cx).then(() => cx.notify()); })
          .child(svg("mods/space-view/x.svg").size(12).text_color(t.muted)))))
      .child(h_flex().gap(2).p(2).rounded(7).bg(t.chrome)
        .child(seg("chat", "Chat", "The chat (Ctrl `)"))
        .child(seg("terminal", "Terminal", "Claude Code, as it runs (Ctrl `)")));
  }
}
