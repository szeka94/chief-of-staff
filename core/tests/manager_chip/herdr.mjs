// A stand-in for Herdr's "herdr" module, for the manager chip and the Initiatives list (sidebar.mjs):
// the agents, terminals and spaces Herdr would list, the block's props, the layout, and a cos the
// harness answers for (world.cli). Every call resolves on a later turn, as Herdr's do.

export const world = {
  agents: [],
  terminals: [],
  files: {},                                       // readTextFile's answers, by path
  link: "/cos/core/herdr/manager-chip\n",          // what readlink says of mods/manager-chip
  runs: [],                                        // run(command, args)
  execs: [],                                       // every exec: [command, ...args]
  cli: () => ({ code: 1, stdout: "", stderr: "no cos" }),
  props: {},                                       // the block's props
  layout: { id: "root", children: [{ id: "sidebar", size: { px: 268 } }] },
  spaces: [],
  shared: {},                                      // shared(key)
  overlays: [],                                    // openOverlay(spec)
  commands: [],                                    // key commands waiting for nextCommand()
  listening: [],                                   // nextCommand() calls waiting for a key
};

const later = (value) => new Promise((resolve) => setTimeout(() => resolve(value), 0));

export function exec(cmd, args = []) {
  world.execs.push([cmd, ...args]);
  if (cmd === "readlink") return later({ code: world.link ? 0 : 1, stdout: world.link, stderr: "" });
  if (cmd === "python3") return later(world.cli(args.slice(1)));
  return later({ code: 0, stdout: "", stderr: "" });
}

export const agents = () => world.agents;
export const terminals = () => world.terminals;
export const run = (command, args) => { world.runs.push([command, args]); };
export const appHome = () => "/herdr";
export const readTextFile = (path) => later(world.files[path] ?? null);
export const theme = () => new Proxy({}, { get: (_t, key) => (key === "then" ? undefined : "#808080") });
export const checking = () => false;
export const props = () => world.props;
export const layout = () => world.layout;
export const spaces = () => world.spaces;
export const shared = (key) => world.shared[key];
export const setShared = (key, value) => { world.shared[key] = value; return null; };
export const layoutOptions = () => ({});
export const openOverlay = (spec) => { world.overlays.push(spec); return "o1"; };
export const window = () => ({ platform: "linux", fullscreen: false });

// Key commands: press(c) hands one to the mod's nextCommand(), as a key bound to `<mod>.<c>` would.
export const nextCommand = () => (world.commands.length
  ? later(world.commands.shift()) : new Promise((resolve) => world.listening.push(resolve)));
export function press(command) {
  const waiting = world.listening.shift();
  if (waiting) waiting(command);
  else world.commands.push(command);
}
