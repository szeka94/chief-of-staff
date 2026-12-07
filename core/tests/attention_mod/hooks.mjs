// Node module hooks for harness.mjs: Herdr's modules resolve to the stand-ins beside this file,
// and the mod's main.js loads as an ES module.
const HERE = new URL("./", import.meta.url);
const STUBS = { "gpui-kit": "gpui-kit.mjs", "gpui-base": "gpui-base.mjs", herdr: "herdr.mjs" };

export async function resolve(specifier, context, next) {
  if (STUBS[specifier]) return { url: new URL(STUBS[specifier], HERE).href, shortCircuit: true };
  return next(specifier, context);
}

export async function load(url, context, next) {
  if (url.endsWith("/core/herdr/attention/main.js")) return next(url, { ...context, format: "module" });
  return next(url, context);
}
