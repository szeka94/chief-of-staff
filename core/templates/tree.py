"""The install's signals/tree.py: start by sending everything to the manager."""

from __future__ import annotations

from bus.tree import Route

ROOT = Route(("manager",))

# To sort events by their initiative fact, replace ROOT with a Pick:
# from bus.tree import Drop, Pick, Rule
#
# SHOP = Rule(
#     "routine",
#     lambda r: r.kind == "routine_check",
#     yes=Drop("routine shop check"),  # An urgent event is never dropped.
#     no=Route(("im.shop", "manager")),
# )
# ROOT = Pick(
#     "initiative",
#     lambda r: str(r.facts.get("initiative", "")),
#     {"shop": SHOP, "blog": Route(("im.blog", "manager")), "acme": Route(("manager",))},
# )
