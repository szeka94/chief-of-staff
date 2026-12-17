// Node module hooks for harness.mjs: Herdr's modules resolve to stand-ins (the UI ones are the
// Attention harness's), and the chip's and the Initiatives list's main.js load as ES modules.
const HERE = new URL("./", import.meta.url);
const STUBS = { "gpui-kit": "../attention_mod/gpui-kit.mjs", "gpui-base": "../attention_mod/gpui-base.mjs", herdr: "herdr.mjs" };

export async function resolve(specifier, context, next) {
  if (STUBS[specifier]) return { url: new URL(STUBS[specifier], HERE).href, shortCircuit: true };
  return next(specifier, context);
}

export async function load(url, context, next) {
  if (url.endsWith("/core/herdr/manager-chip/main.js") || url.endsWith("/core/herdr/initiatives/main.js")) {
    return next(url, { ...context, format: "module" });
  }
  return next(url, context);
}
