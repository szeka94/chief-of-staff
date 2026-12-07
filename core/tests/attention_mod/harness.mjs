// Runs core/herdr/attention/main.js under Node with stand-ins for Herdr's modules, clicks its
// buttons, and prints what happened as JSON (test_attention_mod.py asserts on it).
//
//   node harness.mjs <scenario>
//
// The point is Herdr's two contexts (gpui-kit.d.ts, Context and AsyncContext): the cx a click
// handler gets is good only until the handler returns, then every use throws a stale-context
// error; the one cx.spawn and cx.timer hand out stays good across awaits. A task's rejection is
// reported (here: `errors`); a promise a click handler returns is not adopted, so in Herdr its
// rejection goes nowhere (here it is recorded all the same).
import { register } from "node:module";
import { readFileSync } from "node:fs";
import { world } from "./herdr.mjs";

register("./hooks.mjs", import.meta.url);
const MAIN = new URL("../../herdr/attention/main.js", import.meta.url);
const { default: Attention } = await import(MAIN.href);
const PROTOCOL = Number(/const PROTOCOL = (\d+)/.exec(readFileSync(MAIN, "utf8"))[1]);

const errors = [];
process.on("unhandledRejection", (e) => errors.push(`unhandled: ${e?.message ?? e}`));
const task = { cancel() {}, is_done: () => false };
const held = [];           // timers with a delay: they fire when a scenario says so (tick), not by the clock

async function tick() {
  for (const f of held.splice(0)) f();
  await idle();
}

function adopt(result, where) {
  if (result && typeof result.then === "function") result.catch((e) => errors.push(`${where}: ${e?.message ?? e}`));
}

// An AsyncContext: good across awaits.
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
      every() { return task; },          // the 30 s refresh: not in a test
    },
    stop_propagation() {},
    propagate() {},
    open_url() {},
  };
  return cx;
}

// An ordinary Context for one call (a click, a render): `call(cx)` runs, then the cx goes stale.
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
    propagate: guard(() => {}),
    open_url: guard(() => {}),
  };
  Object.defineProperty(cx, "timer", { get: guard(() => inner.timer) });
  try {
    return call(cx);
  } finally {
    live = false;
  }
}

const idle = async () => { for (let i = 0; i < 60; i++) await new Promise((r) => setTimeout(r, 0)); };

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

// The queue the stand-in CLI answers from.
let items = [];
let starts = 0;            // discuss answers {starting} this many times first (an initiative manager starting)
let opens = false;         // discuss answers with a conversation it opened (End closes it)
function answer(args) {
  const ok = (out) => ({ code: 0, stdout: JSON.stringify(out), stderr: "" });
  const [cmd, id] = args;
  if (cmd === "version") return ok({ protocol: PROTOCOL });
  if (cmd === "list") return ok({ items, queue: "/q", spaces: {} });
  if (cmd === "show") {
    const it = items.find((i) => i.id === id);
    return it ? ok({ ...it, about: "a", decide: "d", options: ["Yes", "No"] }) : { code: 1, stdout: "", stderr: "no such item" };
  }
  if (cmd === "answer" || cmd === "drop") {
    items = items.filter((i) => i.id !== id);
    return ok({ ok: cmd === "answer" ? "Sent." : "Dropped." });
  }
  if (cmd === "discuss" && starts > 0) { starts--; return ok({ starting: "shop", services: "", title: "Item A", item: id }); }
  if (cmd === "discuss") {
    return ok(opens ? { show: "agent-9", space: "shop", tab: "assistant: Item A", who: "shop assistant", title: "Item A",
      ends: true, opened: "agent-9", assistant: "new", initiative: "shop" }
      : { show: "agent-1", space: "shop", tab: "im", who: "shop manager", title: "Item A", ends: false });
  }
  if (cmd === "end") return ok({ closed: args[1] === "agent-9" ? "agent-9" : "" });
  if (cmd === "back") return ok({ back: [] });
  if (cmd === "token") return ok({});
  return { code: 2, stdout: "", stderr: `unknown command ${cmd}` };
}

async function start(props = {}) {
  items = ["A", "B", "C"].map((id, n) => ({ id, title: `Item ${id}`, kind: "question", updated: `2026-12-0${n + 1}` }));
  world.props = props;
  world.files["/herdr/cos-panel-token"] = "tok\n";
  world.cli = answer;
  const view = new Attention();
  view.init(props, asyncCx());
  await idle();
  draw(view);
  await idle();
  draw(view);
  return view;
}

function draw(view) {
  return oneCall((cx) => view.render(cx));
}

// Click the element `id` as drawn now (`times` clicks before anything settles).
async function press(view, id, times = 1) {
  const node = find(draw(view), id);
  if (!node?.on.on_click) throw new Error(`no ${id} to click`);
  for (let n = 0; n < times; n++) adopt(oneCall((cx) => node.on.on_click({}, cx)), `click ${id} (not adopted)`);
  await idle();
}

const SCENARIOS = {
  async submit(v) { await press(v, "attention-submit"); },
  async "submit-twice"(v) { await press(v, "attention-submit", 2); },
  async drop(v) { await press(v, "attention-drop"); },
  async start() {},                                // the pane starts: an earlier release's agents go home
  async discuss(v) { await press(v, "attention-discuss"); },
  async end(v) {
    await press(v, "attention-discuss");          // Discuss
    await press(v, "attention-discuss");          // now it reads End
  },
  async "end-opened"(v) {                          // an assistant Discuss opened: End closes its tab
    opens = true;
    await press(v, "attention-discuss");
    await press(v, "attention-discuss");
  },
  async "next-shown"(v) {                          // another item shown: the discussion ends
    await press(v, "attention-discuss");
    await press(v, "attention-next");
  },
  async "window-closed"(v) {                       // its × shut the window: Discuss shows it again, End discussion ends it
    await press(v, "attention-discuss");
    world.shared["attention.discuss"] = { ...world.shared["attention.discuss"], open: false };
    if (!find(draw(v), "attention-end")) throw new Error("no End discussion with the window closed");
    await press(v, "attention-discuss");
    world.shared["attention.discuss"] = { ...world.shared["attention.discuss"], open: false };
    await press(v, "attention-end");
  },
  async "tab-hidden"(v) {                          // another tab shown: the window hid itself; back: it opens again
    await press(v, "attention-discuss");
    world.shared["attention.discuss"] = { ...world.shared["attention.discuss"], open: false, hidden: true };
    draw(v);
    await idle();
  },
  async "here"(v) {                                // the agent is in the pane's own tab: focused, no window
    world.panes.push({ mod: null, terminal: "agent-1", tab: "t1", pane: "p2" });
    await press(v, "attention-discuss");
  },
  async "close-discussing"(v) {
    await press(v, "attention-discuss");
    await press(v, "attention-close");
  },
  async "next-item"(v) {                           // A, discussed and typed in, is answered elsewhere
    await press(v, "attention-discuss");
    v.note.set("half an answer");
    items = items.filter((i) => i.id !== "A");
    await v.refresh(asyncCx(), true);
    await idle();
    if (!v.gone) throw new Error("the item wasn't kept for what was typed");
    await press(v, "attention-move-on");
  },
  async starting(v) {                              // the initiative manager starts light: the pane asks again
    starts = 2;
    await press(v, "attention-discuss");
    if (!/^Starting shop's manager/.test(v.flash?.text)) throw new Error(`no starting text: ${v.flash?.text}`);
    if (v.busy) throw new Error("busy while it starts: the owner can't do anything else");
    for (let n = 0; n < 4; n++) await tick();
  },
  async "starting-moved-on"(v) {                    // the owner goes to another item meanwhile: no more asking
    starts = 100;
    await press(v, "attention-discuss");
    await press(v, "attention-next");
    for (let n = 0; n < 4; n++) await tick();
  },
  async close(v) { await press(v, "attention-close"); },
  async refresh(v) { await press(v, "attention-refresh"); },
};

const name = process.argv[2];
if (!SCENARIOS[name]) {
  console.error(`scenarios: ${Object.keys(SCENARIOS).join(", ")}`);
  process.exit(2);
}
const view = await start(name === "refresh" ? { part: "sidebar" } : {});
const setup = world.calls.length;
await SCENARIOS[name](view);
await idle();
console.log(JSON.stringify({
  started: world.calls.slice(0, setup).filter((a) => !["version", "list", "show"].includes(a[0])),
  calls: world.calls.slice(setup).filter((a) => !["version", "list", "show"].includes(a[0])),
  overlays: world.overlays,
  shared: world.shared["attention.discuss"] ?? null,
  lists: world.calls.slice(setup).filter((a) => a[0] === "list").length,
  runs: world.runs,
  busy: view.busy,
  flash: view.flash,
  selected: view.selected,
  discussing: view.discussing,
  errors,
}));
