// Doc: one file, shown the way a person reads it, in a pane. Markdown rendered (YAML front matter
// shown dimmed above it), a PDF's pages, an image, any other text in monospace. Props {path}, or {follow: "space-view"}: the file the shown space's viewer shows (core/herdr/space-view).
// The chat opens it beside itself (blocks.js viewFile: pane.split {direction: "right", mod: "doc",
// props: {path}, pane: <the chat's pane>}); the X in its header closes its pane.
//
// Herdr can't draw a PDF and image() loads only files under its own folder (~/.config/herdr-app: an
// absolute or ../ path draws nothing). So PDF pages are rasterized once with pdftoppm (poppler), and
// an image is copied, into ~/.config/herdr-app/cache/doc/<key>/, keyed by the file's real path, size
// and mtime: a changed file renders again, an unchanged one opens from the cache. Entries unused for
// 30 days are removed when another is made. Nothing runs or opens the file: it is only read.
import { View, div, svg, image } from "gpui-kit";
import { v_flex, h_flex, TextView } from "gpui-base";
import { props, theme, exec, run, panes, focused, checking, settings, appHome, readTextFile, shared } from "herdr";

const DPI = 110;            // sharp enough at a typical width, small enough to render fast
const MAX_PAGES = 60;       // a longer PDF shows its first pages and says so
const MAX_TEXT = 200000;    // characters of text shown; a longer file says it was cut
const PAD = 16;
const READ = 880;           // the widest a column of text gets, so a wide pane still reads well
const ICONS = "mods/doc/icons";
const SHOWN = "space-view.shown";   // core/herdr/space-view: {space, path} of the overlay on screen
const PDF = /\.pdf$/i;
const IMAGE = /\.(png|jpe?g|gif|webp|bmp|svg)$/i;
const MARKDOWN = /\.(md|markdown|mdx)$/i;
const FRONT_MATTER = /^---\r?\n([\s\S]*?)\r?\n---[ \t]*(\r?\n|$)/;

// Puts a PDF's pages or an image into the cache (or finds them there) and prints
// {title, pages, images: [{path, w, h}]} with paths relative to Herdr's folder, or {error}.
const CACHE = String.raw`
import hashlib, json, os, shutil, subprocess, sys, time
kind, path, dpi, cap, root = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4]), sys.argv[5]
def done(d):
    print(json.dumps(d))
    sys.exit(0)
def last(text):
    lines = text.strip().splitlines()
    return ": " + lines[-1] if lines else ""
if not os.path.isfile(path):
    done({"error": "No file at " + path})
pages, title = 1, ""
if kind == "pdf":
    info = subprocess.run(["pdfinfo", path], capture_output=True, text=True)
    if info.returncode != 0:
        done({"error": "Not a readable PDF" + last(info.stderr)})
    for line in info.stdout.splitlines():
        k, _, v = line.partition(":")
        if k == "Pages": pages = int(v.strip() or 0)
        if k == "Title": title = v.strip()
st = os.stat(path)
key = hashlib.sha1(f"{kind}\0{os.path.realpath(path)}\0{st.st_size}\0{st.st_mtime_ns}\0{dpi}\0{cap}".encode()).hexdigest()[:16]
d = os.path.join(root, key)
if not os.path.isfile(os.path.join(d, ".done")):
    os.makedirs(root, exist_ok=True)
    now = time.time()
    for old in os.listdir(root):
        p = os.path.join(root, old)
        try:
            if now - os.path.getmtime(p) > 30 * 86400: shutil.rmtree(p, ignore_errors=True)
        except OSError: pass
    tmp = f"{d}.tmp{os.getpid()}"
    os.makedirs(tmp, exist_ok=True)
    if kind == "pdf":
        r = subprocess.run(["pdftoppm", "-png", "-r", str(dpi), "-l", str(cap), path, os.path.join(tmp, "page")],
                           capture_output=True, text=True, timeout=300)
        if r.returncode != 0:
            shutil.rmtree(tmp, ignore_errors=True)
            done({"error": "Couldn't render it" + last(r.stderr)})
    else:
        shutil.copyfile(path, os.path.join(tmp, "image" + os.path.splitext(path)[1].lower()))
    open(os.path.join(tmp, ".done"), "w").close()
    try: os.rename(tmp, d)
    except OSError: shutil.rmtree(tmp, ignore_errors=True)
else:
    os.utime(d)
images = []
for f in sorted(os.listdir(d)):
    if f.startswith("."): continue
    w = h = 0
    r = subprocess.run(["identify", "-format", "%w %h", os.path.join(d, f) + "[0]"], capture_output=True, text=True)
    if r.returncode == 0 and len(r.stdout.split()) == 2:
        w, h = (int(n) for n in r.stdout.split())
    images.append({"path": os.path.join("cache", "doc", key, f), "w": w, "h": h,
                   "n": int(f[5:-4]) if f.startswith("page-") else 0})
images.sort(key=lambda i: i["n"])
done({"title": title, "pages": pages, "images": images})
`;

// Text in a fence longer than any run of backticks inside it, so it shows exactly as written.
function fenced(text, lang = "") {
  const longest = Math.max(0, ...(text.match(/`+/g) || []).map((s) => s.length));
  const fence = "`".repeat(Math.max(3, longest + 1));
  return `${fence}${lang}\n${text}\n${fence}`;
}

export default class Doc extends View {
  init(_props, cx) {
    const p = props() || {};
    // Following the space view's header (core/herdr/space-view): the file the shown space has on top,
    // changing as it does, and the X closes the overlay instead of a pane.
    this.follow = p.follow === "space-view";
    this.width = 0;
    // pane.split focuses the new pane, so the focused doc pane at start is this copy's own.
    this.pane = this.follow ? null : panes().find((q) => q.mod === "doc" && q.focused)?.pane || null;
    this.load(this.follow ? "" : typeof p.path === "string" ? p.path : "", cx);
  }

  load(path, cx) {
    this.path = path;
    this.name = this.path.split("/").pop() || "File";
    this.kind = PDF.test(this.path) ? "pdf" : IMAGE.test(this.path) ? "image" : MARKDOWN.test(this.path) ? "markdown" : "text";
    this.doc = null;            // pdf/image: {title, pages, images}; text: {text, front, cut}
    this.error = this.path ? null : this.follow ? "Nothing is shown here." : "No file given (props.path).";
    // Element state (scroll offset, text selection) is keyed by id: a new viewer starts at the top.
    this.key = `doc-${this.pane || Date.now()}`;
    if (checking() || !this.path) return;
    const want = this.path;
    cx.spawn(async (cx) => {
      let doc = null, error = null;
      try {
        doc = this.kind === "pdf" || this.kind === "image" ? await this.cached() : await this.text();
      } catch (e) {
        error = `Couldn't show it: ${String(e?.message ?? e)}`;
      }
      if (this.path !== want) return;      // another file came on top meanwhile
      this.doc = doc;
      this.error = error;
      cx.notify();
    });
  }

  async cached() {
    const r = await exec("python3", ["-c", CACHE, this.kind, this.path, String(DPI), String(MAX_PAGES),
      `${appHome()}/cache/doc`], { timeout: 320000 });
    const out = JSON.parse(r.stdout.trim().split("\n").pop() || "{}");
    if (out.error) throw new Error(out.error);
    if (!out.images?.length) throw new Error(this.kind === "pdf" ? "The PDF has no pages to show." : "Nothing to show.");
    return out;
  }

  async text() {
    const raw = await readTextFile(this.path);
    if (raw === null) throw new Error(`No file at ${this.path}`);
    if (raw.includes("\u0000")) throw new Error("It isn't text (a binary file).");
    let text = raw.length > MAX_TEXT ? raw.slice(0, MAX_TEXT) : raw;
    let front = "";
    if (this.kind === "markdown") {
      const m = text.match(FRONT_MATTER);
      if (m) { front = m[1]; text = text.slice(m[0].length); }
    }
    return { text, front, cut: raw.length > MAX_TEXT };
  }

  close() {
    if (this.follow) return run("space-view.close");
    // A mod pane isn't told its own id: the one it started in, else the focused or only doc pane here.
    const all = panes().filter((q) => q.mod === "doc");
    const inTab = all.filter((q) => q.tab === focused()?.tab);
    const pane = all.find((q) => q.pane === this.pane) || all.find((q) => q.focused)
      || (inTab.length === 1 ? inTab[0] : null);
    if (pane) run("pane.close", { pane: pane.pane });
  }

  subtitle() {
    if (this.error) return this.path;
    if (!this.doc) return `${this.path} · ${this.kind === "pdf" ? "rendering…" : "loading…"}`;
    if (this.kind !== "pdf") return this.doc.cut ? `${this.path} · first ${MAX_TEXT / 1000}k characters` : this.path;
    const n = this.doc.pages, shown = this.doc.images.length;
    return `${this.path} · ${n} page${n === 1 ? "" : "s"}${shown < n ? `, first ${shown} shown` : ""}`;
  }

  tool(t, id, glyph, onClick) {
    return h_flex().id(id).flex_none().size(28).items_center().justify_center().rounded(7).cursor_pointer()
      .text_color(t.muted).hover((s) => s.bg(t.hover).text_color(t.foreground))
      .on_click((_e, cx) => { cx.stop_propagation(); onClick(); })
      .child(svg(`${ICONS}/${glyph}.svg`).size(14));
  }

  header(t) {
    return h_flex().flex_none().h(50).pl(14).pr(8).gap(10).items_center().border_b(1).border_color(t.border)
      .child(svg(`${ICONS}/file.svg`).flex_none().size(16).text_color(t.accent))
      .child(v_flex().flex_1().min_w(0)
        .child(div().truncate().text_size(13.5).font_medium().child(this.doc?.title || this.name))
        .child(div().truncate().text_size(11).text_color(t.dim).child(this.subtitle())))
      .child(this.tool(t, "doc-close", "x", () => this.close()));
  }

  note(t, text) {
    return div().flex_1().p(PAD).text_size(13).text_color(t.muted).child(text);
  }

  // PDF pages or an image, fitted to the width (an image no wider than it is).
  pictures(t) {
    const zoom = Number(settings()?.zoom) || 1;      // on_size_change reports window px
    const room = Math.max(80, Math.floor(this.width / zoom) - 2 * PAD);
    const col = v_flex().gap(12).p(PAD).items_center();
    this.doc.images.forEach((img, i) => {
      const w = this.kind === "image" && img.w ? Math.min(room, img.w) : room;
      const h = img.w ? Math.round((w * img.h) / img.w) : w;
      col.child(div().id(`page-${i}`).flex_none().w(w).h(h)
        .when(this.kind === "pdf", (el) => el.bg("#ffffff").border_1().border_color(t.border).shadow_sm())
        .child(image(img.path).w(w).h(h)));
    });
    return col;
  }

  words(t) {
    const col = v_flex().w_full().max_w(READ).gap(14).px(24).py(20);
    if (this.doc.front) {
      col.child(TextView.markdown(`${this.key}-front`, fenced(this.doc.front, "yaml")).raw_html(false).selectable(true)
        .w_full().text_size(12).text_color(t.dim).opacity(0.75));
    }
    const body = this.kind === "markdown" ? this.doc.text : fenced(this.doc.text);
    col.child(TextView.markdown(`${this.key}-text`, body).raw_html(false).selectable(true).w_full()
      .text_size(this.kind === "markdown" ? 14 : 12.5).text_color(t.foreground));
    return h_flex().w_full().justify_center().child(col);
  }

  body(t) {
    if (this.error) return this.note(t, this.error);
    if (!this.doc) return this.note(t, this.kind === "pdf" ? "Rendering the pages…" : "Loading…");
    return v_flex().id(`${this.key}-scroll`).flex_1().min_h(0).overflow_y_scroll()
      .child(this.kind === "pdf" || this.kind === "image" ? this.pictures(t) : this.words(t));
  }

  render(cx) {
    const t = theme();
    if (this.follow) {
      const shown = shared(SHOWN)?.path || "";
      if (shown !== this.path) this.load(shown, cx);
    }
    return v_flex().id("doc").size_full().min_h(0).bg(t.background).text_color(t.foreground)
      .on_size_change((size, cx) => {
        if (Math.round(size.width) !== Math.round(this.width)) { this.width = size.width; cx.notify(); }
      })
      .when(!this.follow, (el) => el.child(this.header(t)))   // in a view, the row over it is the header
      .child(this.body(t));
  }
}
