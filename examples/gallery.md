---
title: tpres Feature Gallery
style: default
size: 80x24
---

<!-- tpres layout=title -->
# tpres Feature Gallery

Every feature in one deck — lint me: `tpres lint examples/gallery.md`

<!-- slide-index: 1 -->

---

<!-- tpres transition=fade dur=300 -->
## Text styling (FR-PARSE-07)

**Bold**, *italic*, `inline code`, and [links](https://example.com) render
with standard markdown semantics.

- Unordered lists work
- With `nested` formatting
  - And continuation lines

1. Ordered lists too
2. Just works

---

<!-- tpres transition=slide-left dur=400 -->
## Code highlighting (FR-RENDER-09)

```python
def present(deck: str) -> None:
    """Fenced code is syntax-highlighted when a highlighter is available."""
    with Session(parse_deck(deck)) as session:
        session.run()
```

Plain fences without a language stay monochrome.

---

<!-- tpres transition=wipe dur=300 -->
## Animation fragments (FR-ANIM-03)

Press `N` to reveal each fragment in sequence.

<!-- tpres anim=fade-in delay=0 -->
First: fades in.

<!-- tpres anim=slide-in dur=300 delay=100 -->
Second: slides in from the left.

<!-- tpres anim=typewriter dur=800 delay=100 -->
Third: types out, character by character.

---

<!-- tpres transition=morph dur=500 -->
## Magic Move (FR-ANIM-04)

<!-- tpres id=hero anim=fade-in x=10 y=20 w=60 -->
The hero element below moves and resizes between slides.

---

<!-- tpres transition=morph dur=500 -->
## Magic Move, continued

<!-- tpres id=hero x=45 y=55 w=40 h=20 -->
The hero element below moves and resizes between slides.

---

<!-- tpres transition=black dur=200 -->
## Images (FR-RENDER-05)

<!-- tpres id=art w=40 fit=contain -->
![gallery asset](assets/tpres-demo.png)

Sizing and fit are directive-driven; without directives an image is
centered, aspect-preserved, and clamped to the slide.

---

<!-- tpres transition=white dur=200 -->
## Diagrams (FR-DIAGRAM-*)

Diagram fences route through the plugin registry; a missing backend
degrades to a named placeholder, never a crash (FR-DIAGRAM-05).

```mermaid
flowchart LR
  md[markdown] --> tpres[tpres] --> terminal[terminal]
```

```latex
e^{i\pi} + 1 = 0
```

---

<!-- tpres transition=tte:matrix dur=600 -->
## TTE transitions (FR-ANIM-06)

Any installed TerminalTextEffects effect works as a transition.

---

<!-- tpres transition=cut notes=This slide is skipped by N/P but reachable by typing 9+Enter -->
<!-- tpres skip -->
## Skipped slide (FR-NAV-03)

`skip` slides leave next/prev navigation and the slide list, but a direct
number jump still reaches them.

---

## Wrap-up

- `tpres present examples/gallery.md` — watch it run
- `tpres export examples/gallery.md -o gallery.cast` — record it
- `tpres play gallery.cast` — review it
- `tpres lint examples/*.md` — keep decks healthy