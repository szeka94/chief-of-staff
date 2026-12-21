// A stand-in for Herdr's "herdr" module for the TODO pane (core/herdr/todo): files the harness sets,
// writeTextFile with Herdr's rule (it writes only when the file still reads as `expected`), and the
// block's props. Every call resolves on a later turn, as Herdr's do.

export const world = {
  files: {},          // path -> text
  writes: [],         // [path, text, expected] of every write that took
  refused: 0,         // writes refused for a stale `expected`
  props: {},
  beforeWrite: null,  // run just before a write is checked: a change by someone else in between
};

const later = (value) => new Promise((resolve) => setTimeout(() => resolve(value), 0));

export const props = () => world.props;
export const appHome = () => "/herdr";
export const checking = () => false;
export const theme = () => new Proxy({}, { get: (_t, key) => (key === "then" ? undefined : "#808080") });
export const readTextFile = (path) => later(world.files[path] ?? null);
export function writeTextFile(path, text, expected) {
  return later().then(() => {
    if (world.beforeWrite) { world.beforeWrite(); world.beforeWrite = null; }
    if ((world.files[path] ?? null) !== expected) { world.refused++; throw new Error("stale snapshot"); }
    world.files[path] = text;
    world.writes.push([path, text, expected]);
    return null;
  });
}
export const watchFolder = () => new Promise(() => {});   // never fires: the harness reloads by hand
