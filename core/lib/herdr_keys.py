"""A Herdr mod's own keys.json, merged into the owner's.

The chat's mods (core/lib/chat/install.py) and the Initiatives list (core/lib/sidebar.py) bring
keys this way. Sections and keys are added; a key the owner already binds in that section is never
replaced.
"""

from __future__ import annotations

import json
from pathlib import Path


def merge_keys(keys: Path, extra: Path) -> list[str]:
    """Add a mod's keys.json to Herdr's: its sections and keys, never replacing one already bound.

    What was added ("section key"). Nothing when the mod has none; a keys.json that isn't JSON is
    left alone (ValueError).
    """
    if not extra.is_file():
        return []
    wanted = json.loads(extra.read_text(encoding="utf-8"))
    try:
        have = json.loads(keys.read_text(encoding="utf-8")) if keys.is_file() else {}
    except ValueError:
        raise ValueError(f"{keys} isn't JSON: its keys were left alone") from None
    added = []
    for section, bindings in wanted.items():
        table = have.setdefault(section, {})
        if not isinstance(table, dict) or not isinstance(bindings, dict):
            continue
        for key, action in bindings.items():
            if key not in table:
                table[key] = action
                added.append(f"{section} {key}")
    if added:
        tmp = keys.with_name(f".{keys.name}.tmp")
        tmp.write_text(json.dumps(have, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        tmp.replace(keys)
    return added
