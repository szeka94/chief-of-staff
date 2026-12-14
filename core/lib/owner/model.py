"""Owner fields and the roles that receive them."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Union

Profile = dict[str, Union[str, list[str]]]
EVERYONE = ("name", "language", "timezone")
MANAGERS = ("company", "tools")
FIELDS = (*EVERYONE, *MANAGERS)
_MANAGER_ROLES = ("manager", "initiative-manager")
ROLES = (*_MANAGER_ROLES, "agent", "ticket-agent", "other", "specialist")


def profile_fields(data: Mapping[str, object]) -> Profile:
    """Validate the profile's supported fields and trim surrounding whitespace."""
    return {key: _field(key, value) for key, value in data.items()}


def _line(value: object) -> str:
    if not isinstance(value, str):
        raise TypeError("expected text")
    if value.strip().splitlines() not in ([], [value.strip()]):
        raise ValueError("expected a single line of text")
    return value.strip()


def _field(key: str, value: object) -> str | list[str]:
    if key not in FIELDS:
        raise ValueError(f"unknown owner field: {key}")
    if key != "tools":
        return _line(value)
    if not isinstance(value, list):
        raise TypeError("tools must be an array of strings")
    return list(dict.fromkeys(tool for item in value if (tool := _line(item))))


def visible_fields(profile: Profile, role: str | None) -> Profile:
    """Expose private fields only to the manager and initiative managers."""
    keys = FIELDS if role in _MANAGER_ROLES else EVERYONE
    return {key: profile[key] for key in keys if key in profile}
