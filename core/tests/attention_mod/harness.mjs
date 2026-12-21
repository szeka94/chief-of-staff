// Runs core/herdr/attention/main.js under Node with stand-ins for Herdr's modules, clicks its
// buttons, and prints what happened as JSON (test_attention_mod.py asserts on it).
//
//   node harness.mjs <scenario>
//   node harness.mjs home <temp Herdr home>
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
let discussed = null;      // the agent a discuss moved below, until `back`
let starts = 0;            // discuss answers {starting} this many times first (an initiative manager starting)
const gates = {};          // "<cmd> <id>" → a promise: that call's result comes back once it settles
let staleList = null;      // the next list returns these items: a read made just before an item closed
function hold(key) {
  let open;
  gates[key] = new Promise((resolve) => { open = resolve; });
  return () => { delete gates[key]; open(); };
}
function answer(args) {
  const ok = (out) => ({ code: 0, stdout: JSON.stringify(out), stderr: "" });
  const [cmd, id] = args;
  if (cmd === "version") return ok({ protocol: PROTOCOL });
  if (cmd === "list") {
    const listed = staleList || items;
    staleList = null;
    return ok({ items: listed, queue: "/q", spaces: {} });
  }
  if (cmd === "show") {
    const it = items.find((i) => i.id === id);
    return it ? ok({ ...it, about: "a", decide: "d", options: it.options ?? ["Yes", "No"] }) : { code: 1, stdout: "", stderr: "no such item" };
  }
  if (cmd === "answer" || cmd === "drop") {
    items = items.filter((i) => i.id !== id);
    return ok({ ok: cmd === "answer" ? "Sent." : "Dropped." });
  }
  if (cmd === "discuss" && starts > 0) { starts--; return ok({ starting: "shop", services: "", title: "Item A", item: id }); }
  if (cmd === "discuss") { discussed = "agent-1"; return ok({ moved: discussed, space: "s2", tab: "t2" }); }
  if (cmd === "back") { const back = discussed ? [discussed] : []; discussed = null; return ok({ back }); }
  if (cmd === "token") return ok({});
  return { code: 2, stdout: "", stderr: `unknown command ${cmd}` };
}

async function start(props = {}) {
  items = ["A", "B", "C"].map((id, n) => ({ id, title: `Item ${id}`, kind: "question", updated: `2026-12-0${n + 1}` }));
  world.props = props;
  world.files["/herdr/cos-panel-token"] = "tok\n";
  world.cli = (args) => {          // worked out at the call, as the CLI would; a gate holds only the reply
    const out = answer(args), gate = gates[`${args[0]} ${args[1]}`];
    return gate ? gate.then(() => out) : out;
  };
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
  async "exact-action"(v) {
    const command = "  echo 'Ann  shop'\necho '<blog>'  ";
    Object.assign(items[0], { action: { command }, action_revision: "version-one", approves: "Yes", grant_minutes: 30 });
    await v.refresh(asyncCx(), true);
    await idle();
    const shown = find(draw(v), "attention-action");
    const lines = shown?.kids[2].node.kids.map((line) => line.node.kids[0]);
    if (lines?.join("\n") !== command) throw new Error("the panel altered the command");
    await press(v, "opt-0");
    Object.assign(items[0], { action: { command: "echo blog" }, action_revision: "version-two" });
    await v.refresh(asyncCx(), true);
    await idle();
    if (v.choice) throw new Error("the panel retained a choice from a different action");
    await press(v, "opt-0");
    await press(v, "attention-submit");
  },
  // An error with nothing to choose: Done (answered with no note) and Dismiss.
  async "error-done"(v) {
    Object.assign(items[0], { kind: "error", options: [], questions: [] });
    await v.refresh(asyncCx(), true);
    await idle();
    const label = (id) => find(draw(v), id)?.kids.filter((k) => typeof k === "string").join("");
    if (label("attention-submit") !== "Done" || label("attention-drop") !== "Dismiss") {
      throw new Error(`the buttons read ${label("attention-submit")} / ${label("attention-drop")}`);
    }
    await press(v, "attention-submit");
  },
  async "submit-twice"(v) { await press(v, "attention-submit", 2); },
  async drop(v) { await press(v, "attention-drop"); },
  async end(v) {
    await press(v, "attention-discuss");          // Discuss
    await press(v, "attention-discuss");          // now it reads End
  },
  async "end-discussion"(v) {
    await press(v, "attention-discuss");
    await press(v, "attention-next");
    await press(v, "attention-end");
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
  async "answered-under-a-read"(v) {               // a queue read from just before A closed re-reads A
    const releaseAnswer = hold("answer A"), releaseShow = hold("show A");
    const before = items.slice();
    await press(v, "attention-submit");            // A is closed now; the reply is still on its way
    staleList = before;
    await v.refresh(asyncCx(), true);              // the watch: A is listed still, and changed
    await idle();
    releaseAnswer();                               // Sent: on to B
    await idle();
    releaseShow();                                 // the read of A comes back: no open item A
    await idle();
  },
  async "closed-while-reading"(v) {                // another copy's answer closes A while this pane reads it
    const releaseShow = hold("show A");
    v.select("A", asyncCx());
    items = items.filter((i) => i.id !== "A");
    releaseShow();
    await idle();
  },
  async close(v) { await press(v, "attention-close"); },
  async refresh(v) { await press(v, "attention-refresh"); },
  async home() {},  // only the initial lookup and list
};

const name = process.argv[2];
if (!SCENARIOS[name]) {
  console.error(`scenarios: ${Object.keys(SCENARIOS).join(", ")}`);
  process.exit(2);
}
if (name === "home") world.fixture = process.argv[3];
const view = await start(["refresh", "home"].includes(name) ? { part: "sidebar" } : {});
const setup = world.calls.length;
await SCENARIOS[name](view);
console.log(JSON.stringify({
  calls: world.calls.slice(setup).filter((a) => !["version", "list", "show"].includes(a[0])),
  lists: world.calls.slice(setup).filter((a) => a[0] === "list").length,
  runs: world.runs,
  busy: view.busy,
  flash: view.flash,
  selected: view.selected,
  discussing: view.discussing,
  errors,
  ...(name === "home" ? { commands: world.commands, unknown: view.unknown } : {}),
}));
