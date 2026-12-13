// A stand-in for Herdr's "herdr" module (see gpui-kit.mjs): one space, one tab, the Attention pane
// in it, and a CLI the harness answers for (world.cli). Every call resolves on a later turn, as
// Herdr's do, so an await in the mod really returns to the caller first.

import { spawnSync } from "node:child_process";
import { readFileSync } from "node:fs";

export const world = {
  fixture: null,   // a temp Herdr home for the home lookup scenarios
  commands: [],
  props: {},
  shared: {},
  files: {},
  calls: [],      // the CLI's arguments, per call (after the script's path)
  runs: [],       // run(command, args)
  cli: () => ({ code: 1, stdout: "", stderr: "no CLI" }),
  spaces: [{ id: "s1", active: true, tabs: [{ id: "t1", active: true }] }],
  panes: [{ mod: "attention", terminal: null, tab: "t1", pane: "p1" }],
};

const later = (value) => new Promise((resolve) => setTimeout(() => resolve(value), 0));

export function exec(cmd, args) {
  if (world.fixture && ["readlink", "python3"].includes(cmd)) {
    world.commands.push([cmd, ...args]);
    const result = spawnSync(cmd, args, { encoding: "utf8" });
    if (result.error) throw result.error;
    return later({ code: result.status, stdout: result.stdout, stderr: result.stderr });
  }
  if (cmd === "readlink") return later({ code: 0, stdout: "/cos/core/herdr/attention\n", stderr: "" });
  if (cmd === "python3") {
    const a = args.slice(1);
    world.calls.push(a);
    return later(world.cli(a));
  }
  return later({ code: 0, stdout: "", stderr: "" });
}

export const appHome = () => world.fixture ?? "/herdr";
export const props = () => world.props;
export const theme = () => new Proxy({}, { get: () => "#808080" });
export const settings = () => ({});
export const spaces = () => world.spaces;
export const panes = () => world.panes;
export const run = (command, args) => { world.runs.push([command, args]); };
export const watchFolder = () => new Promise(() => {});
export const openOverlay = () => {};
export const closeOverlay = () => {};
export const window = () => ({ visible: true });
export const checking = () => false;
export const nextCommand = () => new Promise(() => {});
export const shared = (key) => world.shared[key];
export const setShared = (key, value) => { world.shared[key] = value; };
export const layout = () => ({});
export function readTextFile(path) {
  if (!world.fixture) return later(world.files[path] ?? null);
  try { return later(readFileSync(path, "utf8")); }
  catch (error) {
    if (error.code !== "ENOENT") throw error;
    return later(null);
  }
}
export const writeTextFile = () => later(undefined);
export const focused = () => null;
