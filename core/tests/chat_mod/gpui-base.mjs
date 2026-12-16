// The Attention tests' stand-in for Herdr's "gpui-base" (../attention_mod/gpui-base.mjs), plus what
// the chat mod uses: a scroll handle, tables, an input that keeps its handlers (so a test can submit
// it), and Markdown that keeps its text (so a test can see what was drawn).
import { element } from "../attention_mod/gpui-kit.mjs";

export * from "../attention_mod/gpui-base.mjs";

// A scroll area's handle: where it is (`at`: offset, viewport and content heights; a scenario sets it,
// all 0 is before the first layout) and every scroll_to_item asked of it (`scrolled`).
export const ScrollHandle = {
  new: () => {
    const h = { at: { y: 0, view: 0, content: 0 }, scrolled: [] };
    return Object.assign(h, {
      scroll_to_item(n) { h.scrolled.push(n); },
      offset: () => ({ x: 0, y: h.at.y }),
      viewport_size: () => ({ width: 0, height: h.at.view }),
      content_size: () => ({ width: 0, height: h.at.content }),
    });
  },
};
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
    let selection = { start: 0, end: 0 };
    const handlers = {};
    return {
      handlers,
      value: () => text,
      // As Herdr's: set_value leaves the cursor at the start; replace puts text over the selection
      // and the cursor after it, as typing does.
      set_value: (v) => { text = v; selection = { start: 0, end: 0 }; },
      set_selected_range: (r) => {
        const at = (n) => Math.max(0, Math.min(text.length, n));
        selection = { start: at(r.start), end: at(r.end) };
      },
      selected_range: () => ({ ...selection }),
      replace: (v) => {
        text = text.slice(0, selection.start) + v + text.slice(selection.end);
        selection = { start: selection.start + v.length, end: selection.start + v.length };
      },
      on: (event, f) => { handlers[event] = f; },
      set_auto_grow() {},
      set_rows() {},
      focus() {},
      blur() {},
      release() {},
    };
  },
};
export const TextareaState = InputState;
export const Textarea = { new: element };
