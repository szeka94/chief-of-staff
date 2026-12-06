#!/usr/bin/env python3
"""Attention from a shell: what the Herdr panel (core/herdr/attention/) calls, and a way to try it.

    attention.py list [--json]              every open item, newest first (the panel filters by initiative
                                            itself, when the owner asks it to)
    attention.py show <id> [--json]         one item, with its file as the panel shows it
    attention.py answer <id> [--data JSON]  the answer, {choice, answers, note} (default: JSON on stdin)
    attention.py drop <id> [--note TEXT]
    attention.py discuss <id> [--into S:T]  the agent that raised it beside the item (moved into the
                                            Attention tab T of space S), or resumed (JSON out)
    attention.py back --from S:T            every agent Discuss moved into that tab, back to its own
    attention.py visitors --from S:T        the terminals Discuss moved into that tab (JSON)
    attention.py raise [--data JSON]        an item (the hub's `raise` fields; default: JSON on stdin)
    attention.py version [--json]           the protocol this CLI speaks; the panel checks it against its own
    attention.py install-mod [--check]      link the panel into Herdr and reload it (bin/manager does it on
                                            every run); --check changes nothing and says whether all is well
    attention.py install-layout [--switch]  a Herdr layout of our own: main, with a button in the top
                                            right that shows the Attention tab (and takes out the
                                            column the first release added)

`--queue <folder>` (before the command) reads another queue: the tests, and trying the panel. The
default is the manager home's attention/; a home that isn't a manager's (a checkout to work on, no
manager.toml) is refused, never read as an empty list. With --json, a failure is {"error": "..."} and
exit 1.
docs/design/attention.md has the design; core/lib/attention.py the item format.

Python 3.9+, standard library only.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import List, Optional, Tuple

CODE = Path(os.path.abspath(__file__)).resolve().parents[2]
sys.path.insert(0, str(CODE / "core" / "lib"))

import attention  # noqa: E402
import instance  # noqa: E402
from herdr import HerdrError, clean_env  # noqa: E402

MOD = CODE / "core" / "herdr" / "attention"


def herdr_home() -> Path:
    return attention.herdr_home()


def install_mod(target: Optional[Path] = None) -> str:
    """Link mods/attention to this home's core/herdr/attention: never over a folder, or a link to
    anything but an attention mod (another clone's is repointed). Then reload it, always: Herdr
    reads a mod again only when its own folder entry changes, so `touch -h` the link."""
    target = target or herdr_home() / "mods" / "attention"
    if not target.parent.parent.is_dir():
        return f"no Herdr home at {target.parent.parent}: nothing to do"
    if target.is_symlink():
        current = os.readlink(target)
        if Path(current) == MOD:
            os.utime(target, follow_symlinks=False)
            return f"{target} -> {MOD} already; reloaded"
        if not current.rstrip("/").endswith("core/herdr/attention"):
            raise SystemExit(f"attention: {target} links to {current}, not an attention mod; left it alone")
        target.unlink()
    elif target.exists():
        raise SystemExit(f"attention: {target} is a folder of its own; left it alone")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.symlink_to(MOD)
    os.utime(target, follow_symlinks=False)
    return f"linked {target} -> {MOD}; reloaded"


def check_mod(home: Path, herdr: Optional[Path] = None) -> Tuple[List[str], bool]:
    """What `install-mod --check` says, and whether all is well: where the mod links, whether that is
    this home (and a manager's), whether its version is this CLI's, and what the panel last reported."""
    link = attention.mod_link(home, herdr)
    if not link["installed"]:
        return [f"link:     {link['link']} isn't there: run install-mod here"], False
    good = True
    lines = [f"link:     {link['link']} -> {link['target']}"]
    if not link["exists"]:
        lines.append("home:     that folder doesn't exist: Herdr runs the panel from memory until it fails; "
                     "run install-mod in the manager's home")
        good = False
    elif not link["ours"]:
        lines.append(f"home:     another checkout, not this home ({home}): run install-mod in the manager's home")
        good = False
    else:
        try:
            attention.check_home(home)
            lines.append(f"home:     this home ({home})")
        except ValueError as exc:
            lines.append(f"home:     this home, but {exc}")
            good = False
    if link["exists"]:
        mod = attention.mod_protocol(Path(link["target"])) or 1
        agree = mod == attention.PROTOCOL
        lines.append(f"versions: mod v{mod}, CLI v{attention.PROTOCOL}: " + ("agree" if agree else "differ"))
        good = good and agree
    health = attention.read_health(home)
    if health is None:
        lines.append("panel:    no report yet (it writes one when it starts: is Herdr running?)")
    elif health["state"] == "ok":
        lines.append(f"panel:    ok since {health.get('since') or '?'} (running mod v{health.get('mod', '?')})")
    else:
        lines.append(f"panel:    unknown since {health.get('since') or '?'}: {health.get('reason', '')}")
        good = False
    return lines, good


# --- the layout ---------------------------------------------------------------------------------------
#
# Herdr's own layouts are read-only, and its tab bar (sheet-tabs) has buttons for Files and Changes
# only. So Attention gets a place of its own in a clone of `main`: a button right of the tab bar, which
# shows the Attention tab and goes back. `main` and every other layout stay as they are. The first
# release also added a column of the items right of the panel (`attention-panel`); install-layout
# takes it out of a layout that has it.

LAYOUT = "attention"
BUTTON_PX = 132
COLUMN = "attention-panel"      # the first release's column: removed, never added


def find_node(node: dict, id: str):
    """(the node with this id, its parent), or (None, None)."""
    for child in node.get("children", []) or []:
        if child.get("id") == id:
            return child, node
        found = find_node(child, id)
        if found[0] is not None:
            return found
    return (node, None) if node.get("id") == id else (None, None)


def add_attention(tree: dict) -> dict:
    """`main`'s tree with Attention's button added; ValueError when `main` isn't shaped as expected."""
    tabs, work = find_node(tree, "tabs")
    if tabs is None or work is None:
        raise ValueError("main has no `tabs` block (a newer Herdr?): the layout can't be made; nothing was changed")
    bar = {"id": "attention-tab-row", "type": "row", "size": tabs.get("size") or {"px": 46}, "resizable": False,
           "children": [{k: v for k, v in tabs.items() if k != "size"},
                        {"id": "attention-button", "type": "block", "size": {"px": BUTTON_PX}, "window_drag": True,
                         "content": {"mod": "attention", "props": {"part": "button"}}}]}
    work["children"][work["children"].index(tabs)] = bar
    tree["title"] = "Herdr + Attention"
    return tree


def has_attention(tree: dict) -> bool:
    """Made by install-layout: this release's button, or the first release's column."""
    return any(find_node(tree, id)[0] is not None for id in ("attention-button", COLUMN))


def drop_column(tree: dict) -> bool:
    """Take the first release's column out of the tree; whether it was there."""
    column, parent = find_node(tree, COLUMN)
    if column is None or parent is None:
        return False
    parent["children"].remove(column)
    return True


def write_layout(target: Path, tree: dict) -> None:
    tmp = target.with_name(f".{target.name}.tmp")
    tmp.write_text(json.dumps(tree, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, target)


def running() -> bool:
    """A Herdr window answers (layout.clone needs one; without, the file is copied)."""
    import shutil
    import subprocess
    if not shutil.which("herdr-app"):
        return False
    try:
        return subprocess.run(["herdr-app", "status"], capture_output=True, timeout=10, env=clean_env()).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def herdr_do(command: str, args: dict) -> dict:
    from herdr import Herdr
    return Herdr().do(command, args)


def install_layout(home: Optional[Path] = None, do=None, name: str = LAYOUT, switch: bool = False,
                   wait: float = 10.0) -> str:
    """Make layouts/<name>.json from `main` once: with Herdr running, by `layout.clone` (it copies the
    owner's clicks too, the theme and the sidebar's width; then the shown layout is switched back),
    else by copying the file. A layout it made before keeps everything but the first release's column
    (Herdr follows an edit of the file while it runs). Never writes main or any other layout; again,
    it does nothing."""
    import time
    layouts = (home or herdr_home()) / "layouts"
    target = layouts / f"{name}.json"
    said = []
    if target.exists():
        tree = json.loads(target.read_text(encoding="utf-8"))
        if not has_attention(tree):
            raise SystemExit(f"attention: {target} is a layout without Attention; left it alone")
        if drop_column(tree):
            write_layout(target, tree)
            said.append(f"removed the Attention column from {target}: the button shows the Attention tab")
        else:
            said.append(f"{target} has Attention already")
    else:
        source = layouts / "main.json"
        if not source.is_file():
            return f"no Herdr main layout at {source}: nothing to do"
        tree = add_attention(json.loads(source.read_text(encoding="utf-8")))     # checked before cloning
        if do is not None:
            shown = (json.loads((layouts.parent / "shared.json").read_text(encoding="utf-8")).get("layout")
                     if (layouts.parent / "shared.json").is_file() else None) or "main"
            do("layout.clone", {"name": "main", "as": name})
            deadline = time.monotonic() + wait
            while not target.is_file():
                if time.monotonic() >= deadline:
                    raise SystemExit(f"attention: Herdr didn't write {target}")
                time.sleep(0.2)
            tree = add_attention(json.loads(target.read_text(encoding="utf-8")))
        else:
            tree.setdefault("cloned_from", {"name": "main"})
        write_layout(target, tree)
        said.append(f"made {target} from main")
        if do is not None and not switch and shown != name:
            do("layout.switch", {"name": shown})
    if switch:
        if do is None:
            said.append("Herdr isn't running: switch with ctrl-shift-l when it is")
        else:
            do("layout.switch", {"name": name})
            said.append(f"switched to {name} (back: herdr-app do layout.switch '{{\"name\": \"main\"}}')")
    return "; ".join(said)


# What linkify leaves as it is: fenced code, inline code, a Markdown link or image, an autolink, an
# HTML tag. The rest is searched for bare web addresses.
KEPT = r"(?ms:^[ \t]*(?P<fence>```|~~~).*?^[ \t]*(?P=fence)[^\n]*$)|`[^`\n]*`|!?\[[^\]\n]*\]\([^)\n]*\)|<[^>\n]*>"
BARE = r"(?<![\w/=\"'])https?://[^\s<>`\"']+"


def linkify(text: str) -> str:
    """Bare http(s) addresses in Markdown as autolinks (`<https://…>`), so the tab can open them: a
    trailing full stop, comma or unmatched bracket stays outside. Code, links and tags are left as
    they are."""
    import re

    def wrap(match) -> str:
        url, tail = match.group(0), ""
        while url[-1] in ".,;:!?*_~" or (url[-1] == ")" and url.count(")") > url.count("(")) \
                or (url[-1] == "]" and url.count("]") > url.count("[")):
            url, tail = url[:-1], url[-1] + tail
        return match.group(0) if url.endswith("://") else f"<{url}>{tail}"

    def part(match) -> str:
        return match.group(0) if match.group("kept") else re.sub(BARE, wrap, match.group(0))

    return re.sub(f"(?P<kept>{KEPT})|[^`<!\\[]+|.", part, text or "")


def tab_ids(value: str):
    space, sep, tab = (value or "").partition(":")
    if not (sep and space and tab):
        raise ValueError(f"{value!r} is not SPACE:TAB")
    return space, tab


def ago(stamp: str) -> str:
    import datetime
    try:
        secs = (datetime.datetime.now() - datetime.datetime.fromisoformat(stamp)).total_seconds()
    except (TypeError, ValueError):
        return "?"
    for unit, size in (("d", 86400), ("h", 3600), ("m", 60)):
        if secs >= size:
            return f"{int(secs // size)}{unit}"
    return "now"


def hub_parts():
    import hub
    from herdr import Herdr
    return Herdr(), hub.Spool(hub.default_spool())


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="attention.py", description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--queue", help="the queue folder (default: <home>/attention)")
    sub = ap.add_subparsers(dest="command", required=True)
    p = sub.add_parser("list")
    p.add_argument("--json", action="store_true")
    # Accepted and ignored: a panel of the release that scoped the list by space, still running from
    # memory after a pull, passes them, and should keep working until it is reloaded.
    p.add_argument("--space", default="", help=argparse.SUPPRESS)
    p.add_argument("--all", action="store_true", help=argparse.SUPPRESS)
    p = sub.add_parser("show")
    p.add_argument("id")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("answer")
    p.add_argument("id")
    p.add_argument("--data", help="the answer as JSON (default: read from stdin)")
    p = sub.add_parser("drop")
    p.add_argument("id")
    p.add_argument("--note", default="")
    p = sub.add_parser("discuss")
    p.add_argument("id")
    p.add_argument("--into", help="SPACE:TAB, the Attention tab's ids: move a running agent there")
    p = sub.add_parser("back")
    p.add_argument("--from", dest="source", required=True, help="SPACE:TAB, the Attention tab's ids")
    p = sub.add_parser("raise")
    p.add_argument("--data", help="the item as JSON (default: read from stdin)")
    p = sub.add_parser("visitors")
    p.add_argument("--from", dest="source", required=True, help="SPACE:TAB, the Attention tab's ids")
    p = sub.add_parser("install-mod")
    p.add_argument("--check", action="store_true", help="change nothing: say where it links and whether all is well")
    p = sub.add_parser("version")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("install-layout")
    p.add_argument("--switch", action="store_true", help="switch to it afterwards")
    args = ap.parse_args(argv)
    home = instance.default_home()
    queue = Path(os.path.expanduser(args.queue)).resolve() if args.queue else attention.queue_dir(home)
    as_json = getattr(args, "json", False) or args.command in ("answer", "drop", "discuss", "raise", "back", "visitors")

    def fail(why: str) -> int:
        if as_json:
            print(json.dumps({"error": why}, ensure_ascii=False))
        else:
            print(f"attention: {why}", file=sys.stderr)
        return 1

    try:
        if args.command == "install-mod":
            if args.check:
                lines, good = check_mod(home)
                print("\n".join(lines))
                return 0 if good else 1
            print(install_mod())
            return 0
        if args.command == "version":
            out = {"protocol": attention.PROTOCOL, "home": str(home), "code": str(CODE)}
            print(json.dumps(out) if args.json else f"attention.py protocol {out['protocol']} (home {home})")
            return 0
        if args.command == "install-layout":
            print(install_layout(do=herdr_do if running() else None, switch=args.switch))
            return 0
        if not args.queue and args.command not in ("back", "visitors"):
            attention.check_home(home)
        if args.command == "list":
            found = attention.items(queue)
            if args.json:
                queue.mkdir(parents=True, exist_ok=True)     # the panel watches it
                print(json.dumps({"queue": str(queue), "items": found, "spaces": attention.spaces_of(home)},
                                 ensure_ascii=False))
            elif not found:
                print(f"nothing needs you ({queue})")
            else:
                for i in found:
                    where = i.get("initiative") or ("manager" if i.get("role") == "manager" else "")
                    print(f"{i['id']:<36} {i.get('kind', '?'):<9} {where:<14} {ago(i.get('updated', '')):>4}  "
                          + (f"UNREADABLE: {i['error']}" if i.get("error") else i.get("title", "")))
            return 0
        if args.command == "show":
            item, body = attention.load(queue, args.id)
            item["body"] = body = attention.strip_front_matter(body)
            item["preview"] = attention.preview(item.get("file", ""))
            if item["preview"].get("type") == "markdown" and body and item["preview"]["text"].strip() == body.strip():
                item["preview"].update(text="", same_as_body=True)     # shown once, as the body
            for field in ("about", "decide", "recommendation", "body"):        # what the tab renders as Markdown
                if isinstance(item.get(field), str):
                    item[field] = linkify(item[field])
            if item["preview"].get("type") == "markdown":
                item["preview"]["text"] = linkify(item["preview"]["text"])
            if args.json:
                print(json.dumps(item, ensure_ascii=False))
            else:
                print(Path(item["path"]).read_text(encoding="utf-8"))
            return 0
        if args.command == "raise":
            fields = json.loads(args.data if args.data is not None else sys.stdin.read() or "{}")
            raiser = {"raised_by": os.environ.get("HC_TERMINAL_ID", ""), "role": "other",
                      "raised_by_desc": "a shell", "folder": os.getcwd(),
                      "initiative": fields.pop("initiative", "") if isinstance(fields, dict) else ""}
            id, new = attention.raise_item(queue, fields, raiser)
            print(json.dumps({"id": id, "new": new}))
            return 0
        herdr, spool = hub_parts()
        if args.command == "visitors":
            print(json.dumps({"visitors": attention.visitors(herdr, *tab_ids(args.source))}))
            return 0
        if args.command == "back":
            gone = attention.send_all_back(herdr, *tab_ids(args.source))
            print(json.dumps({"ok": f"{len(gone)} back in their own tabs", "back": gone}))
            return 0
        if args.command == "discuss":
            into = tab_ids(args.into) if args.into else None
            out = attention.discuss(home, queue, args.id, herdr, spool, into=into)
            print(json.dumps(out, ensure_ascii=False))
            return 1 if "error" in out else 0
        if args.command == "answer":
            payload = json.loads(args.data if args.data is not None else sys.stdin.read() or "{}")
            text = attention.respond(home, queue, args.id, payload, False, "panel", herdr, spool)
        else:
            text = attention.respond(home, queue, args.id, {"note": args.note}, True, "panel", herdr, spool)
        print(json.dumps({"ok": text}, ensure_ascii=False))
        return 0
    except (ValueError, OSError, UnicodeDecodeError, HerdrError) as exc:
        return fail(str(exc))


if __name__ == "__main__":
    sys.exit(main())
