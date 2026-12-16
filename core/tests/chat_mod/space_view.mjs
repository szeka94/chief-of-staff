// Runs the space view's header (core/herdr/space-view/main.js) under Node with the stand-ins for
// Herdr's modules (hooks.mjs), case by case, and prints what it chose and asked of Herdr as JSON
// (test_space_view.py).
import { register } from "node:module";
import { world } from "./herdr.mjs";

register("./hooks.mjs", import.meta.url);
const mod = await import(new URL("../../herdr/space-view/main.js", import.meta.url).href);
const { where, face, child, noticed, default: SpaceView, SHOWN, FACE } = mod;

const IDS = { stack: "space-view", terminal: "main", overlay: "space-view-overlay" };
const VIEWS = [
  { space: "👑 manager", tab: "manager", child: "sv-m", front: "chat" },
  { space: "shop", tab: "im", child: "sv-s", front: "terminal" },
];

function space(name, shown, tabs, active = true) {
  return { id: `sp-${name}`, name, active,
    tabs: tabs.map(([id, tabName, panes]) => ({ id, name: tabName, active: id === shown, panes: panes || 1, zoomed: false })) };
}

// A header as Herdr would have made it, without its timers: the cases drive its methods.
function header() {
  const v = Object.create(SpaceView.prototype);
  Object.assign(v, { ids: IDS, views: VIEWS, file: "/herdr/cos-overlays.json", faces: {}, under: {}, overlays: {},
    seen: {}, text: null, watch: {}, selected: null });
  return v;
}

function reset(spaces, agents = []) {
  world.spaces = spaces;
  world.agents = agents;
  world.runs = [];
  world.shared = {};
}

const out = {};
const cx = { notify() {} };

// Where we are, and the child for it.
{
  const m = space("👑 manager", "tb-m", [["tb-m", "manager"], ["tb-x", "other"]]);
  const other = space("👑 manager", "tb-x", [["tb-m", "manager"], ["tb-x", "other"]]);
  const blog = space("blog", "tb-b", [["tb-b", "main"]]);
  const shop = space("shop", "tb-s", [["tb-s", "im"]]);
  out.children = {
    managerFront: child(where([m], VIEWS), {}, {}, IDS),
    managerTerminal: child(where([m], VIEWS), { "👑 manager": "terminal" }, {}, IDS),
    anotherTab: child(where([other], VIEWS), {}, {}, IDS),
    noView: child(where([blog], VIEWS), {}, {}, IDS),
    shopFront: child(where([shop], VIEWS), {}, {}, IDS),
    overlay: child(where([m], VIEWS), { "👑 manager": "overlay" }, { "👑 manager": { path: "/a.md" } }, IDS),
    overlayGone: child(where([m], VIEWS), { "👑 manager": "overlay" }, {}, IDS),
  };
  out.faceDefault = face({}, VIEWS[0], {});
}

// What brings a terminal up by itself: the agent going blocked, a pane added to its tab.
{
  const before = noticed([space("shop", "tb-s", [["tb-s", "im", 1]])], [{ tab: "tb-s", status: "working" }], VIEWS, {});
  const blocked = noticed([space("shop", "tb-s", [["tb-s", "im", 1]])], [{ tab: "tb-s", status: "blocked" }], VIEWS, before.now);
  const split = noticed([space("shop", "tb-s", [["tb-s", "im", 2]])], [{ tab: "tb-s", status: "working" }], VIEWS, before.now);
  const still = noticed([space("shop", "tb-s", [["tb-s", "im", 1]])], [{ tab: "tb-s", status: "blocked" }], VIEWS, blocked.now);
  out.noticed = { first: before.up, blocked: blocked.up, split: split.up, stillBlocked: still.up };
}

// The header's commands and its sync.
{
  const v = header();
  reset([space("👑 manager", "tb-m", [["tb-m", "manager"]])], [{ tab: "tb-m", pane: "p-t1", status: "idle" }]);
  v.sync(v.at());
  const first = world.runs.slice();
  await v.command("toggle", cx);
  world.runs = [];
  v.sync(v.at());
  const toTerminal = world.runs.slice();
  const shared = { face: world.shared[FACE] };
  await v.command("toggle", cx);
  world.runs = [];
  v.sync(v.at());
  out.commands = { first, toTerminal, back: world.runs.slice(), shared };
}

// From another tab of the space: its agent's tab first, then the face.
{
  const v = header();
  reset([space("👑 manager", "tb-x", [["tb-m", "manager"], ["tb-x", "other"]])]);
  await v.command("terminal", cx);
  out.fromAnotherTab = { runs: world.runs.slice(), face: v.faces["👑 manager"] };
}

// An overlay: read from the file, on top until closed, then the face it covered; the doc viewer told.
{
  const v = header();
  reset([space("👑 manager", "tb-m", [["tb-m", "manager"]])]);
  v.faces["👑 manager"] = "terminal";
  world.files = { "/herdr/cos-overlays.json": JSON.stringify({ "👑 manager": { path: "/srv/plan.md", title: "plan.md", at: 5 } }) };
  await v.read(cx);
  v.sync(v.at());
  const shown = { runs: world.runs.slice(), doc: world.shared[SHOWN], face: v.faces["👑 manager"] };
  world.runs = [];
  await v.command("close", cx);
  v.sync(v.at());
  out.overlay = { shown, closed: { runs: world.runs.slice(), doc: world.shared[SHOWN], face: v.faces["👑 manager"],
    file: world.written?.["/herdr/cos-overlays.json"] ?? null } };
  await v.read(cx);       // the same overlay read again doesn't come back up
  out.overlay.again = v.faces["👑 manager"];
}

console.log(JSON.stringify(out));
