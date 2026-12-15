"""Made-up shop routes for exercising the bus tools."""

from __future__ import annotations

from bus.tree import Drop, Lookup, Pick, Route

SHOP = Lookup("books", "in_books", {"yes": Drop("already in books"), "no": Route(("im.shop", "manager"))})
ROOT = Pick("initiative", lambda r: str(r.facts.get("initiative", "")), {"shop": SHOP})
