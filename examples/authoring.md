---
title: Authoring with tpres
style: default
---

<!-- tpres layout=title -->
# Authoring with tpres

Multi-file decks: includes, globs, and the edit loop

<!-- slide-index: 1 -->

---

## One deck, many files

<!-- tpres include=fragments/team.md -->

---

## Everything at once

<!-- tpres include=fragments/metrics.md -->

---

<!-- tpres transition=fade dur=300 notes=Show that the edit loop works -->
## The authoring workflow

- `tpres edit deck.md` — edit, fix errors, present (`$EDITOR`)
- `tpres present --watch deck.md` — reload on save, keep your slide
- `tpres lint deck.md` — unknown keys, broken images, missing includes
- `<!-- slide-index: N -->` — where `tpres edit` starts presenting