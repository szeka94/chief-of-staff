"""Type the owner's words into a thread's terminal, as a turn of their own: the chat window's composer.

A hub message would reach the agent marked as coming from another agent, so the window types into
the terminal instead, as the owner would at the keyboard. That makes it the most guarded command
here: only the window (its panel token) may use it, only with chat on, and only into the one live
terminal the thread names in this home's hub directory. Every refusal raises ValueError before anything
is sent, and a failed send is reported, never retried or queued: the window keeps the draft.

An agent at work takes the text in as Claude Code queues what is typed mid-turn: being busy never
fails a send. What holds one is a person's unsent draft in that terminal: hc waits until they send
or clear it, at most a minute after their last key (herdr.DRAFT_HOLD), so `say` waits longer than
that (SEND_TIMEOUT) before it gives up.
"""

from __future__ import annotations

import re
from pathlib import Path

import agent_read
import attention
import hub
import instance
import paths
from chat import settings, threads
from herdr import BLOCKED, DRAFT_HOLD, Herdr, HerdrError

TEXT_MAX = 8000
MANAGER = "manager"  # the manager's thread; every other thread is an initiative's name
SEND_TIMEOUT = DRAFT_HOLD + 15  # seconds: hc's longest hold for a draft, and time to type it in
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")  # every control character but tab and newline


def clean(text: str) -> str:
    """The text without control characters (newlines and tabs stay), trimmed; refused when empty or long."""
    words = _CONTROL.sub("", text.replace("\r\n", "\n").replace("\r", "\n")).strip()
    if not words:
        raise ValueError("there is nothing to send: the text is empty")
    if len(words) > TEXT_MAX:
        raise ValueError(f"the text is {len(words)} characters; one turn takes at most {TEXT_MAX}")
    # hc reads an argument that starts with "-" as an option (--force would pass a dialog), so such
    # text goes in after a space, which the agent doesn't see as a difference.
    return " " + words if words.startswith("-") else words


def thread_name(thread: str) -> str:
    """How the owner calls a thread, in a reason they read."""
    if threads.is_session(thread):
        return "the selected agent session"
    return "the manager" if thread == MANAGER else f"{thread}'s initiative manager"


def _is_thread(agent: hub.Agent, thread: str) -> bool:
    if thread == MANAGER:
        return agent.role == hub.MANAGER
    return agent.role == hub.INITIATIVE_MANAGER and agent.initiative == thread


def target(home: Path, thread: str, herdr: Herdr) -> hub.Agent:
    """The one live agent `thread` names in this home's hub directory; ValueError when it is none or several."""
    if not threads.is_session(thread) and thread != MANAGER and thread not in hub.known(home):
        raise ValueError(
            f"there is no thread {thread[:60]!r}: a thread is the manager or one of this home's initiatives"
        )
    try:
        directory = hub.discover(herdr, home)
    except HerdrError as exc:
        raise ValueError(f"the Herdr window can't be read: {exc}") from None
    if threads.is_session(thread):
        selected = threads.resolve(home, directory, thread, instance.place_for(home).hub_dir)
        agent = selected.agent
        if agent is None:
            raise ValueError("this agent session is no longer attached to its terminal")
        if agent.status == BLOCKED:
            raise ValueError("the selected agent is waiting on a prompt in its terminal: answer it there")
        return agent
    found = sorted((a for a in directory.agents.values() if _is_thread(a, thread)), key=lambda a: a.id)
    name = thread_name(thread)
    if not found:
        raise ValueError(f"{name} is not running: start it from its space")
    if len(found) > 1:
        raise ValueError(
            f"{len(found)} terminals are {name} ({', '.join(a.id for a in found)}): "
            "close the extra one, or type in the terminal you mean"
        )
    if found[0].status == BLOCKED:
        raise ValueError(f"{name} is waiting on a prompt in its terminal: answer it there")
    return found[0]


def with_images(text: str, paths: list[str]) -> str:
    """The turn as typed: the owner's words, then each image's path on a line of its own.

    Claude Code takes an image path in a message as the image (as when a file is dropped on it).
    With no words, the turn is the paths alone.
    """
    if not paths:
        return text
    return "\n\n".join(([text] if text.strip() else []) + ["\n".join(paths)])


def say(home: Path, thread: str, text: str, token: str, *, herdr: Herdr, token_path: Path) -> str:
    """Type `text` into the thread's terminal and press Enter; the terminal's address.

    Raises ValueError, having sent nothing, without the window's token, with chat off, outside a
    manager's home, for a thread that isn't one or isn't running, and when the terminal won't take it.
    """
    if not attention.panel_ok(token, token_path):
        raise ValueError("only the chat window may type into an agent's terminal, and its token is missing or wrong")
    if not settings.enabled(home):
        raise ValueError("chat is off: [chat] enabled = true in manager.toml turns it on")
    if instance.load(home).kind != "manager":
        raise ValueError(f"{home} is an initiative manager's home; the chat runs from the manager's home")
    words = clean(text)
    agent = target(home, thread, herdr)
    try:
        if threads.is_session(thread):
            spool = instance.place_for(home).hub_dir
            if (
                agent.app == "codex"
                and agent_read.record_path(paths.machine()[1].resolve(), agent.app, agent.cwd, agent.session) is None
            ):
                raise ValueError("the bound Codex conversation has no verified rollout")

            def check(terminal: dict) -> None:
                """Recheck the original binding against hc get immediately before handing text to hc."""
                status = terminal.get("status") or {}
                labels = terminal.get("labels") or {}
                fresh = hub.Agent(
                    agent.id,
                    agent.role,
                    app=status.get("app", ""),
                    cwd=terminal.get("cwd", ""),
                    session=labels.get("cos.session", ""),
                )
                selected = threads.agent_thread(fresh, spool)
                if (
                    terminal.get("address") != agent.id
                    or labels.get("cos") != "1"
                    or selected is None
                    or selected.id != thread
                    or fresh.cwd != agent.cwd
                ):
                    raise ValueError("the agent session changed before sending")

            herdr.send(agent.id, words, timeout=SEND_TIMEOUT, check=check)
        else:
            herdr.send(agent.id, words, timeout=SEND_TIMEOUT)
    except HerdrError as exc:
        raise ValueError(not_taken(thread, str(exc))) from None
    return agent.id


def not_taken(thread: str, error: str) -> str:
    """Why a thread's terminal didn't take the text, from hc's error: a dialog, someone typing, or else."""
    name = thread_name(thread)
    if error.rstrip().endswith("blocked") or ": blocked" in error:
        return f"a dialog opened in {name}'s terminal: answer it there, then send again ({error})"
    if "timed out" in error:
        return (
            f"someone kept typing in {name}'s terminal: hc held your message for over {SEND_TIMEOUT} s "
            f"for their unsent text there. Send or clear it there, then send again"
        )
    return f"{name}'s terminal didn't take the text: {error}"
