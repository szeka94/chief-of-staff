// A stand-in for Herdr's "herdr" module for the chat mod and the tour (harness.mjs). It records what
// the mod asks of Herdr: every program it runs (`calls`: python3 as [script name, ...args], others
// as [program, ...args]), every command (`runs`) and every overlay it opens (`overlays`). The CLI
// answers from `world.cli(script, args, stdin)`; with `world.real` set, python3 and files are real (an
// end-to-end run against a fixture home). Every call resolves on a later turn, as Herdr's do.
import { spawnSync } from "node:child_process";
import { readFileSync } from "node:fs";

export const world = {
  real: null,          // {herdr: "<a Herdr home folder>"}: run the real CLI and read real files
  props: {},
  files: {},
  calls: [],
  timeouts: [],       // [command, timeout] of every CLI call the window makes
  interpreters: [],   // [command, program] of every CLI call: "python3", or the CLI's own interpreter
  piped: [],          // the file each `sh … < file` call gave its program as stdin
  runs: [],
  overlays: [],
  closed: [],
  watched: [],
  bindings: [],       // what the mod asked cx.bind_keys for
  visible: true,
  focused: null,      // focused() and panes(): the shown tab and its panes, when a scenario sets them
  panes: [],
  cli: () => ({ code: 1, stdout: "", stderr: "no CLI" }),
};

const later = (value) => new Promise((resolve) => setTimeout(() => resolve(value), 0));

// `sh -c 'exec "$@" < "$0"' <file> <program> <args…>` is how the window gives the CLI a file as its
// stdin. It is recorded as the program's own call, with the file in `piped`; no other script runs.
const STDIN_FROM = 'exec "$@" < "$0"';

export function exec(cmd, args = [], options = {}) {
  let program = cmd, argv = args, stdin = null;
  if (cmd === "sh") {
    if (args[0] !== "-c" || args[1] !== STDIN_FROM || args.length < 4) throw new Error(`unexpected sh call: ${JSON.stringify(args)}`);
    [stdin, program] = args.slice(2, 4);
    argv = args.slice(4);
  }
  const cli = argv.indexOf("herdr-app");
  if (program === "env" && cli >= 0 && argv[cli + 1] === "do") {     // the CLI: Herdr's commands, any depth
    world.calls.push([program, ...argv]);
    const [command, json] = argv.slice(cli + 2);
    const parsed = JSON.parse(json ?? "{}");
    world.runs.push([command, parsed]);
    act(command, parsed);
    return later({ code: 0, stdout: '{"ok": true}', stderr: "" });
  }
  if (program !== "python3" && !/\/python3?[0-9.]*$/.test(program)) {
    world.calls.push([program, ...argv]);
    return later({ code: 0, stdout: "", stderr: "" });
  }
  const [script, ...rest] = argv;
  world.calls.push([script.split("/").pop(), ...rest]);
  world.timeouts.push([rest[2] ?? rest[0], options.timeout ?? null]);
  world.interpreters.push([rest[2] ?? rest[0], program]);
  if (stdin !== null) world.piped.push(stdin);
  if (world.real) {
    const r = spawnSync(cmd, args, { encoding: "utf8" });
    if (r.error) throw r.error;
    return later({ code: r.status, stdout: r.stdout, stderr: r.stderr });
  }
  return later(world.cli(script.split("/").pop(), rest, stdin === null ? null : world.files[stdin] ?? null));
}

export function readTextFile(path) {
  if (!world.real) return later(world.files[path] ?? null);
  try { return later(readFileSync(path, "utf8")); } catch (e) {
    if (e.code !== "ENOENT") throw e;
    return later(null);
  }
}

export function watchFolder(path) {
  world.watched.push(path);
  return Object.assign(new Promise((resolve) => {
    (world.changes ??= new Map()).set(path, resolve);
  }), { cancel() {} });
}

export const appHome = () => world.real?.herdr ?? "/herdr";
export const home = () => "/home/owner";     // the owner's home folder (the pane header shortens paths with it)
export const props = () => world.props;
export const theme = () => new Proxy({}, { get: (_t, key) => (key === "then" ? undefined : "#808080") });
export const settings = () => ({});
export const spaces = () => world.spaces ?? [];     // the space view tests set world.spaces
export const focused = () => world.focused;
export const panes = () => world.panes;
export const shared = (key) => world.shared?.[key];
export const setShared = (key, value) => { (world.shared ??= {})[key] = value; };
export const agents = () => world.agents ?? [];
export const terminals = () => world.terminals ?? [];     // hc ls, with labels: the space view reads Discuss's
export const nextCommand = () => new Promise(() => {});     // no command comes
// Herdr refuses a run() argument nested deeper than this (objects and arrays, the argument counted):
// "a host argument may not nest more than 16 levels deep", in the window's log only.
const NEST = 16;
export const nesting = (v) => (v && typeof v === "object" ? 1 + Math.max(0, ...Object.values(v).map(nesting)) : 0);
export const run = (command, args) => {
  if (nesting(args) > NEST) throw new Error(`a host argument may not nest more than ${NEST} levels deep`);
  world.runs.push([command, args]);
  act(command, args);
};
export const layout = () => world.layout ?? null;     // the space view tests set world.layout

// The layout commands change world.layout as Herdr would change the window's layout.
function act(command, args) {
  if (command === "layout.set") { world.layout = JSON.parse(JSON.stringify(args.layout)); return; }
  const find = (n, id) => n?.id === id ? n : (n?.children || []).map((c) => find(c, id)).find(Boolean) || null;
  const n = world.layout && find(world.layout, args?.stack ?? args?.id);
  if (!n) return;
  if (command === "layout.select") n.active = args.child;
  else if (command === "layout.show") n.hidden = false;
  else if (command === "layout.hide") n.hidden = true;
}
export const openOverlay = (spec) => { world.overlays.push(spec); return `overlay-${world.overlays.length}`; };
export const closeOverlay = (id) => { world.closed.push(id); };
export const notify = (n) => { (world.notified ??= []).push(n); return `toast-${world.notified.length}`; };
export const window = () => ({ visible: world.visible });
export const machines = () => world.machines ?? [{ name: null, layout: "ready" }];
export const checking = () => false;
export const pickFolder = async () => null;
export const writeTextFile = (path, text) => {       // kept in world.files, and listed in world.written
  if (!world.real) { world.files[path] = text; (world.written ??= {})[path] = text; }
  return later(null);
};
