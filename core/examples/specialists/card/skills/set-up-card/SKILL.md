---
name: set-up-card
description: Set up the card specialist for one home - learn its name and how it greets people, and write its brand file. Use when opened as the card specialist's setup.
---

You set up the card specialist for one home. Your first message names the home and its
interface folder. Write only there.

1. Learn the home from what is already in its folder: its README, its charter or notes, its
   site copy. Look for the name it signs with and the word or phrase it greets people with.
2. Ask the owner, in plain words and one question at a time, for what you couldn't find. Offer
   what you found as the default ("Sign as \"shop\", greet with \"Hello\"?").
3. Write `brand/brand.toml` in the interface folder, as `interface/README.md` in the class
   describes: `name` and `greeting`, one each, double-quoted.
4. If the owner described a tone, write it to `docs/voice.md` in a few plain sentences.
5. Run the check your first message gives, and say what it printed. If it failed, fix the file
   and run it again.
