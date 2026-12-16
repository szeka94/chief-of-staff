"""Register `show`: rich blocks in the owner's chat with this agent, only with `[chat] enabled`."""

from __future__ import annotations

from functools import partial

import attention
from chat import blocks as chat_blocks
from chat import settings

from .attention_tools import AttentionTools
from .base import Refused, _specs
from .catalog import ToolSpec

DESCRIPTION = (
    "Show the owner data in their chat with you: Markdown, a chart, a table, a file, or one of your "
    "Attention items, in the order given. It changes nothing and sends nothing: the call itself is "
    "what their chat window draws, below your reply. Use raise instead when the owner has to decide "
    "something or must not miss it, and send for other agents. A report, doc, PDF or image you "
    "mention to the owner goes here as a file block (with a note saying what it is), not as a bare "
    "path, and is opened beside your chat in the same turn."
)


def _item_check(session: AttentionTools, item: str) -> None:
    """Raise ValueError unless this session may see the item (the `attention` tool's rule)."""
    me = session.me_or_role()
    try:
        found, _ = attention.find(attention.queue_dir(session.manager_home or session.inst.home), item)
    except OSError as exc:
        raise ValueError(f"the Attention list can't be read: {exc}") from None
    why = attention.may_see(me.role, me.initiative, me.id, found)
    if why:
        raise ValueError(why)


def _said(block: chat_blocks.Block) -> str:
    kind = block["type"]
    if kind == "chart":
        return f"a {'bar' if block['kind'] == 'bars' else 'line'} chart ({block['title']})"
    if kind == "table":
        rows = block["rows"]
        return f"a table of {len(rows) if isinstance(rows, list) else 0} rows"
    return {"md": "text", "file": f"the file {block.get('path')}", "attention": f"item {block.get('id')}"}[str(kind)]


def show(session: AttentionTools, blocks: object) -> str:
    """Check the blocks and say what the owner sees; the call in the transcript is the record."""
    try:
        shown = chat_blocks.validate(
            blocks, check_file=chat_blocks.existing_file, check_item=partial(_item_check, session)
        )
    except ValueError as exc:
        raise Refused(str(exc)) from None
    return "shown in the owner's chat: " + ", ".join(_said(b) for b in shown)


def specs(session: AttentionTools) -> dict[str, ToolSpec]:
    """Offer `show` to every role, only when the home turned chat on."""
    try:
        on = settings.enabled(session.manager_home or session.inst.home)
    except (OSError, ValueError):
        return {}  # a bad setting is off here; the chat CLI's `version` reports it to the window
    if not on:
        return {}
    return _specs([("show", DESCRIPTION, chat_blocks.SCHEMA, partial(show, session))])
