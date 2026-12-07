// A stand-in for Herdr's "herdr" module (see gpui-kit.mjs): one space, one tab, the Attention pane
// in it, and a CLI the harness answers for (world.cli). Every call resolves on a later turn, as
// Herdr's do, so an await in the mod really returns to the caller first.

export const world = {
  props: {},
  shared: {},
  files: {},
  calls: [],      // the CLI's arguments, per call (after the script's path)
  runs: [],       // run(command, args)
  overlays: [],   // ["open", spec, id] and ["close", id], in order
  cli: () => ({ code: 1, stdout: "", stderr: "no CLI" }),
  spaces: [{ id: "s1", active: true, tabs: [{ id: "t1", active: true }] }],
  panes: [{ mod: "attention", terminal: null, tab: "t1", pane: "p1" }],
};

const later = (value) => new Promise((resolve) => setTimeout(() => resolve(value), 0));

export function exec(cmd, args) {
  if (cmd === "readlink") return later({ code: 0, stdout: "/cos/core/herdr/attention\n", stderr: "" });
  if (cmd === "python3") {
    const a = args.slice(1);
    world.calls.push(a);
    return later(world.cli(a));
  }
  return later({ code: 0, stdout: "", stderr: "" });
}

export const appHome = () => "/herdr";
export const props = () => world.props;
export const theme = () => new Proxy({}, { get: () => "#808080" });
export const settings = () => ({});
export const spaces = () => world.spaces;
export const panes = () => world.panes;
export const run = (command, args) => { world.runs.push([command, args]); };
export const watchFolder = () => new Promise(() => {});
let overlays = 0;
export const openOverlay = (spec) => { const id = `ov${++overlays}`; world.overlays.push(["open", spec, id]); return id; };
export const closeOverlay = (id) => { world.overlays.push(["close", id]); return null; };
export const window = () => ({ visible: true });
export const checking = () => false;
export const nextCommand = () => new Promise(() => {});
export const shared = (key) => world.shared[key];
export const setShared = (key, value) => { world.shared[key] = value; };
export const layout = () => ({});
export const readTextFile = (path) => later(world.files[path] ?? null);
export const writeTextFile = () => later(undefined);
export const focused = () => null;
