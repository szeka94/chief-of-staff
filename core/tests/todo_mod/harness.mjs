// Runs core/herdr/todo (list.js and main.js) under Node with stand-ins for Herdr's modules, clicks
// its boxes, and prints what each scenario saw as JSON (test_todo_mod.py asserts on it).
//
//   node harness.mjs
import { register } from "node:module";
import { world } from "./herdr.mjs";

register("./hooks.mjs", import.meta.url);
const store = {};
globalThis.localStorage = { getItem: (k) => store[k] ?? null, setItem: (k, v) => { store[k] = String(v); } };
const list = await import(new URL("../../herdr/todo/list.js", import.meta.url).href);
const { default: Todo } = await import(new URL("../../herdr/todo/main.js", import.meta.url).href);

const errors = [];
process.on("unhandledRejection", (e) => errors.push(`unhandled: ${e?.message ?? e}`));
const task = { cancel() {}, is_done: () => false };
const idle = async () => { for (let i = 0; i < 40; i++) await new Promise((r) => setTimeout(r, 0)); };
const cx = {
  notify() {},
  spawn(body) { const r = body(cx); r?.catch?.((e) => errors.push(`task: ${e?.message ?? e}`)); return task; },
  timer: { every() { return task; }, after() { return task; } },
  stop_propagation() {},
};

function find(el, id) {
  const node = el?.node;
  if (!node) return null;
  if (node.id === id) return node;
  for (const kid of node.kids) { const f = find(kid, id); if (f) return f; }
  return null;
}
function ids(el, out = []) {
  const node = el?.node;
  if (!node) return out;
  if (node.id) out.push(node.id);
  for (const kid of node.kids) ids(kid, out);
  return out;
}

const HOME = "/srv/m";
const PATH = `${HOME}/TODO.md`;
const TODO = [
  "# TODO",
  "",
  "Intro.",
  "",
  "## Now",
  "",
  "Your focus today, in order.",
  "",
  "- [x] **Morning:** done already #shop",
  "- [ ] **By 16:00:** say merge 2300 #shop",
  "- [ ] Worker on #309 for blog #blog",
  "- [ ] Second shop thing #shop",
  "- [ ] When there's room: reading",
  "",
  "## Owner",
  "",
  "### Shop",
  "- [ ] Not a Now item #shop",
  "  - [ ] a sub-item #shop",
  "- [x] Done but not moved yet #shop",
  "### Blog",
  "- [ ] A blog item #blog",
  "- [ ] A second shop item filed here #shop",
  "### Garden",
  "- [ ] No tag at all",
  "",
  "## Agents",
  "- [ ] (manager) an agent's item #shop",
  "",
  "## Done today",
  "- [x] Finished #shop ✅ 2026-12-21",
  "",
].join("\n");

async function pane(p, files) {
  world.files = { "/herdr/cos-home": `${HOME}\n`, ...files };
  world.writes = []; world.refused = 0; world.props = p; world.beforeWrite = null;
  const v = new Todo();
  v.init(p, cx);
  await idle();
  return v;
}
async function click(v, line) {
  const box = find(v.render(cx), `todo-box-${line}`);
  if (!box?.on.on_click) return false;
  box.on.on_click({}, cx);
  await idle();
  return true;
}
const rows = (v) => ids(v.render(cx)).filter((i) => i.startsWith("todo-row-")).map((i) => Number(i.slice(9)));
const nextRow = (v) => { const items = v.shown(); const i = list.next(items); return i < 0 ? null : items[i].line; };

const seen = { errors };

// The pure reading.
const items = list.now(TODO);
seen.parse = {
  lines: items.map((it) => it.line),
  done: items.map((it) => it.done),
  tags: items.map((it) => it.tags),
  next: items[list.next(items)].line,
  shop: list.mine(items, "shop").map((it) => it.line),
  blog: list.mine(items, "Blog").map((it) => it.line),
  untagged: list.untagged("Worker on #309 for blog #blog"),
  none: list.now("# TODO\n\n## Owner\n- [ ] x\n"),
  empty: list.now("## Now\n\nJust words.\n## Agents\n"),
};
const crlf = TODO.replace(/\n/g, "\r\n");
const ci = list.now(crlf);
const t1 = list.tick(crlf, ci[1]);
seen.tick = {
  crlf: t1.text === crlf.replace("- [ ] **By 16:00:**", "- [x] **By 16:00:**"),
  moved: list.tick("new line\n" + TODO, items[1]).refused ?? null,
  changed: list.tick(TODO.replace("say merge 2300", "say merge 2301"), items[1]).refused ?? null,
  ticked: list.tick(TODO, items[0]).refused ?? null,
};

// The manager's space: every Now line, the first open one is Next; a click ticks only it.
let v = await pane({}, { [PATH]: TODO });
seen.manager = { rows: rows(v), next: nextRow(v), doneClickable: Boolean(find(v.render(cx), "todo-box-8")?.on.on_click) };
await click(v, 9);
seen.manager.writes = world.writes.length;
seen.manager.onlyThatLine = world.files[PATH] === TODO.replace("- [ ] **By 16:00:**", "- [x] **By 16:00:**");
seen.manager.nextAfter = nextRow(v);

// An initiative's space: its own lines only.
v = await pane({ initiative: "shop" }, { [PATH]: TODO });
seen.shop = { rows: rows(v), next: nextRow(v) };

// The file changed since it was shown (a line added above): nothing is written, it is shown again.
v = await pane({}, { [PATH]: TODO });
world.files[PATH] = TODO.replace("## Now\n", "## Now\n- [ ] A new first step #shop\n");
const before = world.files[PATH];
await click(v, 9);
seen.moved = { writes: world.writes.length, same: world.files[PATH] === before, note: v.note, rows: rows(v), next: nextRow(v) };

// The file changes between the read before the write and the write: the write is refused.
v = await pane({}, { [PATH]: TODO });
world.beforeWrite = () => { world.files[PATH] = TODO + "- [ ] Someone else's line\n"; };
await click(v, 9);
seen.race = { writes: world.writes.length, refused: world.refused, note: v.note, kept: world.files[PATH].endsWith("Someone else's line\n") };

// Moving a Now line: it trades places with the line shown next to it; nothing else moves.
const L = TODO.split("\n");
const swapped = (a, b) => { const c = [...L]; [c[a], c[b]] = [c[b], c[a]]; return c.join("\n"); };
const press = async (v, id) => { const n = find(v.render(cx), id); if (!n?.on.on_click) return false; n.on.on_click({}, cx); await idle(); return true; };
v = await pane({}, { [PATH]: TODO });
seen.move = {
  topUp: await press(v, "todo-up-8"),          // the first line has no way up
  lastDown: await press(v, "todo-down-12"),
};
await press(v, "todo-down-9");
seen.move.down = world.files[PATH] === swapped(9, 10);
seen.move.next = nextRow(v);                    // the line now first among the open ones
seen.move.nextText = v.shown()[list.next(v.shown())].text;
v = await pane({ initiative: "shop" }, { [PATH]: TODO });
await press(v, "todo-up-11");                   // its neighbour in this space is line 9, not 10
seen.move.mine = world.files[PATH] === swapped(9, 11);
seen.move.mineNext = v.shown()[list.next(v.shown())].text;
v = await pane({}, { [PATH]: TODO });
world.files[PATH] = TODO.replace("say merge 2300", "say merge 2301");
await press(v, "todo-down-9");
seen.move.refused = { writes: world.writes.length, note: v.note };
seen.move.pure = list.swap(TODO, list.now(TODO)[1], list.now(TODO)[1]).refused ?? null;

// The rest of the list: an initiative's own open items; the manager's grouped, folded, remembered.
const rest = list.open(TODO);
seen.open = {
  lines: rest.map((it) => it.line),
  under: rest.map((it) => it.under),
  agents: rest.map((it) => it.agents),
  groups: list.groups(rest).map((g) => [g.name, g.items.map((it) => it.line)]),
};
const itemIds = (v) => ids(v.render(cx)).filter((i) => /^todo-item-\d+$/.test(i)).map((i) => Number(i.slice(10)));
v = await pane({ initiative: "shop" }, { [PATH]: TODO });
seen.shopList = itemIds(v);
v = await pane({}, { [PATH]: TODO });
seen.folded = { groups: ids(v.render(cx)).filter((i) => i.startsWith("todo-group-")), items: itemIds(v) };
find(v.render(cx), "todo-fold-blog").on.on_click({}, cx);
seen.opened = itemIds(v);
v = await pane({}, { [PATH]: TODO });   // a new copy: the group the owner opened is still open
seen.remembered = itemIds(v);
find(v.render(cx), "todo-fold-blog").on.on_click({}, cx);
seen.foldedAgain = itemIds(v);

// No Now, or an empty one: nothing at all.
v = await pane({}, { [PATH]: "# TODO\n\n## Owner\n" });
seen.noNow = ids(v.render(cx));
v = await pane({}, { [PATH]: "# TODO\n\n## Owner\n- [ ] x #shop\n" });
seen.listOnly = ids(v.render(cx)).filter((i) => i.startsWith("todo-now") || i === "todo-list-head");
v = await pane({ initiative: "pond" }, { [PATH]: TODO });
seen.notMine = ids(v.render(cx));

// No TODO.md: it says so.
v = await pane({}, {});
seen.missing = v.error;

console.log(JSON.stringify(seen));
