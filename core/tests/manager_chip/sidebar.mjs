// Runs core/herdr/initiatives/main.js (the sidebar's Initiatives list) under Node with the chip's
// stand-ins for Herdr's modules, clicks its rows, and prints what each scenario saw as JSON
// (test_sidebar.py asserts on it).
//
//   node sidebar.mjs
import { register } from "node:module";
import { world, press } from "./herdr.mjs";

register("./hooks.mjs", import.meta.url);
const { default: Initiatives, arrange, initiatives, step } =
  await import(new URL("../../herdr/initiatives/main.js", import.meta.url).href);

const errors = [];
process.on("unhandledRejection", (e) => errors.push(`unhandled: ${e?.message ?? e}`));
const task = { cancel() {}, is_done: () => false };
const idle = async () => { for (let i = 0; i < 40; i++) await new Promise((r) => setTimeout(r, 0)); };
const cx = { notify() {}, spawn(body) { body(cx)?.catch?.((e) => errors.push(String(e))); return task; },
  timer: { every() { return task; }, after() { return task; } }, stop_propagation() {} };

function walk(el, out) {
  const node = el?.node;
  if (!node) {
    if (typeof el === "string") out.texts.push(el);
    return out;
  }
  if (node.id) out.ids.push(node.id);
  for (const kid of node.kids) walk(kid, out);
  return out;
}

function find(el, id) {
  const node = el?.node;
  if (!node) return null;
  if (node.id === id) return node;
  for (const kid of node.kids) {
    const found = find(kid, id);
    if (found) return found;
  }
  return null;
}

const SPACES = [
  { id: "s0", name: "👑 manager", status: "working", active: false },
  { id: "s1", name: "shop", status: "blocked", active: true },
  { id: "s2", name: "blog", status: "idle", active: false },
  { id: "s3", name: "shop-ticket-42", status: "working", active: false },
  { id: "s4", name: "scratch", status: null, active: false },
];
const OWNERS = [
  { id: "s0", name: "👑 manager", initiative: "", own: false },
  { id: "s1", name: "shop", initiative: "shop", own: true },
  { id: "s2", name: "blog", initiative: "blog", own: true },
  { id: "s3", name: "shop-ticket-42", initiative: "shop", own: false },
  { id: "s4", name: "scratch", initiative: "", own: false },
];

async function begin(setup = {}) {
  Object.assign(world, { agents: [], terminals: [], files: { "/herdr/cos-home": "/cos\n" }, runs: [], execs: [],
    overlays: [], commands: [], listening: [], spaces: SPACES, shared: {}, props: {},
    layout: { id: "root", children: [{ id: "sidebar", size: { px: 268 } }] },
    cli: () => ({ code: 1, stdout: "", stderr: "no cos" }) }, setup);
  const list = new Initiatives();
  list.init({}, cx);
  await idle();
  return list;
}

const seen = (list) => walk(list.render(cx), { ids: [], texts: [] });

const SCENARIOS = {
  async flat() {                 // cos doesn't answer: every space but the manager's, in Herdr's order
    const list = await begin();
    return seen(list);
  },
  async nested() {               // cos says whose each space is: the ticket's space under shop
    const list = await begin({ cli: (args) => args.join(" ") === "spaces --json"
      ? { code: 0, stdout: JSON.stringify(OWNERS), stderr: "" } : { code: 2, stdout: "", stderr: "" } });
    return { ...seen(list), asked: world.execs.filter((e) => e[0] === "python3").map((e) => e.slice(1).join(" ")) };
  },
  async labelled() {             // the manager's space renamed: its hub's label still leaves it out
    const list = await begin({ spaces: [{ ...SPACES[0], name: "boss" }, SPACES[1]],
      terminals: [{ address: "t1", space: "s0", state: "live", labels: { "cos.role": "manager" } }] });
    return seen(list);
  },
  async clicks() {
    const list = await begin();
    const drawn = list.render(cx);
    find(drawn, "initiative-s2").on.on_click({}, cx);
    find(drawn, "initiative-s4").on.on_mouse_down({}, cx);
    find(drawn, "initiatives-new").on.on_click({}, cx);
    return { runs: world.runs, overlays: world.overlays };
  },
  async rail() {
    const list = await begin({ layout: { id: "root", children: [{ id: "sidebar", size: { px: 44 } }] } });
    return seen(list);
  },
  async arrange() {              // an orphan ticket space (its initiative's own space isn't open) stands alone
    const rows = arrange([SPACES[2], SPACES[3]], Object.fromEntries(OWNERS.map((o) => [o.id, o])));
    return rows.map((r) => [r.space.id, r.nested]);
  },
  async keys() {                 // next/prev in the list's order: shop is shown; the manager's space never comes
    const shown = (id) => SPACES.map((s) => ({ ...s, active: s.id === id }));
    const owners = Object.fromEntries(OWNERS.map((o) => [o.id, o]));
    const go = (id, by, nested = false) => step(arrange(initiatives(shown(id), []), nested ? owners : {}), by);
    const flat = { next: go("s1", 1), prev: go("s1", -1), lastNext: go("s4", 1), firstPrev: go("s1", -1) };
    const fromManager = { next: go("s0", 1), prev: go("s0", -1) };
    const nested = { next: go("s1", 1, true), nextNext: go("s3", 1, true), prev: go("s2", -1, true) };
    const alone = step(arrange([{ id: "s1", name: "shop", active: true }]), 1);
    const none = step([], 1);
    const list = await begin({ spaces: shown("s0") });   // pressed in the window: from the manager's space
    for (const c of ["next", "prev", "toggle"]) {
      press(c);
      await idle();
    }
    return { flat, fromManager, nested, alone, none, runs: world.runs };
  },
  async without() {
    return initiatives(SPACES, []).map((s) => s.id);
  },
};

const out = {};
for (const [name, scenario] of Object.entries(SCENARIOS)) out[name] = await scenario();
console.log(JSON.stringify({ ...out, errors }));
