"""Check the card interface by rendering a sample outside the class and interface."""

from __future__ import annotations

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory


def read_brand(source: Path) -> tuple[str, str]:
    """Read the name and greeting from the example's two-key TOML subset."""
    brand: dict[str, str] = {}
    for raw in source.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        key, _, text = line.partition("=")
        key = key.strip()
        if key not in {"name", "greeting"} or key in brand:
            raise ValueError("brand/brand.toml: use name and greeting once each")
        value = json.loads(text.strip())
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"brand/brand.toml: {key} must be non-empty quoted text")
        brand[key] = value
    if brand.keys() != {"name", "greeting"}:
        raise ValueError("brand/brand.toml: name and greeting are required")
    return brand["name"], brand["greeting"]


def write_card(interface: Path, destination: Path, *, recipient: str, message: str) -> None:
    """Render one card to the requested file without changing the interface."""
    name, greeting = read_brand(interface / "brand" / "brand.toml")
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(f"{greeting} {recipient},\n\n{message.strip()}\n\n{name}\n", encoding="utf-8")


def main() -> None:
    """Render a sample card using the interface supplied by the check runner."""
    interface = Path(os.environ["COS_INTERFACE"])
    with TemporaryDirectory() as directory:
        write_card(interface, Path(directory) / "card.txt", recipient="Ann", message="Have a good day!")


if __name__ == "__main__":
    main()
