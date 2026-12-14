"""Put connect reminders into the manager's existing ask queue."""

from __future__ import annotations

import re
from hashlib import sha256
from importlib import import_module
from pathlib import Path

_MAX_TOOL_SLUG = 56  # 64 characters less the connect- prefix.


def connect_asks(home: Path, tools: list[str], day: str) -> None:
    """Keep one install ask per daily tool without reopening past answers."""
    asks = import_module("asks")
    for tool in tools:
        slug = "-".join(re.findall(r"[a-z0-9]+", tool.lower()))
        # Preserve short, simple ids. Other names get an identity that cannot change with list order.
        if slug != tool.lower() or not 0 < len(slug) <= _MAX_TOOL_SLUG:
            slug = f"{slug[:39]}-{sha256(tool.lower().encode()).hexdigest()[:12]}".lstrip("-")
        ident = f"connect-{slug}"
        if not asks.exists(home, ident):
            asks.save(
                home,
                asks.new(
                    f"Connect {tool}?",
                    "Connect it when you want the manager to watch it.",
                    f"The source for {tool} in sources/",
                    origin="install",
                    ask_id=ident,
                    on=day,
                ),
            )
