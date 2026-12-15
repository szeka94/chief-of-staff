// The Attention tests' stand-in for Herdr's "gpui-base" (../attention_mod/gpui-base.mjs), plus what
// the chat mod uses: a scroll handle, tables, an input that keeps its handlers (so a test can submit
// it), and Markdown that keeps its text (so a test can see what was drawn).
import { element } from "../attention_mod/gpui-kit.mjs";

export * from "../attention_mod/gpui-base.mjs";

export const ScrollHandle = { new: () => ({ scroll_to_item() {} }) };
export const Table = { new: element };
export const TableHeader = { new: element };
export const TableBody = { new: element };
export const TableRow = { new: element };
export const TableHead = { new: element };
export const TableCell = { new: element };

export const TextView = {
  markdown(id, text) {
    const el = element();
    Object.assign(el.node, { id, text });
    return el;
  },
};

export const InputState = {
  new() {
    let text = "";
    const handlers = {};
    return {
      handlers,
      value: () => text,
      set_value: (v) => { text = v; },
      on: (event, f) => { handlers[event] = f; },
      focus() {},
      blur() {},
      release() {},
    };
  },
};
