// Runs core/herdr/specialists/main.js (the sidebar's Specialists section) under Node with the chip's
// stand-ins for Herdr's modules, opens it, clicks Run, and prints what each scenario saw as JSON
// (test_specialists_mod.py asserts on it).
//
//   node specialists.mjs
import { register } from "node:module";
import { world, press } from "./herdr.mjs";

register("./hooks.mjs", import.meta.url);
const { default: Specialists, tip } = await import(new URL("../../herdr/specialists/main.js", import.meta.url).href);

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

const CLASSES = [
  { name: "card", summary: "Makes a card.", kind: "job", state: "ready", reason: "", task: "", action: "run",
    ready_in: ["shop", "blog"] },
  { name: "notes", summary: "Keeps notes.", kind: "job", state: "approval", reason: "its MCP binding waits",
    task: "", action: "attention", ready_in: [] },
  { name: "stamp", summary: "Stamps a document.", kind: "skills", state: "setup", reason: "docs/stamp.txt missing",
    task: "briefs/stamp.md", action: "", ready_in: ["blog"] },
  { name: "poster", summary: "Makes a poster.", kind: "job", state: "class", reason: "not onboarded into cos",
    task: "", action: "", ready_in: [] },
];
const SPACES = [{ id: "s1", name: "shop", active: true }, { id: "s2", name: "blog", active: false }];
const listed = (home, classes = CLASSES) => ({ code: 0, stdout: JSON.stringify({ space: "s1", home, classes }), stderr: "" });

async function begin(setup = {}) {
  Object.assign(world, { agents: [], files: { "/herdr/cos-home": "/cos\n" }, runs: [], execs: [], commands: [], listening: [],
    spaces: SPACES, shared: {}, props: {}, layout: { id: "root", children: [{ id: "sidebar", size: { px: 268 } }] },
    cli: (args) => (args.includes("list") ? listed("shop") : { code: 2, stdout: "", stderr: "" }) }, setup);
  const section = new Specialists();
  section.init({}, cx);
  await idle();
  return section;
}

const seen = (section) => walk(section.render(cx), { ids: [], texts: [] });
const asked = () => world.execs.filter((e) => e[0] === "python3").map((e) => e.slice(1).join(" "));

const SCENARIOS = {
  async folded() {               // folded at first: the heading and how many, no rows
    const section = await begin();
    return { ...seen(section), asked: asked() };
  },
  async open() {                 // opened (remembered): a row each, with what it takes in shop
    const section = await begin({ shared: { "specialists.open": true } });
    return seen(section);
  },
  async nowhere() {              // a space that is no initiative's: no buttons, a word on why
    const section = await begin({ shared: { "specialists.open": true },
      cli: () => listed("", CLASSES.map((c) => ({ ...c, state: "", action: "" }))) });
    return seen(section);
  },
  async run() {                  // Run opens a job in shop; a refusal is said under the row
    let answer = { ok: true, message: "opened" };
    const section = await begin({ shared: { "specialists.open": true },
      cli: (args) => (args.includes("open") ? { code: answer.ok ? 0 : 1, stdout: JSON.stringify(answer), stderr: "" }
        : listed("shop")) });
    find(section.render(cx), "specialist-run-card").on.on_click({}, cx);
    await idle();
    const first = seen(section);
    answer = { ok: false, message: "card is unavailable for shop" };
    find(section.render(cx), "specialist-run-card").on.on_click({}, cx);
    await idle();
    find(section.render(cx), "specialist-attention-notes").on.on_click({}, cx);
    return { asked: asked(), first: first.texts, after: seen(section).texts, runs: world.runs };
  },
  async toggle() {               // the heading (or the palette) opens and folds it, resizing its block
    const section = await begin();
    find(section.render(cx), "specialists-heading").on.on_click({}, cx);
    const opened = { ...world.shared };
    press("toggle");
    await idle();
    return { opened, shared: world.shared, runs: world.runs };
  },
  async setup() {                // Set up writes what a home lacks; while its tab runs, Show goes to it
    const classes = [
      { ...CLASSES[0], setup: true },
      { name: "video", summary: "Makes videos.", kind: "job", state: "setup", reason: "video.toml missing",
        task: "", action: "setup", setup: true, ready_in: [] },
    ];
    const section = await begin({ shared: { "specialists.open": true },
      cli: (args) => (args.includes("open") ? { code: 0, stdout: JSON.stringify({ ok: true, message: "ok" }), stderr: "" }
        : listed("shop", classes)) });
    const before = seen(section);
    find(section.render(cx), "specialist-setup-video").on.on_click({}, cx);
    await idle();
    find(section.render(cx), "specialist-resetup-card").on.on_click({}, cx);
    await idle();
    world.agents = [{ space: "s1", tab: "tb9", tab_name: "video-setup" }, { space: "s2", tab: "tb3", tab_name: "card-setup" }];
    const during = seen(section);
    find(section.render(cx), "specialist-show-video").on.on_click({}, cx);
    return { before, during, asked: asked().filter((a) => a.includes(" open ")), runs: world.runs };
  },
  async broken() {               // cos can't answer: it says why
    const section = await begin({ shared: { "specialists.open": true },
      cli: () => ({ code: 1, stdout: JSON.stringify({ error: "no manager home" }), stderr: "" }) });
    return seen(section);
  },
  async rail() {
    const section = await begin({ layout: { id: "root", children: [{ id: "sidebar", size: { px: 44 } }] } });
    return seen(section);
  },
  async tips() {
    return { card: tip(CLASSES[0], "shop"), stamp: tip(CLASSES[2], "shop") };
  },
};

const out = {};
for (const [name, scenario] of Object.entries(SCENARIOS)) out[name] = await scenario();
console.log(JSON.stringify({ ...out, errors }));
