---
name: write-card
description: Make a plain-text greeting card from a job brief.
---

Read the brief. Use `to` as the recipient and `message` as the path to the text.
Read `docs/voice.md` in the interface if it exists. Run `make-card --interface DIR
--job DIR --to NAME --message FILE` with the interface and job directories from
the brief. Report `out/card.txt` in the job directory. Do not send it.
