// Node module hooks for harness.mjs: Herdr's modules resolve to the stand-ins beside this file, and
// the chat mod's, the space view header's and the tour's .js files load as ES modules.
const HERE = new URL("./", import.meta.url);
const STUBS = { "gpui-kit": "gpui-kit.mjs", "gpui-base": "gpui-base.mjs", herdr: "herdr.mjs", "fs/promises": "fs.mjs" };

export async function resolve(specifier, context, next) {
  if (STUBS[specifier]) return { url: new URL(STUBS[specifier], HERE).href, shortCircuit: true };
  return next(specifier, context);
}

export async function load(url, context, next) {
  if (/\/core\/herdr\/(chat|space-view)\/[a-z]+\.js$|\/core\/demo\/herdr\/tour\/main\.js$/.test(url)) {
    return next(url, { ...context, format: "module" });
  }
  return next(url, context);
}
