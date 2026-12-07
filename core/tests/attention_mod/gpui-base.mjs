// A stand-in for Herdr's "gpui-base" (see gpui-kit.mjs).
import { element } from "./gpui-kit.mjs";

export const v_flex = element;
export const h_flex = element;
export const InputState = {
  new() {
    let text = "";
    return { value: () => text, set: (v) => { text = v; }, release() {} };
  },
};
export const Input = { new: element };
export const TextView = { markdown: element };
export const Editor = { new: element };
export const EditorState = { new: () => ({ release() {} }) };
