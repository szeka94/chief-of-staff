// Runs the chat mod (core/herdr/chat/main.js) under Node with stand-ins for Herdr's modules, clicks
// it, and prints what it drew and what it asked of Herdr as JSON (test_chat_mod.py asserts on it).
//
//   node harness.mjs <scenario>           the CLI answers from fixtures/ (spec: docs/design/chat.md)
//   node harness.mjs real <Herdr home>    the real CLI, in the home that Herdr home's cos-home names
//                                         (real-shop: open shop's thread; real-say: send in it;
//                                         real-answer: the Manager's card's first option;
//                                         test_chat_e2e.py builds that home and its stand-in hc)
//   node harness.mjs tour                 the demo tour's chat button, clicked
//
// As in Herdr (and attention_mod/harness.mjs), the cx a click or a render gets goes stale when the
// call returns; the one cx.spawn and cx.timer hand out stays good across awaits. Timers with a delay
// fire only when a scenario ticks; `every` timers never do.
import { register } from "node:module";
import { readFileSync } from "node:fs";
import { element } from "./gpui-kit.mjs";
import { world } from "./herdr.mjs";

register("./hooks.mjs", import.meta.url);
globalThis.window = { paint_path: () => element() };     // blocks.js paints its charts' lines through it
const ROOT = new URL("../../../", import.meta.url);
const FIXTURES = new URL("fixtures/", import.meta.url);
const HOME = "/srv/cos-home";
// The panel token's file name in Herdr's home: attention.py's TOKEN, the one place it is defined.
const TOKEN = /^TOKEN = "([^"]+)"/m.exec(readFileSync(new URL("core/lib/attention.py", ROOT), "utf8"))[1];

const errors = [];
process.on("unhandledRejection", (e) => errors.push(`unhandled: ${e?.message ?? e}`));
const task = { cancel() {}, is_done: () => false };
const held = [];

function adopt(result, where) {
  if (result && typeof result.then === "function") result.catch((e) => errors.push(`${where}: ${e?.message ?? e}`));
}

function asyncCx() {
  const cx = {
    notify() {},
    spawn(body) { adopt(body(cx), "task"); return task; },
    timer: {
      after(ms, f) {
        const fire = () => adopt(f(cx), "timer");
        if (ms > 0) held.push(fire); else setTimeout(fire, 0);
        return task;
      },
      every() { return task; },
    },
    stop_propagation() {},
    write_to_clipboard(text) { world.clipboard = text; },
    bind_keys() { return 1; },
  };
  return cx;
}

function oneCall(call) {
  let live = true;
  const guard = (f) => (...args) => {
    if (!live) throw new Error("stale context: the call that made this cx has returned");
    return f(...args);
  };
  const inner = asyncCx();
  const cx = {
    notify: guard(() => {}),
    spawn: guard((body) => { adopt(body(inner), "task"); return task; }),
    stop_propagation: guard(() => {}),
    write_to_clipboard: guard((text) => { world.clipboard = text; }),
  };
  Object.defineProperty(cx, "timer", { get: guard(() => inner.timer) });
  try {
    return call(cx);
  } finally {
    live = false;
  }
}

const idle = async () => { for (let i = 0; i < 60; i++) await new Promise((r) => setTimeout(r, 0)); };

async function tick(times = 1) {
  for (let n = 0; n < times; n++) {
    for (const f of held.splice(0)) f();
    await idle();
  }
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

// Every text drawn (children and Markdown) and every element id, in drawing order.
function drawn(el, out = { texts: [], ids: [] }) {
  const node = el?.node;
  if (!node) return out;
  if (node.id) out.ids.push(node.id);
  if (typeof node.text === "string") out.texts.push(node.text);
  for (const kid of node.kids) {
    if (typeof kid === "string") out.texts.push(kid);
    else drawn(kid, out);
  }
  return out;
}

function fixture(name) {
  return JSON.parse(readFileSync(new URL(`${name}.json`, FIXTURES), "utf8"));
}

const ok = (out) => ({ code: 0, stdout: JSON.stringify(out), stderr: "" });
const refused = (out) => ({ code: 1, stdout: JSON.stringify(out), stderr: "" });

// The CLIs, answering from the fixtures. `replies` overrides one answer by command (a function of
// the arguments, or the JSON to print).
function fixtureCli(replies = {}) {
  const reads = {};
  return (script, args) => {
    if (script === "chat.py") {
      if (args[0] !== "--home" || args[1] !== HOME) return { code: 2, stdout: "", stderr: "no --home" };
      const [cmd, thread] = args.slice(2);
      if (replies[cmd]) return typeof replies[cmd] === "function" ? replies[cmd](args.slice(2)) : ok(replies[cmd]);
      if (cmd === "version") return ok(fixture("version"));
      if (cmd === "threads") return ok(fixture("threads"));
      if (cmd === "traffic") return ok(fixture("traffic"));
      if (cmd === "read") {
        reads[thread] = (reads[thread] || 0) + 1;
        return ok(fixture(args.includes("--after") ? `read-${thread}-after` : `read-${thread}`));
      }
      if (cmd === "say") return ok({ sent: true });
      return { code: 2, stdout: "", stderr: `unknown command ${cmd}` };
    }
    if (script === "attention.py") {
      const [cmd, id] = args;
      if (replies[`attention ${cmd}`]) return ok(replies[`attention ${cmd}`]);
      if (cmd === "list") return ok(fixture("attention-list"));
      if (cmd === "show") return ok(fixture(`show-${id}`));
      if (cmd === "answer") return ok({ ok: "Sent to shop." });
      if (cmd === "token") return ok({});
      return { code: 2, stdout: "", stderr: `unknown command ${cmd}` };
    }
    return { code: 2, stdout: "", stderr: `unknown script ${script}` };
  };
}

async function start({ props = {}, replies = {}, linked = true, token = true }) {
  world.props = props;
  if (linked) world.files["/herdr/cos-home"] = `${HOME}\n`;
  if (token) world.files[`/herdr/${TOKEN}`] = "tok\n";
  world.cli = fixtureCli(replies);
  const { default: Chat } = await import(new URL("core/herdr/chat/main.js", ROOT).href);
  const view = new Chat();
  view.init(props, asyncCx());
  view.width = 1000;
  await idle();
  return view;
}

function draw(view) {
  return oneCall((cx) => view.render(cx));
}

// Click the element `id` as drawn now (`times` clicks before anything settles).
async function press(view, id, times = 1) {
  const node = find(draw(view), id);
  if (!node?.on.on_click) throw new Error(`no ${id} to click`);
  for (let n = 0; n < times; n++) adopt(oneCall((cx) => node.on.on_click({}, cx)), `click ${id}`);
  await idle();
}

function type(view, text) {
  view.input.set_value(text);
}

const SCENARIOS = {
  async live(v) { await press(v, "trace-e-3"); },
  async clean() {},
  async incremental(v) { v.source.read("manager", asyncCx()); await idle(); },
  async reset(v) {
    world.cli = fixtureCli({ read: (args) => ok(fixture(args.includes("--after") ? "read-manager-reset" : "read-manager")) });
    v.source.read("manager", asyncCx());
    await idle();
  },
  async say(v) { type(v, "Merge it\tplease"); await press(v, "chat-send"); },
  async "say-twice"(v) { type(v, "Merge it"); await press(v, "chat-send", 2); },
  async "say-enter"(v) { type(v, "Merge it"); oneCall((cx) => v.input.handlers.submit({}, cx)); await idle(); },
  async "say-refused"(v) { type(v, "Merge it"); await press(v, "chat-send"); },
  async "say-no-token"(v) { type(v, "Merge it"); await press(v, "chat-send"); },
  async "answer-no-token"(v) { await press(v, "card-shop-12-o-0"); },
  async answer(v) { await press(v, "card-shop-12-o-0"); },
  async "answer-action"(v) { await press(v, "card-shop-12-o-0"); },
  async "not-running"(v) { await press(v, "thread-blog"); type(v, "hello"); await press(v, "chat-send"); },
  async blocked(v) { await press(v, "thread-shop"); await press(v, "chat-open-terminal"); },
  async panel(v) { await press(v, "chat-team"); },
  async "traffic-off"(v) { await press(v, "chat-team"); },
  async inbox(v) { await press(v, "chat-team"); await press(v, "inbox-blog-3"); },
  async "file-folder"(v) { await press(v, "b-e-3-5-folder"); await press(v, "b-e-3-5-copy"); },
  async off() {},
  async "no-home"() {},
  async "old-cli"() {},
  async demo(v) {
    await press(v, "chat-suggest-6");          // Show me everything
    await tick(40);
    await press(v, "b-2-8-o-0");               // the decision card's first option
    await tick(40);
  },
  async real() {},
  async "real-shop"(v) { await press(v, "thread-shop"); },
  async "real-answer"(v) { await press(v, "card-manager.price-check-o-0"); },
  async "real-say"(v) { await press(v, "thread-shop"); type(v, "Ship it\u0007 today"); await press(v, "chat-send"); },
};

const SETUP = {
  clean: { replies: { read: () => ok(fixture("read-manager-clean")) } },
  "say-refused": { replies: { say: () => refused({ sent: false,
    reason: "the owner has an unfinished draft in that terminal: nothing was typed" }) } },
  "answer-action": { replies: { "attention show": { ...fixture("show-shop-12"), action: { command: "gh pr merge 7" } } } },
  "traffic-off": { replies: { traffic: { available: false, reason: "this home has no bus log", cursor: 0, messages: [] } } },
  off: { replies: { version: { version: 1, enabled: false } } },
  "old-cli": { replies: { version: { version: 2, enabled: true } } },
  demo: { props: { source: "demo" } },
  "say-no-token": { token: false, replies: { say: (args) => (args.some((a) => a.startsWith("--panel-token"))
    ? ok({ sent: true }) : refused({ sent: false, reason: "only the owner's window may type into a terminal: no panel token" })) } },
  "answer-no-token": { token: false },
};

const [name, herdrHome] = process.argv.slice(2);
if (name === "tour") {
  const { default: Tour } = await import(new URL("core/demo/herdr/tour/main.js", ROOT).href);
  const tour = new Tour();
  tour.init({}, asyncCx());
  await idle();
  const before = { runs: world.runs.length, calls: world.calls.length };
  await press(tour, "tour-chat");
  console.log(JSON.stringify({ overlays: world.overlays, runs: world.runs.slice(before.runs),
    calls: world.calls.slice(before.calls), errors }));
  process.exit(0);
}
if (!SCENARIOS[name]) {
  console.error(`scenarios: ${Object.keys(SCENARIOS).join(", ")}`);
  process.exit(2);
}
if (name.startsWith("real")) world.real = { herdr: herdrHome };
const setup = SETUP[name] || {};
const view = await start({ ...setup, linked: name !== "no-home" });
const before = world.calls.length;
await SCENARIOS[name](view);
const out = drawn(draw(view));
console.log(JSON.stringify({
  ...out,
  setup: world.calls.slice(0, before),
  calls: world.calls.slice(before),
  runs: world.runs,
  watched: world.watched,
  clipboard: world.clipboard ?? null,
  problem: view.source.problem,
  note: view.source.note ?? null,
  input: view.input.value(),
  rows: view.source.rows().length,
  selected: view.source.selected ?? null,
  errors,
}));
