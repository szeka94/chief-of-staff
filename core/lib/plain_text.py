"""Text from an agent, for one line that a manager reads."""


def shown(text: str) -> str:
    """The text with what doesn't show, or turns the rest round, written out."""
    return "".join(c if c.isprintable() else ascii(c)[1:-1] for c in text)
