// The header of an agent space's one view (core/lib/views/, docs/design/views.md). The view is one
// slot, a layout stack showing either the agent's chat or Claude Code (Herdr's own drawing of the
// agent's tab), with the space's side panes and the viewer beside it. Every header in it is this mod,
// so the row looks the same whatever is up: the agent's name, its status and [Chat | Terminal] at the
// right end, 32 px like Herdr's pane headers. A copy is one of three:
//
//   pane    the header Herdr draws on each pane of a tab (the layout's tab block names this mod):
//           the agent's row on the agent's own pane, else a plain pane header (name, folder, status,
//           split, zoom, close; on an agent Discuss moved here, close sends it back: paneClose); also
//           the header over a pane the chat face shows (props {pane, terminal, adopted: true}), without
//           zoom
//   chat    the row over the chat, in the slot's chat child (props {role: "chat", space})
//   viewer  the row over the viewer: the file's name and an x (props {role: "viewer"})
//
// The views come from cos-views.json in Herdr's home (views/layout.py build writes it); what each
// viewer shows from the overlays file it names (chat.py view --overlay and the hub's herdr_open write
// it). One copy at a time leads: the one on screen in the slot (the chat row while the chat is up,
// else the header of the shown tab's first pane, its zoomed one if any). It selects the slot's child
// for the shown space, shows that space's side panes and its viewer, hides the others, and takes the
// commands:
//
//   a space with no view, or another tab than the agent's shown   → Claude Code's child (plain Herdr)
//   the agent's tab                                               → its face: chat or terminal
//
// The terminal comes up by itself when the agent needs the owner (status "blocked") and when a mod pane
// is added to its tab (Attention's Discuss). A terminal pane split into the agent's tab, by hand or by
// a key, keeps the face: the chat face shows it too, beside the chat under the chat's header, as a
// layout block of that terminal (adopt). Herdr takes the block away when the terminal ends. Each
// space's face is kept while the window is open (on globalThis, which every copy shares); after a
// restart every space starts on its [view] front. Whatever re-lays the window (a views build, Herdr
// pruning a block) and puts the slot back on its file's child, the face is selected again.
// Commands (keys.json, palette, `herdr-app do space-view.<command>`): toggle, chat, terminal, close, sync.
//
// One chat (native manager tabs, docs/design/views.md): every view's space has exactly one chat tab for
// its manager, and this mod is the one place that opens it. Each sync the leader looks at every view's
// space (ensureChat): the chat is the chat pane outside the agent's tab (chatIn), found where it is, not
// by the ids saved last time, which a restart (a new agent tab) or a restore (a new pane id) changes;
// the pair saved for the agent's tab is put right; a tab is opened only when the space has no chat
// pane at all, once, and asked again only after OPEN_WAIT_MS. A pair saved for a tab that is gone is
// dropped. Extra chats from before are taken away by `cos views --chats --fix`, not here.
//
// Same panes in both faces (core/lib/views/carry.py): Chat and Terminal are two tabs, each with its own
// splits, but the panes beside the conversation (every mod pane but a chat: the project's panes, the
// file viewer, the TODO pane, Attention) belong to both. Whenever the agent's tab or its chat tab is
// shown, however it came up (the switch, Ctrl+`, a click on the tab, a blocked agent), the leader has
// the other tab's side panes carried into it (core/bin/carry-panes.py: one change of Herdr's layout
// document, pane ids and split shares kept). Terminals and chats never move. A zoom over the
// conversation (the project desk hidden) is carried too, and so is its absence. A tab holding a
// terminal Attention's Discuss moved in keeps its panes.
import { View, div, svg } from "gpui-kit";
import { h_flex } from "gpui-base";
import { props, theme, spaces, agents, panes, terminals, layout, run, exec, readTextFile, writeTextFile, shared, setShared,
  appHome, home, nextCommand, checking, machines } from "herdr";

export const SHOWN = "space-view.shown";      // shared: {space, path} the viewer on screen shows, for the doc mod
export const FACE = "space-view.face";        // shared: {space, face} on screen, for the chat's composer
export const TEAM = "space-view.team";        // shared: {thread, n}: the team button over a chat was pressed
const CONFIG = "cos-views.json";
const POLL_MS = 2000;                          // the views and overlays files are re-read this often (and on sync)
const RETRY_MS = 1500;                         // a layout command that hasn't taken by then is run again
const OPEN_WAIT_MS = 10000;                    // a chat tab asked for and not there by then is asked for again
export const PAIR = "space-view.pair.";        // shared: + the agent's tab id → {tab, pane} of its chat
export const CARRY_WAIT_MS = 10000;            // a carry that failed is tried again after this long
const CARRY_QUIET_MS = 3000;                   // after a carry, panes gained by the agent's tab are its doing

// What every copy shares while the window is open.
export function memory() {
  globalThis.cosSpaceView ??= { faces: {}, overlays: {}, text: null, config: null, watch: {}, asked: {} };
  return globalThis.cosSpaceView;
}

// The view of the shown space, the shown tab, and whether that tab is the agent's: {space, tab, view, home}.
export function where(list, views) {
  const space = list.find((s) => s.active) || null;
  const tab = space?.tabs.find((tb) => tb.active) || null;
  const view = space ? views.find((v) => v.space === space.name) || null : null;
  return { space, tab, view, home: Boolean(view && tab && tab.name === view.tab) };
}

// The face a space shows: what the owner chose last, else its front; Claude Code when it has no chat.
export function face(faces, view) {
  if (!view.child) return "terminal";
  return faces[view.space] || view.front || "chat";
}

// What the leader wants on screen: the slot's child, the side panes to show, whether the viewer is up.
export function wanted(at, faces, overlays, ids) {
  if (!at.home) return { child: ids.terminal, side: null, viewer: false };
  const f = face(faces, at.view);
  return { child: f === "chat" ? at.view.child : ids.terminal, side: at.view.side || null, viewer: Boolean(overlays[at.view.space]) };
}

// The pane whose header leads while Claude Code is in the slot: the shown tab's zoomed pane, else its first.
export function leadPane(all, tab) {
  const mine = all.filter((p) => p.tab === tab?.id);
  return (mine.find((p) => p.zoomed) || mine[0])?.pane || null;
}

// The agent's own pane in its tab: its agent's, else (the agent has exited) the tab's first terminal.
export function agentPane(agentList, all, tab) {
  return agentList.find((a) => a.tab === tab?.id)?.pane || all.find((p) => p.tab === tab?.id && p.terminal)?.pane || null;
}

// The node `id` in a layout tree.
export function node(tree, id) {
  if (!tree || typeof tree !== "object") return null;
  if (tree.id === id) return tree;
  for (const c of tree.children || []) { const n = node(c, id); if (n) return n; }
  return null;
}

// The manager's chat in `space`: a chat pane outside the agent's tab (`agentTab`, null when it has
// none), the one `saved` names if it is still there, else one in the tab it names, else the first in
// tab order. {tab, pane} or null. Only the manager's chat opens as a chat pane in a space (ensureChat);
// other chats are overlays.
export function chatIn(space, agentTab, all, saved) {
  const order = (space?.tabs || []).filter((t) => t.id !== agentTab?.id).map((t) => t.id);
  const found = all.filter((p) => p.mod === "chat" && order.includes(p.tab))
    .sort((a, b) => order.indexOf(a.tab) - order.indexOf(b.tab));
  const pick = found.find((p) => p.pane === saved?.pane) || found.find((p) => p.tab === saved?.tab) || found[0];
  return pick ? { tab: space.tabs.find((t) => t.id === pick.tab), pane: pick.pane } : null;
}

// The pair keys in shared.json's text whose agent tab is in none of `list`'s spaces.
export function stalePairs(text, list) {
  const ids = new Set(list.flatMap((s) => s.tabs.map((t) => t.id)));
  return Object.keys(parse(text)).filter((k) => k.startsWith(PAIR) && !ids.has(k.slice(PAIR.length)));
}

// What changed since the last look that brings a space's terminal up by itself: its agent went from
// anything to blocked, or its tab gained a mod pane (Attention's Discuss: the chat face can't show a
// mod pane). A terminal pane doesn't: the chat face shows it (adopt). `before` and the result:
// {space: {status, panes}}, panes counting the tab's mod panes.
export function noticed(list, agentList, all, views, before) {
  const now = {}, up = [];
  for (const v of views) {
    const space = list.find((s) => s.name === v.space);
    const tab = space?.tabs.find((tb) => tb.name === v.tab);
    if (!tab) continue;
    const agent = agentList.find((a) => a.tab === tab.id);
    now[v.space] = { status: agent?.status || null, panes: all.filter((p) => p.tab === tab.id && !p.terminal).length };
    const was = before[v.space];
    if (!was) continue;
    if (now[v.space].status === "blocked" && was.status !== "blocked") up.push(v.space);
    else if (now[v.space].panes > was.panes) up.push(v.space);
  }
  return { now, up };
}

// What a plain pane header's close does: [command, args, tooltip], or null for no close at all.
// Herdr ends the terminal in a pane that closes. An agent Attention's Discuss moved into this tab (its
// home tab, in its attention.tab label, is another) must not end so: its close is Attention's `close`,
// which sends it back to its own tab, while an Attention pane is in this tab to take it; without one
// it has no close here (End, or the Attention pane, does it). docs/design/attention.md.
export function paneClose(p, terms, all) {
  const labels = (terms.find((x) => x.address === p.terminal) || {}).labels || {};
  const home = labels["attention.tab"];
  if (!p.terminal || !home || home === p.tab) return ["pane.close", { pane: p.pane }, "Close"];
  return all.some((o) => o.tab === p.tab && o.mod === "attention" && !o.terminal)
    ? ["attention.close", undefined, "Send it back to its own tab (closing would end it)"] : null;
}

// The panes of the agent's tab the chat face shows beside the chat: its terminal panes but the agent's
// own, in Herdr's order. [{pane, terminal}].
export function strays(agentList, all, tab) {
  if (!tab) return [];
  const own = agentPane(agentList, all, tab);
  return all.filter((p) => p.tab === tab.id && p.terminal && p.pane !== own).map((p) => ({ pane: p.pane, terminal: p.terminal }));
}

// What a frame sets on a layout node (views/layout.py PAINT): copied from the chat's column.
export const PAINT = ["background", "border", "radius", "focus"];

// The id of the node that shows terminal `t` beside the chat of chat child `child`.
export const adoptedId = (child, t) => `${child}-pane-${t}`;

// The layout with the chat child `child` showing `list` (strays()) beside its chat, or null when it
// already does, or has no chat to put them beside. They go after the row's first column
// (`<child>-body`: the chat under its header, `<child>-main`), each framed as that column is. A build
// older than adoption left the chat alone under its header: it goes in such a row. The slot keeps
// the child layout() says (its click): a file edit of `active` would win on screen while layout()
// went on saying the click, and the copies would lead by the wrong one. A layout.set landing after
// a layout.select undoes it; ask() runs the select again.
export function adopt(tree, child, list) {
  const chatId = `${child}-chat`, bodyId = `${child}-body`;
  const body = node(tree, bodyId);
  const shown = body ? body.children.slice(1).map((c) => c.id) : [];
  const want = list.map((s) => adoptedId(child, s.terminal));
  if (body ? shown.join("\n") === want.join("\n") : !want.length) return null;
  const copy = JSON.parse(JSON.stringify(tree));
  const into = node(copy, bodyId);
  const holder = into || parent(copy, chatId);
  if (!holder || !holder.children.length) return null;
  const first = into ? holder.children[0] : holder.children.find((c) => c.id === chatId);
  // Each pane framed as the chat's column is (the build frames it as Herdr frames the tab's panes).
  const frame = Object.fromEntries(PAINT.filter((k) => k in first).map((k) => [k, first[k]]));
  const blocks = list.map((s) => ({ id: adoptedId(child, s.terminal), type: "column", size: { weight: 1 }, ...frame, children: [
    { id: `${adoptedId(child, s.terminal)}-head`, type: "block", size: { px: 32 },
      content: { mod: "space-view", props: { pane: s.pane, terminal: s.terminal, adopted: true } } },
    { id: `${adoptedId(child, s.terminal)}-term`, type: "block", size: { weight: 1 }, content: { terminal: s.terminal } },
  ] }));
  if (into) into.children = [first, ...blocks];
  else holder.children[holder.children.indexOf(first)] = { id: bodyId, type: "row", size: first.size || { weight: 1 }, children: [first, ...blocks] };
  return copy;
}

// The node whose children hold the node `id`.
function parent(tree, id) {
  for (const c of tree?.children || []) {
    if (c.id === id) return tree;
    const p = parent(c, id);
    if (p) return p;
  }
  return null;
}

// The side panes of tab `tab`: its mod panes but a chat (core/lib/views/carry.py moves these).
export function sidePanes(all, tab) {
  return all.filter((p) => p.tab === tab && p.mod && p.mod !== "chat" && !p.terminal);
}

// Whether tab `tab` holds a terminal Attention's Discuss moved in (its attention.tab label names
// another tab): its panes stay with that discussion.
export function hosting(all, terms, tab) {
  return all.some((p) => p.tab === tab && p.terminal
    && ![undefined, tab].includes(((terms.find((x) => x.address === p.terminal) || {}).labels || {})["attention.tab"]));
}

// The conversation's pane in a tab of the pair: its chat, else the agent's own pane.
export function mainPane(agentList, all, tab) {
  return all.find((p) => p.tab === tab && p.mod === "chat")?.pane || agentPane(agentList, all, { id: tab });
}

// The pane.zoom commands that give tab `to` the zoom tab `from` had over its conversation, once the
// side panes moved: zoomed over it (the project desk hidden), or not zoomed. [[command, args]].
export function zoomAfter(all, from, to, mainFrom, mainTo) {
  const zf = all.find((p) => p.tab === from && p.zoomed) || null;
  const zt = all.find((p) => p.tab === to && p.zoomed) || null;
  if (!mainTo) return [];
  if (zf && zf.pane === mainFrom && !zt) return [["pane.zoom", { pane: mainTo }]];
  if (!zf && zt && zt.pane === mainTo) return [["pane.zoom", { pane: mainTo }]];
  return [];
}

// layout.set goes through the CLI, to this window (its home named, as a window started with its own
// HERDR_APP_HOME has one): run() refuses an argument nested more than 16 levels, and a real
// window's tree is deeper than that (a terminal beside a chat sits ten nodes down), so from run()
// the set never happened, with only a line in the window's log to say so.
export function setLayout(tree) {
  const args = [`HERDR_APP_HOME=${appHome()}`, "herdr-app", "do", "layout.set", JSON.stringify({ layout: tree })];
  return exec("env", args).then(
    (r) => { if (r.code !== 0) console.log(`space-view: layout.set failed: ${(r.stdout || r.stderr).slice(0, 300)}`); },
    (e) => console.log(`space-view: layout.set failed: ${e}`));
}

function folder(cwd) {
  if (!cwd) return "";
  const h = home();
  return cwd === h ? "~" : cwd.startsWith(h + "/") ? "~" + cwd.slice(h.length) : cwd;
}

function parse(text) {
  try { const d = text ? JSON.parse(text) : {}; return d && typeof d === "object" ? d : {}; } catch { return {}; }
}

export default class SpaceView extends View {
  init(_props, cx) {
    const p = props() || {};
    this.role = p.pane ? "pane" : p.role === "chat" ? "chat" : "viewer";
    this.pane = p.pane || null;
    this.adopted = Boolean(p.adopted);
    this.space = typeof p.space === "string" ? p.space : null;
    this.hovered = false;
    this.m = memory();
    if (checking()) return;
    // The leader puts the layout right after each command and each poll, not only when Herdr draws it
    // again: an idle copy isn't redrawn, so a face asked for, or a pane split in, would wait for the
    // agent's next status change.
    cx.spawn(async (cx) => {
      for (;;) {
        const c = await nextCommand();
        if (this.leads()) {
          if (c === "next-tab" || c === "prev-tab") this.cycle(this.at(), c === "next-tab" ? 1 : -1);
          else { await this.command(c, cx); this.sync(this.at()); }
        }
        cx.notify();
      }
    });
    cx.timer.every(POLL_MS, (cx) => {
      if (this.leads() || !this.m.config) this.read(cx).then(() => this.sync(this.at()));
    });
    cx.timer.after(0, (cx) => this.read(cx));
  }

  config() {
    const c = this.m.config || {};
    return { ids: { stack: c.stack || "space-view", terminal: c.terminal || "main", viewer: c.viewer || "space-view-viewer" },
      views: Array.isArray(c.views) ? c.views : [], file: typeof c.overlays === "string" ? c.overlays : "" };
  }

  async read(cx) {
    this.m.home ??= ((await readTextFile(`${appHome()}/cos-home`)) || "").trim() || null;
    const raw = await readTextFile(`${appHome()}/${CONFIG}`);
    const changed = this.m.raw !== raw;
    if (changed) {
      this.m.raw = raw;
      this.m.config = parse(raw);
    }
    const file = this.config().file;
    const text = file ? await readTextFile(file) : null;
    if (changed || text !== this.m.text) {
      this.m.text = text;
      this.m.overlays = parse(text);
      cx.notify();
    }
  }

  at() { return where(spaces(), this.config().views); }

  // Whether this copy is the one on screen in the slot, which acts for all of them.
  leads() {
    if (this.role === "viewer" || this.adopted) return false;
    const { ids, views } = this.config();
    const active = node(layout(), ids.stack)?.active || ids.terminal;
    if (this.role === "chat") return active === views.find((v) => v.space === this.space)?.child;
    const tab = spaces().find((s) => s.active)?.tabs.find((tb) => tb.active);
    return active === ids.terminal && this.pane === leadPane(panes(), tab);
  }

  // Older saved layouts keep their controller until the manager rebuilds them.
  native() { return !node(layout(), this.config().ids.stack); }

  // The shown space's agent tab and its chat tab: {agent, chat}, {} when the space has no view with a
  // chat or two tabs with the agent's name. Opens nothing.
  pair(at) {
    if (!at.view?.child) return {};
    const source = at.space?.tabs.filter((t) => t.name === at.view.tab) || [];
    if (source.length !== 1) return {};
    return { agent: source[0], chat: this.ensureChat(at.space, at.view, { open: false })?.tab || null };
  }

  // The one place a manager's chat tab is found, paired with the agent's tab and opened (the header's
  // "One chat"). Its chat {tab, pane}, or null while there is none.
  ensureChat(space, view, { open = true, focus = false } = {}) {
    const source = space.tabs.filter((t) => t.name === view.tab);
    if (source.length > 1) return null;          // two tabs with the agent's name: whose chat is unclear
    const key = source.length ? PAIR + source[0].id : null;
    const saved = key ? shared(key) : null;
    const found = chatIn(space, source[0], panes(), saved);
    this.m.opening ??= {};
    if (found) {
      delete this.m.opening[space.id];
      if (key && (saved?.tab !== found.tab.id || saved?.pane !== found.pane)) setShared(key, { tab: found.tab.id, pane: found.pane });
      return found;
    }
    const prior = this.m.opening[space.id];
    if (!open || (prior && Date.now() - prior.at < OPEN_WAIT_MS)) return null;
    let name = "chat";
    for (let i = 2; space.tabs.some((t) => t.name === name); i++) name = `chat ${i}`;
    this.m.opening[space.id] = { at: Date.now() };
    run("tab.new", { space: space.id, name, mod: "chat", props: { thread: view.thread, nativeManager: true }, focus });
    return null;
  }

  // Every view's space has its chat; pairs saved for tabs that are gone are dropped, once a window.
  ensureChats(views) {
    const list = spaces();
    for (const v of views) {
      const space = v.child ? list.find((s) => s.name === v.space) : null;
      if (space) this.ensureChat(space, v);
    }
    if (this.m.pruned || machines().some((m) => m.layout !== "ready")) return;
    this.m.pruned = true;
    readTextFile(`${appHome()}/shared.json`).then((text) => {
      for (const key of stalePairs(text, spaces())) setShared(key, null);
    });
  }

  selectNative(at, choice) {
    const {agent, chat} = this.pair(at);
    if (!agent) return;
    const target = choice === "terminal" || (choice === "toggle" && chat?.id === at.tab?.id)
      ? agent : chat;
    if (target) {
      if (target.id !== at.tab?.id) run("tab.select", {id: target.id});
    } else this.ensureChat(at.space, at.view, { focus: true });
  }

  // The shown face gets the side panes the other one holds (Same panes in both faces, above).
  follow(at, agent, chat) {
    const shown = at.tab?.id;
    if (!chat || (shown !== agent.id && shown !== chat.id)) return;
    const other = shown === agent.id ? chat.id : agent.id;
    const all = panes();
    if (sidePanes(all, other).length && !hosting(all, terminals(), other)) this.carry(other, shown);
  }

  // Have core/bin/carry-panes.py move tab `from`'s side panes into tab `to`, then give `to` the zoom
  // `from` had over its conversation. One at a time; a failure waits CARRY_WAIT_MS.
  carry(from, to) {
    const c = (this.m.carrying ??= { busy: false, failed: null });
    const key = `${from}>${to}`;
    if (c.busy || !this.m.home || (c.failed?.key === key && Date.now() - c.failed.at < CARRY_WAIT_MS)) return;
    c.busy = true;
    const all = panes(), list = agents();
    const zoom = zoomAfter(all, from, to, mainPane(list, all, from), mainPane(list, all, to));
    exec("python3", [`${this.m.home}/core/bin/carry-panes.py`, from, to], { timeout: 15000 }).then((r) => {
      if (r.code !== 0) throw new Error((r.stderr || r.stdout || "").trim().split("\n").pop());
      c.failed = null;
      for (const [command, args] of zoom) run(command, args);
    }).catch((e) => {
      c.failed = { key, at: Date.now() };
      console.log(`space-view: carrying the side panes failed: ${e?.message ?? e}`);
    }).finally(() => { c.busy = false; c.at = Date.now(); });
  }

  async command(c, cx) {
    const at = this.at();
    if (c === "sync") return this.read(cx);
    if (c === "close") return at.view ? this.close(at.view.space, cx) : undefined;
    if (!at.view || !at.view.child) return;
    if (this.native()) return this.selectNative(at, c);
    if (!at.home) {                            // from another tab of the space: its agent's tab, then the face
      const tab = at.space.tabs.find((tb) => tb.name === at.view.tab);
      if (tab) run("tab.select", { id: tab.id });
    }
    const now = at.home ? face(this.m.faces, at.view) : "terminal";
    if (c === "toggle") this.m.faces[at.view.space] = now === "chat" ? "terminal" : "chat";
    else if (c === "chat" || c === "terminal") this.m.faces[at.view.space] = c;
  }

  // The host changes the selected tab before the header gets a render. On the way into a dashboard
  // chat, select its layout child first so the manager's terminal never occupies the slot in between.
  cycle(at, direction) {
    const tabs = at.space?.tabs || [];
    const index = tabs.findIndex((tab) => tab.id === at.tab?.id);
    const native = direction > 0 ? "tab.next" : "tab.prev";
    if (index < 0 || !at.view?.child) { run(native); return; }
    let target;
    for (let offset = 1; offset < tabs.length; offset++) {
      const tab = tabs[(index + offset * direction + tabs.length) % tabs.length];
      if (!tab.settled) { target = tab; break; }
    }
    if (target?.name !== at.view.tab || face(this.m.faces, at.view) !== "chat") { run(native); return; }
    const { ids } = this.config();
    run("layout.select", { stack: ids.stack, child: at.view.child });
    run("tab.select", { id: target.id });
  }

  // Take what a space's viewer shows away, from the file too so it doesn't come back.
  async close(space, cx, again = true) {
    const { file } = this.config();
    if (!file || !this.m.overlays[space]) return;
    const rest = { ...this.m.overlays };
    delete rest[space];
    const text = JSON.stringify(rest, null, 2) + "\n";
    try { await writeTextFile(file, text, this.m.text); } catch {
      await this.read(cx);                     // changed meanwhile: read it again, and try once more
      return again ? this.close(space, cx, false) : undefined;
    }
    this.m.overlays = rest;
    this.m.text = text;
  }

  // Run a layout command once for what it should be, until the layout says it is (sync then forgets it,
  // so it runs again if something later undoes it), or again after RETRY_MS if it hasn't taken: a
  // layout.set landing after a layout.select puts the stack back on its own child.
  ask(key, want, command, args) {
    const was = this.m.asked[key];
    if (was && was.want === want && Date.now() - was.at < RETRY_MS) return;
    this.m.asked[key] = { want, at: Date.now() };
    if (command === "layout.set") setLayout(args.layout);
    else run(command, args);
  }

  // The leader (or the copy the owner just clicked) keeps the slot, the side panes and the viewer right.
  sync(at, force = false) {
    if (!force && !this.leads()) return;
    const { ids, views } = this.config();
    const { now, up } = noticed(spaces(), agents(), panes(), views, this.m.watch);
    this.m.watch = now;
    if (this.native()) {
      const {agent, chat} = this.pair(at);
      if (agent) {
        this.m.seenTabs ??= {};
        const first = !this.m.seenTabs[agent.id];
        this.m.seenTabs[agent.id] = true;
        // Side panes carried into the agent's tab are not Attention's Discuss: no terminal for those.
        const carried = this.m.carrying?.busy || Date.now() - (this.m.carrying?.at || 0) < CARRY_QUIET_MS;
        if (at.tab?.id === chat?.id && up.includes(at.view.space) && !carried) this.selectNative(at, "terminal");
        else if (first && at.home && !chat && at.view.front === "chat" && agent.status !== "blocked")
          this.selectNative(at, "chat");
        if (chat && at.tab?.id === chat.id) at = {...at, home: true};
        this.follow(at, agent, chat);
      }
      this.ensureChats(views);
    } else for (const space of up) this.m.faces[space] = "terminal";
    const want = wanted(at, this.m.faces, this.m.overlays, ids);
    let tree = layout();
    if (!this.native() && at.view?.child) {     // the panes split into the agent's tab, beside its chat
      const list = strays(agents(), panes(), at.space.tabs.find((tb) => tb.name === at.view.tab));
      const next = adopt(tree, at.view.child, list);
      const key = `adopt:${at.view.space}`;
      if (next) { this.ask(key, list.map((s) => s.terminal).join(" "), "layout.set", { layout: next }); tree = next; }
      else delete this.m.asked[key];
    }
    const active = node(tree, ids.stack)?.active || ids.terminal;
    if (!this.native() && active !== want.child) {
      this.ask("slot", want.child, "layout.select", { stack: ids.stack, child: want.child });
      // The keyboard goes with the face: Claude Code's pane (the chat's composer takes it by itself).
      // Not in a zoomed tab: a pane.focus there would change what the zoom shows.
      const agent = at.home && want.child === ids.terminal && !at.tab.zoomed ? agents().find((a) => a.tab === at.tab.id) : null;
      if (agent?.pane) run("pane.focus", { pane: agent.pane });
    } else delete this.m.asked.slot;          // it holds: a later re-lay that moves it is put right again
    for (const id of [...views.map((v) => v.side).filter(Boolean), ids.viewer]) {
      const show = id === ids.viewer ? want.viewer : id === want.side;
      if (Boolean(node(tree, id)?.hidden) === show) this.ask(id, show, show ? "layout.show" : "layout.hide", { id });
      else delete this.m.asked[id];
    }
    const f = at.view ? { space: at.view.space, face: this.native() ? (this.pair(at).chat?.id === at.tab?.id ? "chat" : "terminal")
      : at.home ? face(this.m.faces, at.view) : "terminal" } : null;
    this.share(FACE, f, f ? `${f.space}\n${f.face}` : "");
    const o = at.home ? this.m.overlays[at.view.space] : null;
    this.share(SHOWN, o ? { space: at.view.space, path: o.path } : null, o ? `${at.view.space}\n${o.path}` : "");
  }

  share(key, value, text) {
    if (this.m[key] === text) return;
    this.m[key] = text;
    setShared(key, value);
  }

  // A click on the switch: this copy is on screen, so it acts even when another copy leads.
  click(id, cx) {
    const at = this.at();
    if (!at.view || !at.view.child) return;
    if (this.native()) return this.selectNative(at, id);
    this.m.faces[at.view.space] = id;
    this.sync(at, true);
    cx.notify();
  }

  render(cx) {
    const t = theme();
    const at = this.at();
    if (!checking()) cx.timer.after(0, () => this.sync(this.at()));
    if (this.role === "viewer") return this.viewerRow(t, at);
    const views = this.config().views;
    if (this.role === "chat") {
      const v = views.find((x) => x.space === this.space);
      return v ? this.agentRow(t, v, "chat") : this.bar(t);
    }
    const p = panes().find((x) => x.pane === this.pane);
    if (!p) return div();
    if (this.native() && p.mod === "chat" && this.pair(at).chat?.id === p.tab)
      return this.agentRow(t, at.view, "chat");
    const v = at.home && at.tab.id === p.tab && p.pane === agentPane(agents(), panes(), at.tab) ? at.view : null;
    return v ? this.agentRow(t, v, "terminal") : this.paneRow(t, p);
  }

  bar(t) {
    return h_flex().id(`sv-row-${this.pane || this.role}`).size_full().px(14).gap(8).items_center().bg(t.background).text_size(12.5);
  }

  status(t, status) {
    if (status === "working") return svg("mods/workspace-chrome/spinner.svg").size(12).flex_none().text_color(t.working).spin(900);
    if (status === "blocked") return div().flex_none().px(6).h(18).flex().items_center().rounded(5).bg(t.blocked + "26")
      .text_size(10.5).font_semibold().text_color(t.blocked).child("Needs you");
    return div().flex_none().text_color(t.dim).child(status || "not running");
  }

  // The agent's row: the same over Claude Code and over the chat.
  agentRow(t, v, shown) {
    const tab = spaces().find((s) => s.name === v.space)?.tabs.find((tb) => tb.name === v.tab);
    const agent = tab ? agents().find((a) => a.tab === tab.id) : null;
    const seg = (id, label, tip) => div().id(`sv-${id}`).px(10).h(22).flex().items_center().rounded(5)
      .text_size(12).cursor_pointer().tooltip(tip)
      .bg(shown === id ? t.selected : t.chrome).text_color(shown === id ? t.foreground : t.muted)
      .on_click((_e, cx) => { cx.stop_propagation(); this.click(id, cx); })
      .child(label);
    return this.bar(t)
      .child(div().flex_none().font_medium().text_color(t.foreground).child(v.space))
      .child(this.status(t, agent?.status))
      .child(div().flex_1())
      .when(shown === "chat" && !this.native(), (el) => el.child(div().id("sv-team").p(3).rounded(4).cursor_pointer().text_color(t.dim)
        .hover((s) => s.bg(t.hover).text_color(t.foreground)).tooltip("The team (Alt T)")
        .on_click((_e, cx) => { cx.stop_propagation(); setShared(TEAM, { thread: v.thread, n: Date.now() }); })
        .child(svg("mods/chat/icons/users.svg").size(14))))
      .when(Boolean(v.child), (el) => el.child(h_flex().gap(2).p(2).rounded(7).bg(t.chrome)
        .child(seg("chat", "Chat", "The chat (Ctrl `)"))
        .child(seg("terminal", "Terminal", "Claude Code, as it runs (Ctrl `)"))));
  }

  viewerRow(t, at) {
    const o = at.view ? this.m.overlays[at.view.space] : null;
    return this.bar(t)
      .child(svg("mods/doc/icons/file.svg").size(14).flex_none().text_color(t.dim))
      .child(div().flex_none().truncate().max_w(320).font_medium().text_color(t.foreground).child(o ? o.title || o.path : ""))
      .child(div().flex_1().truncate().text_color(t.dim).child(o ? folder(o.path.slice(0, o.path.lastIndexOf("/"))) : ""))
      .child(div().id("sv-close").p(3).rounded(4).cursor_pointer().text_color(t.dim).tooltip("Close it")
        .hover((s) => s.bg(t.hover).text_color(t.foreground))
        .on_click((_e, cx) => { cx.stop_propagation(); if (at.view) this.close(at.view.space, cx).then(() => cx.notify()); })
        .child(svg("mods/space-view/x.svg").size(14)));
  }

  button(t, id, icon, command, args, tip) {
    return div().id(id).p(3).rounded(4).text_color(t.dim).hover((s) => s.bg(t.hover).text_color(t.foreground))
      .when(Boolean(tip), (el) => el.tooltip(tip))
      .on_click((_e, cx) => { cx.stop_propagation(); run(command, args); })
      .child(svg(`mods/pane/${icon}.svg`).size(14));
  }

  // Any other pane: its name, folder and branch, status, and (on hover) split, zoom and close.
  paneRow(t, p) {
    const pane = p.pane;
    const title = p.title && p.title !== p.terminal && !/^t\d+$/.test(p.title) ? p.title : null;
    const name = p.name || ((p.program?.agent || p.program?.shell) && p.program.name) || title || p.program?.name || p.mod || "terminal";
    const all = panes();
    const count = all.filter((o) => o.tab === p.tab).length;
    const shut = this.hovered ? paneClose(p, terminals(), all) : null;
    return this.bar(t)
      .on_hover((hovered, cx) => { this.hovered = hovered; cx.notify(); })
      .on_click(() => run("pane.focus", this.adopted ? { terminal: p.terminal } : { pane }))
      .child(div().flex_none().truncate().max_w(260).font_medium().text_color(p.focused ? t.foreground : t.muted).child(name))
      .when(p.zoomed, (el) => el.child(div().id(`sv-zoomed-${pane}`).flex_none().h(20).px(7).flex().items_center().rounded(6)
        .bg(t.accent + "24").text_size(11).font_medium().text_color(t.accent).cursor_pointer().tooltip("Show all panes")
        .on_click((_e, cx) => { cx.stop_propagation(); run("pane.zoom", { pane }); })
        .child(`Zoomed · ${count} panes`)))
      .child(div().flex_1().truncate().text_color(t.dim).child(p.branch ? `${folder(p.cwd)} · ${p.branch}` : folder(p.cwd)))
      .when(Boolean(p.status), (el) => el.child(this.status(t, p.status)))
      .when(this.hovered, (el) => el
        .child(this.button(t, `sv-r-${pane}`, "split-right", "pane.split", { direction: "right", pane }))
        .child(this.button(t, `sv-d-${pane}`, "split-down", "pane.split", { direction: "down", pane }))
        .when(!this.adopted, (e) => e.child(this.button(t, `sv-z-${pane}`, p.zoomed ? "unzoom" : "zoom", "pane.zoom", { pane })))
        .when(Boolean(shut), (el) => el.child(this.button(t, `sv-x-${pane}`, "close", shut[0], shut[1], shut[2]))));
  }
}
