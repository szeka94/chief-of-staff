// Runs the space view's header (core/herdr/space-view/main.js) under Node with the stand-ins for
// Herdr's modules (hooks.mjs), case by case, and prints what it chose and asked of Herdr as JSON
// (test_space_view.py). world.layout is the slot, the side panes and the viewer as views/layout.py
// builds them; the stand-in's layout commands change it as Herdr would.
import { register } from "node:module";
import { world, nesting } from "./herdr.mjs";

register("./hooks.mjs", import.meta.url);
const mod = await import(new URL("../../herdr/space-view/main.js", import.meta.url).href);
const { where, face, wanted, leadPane, agentPane, noticed, strays, adopt, PAINT, paneClose, memory, default: SpaceView, SHOWN, FACE, TEAM } = mod;

const M = "👑 manager";
const IDS = { stack: "space-view", terminal: "main", viewer: "space-view-viewer" };
const VIEWS = [
  { space: M, tab: "manager", thread: "manager", child: "sv-m", front: "chat", side: null },
  { space: "shop", tab: "im", thread: "shop", child: "sv-s", front: "terminal", side: "sv-s-side" },
  { space: "blog", tab: "im", thread: "blog", child: null, front: "terminal", side: null },   // chat off
];
const CONFIG = { ...IDS, overlays: "/herdr/cos-overlays.json", views: VIEWS };

function space(name, shown, tabs, active = true) {
  return { id: `sp-${name}`, name, active,
    tabs: tabs.map(([id, tabName, panes]) => ({ id, name: tabName, active: id === shown, panes: panes || 1, zoomed: false })) };
}

// A chat child as views/layout.py builds it: a row of framed panes, the chat under its header first.
const FRAME = { background: "background", border: { width: 1, color: "border" }, radius: 11, focus: { border: { width: 1, color: "accent" } } };
function chatChild(child) {
  return { id: child, type: "column", children: [
    { id: `${child}-body`, type: "row", gap: 8, background: "chrome", children: [
      { id: `${child}-main`, type: "column", ...FRAME, children: [{ id: `${child}-head`, type: "block" }, { id: `${child}-chat`, type: "block" }] },
    ] },
  ] };
}

function tree() {
  return { id: "space-view-area", type: "row", children: [
    { id: "space-view", type: "stack", active: "main", children: [{ id: "main" }, chatChild("sv-m"), chatChild("sv-s")] },
    { id: "sv-s-side", type: "row", hidden: true, children: [] },
    { id: "space-view-viewer", type: "column", hidden: true, children: [] },
  ] };
}

// A fresh window: no faces kept, the layout as built, the views file written.
function reset(spaces, agents = [], panes = []) {
  delete globalThis.cosSpaceView;
  Object.assign(world, { spaces, agents, panes, runs: [], shared: {}, layout: tree(), written: {},
    files: { "/herdr/cos-views.json": JSON.stringify(CONFIG) } });
}

// A copy as Herdr would have made it, without its timers: the cases drive its methods.
function copy(p) {
  const v = Object.create(SpaceView.prototype);
  Object.assign(v, { role: p.pane ? "pane" : p.role, pane: p.pane || null, space: p.space || null, adopted: Boolean(p.adopted),
    hovered: false, m: memory() });
  return v;
}

const out = {};
const cx = { notify() {} };
const active = () => world.layout.children[0].active;
const hidden = () => ({ side: world.layout.children[1].hidden, viewer: world.layout.children[2].hidden });

// What each place wants: the slot's child, the side panes, the viewer.
{
  const at = (s) => where([s], VIEWS);
  const m = space(M, "tb-m", [["tb-m", "manager"], ["tb-x", "other"]]);
  const other = space(M, "tb-x", [["tb-m", "manager"], ["tb-x", "other"]]);
  const shop = space("shop", "tb-s", [["tb-s", "im"]]);
  out.wanted = {
    managerFront: wanted(at(m), {}, {}, IDS),
    managerTerminal: wanted(at(m), { [M]: "terminal" }, {}, IDS),
    anotherTab: wanted(at(other), {}, { [M]: { path: "/a.md" } }, IDS),
    noView: wanted(at(space("x", "tb-b", [["tb-b", "main"]])), {}, {}, IDS),
    shopFront: wanted(at(shop), {}, { shop: { path: "/a.md" } }, IDS),
    chatOff: wanted(at(space("blog", "tb-b", [["tb-b", "im"]])), { blog: "chat" }, {}, IDS),
  };
  out.faceDefault = face({}, VIEWS[0]);
  out.leadPane = {
    first: leadPane([{ pane: "p1", tab: "t" }, { pane: "p2", tab: "t" }, { pane: "p0", tab: "u" }], { id: "t" }),
    zoomed: leadPane([{ pane: "p1", tab: "t" }, { pane: "p2", tab: "t", zoomed: true }], { id: "t" }),
  };
  const all = [{ pane: "pd", tab: "t", mod: "doc" }, { pane: "p1", tab: "t", terminal: "t1" }, { pane: "p2", tab: "t", terminal: "t2" }];
  out.agentPane = {
    agent: agentPane([{ tab: "t", pane: "p2" }], all, { id: "t" }),
    exited: agentPane([], all, { id: "t" }),     // no agent reports there: the tab's first terminal
  };
}

// What brings a terminal up by itself: the agent going blocked, a mod pane added to its tab (Attention's
// Discuss). A terminal pane split in doesn't: the chat face shows it.
{
  const shop = [space("shop", "tb-s", [["tb-s", "im", 1]])];
  const own = [{ pane: "p-a", tab: "tb-s", terminal: "t1" }];
  const term = [...own, { pane: "p-b", tab: "tb-s", terminal: "t2" }];
  const discuss = [...own, { pane: "p-d", tab: "tb-s", terminal: null, mod: "attention" }];
  const before = noticed(shop, [{ tab: "tb-s", status: "working" }], own, VIEWS, {});
  const blocked = noticed(shop, [{ tab: "tb-s", status: "blocked" }], own, VIEWS, before.now);
  const split = noticed(shop, [{ tab: "tb-s", status: "working" }], term, VIEWS, before.now);
  const modPane = noticed(shop, [{ tab: "tb-s", status: "working" }], discuss, VIEWS, before.now);
  const still = noticed(shop, [{ tab: "tb-s", status: "blocked" }], own, VIEWS, blocked.now);
  out.noticed = { first: before.up, blocked: blocked.up, split: split.up, modPane: modPane.up, stillBlocked: still.up };
}

// The panes split into the agent's tab, beside its chat: which, and the layout that shows them.
{
  const all = [
    { pane: "p-a", tab: "tb-m", terminal: "t1" }, { pane: "p-b", tab: "tb-m", terminal: "t2" },
    { pane: "p-d", tab: "tb-m", terminal: null, mod: "doc" }, { pane: "p-x", tab: "tb-x", terminal: "t9" },
  ];
  const list = strays([{ tab: "tb-m", pane: "p-a" }], all, { id: "tb-m" });
  const built = adopt(tree(), "sv-m", list);
  const body = (t) => t.children[0].children[1].children[0];
  const old = tree();
  old.children[0].children[1] = { id: "sv-m", type: "column", children: [{ id: "sv-m-head" }, { id: "sv-m-chat", size: { weight: 1 } }] };
  const wrapped = adopt(old, "sv-m", list);
  out.adopt = {
    strays: list,
    body: body(built).children.map((c) => c.id),
    pane: body(built).children[1].children.map((c) => c.content),
    frame: Object.fromEntries(Object.entries(body(built).children[1]).filter(([k]) => PAINT.includes(k))),
    again: adopt(built, "sv-m", list),
    gone: body(adopt(built, "sv-m", [])).children.map((c) => c.id),
    nothing: adopt(tree(), "sv-m", []),
    wrapped: wrapped.children[0].children[1].children[1].children.map((c) => c.id),
    noChat: adopt(tree(), "sv-nope", list),
  };
}

// A split by hand in the agent's tab: the face holds, and the pane is part of the view in both faces.
{
  const own = { pane: "p-t1", tab: "tb-m", terminal: "t1" };
  reset([space(M, "tb-m", [["tb-m", "manager"]])], [{ tab: "tb-m", pane: "p-t1", status: "idle" }], [own]);
  const paneHead = copy({ pane: "p-t1" }), chatHead = copy({ role: "chat", space: M });
  await paneHead.read(cx);
  paneHead.sync(paneHead.at());                      // the chat comes up (front)
  chatHead.sync(chatHead.at());                      // the watch has seen the tab
  const slotBody = () => world.layout.children[0].children[1].children[0].children.map((c) => c.id);
  const step = (lead) => { world.runs = []; lead.sync(lead.at()); return { runs: world.runs.map(([c]) => c), active: active(), body: slotBody(), face: memory().faces[M] ?? null }; };
  world.panes = [own, { pane: "p-s1", tab: "tb-m", terminal: "t2" }];
  const fromChat = step(chatHead);
  world.panes.push({ pane: "p-s2", tab: "tb-m", terminal: "t3" });     // a split of that pane
  const ofSide = step(chatHead);
  await chatHead.command("terminal", cx);
  const terminal = step(chatHead);
  world.panes.push({ pane: "p-s3", tab: "tb-m", terminal: "t4" });     // a split from Claude Code's face
  const fromTerminal = step(paneHead);
  paneHead.click("chat", cx);
  const back = { active: active(), body: slotBody() };
  world.panes = world.panes.filter((p) => p.pane !== "p-s1");        // its pane closed
  const closed = step(chatHead);
  const sideHead = copy({ pane: "p-s2", adopted: true });
  out.split = { fromChat, ofSide, terminal, fromTerminal, back, closed, sideLeads: sideHead.leads() };
}

// The owner's window: the views sit four nodes down (the work column, its body, the sheet), the
// manager's view, its viewer open. A layout that deep is more than run() takes, so a pane split in
// from the chat face is put beside the chat through the CLI.
{
  const own = { pane: "p-t1", tab: "tb-m", terminal: "t1" };
  reset([space(M, "tb-m", [["tb-m", "manager"]])], [{ tab: "tb-m", pane: "p-t1", status: "idle" }], [own]);
  world.layout = { id: "root", type: "row", children: [
    { id: "sidebar", type: "column", children: [{ id: "spaces", type: "block" }] },
    { id: "work", type: "column", children: [{ id: "tabs", type: "block" },
      { id: "work-body", type: "row", children: [{ id: "sheet", type: "row", children: [tree()] }] }] }] };
  world.files["/herdr/cos-overlays.json"] = JSON.stringify({ [M]: { path: "/srv/notes/today.md", title: "today.md", at: 5 } });
  const find = (n, id) => n?.id === id ? n : (n?.children || []).map((c) => find(c, id)).find(Boolean) || null;
  const paneHead = copy({ pane: "p-t1" }), chatHead = copy({ role: "chat", space: M });
  await paneHead.read(cx);
  paneHead.sync(paneHead.at());                      // the chat comes up, the viewer beside it
  chatHead.sync(chatHead.at());
  world.panes = [own, { pane: "p-s1", tab: "tb-m", terminal: "t2" }];     // ctrl+a % on the chat face
  Object.assign(world, { calls: [], runs: [] });
  let error = null;
  try { chatHead.sync(chatHead.at()); } catch (e) { error = e.message; }
  out.deep = { error, cli: world.calls.map((c) => c.slice(0, 5)), runs: world.runs.map(([c]) => c),
    active: find(world.layout, "space-view").active, viewer: find(world.layout, "space-view-viewer").hidden,
    body: find(world.layout, "sv-m-body").children.map((c) => c.id), tooDeep: nesting({ layout: world.layout }) > 16 };
}

// Something re-lays the window (a views build, Herdr dropping a block) and the slot goes back to its
// file's child: the face is selected again.
{
  reset([space(M, "tb-m", [["tb-m", "manager"]])], [{ tab: "tb-m", pane: "p-t1", status: "idle" }], [{ pane: "p-t1", tab: "tb-m", terminal: "t1" }]);
  const paneHead = copy({ pane: "p-t1" }), chatHead = copy({ role: "chat", space: M });
  await paneHead.read(cx);
  paneHead.sync(paneHead.at());
  chatHead.sync(chatHead.at());                      // the next poll sees the chat up
  const first = active();
  world.layout.children[0].active = "main";
  world.runs = [];
  paneHead.sync(paneHead.at());
  out.relaid = { first, runs: world.runs.slice(), active: active() };
}

// One copy leads, the one on screen in the slot; the switch moves the slot and the keyboard.
{
  reset([space(M, "tb-m", [["tb-m", "manager"]])], [{ tab: "tb-m", pane: "p-t1", status: "idle" }], [{ pane: "p-t1", tab: "tb-m" }]);
  const paneHead = copy({ pane: "p-t1" }), chatHead = copy({ role: "chat", space: M }), viewerHead = copy({ role: "viewer" });
  const shopHead = copy({ role: "chat", space: "shop" });
  await paneHead.read(cx);
  const before = { pane: paneHead.leads(), chat: chatHead.leads(), viewer: viewerHead.leads(), shop: shopHead.leads() };
  paneHead.sync(paneHead.at());
  const first = { runs: world.runs.slice(), active: active() };
  const after = { pane: paneHead.leads(), chat: chatHead.leads() };
  world.runs = [];
  chatHead.sync(chatHead.at());      // nothing more to do
  const settled = world.runs.slice();
  await chatHead.command("toggle", cx);   // the leader takes it (init's loop asks leads() first)
  chatHead.sync(chatHead.at());
  const toTerminal = { runs: world.runs.slice(), active: active(), face: world.shared[FACE] };
  world.runs = [];
  paneHead.click("chat", cx);
  out.lead = { before, after, first, settled, toTerminal, back: { runs: world.runs.slice(), active: active() } };
}

// From another tab of the space: its agent's tab first, then the face.
{
  reset([space(M, "tb-x", [["tb-m", "manager"], ["tb-x", "other"]])], [], [{ pane: "p-x", tab: "tb-x" }]);
  const head = copy({ pane: "p-x" });
  await head.read(cx);
  await head.command("terminal", cx);
  out.fromAnotherTab = { runs: world.runs.slice(), face: memory().faces[M] };
}

// Native tab cycling is kept except when entering a dashboard chat, where the layout leads the tab.
{
  const current = space(M, "tb-d", [["tb-m", "manager"], ["tb-s", "settled"], ["tb-d", "chat"], ["tb-x", "other"]]);
  current.tabs[1].settled = true;
  reset([current]);
  const head = copy({ pane: "p-d" });
  await head.read(cx);
  head.cycle(head.at(), -1);
  const backwards = world.runs.splice(0);
  world.spaces = [space(M, "tb-x", [["tb-m", "manager"], ["tb-x", "other"]])];
  head.cycle(head.at(), 1);
  const wrap = world.runs.splice(0);
  memory().faces[M] = "terminal";
  head.cycle(head.at(), 1);
  const terminal = world.runs.splice(0);
  world.spaces = [space(M, "tb-d", [["tb-m", "manager"], ["tb-d", "chat"], ["tb-x", "other"]])];
  head.cycle(head.at(), 1);
  out.cycle = { backwards, wrap, terminal, other: world.runs.slice() };
}

// The side panes: the shown space's, on its agent's tab only.
{
  reset([space("shop", "tb-s", [["tb-s", "im"], ["tb-w", "worker"]])], [], [{ pane: "p-s", tab: "tb-s" }]);
  const head = copy({ pane: "p-s" });
  await head.read(cx);
  head.sync(head.at());
  const shown = { runs: world.runs.slice(), hidden: hidden() };
  world.runs = [];
  world.spaces = [space("shop", "tb-w", [["tb-s", "im"], ["tb-w", "worker"]])];
  world.panes = [{ pane: "p-w", tab: "tb-w" }];
  const worker = copy({ pane: "p-w" });
  worker.sync(worker.at());
  out.side = { shown, worker: { runs: world.runs.slice(), hidden: hidden() } };
}

// A file in the viewer: read from the file, shown beside the slot in both faces, closed by its x.
{
  reset([space(M, "tb-m", [["tb-m", "manager"]])], [], [{ pane: "p-t1", tab: "tb-m" }]);
  memory().faces[M] = "terminal";
  world.files["/herdr/cos-overlays.json"] = JSON.stringify({ [M]: { path: "/srv/plan.md", title: "plan.md", at: 5 } });
  const head = copy({ pane: "p-t1" }), viewerHead = copy({ role: "viewer" });
  await head.read(cx);
  head.sync(head.at());
  const shown = { runs: world.runs.slice(), doc: world.shared[SHOWN], hidden: hidden(), active: active() };
  world.runs = [];
  await viewerHead.close(M, cx);
  head.sync(head.at());
  out.viewer = { shown, closed: { runs: world.runs.slice(), doc: world.shared[SHOWN], hidden: hidden(),
    file: world.written["/herdr/cos-overlays.json"] ?? null } };
}

// The team button over a chat tells that chat.
{
  reset([space(M, "tb-m", [["tb-m", "manager"]])]);
  out.team = TEAM;
}

// A pane's close: Herdr ends what is in it, so an agent Discuss moved here is sent back instead.
{
  const moved = { address: "t9", labels: { "attention.tab": "tb-home", "attention.space": "sp-shop" } };
  const own = { address: "t1", labels: {} };
  const attention = { pane: "pa", tab: "tb-m", mod: "attention" };
  const im = { pane: "p9", tab: "tb-m", terminal: "t9" };
  const mine = { pane: "p1", tab: "tb-m", terminal: "t1" };
  const home = { pane: "p9", tab: "tb-home", terminal: "t9" };
  out.paneClose = {
    own: paneClose(mine, [own, moved], [mine, im, attention]),
    moved: paneClose(im, [own, moved], [mine, im, attention]),
    movedNoAttention: paneClose(im, [own, moved], [mine, im]),
    backHome: paneClose(home, [moved], [home]),
    modPane: paneClose(attention, [], [attention]),
  };
}

{
  const manager = space(M, "tb-m", [["tb-m", "manager"]]);
  reset([manager], [{tab: "tb-m", pane: "p-t1"}], [{tab: "tb-m", pane: "p-t1", terminal: "t1"}]);
  world.layout.children[0] = {id: "main", content: {tab: "active"}};
  const header = copy({pane: "p-t1"});
  await header.read(cx);
  header.sync(header.at());
  const opened = world.runs.splice(0);
  manager.tabs.push({id: "tb-chat", name: "chat", active: true});
  manager.tabs[0].active = false;
  world.panes.push({tab: "tb-chat", pane: "p-chat", mod: "chat"});
  header.click("terminal", cx);
  const returned = world.runs.splice(0);
  manager.tabs[0].active = true;
  manager.tabs[1].active = false;
  header.click("chat", cx);
  out.native = {opened, returned, reused: world.runs};
}

// One chat: each view's space has exactly one chat tab, found where it is (not by saved ids alone).
{
  const PAIR = mod.PAIR;
  const nativeWorld = (spaceList, panes, pairs = {}) => {
    reset(spaceList, [], panes);
    world.layout.children[0] = {id: "main", content: {tab: "active"}};
    world.shared = {...pairs};
  };
  const sync = async (pane = "p-t1") => {
    const header = copy({pane});
    await header.read(cx);
    header.sync(header.at());
    await new Promise((r) => setTimeout(r, 5));    // the prune's read of shared.json
    return header;
  };
  const chatTab = (id, pane) => ({tab: id, pane, mod: "chat"});
  const one = {};

  // A restart: the agent's tab is new, the pair names the old one. Its chat is adopted, nothing opens.
  nativeWorld([space(M, "tb-m2", [["tb-m2", "manager"], ["tb-chat", "chat"]])],
    [{tab: "tb-m2", pane: "p-t1", terminal: "t1"}, chatTab("tb-chat", "p-chat")],
    {[PAIR + "tb-m"]: {tab: "tb-chat", pane: "p-chat"}});
  await sync();
  one.restart = {runs: world.runs.splice(0), pair: world.shared[PAIR + "tb-m2"], old: world.shared[PAIR + "tb-m"]};

  // A restore: the chat pane has a new id. Adopted, the pair put right.
  nativeWorld([space(M, "tb-m", [["tb-m", "manager"], ["tb-chat", "chat"]])],
    [{tab: "tb-m", pane: "p-t1", terminal: "t1"}, chatTab("tb-chat", "p-new")],
    {[PAIR + "tb-m"]: {tab: "tb-chat", pane: "p-old"}});
  await sync();
  one.restored = {runs: world.runs.splice(0), pair: world.shared[PAIR + "tb-m"]};

  // Another view's space with no chat, not shown: opened once, in the background; not again while asked.
  nativeWorld([space(M, "tb-m", [["tb-m", "manager"], ["tb-chat", "chat"]]),
    space("shop", "tb-im", [["tb-im", "im"], ["tb-sh", "chat"]], false)],
    [{tab: "tb-m", pane: "p-t1", terminal: "t1"}, chatTab("tb-chat", "p-chat"), {tab: "tb-im", pane: "p-im", terminal: "t5"},
      {tab: "tb-sh", pane: "p-sh", terminal: "t6"}]);
  const header = await sync();
  const first = world.runs.splice(0);
  header.sync(header.at());
  one.missing = {first, again: world.runs.splice(0)};
  // It appears: paired, and the space is not asked again.
  world.spaces[1].tabs.push({id: "tb-new", name: "chat 2", active: false});
  world.panes.push(chatTab("tb-new", "p-new"));
  header.sync(header.at());
  one.missing.after = {runs: world.runs.splice(0), pair: world.shared[PAIR + "tb-im"]};

  // Two tabs with the agent's name: whose chat it is is unclear, so nothing opens.
  nativeWorld([space(M, "tb-m", [["tb-m", "manager"], ["tb-chat", "chat"]]),
    space("shop", "tb-a", [["tb-a", "im"], ["tb-b", "im"]], false)],
    [{tab: "tb-m", pane: "p-t1", terminal: "t1"}, chatTab("tb-chat", "p-chat")]);
  await sync();
  one.ambiguous = world.runs.splice(0);

  // Pairs saved for tabs that are gone are dropped; a live one stays.
  nativeWorld([space(M, "tb-m", [["tb-m", "manager"], ["tb-chat", "chat"]])],
    [{tab: "tb-m", pane: "p-t1", terminal: "t1"}, chatTab("tb-chat", "p-chat")],
    {[PAIR + "tb-gone"]: {tab: "tb-x", pane: "p-x"}, [PAIR + "tb-m"]: {tab: "tb-chat", pane: "p-chat"}});
  world.files["/herdr/shared.json"] = JSON.stringify({...world.shared, layout: "attention"});
  await sync();
  one.pruned = {gone: world.shared[PAIR + "tb-gone"], live: world.shared[PAIR + "tb-m"]};
  world.machines = [{name: null, layout: "ready"}, {name: "box", layout: "loading"}];
  delete globalThis.cosSpaceView;
  world.shared[PAIR + "tb-gone"] = {tab: "tb-x", pane: "p-x"};
  await sync();
  one.pruned.whileLoading = world.shared[PAIR + "tb-gone"];
  delete world.machines;

  one.stale = mod.stalePairs(JSON.stringify({[PAIR + "a"]: {}, [PAIR + "b"]: {}, other: 1}), [{tabs: [{id: "b"}]}]);
  one.chatIn = {
    saved: mod.chatIn({tabs: [{id: "a"}, {id: "c1"}, {id: "c2"}]}, {id: "a"}, [chatTab("c1", "p1"), chatTab("c2", "p2")], {pane: "p2"})?.pane,
    first: mod.chatIn({tabs: [{id: "a"}, {id: "c2"}, {id: "c1"}]}, {id: "a"}, [chatTab("c1", "p1"), chatTab("c2", "p2")], null)?.pane,
    notTheAgents: mod.chatIn({tabs: [{id: "a"}]}, {id: "a"}, [chatTab("a", "p1")], null),
  };
  out.oneChat = one;
}
// Same panes in both faces: the shown face gets the side panes the other one holds.
{
  const PAIR = mod.PAIR;
  const tick = () => new Promise((r) => setTimeout(r, 5));
  const both = (shown, panes, extra = {}) => {
    reset([space(M, shown, [["tb-m", "manager"], ["tb-chat", "chat"]])], [{tab: "tb-m", pane: "p-t1", status: "idle"}], panes);
    world.layout.children[0] = {id: "main", content: {tab: "active"}};
    world.shared = {[PAIR + "tb-m"]: {tab: "tb-chat", pane: "p-chat"}};
    world.files["/herdr/cos-home"] = "/cos\n";
    world.calls = [];
    world.cli = (script) => (script === "carry-panes.py" ? {code: 0, stdout: '{"moved": true}', stderr: ""} : {code: 1, stdout: "", stderr: "?"});
    Object.assign(world, extra);
  };
  const lead = async (pane) => {
    const header = copy({pane});
    await header.read(cx);
    header.sync(header.at());
    await tick();
    return header;
  };
  const carried = () => world.calls.filter((c) => c[0] === "carry-panes.py");
  const term = {tab: "tb-m", pane: "p-t1", terminal: "t1"};
  const chat = {tab: "tb-chat", pane: "p-chat", mod: "chat"};
  const desk = (tab) => ({tab, pane: "p-desk", mod: "project-desk"});
  const todo = (tab) => ({tab, pane: "p-todo", mod: "todo"});
  const same = {};

  both("tb-m", [term, chat, desk("tb-chat"), todo("tb-chat")]);
  await lead("p-t1");
  same.toTerminal = {calls: carried(), runs: world.runs.filter((r) => r[0] === "pane.zoom")};

  both("tb-chat", [term, desk("tb-m"), chat]);
  await lead("p-chat");
  same.toChat = carried();

  both("tb-m", [term, chat]);
  await lead("p-t1");
  same.nothing = carried();

  // A terminal Discuss moved into the chat's tab: its panes stay with that discussion.
  both("tb-m", [term, chat, desk("tb-chat"), {tab: "tb-chat", pane: "p-guest", terminal: "t9"}],
    {terminals: [{address: "t9", labels: {"attention.tab": "tb-other"}}]});
  await lead("p-t1");
  same.discuss = carried();
  world.terminals = [];

  // The desk hidden in the chat face (its tab zoomed on the chat): hidden in the terminal face too.
  both("tb-m", [term, {...chat, zoomed: true}, desk("tb-chat")]);
  await lead("p-t1");
  same.hidden = world.runs.filter((r) => r[0] === "pane.zoom");

  // A failed carry is said, and not tried again at once.
  both("tb-m", [term, chat, desk("tb-chat")]);
  world.cli = () => ({code: 1, stdout: "", stderr: "the layout kept changing"});
  const log = console.log, said = [];
  console.log = (line) => said.push(line);
  const header = await lead("p-t1");
  header.sync(header.at());
  await tick();
  console.log = log;
  same.failed = {calls: carried().length, said};

  same.pure = {
    side: mod.sidePanes([term, chat, desk("tb-chat"), {tab: "tb-chat", pane: "p-sh", terminal: "t3"}], "tb-chat").map((p) => p.pane),
    main: [mod.mainPane([{tab: "tb-m", pane: "p-t1"}], [term, chat], "tb-chat"), mod.mainPane([{tab: "tb-m", pane: "p-t1"}], [term, chat], "tb-m")],
    unzoom: mod.zoomAfter([term, {...chat, zoomed: true}], "tb-m", "tb-chat", "p-t1", "p-chat"),
    zoomedOnSide: mod.zoomAfter([term, chat, {...desk("tb-m"), zoomed: true}], "tb-m", "tb-chat", "p-t1", "p-chat"),
  };
  out.samePanes = same;
}
console.log(JSON.stringify(out));
