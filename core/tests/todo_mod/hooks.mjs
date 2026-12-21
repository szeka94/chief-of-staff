// Node module hooks for harness.mjs: Herdr's modules resolve to stand-ins (the UI ones are the
// Attention harness's), and the TODO pane's files load as ES modules.
const HERE = new URL("./", import.meta.url);
const STUBS = { "gpui-kit": "../attention_mod/gpui-kit.mjs", "gpui-base": "../attention_mod/gpui-base.mjs", herdr: "herdr.mjs" };

export async function resolve(specifier, context, next) {
  if (STUBS[specifier]) return { url: new URL(STUBS[specifier], HERE).href, shortCircuit: true };
  return next(specifier, context);
}

export async function load(url, context, next) {
  if (url.includes("/core/herdr/todo/")) return next(url, { ...context, format: "module" });
  return next(url, context);
}
