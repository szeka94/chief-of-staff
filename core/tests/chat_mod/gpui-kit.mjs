// The Attention tests' stand-in for Herdr's "gpui-kit" (../attention_mod/gpui-kit.mjs), plus what
// the chat mod draws with: PathBuilder (its charts' lines), which builds nothing.
import { element } from "../attention_mod/gpui-kit.mjs";

export * from "../attention_mod/gpui-kit.mjs";
export const PathBuilder = { stroke: element, fill: element };
export const image = element;
