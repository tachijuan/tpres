"""Golden frame sequences for M3 transitions and entrance animations.

FR-ANIM-02/03 goldens: every built-in transition is sampled mid-flight
between two deterministic slide renders, and each per-element entrance effect
is sampled at fixed progress values. All sampling is clock-free (pure
functions of progress), so these are deterministic across machines (NFR-05).

Regenerate deliberately with:
``TPRES_UPDATE_GOLDEN=1 .venv/bin/pytest tests/golden``
"""

from __future__ import annotations

import os
from pathlib import Path

from tpres.anim.transitions import ANIMATED_TRANSITIONS, transition_frame
from tpres.deck.model import AnimSpec, Element, ElementKind, Slide
from tpres.deck.parser import parse_text
from tpres.present.session import Session
from tpres.render.slide import RenderOptions, SlideRenderer

GOLDEN_DIR = Path(__file__).parent
UPDATE = os.environ.get("TPRES_UPDATE_GOLDEN") == "1"

# Two placed headings (left + right) so every transition — wipe sweeps,
# slides, fades — shows both A and B content in its mid-frames.
SLIDE_A = """---
title: Golden Anim
---

<!-- tpres x=4 y=20 w=42 h=30 -->

# alpha-left

<!-- tpres x=54 y=20 w=42 h=30 -->

# alpha-right
"""

SLIDE_B = """---
title: Golden Anim
---

<!-- tpres x=4 y=20 w=42 h=30 -->

# beta-left

<!-- tpres x=54 y=20 w=42 h=30 -->

# beta-right
"""

ANIM_DECK = """---
title: Golden Anim
---

<!-- tpres anim=fade-in dur=400 -->

# Fading fragment

<!-- tpres anim=slide-in dur=400 -->

# Sliding fragment

<!-- tpres anim=typewriter dur=400 -->

# Typing fragment
"""

SAMPLES = (0.25, 0.5, 0.75)
WIDTH, HEIGHT = 60, 16


def _check(name: str, content: str) -> None:
    path = GOLDEN_DIR / f"M3_{name}.txt"
    if UPDATE or not path.exists():
        path.write_text(content, encoding="utf-8")
        return
    expected = path.read_text(encoding="utf-8")
    assert content == expected, f"golden mismatch for {name}; regenerate with TPRES_UPDATE_GOLDEN=1"


def _canvases() -> tuple:
    renderer = SlideRenderer(WIDTH, HEIGHT, RenderOptions())
    deck_a = parse_text(SLIDE_A, file="a.md")
    deck_b = parse_text(SLIDE_B, file="b.md")
    return (
        renderer.render(deck_a, deck_a.slides[0], 0),
        renderer.render(deck_b, deck_b.slides[0], 0),
    )


def test_golden_transition_sequences() -> None:
    """One golden per built-in transition: frames at 25/50/75% progress."""
    a, b = _canvases()
    for name in sorted(ANIMATED_TRANSITIONS):
        frames = [f"t={t}\n" + transition_frame(name, a, b, t).text_grid() for t in SAMPLES]
        _check(f"transition_{name}", "\n\x1b[2J===FRAME===\n".join(frames))


def test_golden_entrance_animations() -> None:
    """Per-element entrance effects sampled at fixed progress (FR-ANIM-03)."""
    renderer = SlideRenderer(WIDTH, HEIGHT, RenderOptions())
    deck = parse_text(ANIM_DECK, file="anim.md")
    slide = deck.slides[0]
    names = [el.anim.name for el in slide.elements if el.anim]
    assert names == ["fade-in", "slide-in", "typewriter"]
    for effect_index, effect in enumerate(names):
        frames = []
        for t in SAMPLES:
            reveals = {i: (t if i == effect_index else 1.0) for i in range(len(slide.elements))}
            canvas = renderer.render_anim(deck, slide, 0, reveals=reveals)
            frames.append(f"{effect} t={t}\n" + canvas.text_grid())
        _check(f"entrance_{effect}", "\n\x1b[2J===FRAME===\n".join(frames))


def test_golden_session_transition_frames() -> None:
    """Session-driven fade frames (fake clock) between two real slides."""

    class FakeClock:
        def __init__(self) -> None:
            self.value = 1000.0

        def __call__(self) -> float:
            return self.value

    clock = FakeClock()
    body = SLIDE_B.split("---\n", 2)[-1]
    deck = parse_text(
        SLIDE_A + "\n---\n\n<!-- tpres transition=fade dur=400 -->\n\n" + body,
        file="sess.md",
    )
    session = Session(deck, width=WIDTH, height=HEIGHT, clock=clock)
    session.feed_key("n")
    frames = []
    for _ in range(1, 4):
        clock.value += 100.0
        frames.append(session.current_canvas().text_grid())
    _check("session_fade", "\n\x1b[2J===FRAME===\n".join(frames))


def test_golden_slide_in_uses_moved_content() -> None:
    """Sanity: slide-in goldens actually differ from the static render."""
    renderer = SlideRenderer(WIDTH, HEIGHT, RenderOptions())
    element = Element(kind=ElementKind.TEXT, text="Moving", level=1, anim=AnimSpec(name="slide-in"))
    slide = Slide(elements=[element])
    deck = parse_text("base\n", file="base.md")
    deck.slides.append(slide)
    static = renderer.render(deck, slide, 1).text_grid()
    moving = renderer.render_anim(deck, slide, 1, reveals={0: 0.5}).text_grid()
    assert static != moving
