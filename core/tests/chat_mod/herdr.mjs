// A stand-in for Herdr's "herdr" module for the chat mod and the tour (harness.mjs). It records what
// the mod asks of Herdr: every program it runs (`calls`: python3 as [script name, ...args], others
// as [program, ...args]), every command (`runs`) and every overlay it opens (`overlays`). The CLI
// answers from `world.cli(script, args)`; with `world.real` set, python3 and files are real (an
// end-to-end run against a fixture home). Every call resolves on a later turn, as Herdr's do.
import { spawnSync } from "node:child_process";
import { readFileSync } from "node:fs";

export const world = {
  real: null,          // {herdr: "<a Herdr home folder>"}: run the real CLI and read real files
  props: {},
  files: {},
  calls: [],
  runs: [],
  overlays: [],
  closed: [],
  watched: [],
  visible: true,
  cli: () => ({ code: 1, stdout: "", stderr: "no CLI" }),
};

const later = (value) => new Promise((resolve) => setTimeout(() => resolve(value), 0));

export function exec(cmd, args = []) {
  if (cmd !== "python3") {
    world.calls.push([cmd, ...args]);
    return later({ code: 0, stdout: "", stderr: "" });
  }
  const [script, ...rest] = args;
  world.calls.push([script.split("/").pop(), ...rest]);
  if (world.real) {
    const r = spawnSync(cmd, args, { encoding: "utf8" });
    if (r.error) throw r.error;
    return later({ code: r.status, stdout: r.stdout, stderr: r.stderr });
  }
  return later(world.cli(script.split("/").pop(), rest));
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
  return Object.assign(new Promise(() => {}), { cancel() {} });
}

export const appHome = () => world.real?.herdr ?? "/herdr";
export const props = () => world.props;
export const theme = () => new Proxy({}, { get: (_t, key) => (key === "then" ? undefined : "#808080") });
export const settings = () => ({});
export const spaces = () => [];
export const shared = () => undefined;
export const setShared = () => {};
export const run = (command, args) => { world.runs.push([command, args]); };
export const openOverlay = (spec) => { world.overlays.push(spec); return `overlay-${world.overlays.length}`; };
export const closeOverlay = (id) => { world.closed.push(id); };
export const window = () => ({ visible: world.visible });
export const checking = () => false;
export const pickFolder = async () => null;
export const writeTextFile = () => later(undefined);
