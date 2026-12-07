// A stand-in for Herdr's "gpui-kit", enough for core/herdr/attention/main.js under Node
// (test_attention_mod.py). An element records its id, its children and its on_* handlers, so
// the harness can find a button and click it; every other builder call is accepted and ignored.

export class View {}

export function element() {
  const node = { id: null, kids: [], on: {} };
  const el = new Proxy(node, {
    get(_t, key) {
      if (key === "node") return node;
      if (key === "then") return undefined;
      if (key === "id") return (id) => { node.id = id; return el; };
      if (key === "child") return (c) => { node.kids.push(c); return el; };
      if (key === "children") return (cs) => { node.kids.push(...cs); return el; };
      if (key === "when") return (yes, f) => (yes ? f(el) : el);
      if (typeof key === "string" && key.startsWith("on_")) {
        return (...args) => { node.on[key] = args[args.length - 1]; return el; };
      }
      return () => el;
    },
  });
  return el;
}

export const div = element;
export const svg = element;
