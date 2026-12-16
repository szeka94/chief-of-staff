// A stand-in for Herdr's "herdr" module, for the manager chip: the agents and terminals Herdr would
// list, and a cos the harness answers for (world.cli). Every call resolves on a later turn, as
// Herdr's do.

export const world = {
  agents: [],
  terminals: [],
  files: {},                                       // readTextFile's answers, by path
  link: "/cos/core/herdr/manager-chip\n",          // what readlink says of mods/manager-chip
  runs: [],                                        // run(command, args)
  execs: [],                                       // every exec: [command, ...args]
  cli: () => ({ code: 1, stdout: "", stderr: "no cos" }),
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
