// Runs the space view's header (core/herdr/space-view/main.js) under Node with the stand-ins for
// Herdr's modules (hooks.mjs), case by case, and prints what it chose and asked of Herdr as JSON
// (test_space_view.py). world.layout is the slot, the side panes and the viewer as views/layout.py
// builds them; the stand-in's layout commands change it as Herdr would.
import { register } from "node:module";
import { world } from "./herdr.mjs";

register("./hooks.mjs", import.meta.url);
const mod = await import(new URL("../../herdr/space-view/main.js", import.meta.url).href);
const { where, face, wanted, leadPane, agentPane, noticed, paneClose, memory, default: SpaceView, SHOWN, FACE, TEAM } = mod;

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

function tree() {
  return { id: "space-view-area", type: "row", children: [
    { id: "space-view", type: "stack", active: "main", children: [{ id: "main" }, { id: "sv-m" }, { id: "sv-s" }] },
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
  Object.assign(v, { role: p.pane ? "pane" : p.role, pane: p.pane || null, space: p.space || null, hovered: false, m: memory() });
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

// What brings a terminal up by itself: the agent going blocked, a pane added to its tab.
{
  const before = noticed([space("shop", "tb-s", [["tb-s", "im", 1]])], [{ tab: "tb-s", status: "working" }], VIEWS, {});
  const blocked = noticed([space("shop", "tb-s", [["tb-s", "im", 1]])], [{ tab: "tb-s", status: "blocked" }], VIEWS, before.now);
  const split = noticed([space("shop", "tb-s", [["tb-s", "im", 2]])], [{ tab: "tb-s", status: "working" }], VIEWS, before.now);
  const still = noticed([space("shop", "tb-s", [["tb-s", "im", 1]])], [{ tab: "tb-s", status: "blocked" }], VIEWS, blocked.now);
  out.noticed = { first: before.up, blocked: blocked.up, split: split.up, stillBlocked: still.up };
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

console.log(JSON.stringify(out));
