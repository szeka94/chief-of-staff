// Runs core/herdr/manager-chip/main.js under Node with stand-ins for Herdr's modules and a clock
// the scenarios move, clicks its buttons, and prints what each scenario saw as JSON
// (test_manager_chip.py asserts on it).
//
//   node harness.mjs
//
// As in Herdr, the cx a click handler gets is good only until the handler returns: the chip must
// do its work in a task (cx.spawn), whose cx stays good across awaits.
import { register } from "node:module";
import { world } from "./herdr.mjs";

register("./hooks.mjs", import.meta.url);
const { default: ManagerChip, TICK_MS, GRACE_MS, START_MS } =
  await import(new URL("../../herdr/manager-chip/main.js", import.meta.url).href);

const errors = [];
process.on("unhandledRejection", (e) => errors.push(`unhandled: ${e?.message ?? e}`));
let now = 1_000_000;
Date.now = () => now;
const task = { cancel() {}, is_done: () => false };
const idle = async () => { for (let i = 0; i < 40; i++) await new Promise((r) => setTimeout(r, 0)); };

function adopt(result, where) {
  if (result && typeof result.then === "function") result.catch((e) => errors.push(`${where}: ${e?.message ?? e}`));
}

function asyncCx() {
  const cx = {
    notify() {},
    spawn(body) { adopt(body(cx), "task"); return task; },
    timer: { every() { return task; }, after() { return task; } },     // ticks come from the scenarios
    stop_propagation() {},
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
  };
  try { return call(cx); } finally { live = false; }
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

function ids(el, out = []) {
  const node = el?.node;
  if (!node) return out;
  if (node.id) out.push(node.id);
  for (const kid of node.kids) ids(kid, out);
  return out;
}

const draw = (chip) => oneCall((cx) => chip.render(cx));

async function press(chip, id, times = 1) {
  const node = find(draw(chip), id);
  if (!node?.on.on_click) throw new Error(`no ${id} to click`);
  for (let n = 0; n < times; n++) adopt(oneCall((cx) => node.on.on_click({}, cx)), `click ${id}`);
  await idle();
}

async function tick(chip, ms = TICK_MS) {
  now += ms;
  await chip.tick(asyncCx());
  await idle();
}

// cos as the chip asks it: `start --manager --status` answers `status` (a function of how many
// times it was asked), `start --manager` answers `started`.
function cos({ status, started = { code: 0, stdout: "", stderr: "" } }) {
  let asked = 0;
  return (args) => {
    if (args.join(" ") === "start --manager --status") {
      const s = typeof status === "function" ? status(asked++) : status;
      return { code: 0, stdout: JSON.stringify({ log: "/hub/restart/manager.log", ...s }), stderr: "" };
    }
    if (args.join(" ") === "start --manager") return started;
    return { code: 2, stdout: "", stderr: `unknown: ${args.join(" ")}` };
  };
}

const MANAGER = { space_name: "👑 manager", tab_name: "manager", address: "t1", status: "working" };

async function begin(setup = {}) {
  Object.assign(world, { agents: [], terminals: [], files: {}, link: "/cos/core/herdr/manager-chip\n",
    runs: [], execs: [], cli: cos({ status: { state: "down", failed: false } }), props: {},
    layout: { id: "root", children: [{ id: "sidebar", size: { px: 268 } }] } }, setup);
  const chip = new ManagerChip();
  chip.init({}, asyncCx());
  await idle();
  return chip;
}

const starts = () => world.execs.filter((e) => e.slice(2).join(" ") === "start --manager").length;
const asks = () => world.execs.filter((e) => e.slice(2).join(" ") === "start --manager --status").length;
const seen = (chip) => ({ face: chip.face(), ids: ids(draw(chip)) });

const SCENARIOS = {
  async alive() {
    const chip = await begin({ agents: [MANAGER] });
    const shown = seen(chip);
    await press(chip, "manager-chip-show");
    return { ...shown, runs: world.runs, asks: asks() };
  },
  async labelled() {             // the manager's terminal is elsewhere, but its hub labelled it
    const chip = await begin({ agents: [{ ...MANAGER, space_name: "elsewhere", address: "t9", status: "blocked" }],
      terminals: [{ address: "t9", state: "live", labels: { "cos.role": "manager" } }] });
    return seen(chip);
  },
  async "labelled-shell"() {      // its hub's label outlived it: the terminal is a plain shell now
    const chip = await begin({ terminals: [{ address: "t9", state: "live", labels: { "cos.role": "manager" } }] });
    return seen(chip);
  },
  async "gone-briefly"() {
    const chip = await begin();
    await tick(chip, GRACE_MS - TICK_MS);
    return { ...seen(chip), asks: asks() };
  },
  async "gone-then-start"() {
    const chip = await begin({ cli: cos({ status: (n) => (n < 7 ? { state: "down", failed: false } : { state: "starting", line: "👑 manager: starting a fresh session" }) }) });
    for (let n = 0; n < 6; n++) await tick(chip);
    const before = seen(chip);
    await press(chip, "manager-chip-start", 2);           // a double click starts once
    const starting = seen(chip);
    await tick(chip);
    const line = chip.face().line;
    world.agents = [MANAGER];
    await tick(chip);
    return { before, starting, line, after: seen(chip), starts: starts() };
  },
  async "restart-gap"() {        // a restart under way, long past the grace: never the button
    const chip = await begin({ cli: cos({ status: { state: "starting", line: "👑 manager: closed tab manager" } }) });
    for (let n = 0; n < 10; n++) await tick(chip);
    return { ...seen(chip), starts: starts() };
  },
  async failed() {
    const chip = await begin({ cli: cos({ status: { state: "down", failed: true, why: "its terminal runs zsh" } }) });
    await tick(chip, GRACE_MS);
    const shown = seen(chip);
    await press(chip, "manager-chip-log");
    await press(chip, "manager-chip-retry");
    return { ...shown, opened: world.execs.filter((e) => e[0] === "xdg-open"), starts: starts() };
  },
  async "start-refused"() {      // cos itself fails (an older one, without `start`)
    const chip = await begin({ cli: cos({ status: { state: "down", failed: false },
      started: { code: 2, stdout: "", stderr: "usage: cos ...\ncos: error: invalid choice: 'start'" } }) });
    await tick(chip, GRACE_MS);
    await press(chip, "manager-chip-start");
    return seen(chip);
  },
  async "never-came-up"() {
    const chip = await begin();
    await tick(chip, GRACE_MS);
    await press(chip, "manager-chip-start");
    await tick(chip, START_MS);
    return seen(chip);
  },
  async pointer() {              // Herdr's cos-home file names the home
    const chip = await begin({ files: { "/herdr/cos-home": "/srv/ann-manager\n" } });
    await tick(chip);
    return { cos: world.execs.filter((e) => e[0] === "python3").map((e) => e[1])[0] };
  },
  async "sidebar-alive"() {      // the Manager block at the top of the sidebar
    const chip = await begin({ agents: [{ ...MANAGER, status: "blocked" }], props: { part: "sidebar" } });
    const shown = seen(chip);
    await press(chip, "manager-chip-row");
    return { ...shown, runs: world.runs };
  },
  async "sidebar-start"() {
    const chip = await begin({ props: { part: "sidebar" } });
    await tick(chip, GRACE_MS);
    const shown = seen(chip);
    await press(chip, "manager-chip-start");
    return { ...shown, starts: starts() };
  },
  async "sidebar-rail"() {       // the sidebar folded: the crown, a click shows the manager
    const chip = await begin({ agents: [MANAGER], props: { part: "sidebar" },
      layout: { id: "root", children: [{ id: "sidebar", size: { px: 44 } }] } });
    const shown = seen(chip);
    await press(chip, "manager-chip-show");
    return { ...shown, runs: world.runs };
  },
  async unlinked() {             // neither a pointer nor a link to a chief-of-staff home
    const chip = await begin({ link: "/somewhere/else\n" });
    await tick(chip, GRACE_MS);
    return { ...seen(chip), asks: asks() };
  },
};

const out = {};
for (const [name, scenario] of Object.entries(SCENARIOS)) {
  out[name] = await scenario();
}
console.log(JSON.stringify({ ...out, errors }));
