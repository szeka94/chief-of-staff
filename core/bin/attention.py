#!/usr/bin/env python3
"""Attention from a shell: what the Herdr panel (core/herdr/attention/) calls, and a way to try it.

    attention.py list [--json]              every open item, newest first (the panel filters by initiative
                                            itself, when the owner asks it to)
    attention.py show <id> [--json]         one item, with its file as the panel shows it
    attention.py answer <id> [--data JSON] [--panel-token T | --by NAME]
                                            the answer, {choice, answers, note} (default: JSON on stdin);
                                            only with the panel's token is it the owner's (a relayed
                                            permission prompt needs it); without, a shell's, or NAME's
    attention.py drop <id> [--note TEXT] [--panel-token T | --by NAME]
    attention.py token                      make the panel's token if there is none (never prints it)
    attention.py discuss <id> [--into S:T --below P]
                                            the agent that raised it below the item (moved into tab T
                                            of space S, below the Attention pane P), or resumed there;
                                            with neither, an assistant in the item's initiative,
                                            briefed on it; an initiative manager that raised it and
                                            is down, started light, {"starting"} (JSON out)
    attention.py start-light <initiative>   what Discuss runs in the background for that: cos run
                                            <initiative> manager --light, the result kept for Discuss
    attention.py resume <id>                the agent that raised an answered item, which has ended,
                                            resumed in a new tab of its initiative's space (JSON out:
                                            its terminal); run from an initiative manager's home too
    attention.py back --from S:T            every agent Discuss moved into that tab, back to its own;
                                            a conversation it resumed there, closed
    attention.py visitors --from S:T        the terminals Discuss put in that tab (JSON)
    attention.py raise [--data JSON]        an item (the hub's `raise` fields; default: JSON on stdin)
                                            then the decision dispatcher (core/lib/dispatch.py)
    attention.py version [--json]           the protocol this CLI speaks; the panel checks it against its own
    attention.py install-mod [--check]      link the panel into Herdr and reload it (bin/manager does it on
                                            every run); --check changes nothing and says whether all is well
    attention.py install-layout [--switch]  a Herdr layout of our own: main, with an Attention section,
                                            a Manager block and the Initiatives in the sidebar, no
                                            Agents list (and takes out the button and the column
                                            earlier releases added)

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
from datetime import datetime
from functools import partial
from pathlib import Path
from typing import List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import action_grants
import attention  # noqa: E402
import dispatch  # noqa: E402
import hub
import instance  # noqa: E402
import manager_chip
import paths
import place
import sidebar
from herdr import Herdr, HerdrError, clean_env
from hubtools.relay import run_grant_hook

CODE = paths.ROOT

MOD = CODE / "core" / "herdr" / "attention"


def herdr_home() -> Path:
    return attention.herdr_home()


def install_mod(target: Path | None = None, *, home: Path | None = None) -> str:
    """Wire and reload the Attention panel in this home's Herdr window."""
    home = (home or instance.default_home(called=__file__)).absolute()
    return attention.install_mod(home, target or place.current(home).herdr_home / "mods" / "attention")


def check_mod(home: Path, herdr: Optional[Path] = None) -> Tuple[List[str], bool]:
    """What `install-mod --check` says, and whether all is well: where the mod links, whether that is
    this home (and a manager's), whether its version is this CLI's, and what the panel last reported."""
    link = attention.mod_link(home.absolute(), herdr or place.current(home).herdr_home)
    if not link["installed"]:
        return [f"link:     {link['link']} isn't there: run install-mod here"], False
    good = True
    lines = [f"link:     {link['link']} -> {link['target']}"]
    if not link["exists"]:
        lines.append("home:     that folder doesn't exist: Herdr runs the panel from memory until it fails; "
                     "run install-mod in the manager's home")
        good = False
    elif not link["link_ours"]:
        lines.append(f"home:     another checkout, not this home ({home}): run install-mod in the manager's home")
        good = False
    else:
        try:
            attention.check_home(home)
            lines.append(f"home:     this home ({home})")
        except ValueError as exc:
            lines.append(f"home:     this home, but {exc}")
            good = False
    if link["pointer_problem"]:
        lines.append(f"pointer:  {link['pointer_problem']}: run install-mod in the manager's home")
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
# Herdr's own layouts are read-only. So Attention gets a place of its own in a clone of `main`: a
# section of the sidebar, "Attention" and how many, under the spaces list (the two share the
# column's height). A click on an item opens it in a split of the tab shown. The sidebar also gets
# the Manager block over the spaces list, which our Initiatives list draws, and loses the Agents
# list (core/lib/sidebar.py). `main` and every other layout stay as they are. Earlier releases put
# a button right of the tab bar (`attention-button`, in a row with the tab bar), and before that a
# column of the items right of the panel (`attention-panel`); install-layout takes both out of a
# layout that has them.

LAYOUT = "attention"
SECTION = "attention-section"   # the sidebar block
BUTTON = "attention-button"     # the previous release's button: removed, never added
TAB_ROW = "attention-tab-row"   # the row it shared with the tab bar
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


def add_section(tree: dict) -> bool:
    """Put the Attention section in the sidebar, under `spaces`, of the same weight; whether it was added.

    False: it is there already. ValueError when the sidebar isn't shaped as expected.
    """
    if find_node(tree, SECTION)[0] is not None:
        return False
    spaces, lists = find_node(tree, "spaces")
    if spaces is None or lists is None:
        raise ValueError("the layout has no `spaces` block (a newer Herdr?): "
                         "Attention can't be added; nothing was changed")
    spaces["size"] = {"weight": 1}
    lists["children"].insert(lists["children"].index(spaces) + 1, {
        "id": SECTION, "type": "block", "size": {"weight": 1},
        "content": {"mod": "attention", "props": {"part": "sidebar"}}})
    return True


def add_attention(tree: dict) -> dict:
    """Give `main`'s tree Attention's section, the manager chip and the sidebar's Manager and Initiatives.

    The Agents list goes; ValueError when it isn't shaped so.
    """
    add_section(tree)
    bring_up_to_date(tree)
    tree["title"] = "Herdr + Attention"
    return tree


def has_attention(tree: dict) -> bool:
    """Made by install-layout: this release's section, the previous one's button, or the first
    release's column."""
    return any(find_node(tree, id)[0] is not None for id in (SECTION, BUTTON, COLUMN))


def drop_column(tree: dict) -> bool:
    """Take the first release's column out of the tree; whether it was there."""
    column, parent = find_node(tree, COLUMN)
    if column is None or parent is None:
        return False
    parent["children"].remove(column)
    return True


def drop_button(tree: dict) -> bool:
    """Take the previous release's button out, and the tab bar back out of the row it shared with
    it, in the row's place and size; whether it was there."""
    button, row = find_node(tree, BUTTON)
    if button is None or row is None:
        return False
    row["children"].remove(button)
    _, work = find_node(tree, TAB_ROW)
    if row.get("id") == TAB_ROW and work is not None and len(row["children"]) == 1:
        tabs = dict(row["children"][0])
        if row.get("size"):
            tabs["size"] = row["size"]
        work["children"][work["children"].index(row)] = tabs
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


def bring_up_to_date(tree: dict) -> list:
    """Bring an earlier release's layout up to date; what was done.

    Its button and column out, section and chip in, the sidebar's Manager block, Initiatives and
    Specialists in and its Agents list out (core/lib/sidebar.py).
    """
    steps = (("removed the Attention column", drop_column),
             ("removed the Attention button", drop_button),
             ("added the Attention section to the sidebar", add_section),
             ("added the manager chip to the top bar", manager_chip.add),
             ("put the Manager block at the top of the sidebar", sidebar.add_manager),
             ("named the spaces list Initiatives, without the manager's space", sidebar.initiatives),
             ("added the Specialists section under the Initiatives", sidebar.add_specialists),
             ("took the Agents list out of the sidebar", sidebar.drop_agents))
    return [what for what, step in steps if step(tree)]


def install_layout(home: Optional[Path] = None, do=None, name: str = LAYOUT, switch: bool = False,
                   wait: float = 10.0) -> str:
    """Make layouts/<name>.json from `main` once: with Herdr running, by `layout.clone` (it copies the
    owner's clicks too, the theme and the sidebar's width; then the shown layout is switched back),
    else by copying the file. A layout an earlier release made loses its button and column and gains
    the section, keeping everything else (Herdr follows an edit of the file while it runs). Never
    writes main or any other layout; again, it does nothing."""
    import time
    layouts = (home or herdr_home()) / "layouts"
    target = layouts / f"{name}.json"
    said = []
    if target.exists():
        tree = json.loads(target.read_text(encoding="utf-8"))
        if not has_attention(tree):
            raise SystemExit(f"attention: {target} is a layout without Attention; left it alone")
        changes = bring_up_to_date(tree)
        if changes:
            write_layout(target, tree)
            said.append(f"{'; '.join(changes)} in {target}")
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


def who_answers(token: str, by: str = "", *, path: Path | None = None) -> tuple[str, str]:
    """(answered_via, decided_by) of an answer or a drop from this CLI. Only the panel is the owner,
    and only its token shows it is the panel: without it, a shell decided (or whom `--by` names,
    never the owner)."""
    if attention.panel_ok(token, path):
        return "panel", attention.OWNER
    by = " ".join((by or "").split())
    if by.lower() in (attention.OWNER, "the owner"):
        raise ValueError("only the panel's click is the owner's: --by can't name the owner")
    return attention.CLI, by or attention.SHELL


def answer_from_cli(home: Path, queue: Path, args: argparse.Namespace, herdr: Herdr, *, spool: hub.Spool) -> str:
    """Pass the panel's version and token only when answering a displayed action."""
    revision = getattr(args, "action_revision", "")
    token_path = place.current(home).herdr_home / attention.TOKEN if revision else None
    via, by = who_answers(args.panel_token, args.by, path=token_path)
    drop = args.command == "drop"
    if drop:
        payload = {"note": args.note}
    else:
        payload = json.loads(args.data if args.data is not None else sys.stdin.read() or "{}")
    save = partial(attention.respond, home, queue, args.id, payload, via=via, drop=drop,
                   herdr=herdr, spool=spool, decided_by=by, panel_token=args.panel_token)
    if revision:
        text = action_grants.record_answer(
            action_grants.folder_for(spool.root, home),
            action_grants.PanelAnswer(revision, args.panel_token, via == "panel"),
            load_item=lambda: attention.load(queue, args.id)[0], save=save,
            checks=action_grants.AnswerChecks(
                lambda item: attention.check_answer(item, payload)["choice"] == item.get("approves"),
                lambda: action_grants.enabled(home) and attention.panel_ok(args.panel_token, token_path),
            ),
            now=datetime.now().astimezone(),
        )
    else:
        text = save(grant_result="")
    if by != attention.OWNER:
        text += f" (recorded as {by}'s, not the owner's: only the panel's click, with its token, is the owner's)"
    return text


def hub_parts(at: place.Place | None = None) -> tuple[Herdr, hub.Spool]:
    """Use the explicit place for grants; otherwise keep the ordinary CLI's routing."""
    return Herdr(at), hub.Spool(hub.default_spool(at))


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
    for name in ("answer", "drop"):
        p = sub.add_parser(name)
        p.add_argument("id")
        if name == "answer":
            p.add_argument("--data", help="the answer as JSON (default: read from stdin)")
            p.add_argument("--action-revision", default="", help=argparse.SUPPRESS)
        else:
            p.add_argument("--note", default="")
        p.add_argument("--panel-token", default="",
                       help="the panel's: only with it is the answer the owner's (a relayed permission prompt needs it)")
        p.add_argument("--by", default="", help="without the panel's token: who decided (default: a shell)")
    sub.add_parser("token", help="make the panel's token in Herdr's home if there is none")
    p = sub.add_parser("discuss")
    p.add_argument("id")
    p.add_argument("--into", help="SPACE:TAB, the ids of the Attention pane's tab: move a running agent there")
    p.add_argument("--below", default="", help="the Attention pane's id: the agent goes below it")
    p = sub.add_parser("start-light", help=argparse.SUPPRESS)
    p.add_argument("initiative")
    p = sub.add_parser("resume", help="resume the agent that raised an answered item, in a new tab of its space")
    p.add_argument("id", help="the item's id (open or answered)")
    p = sub.add_parser("back")
    p.add_argument("--from", dest="source", required=True, help="SPACE:TAB, the ids of the Attention pane's tab")
    p = sub.add_parser("raise")
    p.add_argument("--data", help="the item as JSON (default: read from stdin)")
    p = sub.add_parser("visitors")
    p.add_argument("--from", dest="source", required=True, help="SPACE:TAB, the ids of the Attention pane's tab")
    p = sub.add_parser("install-mod")
    p.add_argument("--check", action="store_true", help="change nothing: say where it links and whether all is well")
    p = sub.add_parser("version")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("install-layout")
    p.add_argument("--switch", action="store_true", help="switch to it afterwards")
    sub.add_parser("action-grants-hook").add_argument("home", type=Path)
    args = ap.parse_args(argv)
    if args.command == "action-grants-hook":
        return run_grant_hook(args.home, os.environ, sys.stdin, out=sys.stdout, user_home=Path.home(),
                              now=lambda: datetime.now().astimezone())
    home = instance.default_home(called=__file__)
    if args.command == "resume" and instance.load(home).kind == "initiative":
        home = instance.load(home).parent             # an initiative manager's: the list is its manager's
    queue = Path(os.path.expanduser(args.queue)).resolve() if args.queue else attention.queue_dir(home)
    as_json = getattr(args, "json", False) or args.command in ("answer", "drop", "discuss", "raise", "back", "visitors",
                                                              "resume")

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
            print(install_mod(home=home))
            return 0
        if args.command == "version":
            out = {"protocol": attention.PROTOCOL, "home": str(home), "code": str(CODE)}
            print(json.dumps(out) if args.json else f"attention.py protocol {out['protocol']} (home {home})")
            return 0
        if args.command == "token":
            path = attention.make_token()
            print(json.dumps({"path": str(path), "made": path.is_file()}))
            return 0 if path.is_file() else 1
        if args.command == "install-layout":
            print(install_layout(do=herdr_do if running() else None, switch=args.switch))
            return 0
        if not args.queue and args.command not in ("back", "visitors"):
            attention.check_home(home)
        if args.command == "list":
            found = attention.in_order(attention.items(queue))
            if args.json:
                queue.mkdir(parents=True, exist_ok=True)     # the panel watches it
                print(json.dumps({"queue": str(queue), "items": found, "spaces": attention.spaces_of(home)},
                                 ensure_ascii=False))
            elif not found:
                print(f"nothing needs you ({queue})")
            else:
                for i in found:
                    where = i.get("initiative") or ("manager" if i.get("role") == "manager" else "")
                    print(f"{i['id']:<36} {i.get('kind', '?'):<9} {where:<14} {attention.ago(i.get('updated', '')):>4}  "
                          + (f"UNREADABLE: {i['error']}" if i.get("error") else i.get("title", "")))
            return 0
        if args.command == "show":
            item, body = attention.load(queue, args.id)
            if item.get("action"):
                item["action_revision"] = action_grants.revision(item)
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
            folder = (action_grants.folder_for(place.current(home).hub_dir, home)
                      if action_grants.enabled(home) else None)
            item_id, new = attention.raise_item(queue, fields, raiser, grant_folder=folder)
            routed, said = dispatch.run(queue.parent, queue, item_id)     # the queue is <home>/attention
            print(json.dumps({"id": item_id, "new": new, **({"routed": routed, "dispatch": said} if said else {})},
                             ensure_ascii=False))
            return 0
        herdr, spool = hub_parts(place.current(home) if getattr(args, "action_revision", "") else None)
        if args.command == "visitors":
            print(json.dumps({"visitors": attention.visitors(herdr, *tab_ids(args.source))}))
            return 0
        if args.command == "back":
            gone = attention.send_all_back(herdr, *tab_ids(args.source))
            print(json.dumps({"ok": f"{len(gone)} back in their own tabs", "back": gone}))
            return 0
        if args.command == "start-light":
            out = attention.run_light(home, queue, args.initiative, herdr)
            print(json.dumps(out, ensure_ascii=False))
            return 0 if out.get("rc") == 0 else 1
        if args.command == "resume":
            out = attention.resume(home, queue, args.id, herdr)
            print(json.dumps(out, ensure_ascii=False))
            return 1 if "error" in out else 0
        if args.command == "discuss":
            into = tab_ids(args.into) if args.into else None
            out = attention.discuss(home, queue, args.id, herdr, spool, into=into, below=args.below)
            print(json.dumps(out, ensure_ascii=False))
            return 1 if "error" in out else 0
        text = answer_from_cli(home, queue, args, herdr, spool=spool)
        print(json.dumps({"ok": text, "said": attention.said(text)}, ensure_ascii=False))
        return 0
    except (ValueError, OSError, UnicodeDecodeError, HerdrError) as exc:
        return fail(str(exc))


if __name__ == "__main__":
    sys.exit(main())
