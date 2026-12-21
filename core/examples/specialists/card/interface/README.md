# Card interface

Provide `brand/brand.toml` with `name` and `greeting`. Put each key on its own line
and use double-quoted strings with JSON escapes. Blank lines and full-line comments
are fine. `greeting` is the word or phrase just before the recipient's name.
See `sample/brand/brand.toml` for an example.

Optionally provide `docs/voice.md` for advice on the tone of the card. The check
renders a sample card from the greeting and name without writing to the interface.

The class's `set-up-card` skill writes these for a home: **Set up** in the window's
Specialists list, or `open_agent(initiative, specialist="card", setup=true)`.
