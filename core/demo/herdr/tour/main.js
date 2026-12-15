import { View, div } from "gpui-kit";
import { v_flex, h_flex } from "gpui-base";
import * as api from "herdr";

export default class Tour extends View {
  init(_props, cx) {
    this.argv = api.props()?.argv;
    this.state = {};
    this.busy = false;
    if (api.checking()) return;
    if (typeof api.setWindowTitle === "function") api.setWindowTitle("chief-of-staff demo");
    cx.spawn((cx) => this.refresh(cx));
    cx.timer.every(500, (cx) => this.refresh(cx));
  }

  async refresh(cx) {
    try {
      this.state = JSON.parse(await api.readTextFile(`${api.appHome()}/../tour.json`) || "{}");
    } catch {
      this.state = {};
    }
    cx.notify();
  }

  button(label, args) {
    return div().id(`tour-${label}`).px(8).py(4).border_1().border_color(api.theme().border).rounded(4).cursor_pointer().child(label)
      .on_click((_event, cx) => cx.spawn(async (cx) => {
        if (this.busy || !this.argv?.length) return;
        this.busy = true;
        this.error = "";
        try {
          const [command, ...prefix] = this.argv;
          const reply = await api.exec(command, [...prefix, ...args]);
          if (reply.code !== 0) this.error = reply.stderr || "The demo command failed.";
          await this.refresh(cx);
        } finally {
          this.busy = false;
          cx.notify();
        }
      }));
  }

  // The scripted chat preview (core/herdr/chat-preview), only when asked: a second click closes it.
  chatButton(t) {
    return div().id("tour-chat").px(8).py(4).border_1().border_color(t.border).rounded(4).cursor_pointer()
      .tooltip("A scripted chat window: replies are demos, and it reaches no agent")
      .child("Chat preview (demo)")
      .on_click(() => { api.run("mod.open", { name: "chat-preview" }); });
  }

  render() {
    const t = api.theme();
    return v_flex().size_full().p(16).gap(10).bg(t.background).text_color(t.foreground)
      .child(div().child(this.state.beat ? `${this.state.beat} · ${this.state.title}` : "The demo tour"))
      .child(div().child(this.state.see || "Press Next to begin."))
      .child(h_flex().gap(8).child(this.button("Next", ["cue", "next"])).child(this.button("Reset", ["reset"]))
        .child(this.chatButton(t)))
      .child(div().child(this.error || ""));
  }
}
