"""Golden frame sequences for M4 Magic Move (FR-ANIM-04/05).

A two-slide deck with a shared ``id`` moves a heading between percent rects
while an unmatched element fades out and another fades in. Frames are pure
functions of progress (no clock), so these goldens are deterministic across
machines (NFR-05).

Regenerate deliberately with:
``TPRES_UPDATE_GOLDEN=1 .venv/bin/pytest tests/golden``
"""

from __future__ import annotations

import os
from pathlib import Path

from tpres.anim.morph import match_slides, morph_frame
from tpres.deck.parser import parse_text
from tpres.present.session import Session
from tpres.render.slide import RenderOptions, SlideRenderer

GOLDEN_DIR = Path(__file__).parent
UPDATE = os.environ.get("TPRES_UPDATE_GOLDEN") == "1"

# Slide A: one placed heading (id=hero) + one flow paragraph.
MORPH_A = """---
title: Golden Morph
---

<!-- tpres id=hero x=4 y=15 w=60 h=25 -->

# Moving heading

flowing paragraph text
"""

# Slide B: the same id at a new position with new text; the paragraph is
# replaced by a second placed heading (unmatched → fade out/in).
MORPH_B = """---
title: Golden Morph
---

<!-- tpres id=hero x=30 y=45 w=60 h=25 -->

# Moved heading

<!-- tpres x=50 y=5 w=40 h=15 -->

# New heading
"""

SAMPLES = (0.25, 0.5, 0.75)
WIDTH, HEIGHT = 60, 16


def _check(name: str, content: str) -> None:
    path = GOLDEN_DIR / f"M4_{name}.txt"
    if UPDATE or not path.exists():
        path.write_text(content, encoding="utf-8")
        return
    expected = path.read_text(encoding="utf-8")
    assert content == expected, f"golden mismatch for {name}; regenerate with TPRES_UPDATE_GOLDEN=1"


def test_golden_morph_frames() -> None:
    """Pure morph frames: id-matched move + unmatched fade in/out."""
    deck = parse_text(MORPH_A + "\n---\n\n" + MORPH_B.split("---\n", 2)[-1], file="morph.md")
    slide_a, slide_b = deck.slides[0], deck.slides[1]
    match = match_slides(slide_a, slide_b)
    assert len(match.pairs) == 1 and match.pairs[0].method == "id"
    renderer = SlideRenderer(WIDTH, HEIGHT, RenderOptions())
    placements_a = renderer.placements(deck, slide_a)
    placements_b = renderer.placements(deck, slide_b)
    canvas_a = renderer.render(deck, slide_a, 0)
    canvas_b = renderer.render(deck, slide_b, 1)
    frames = []
    for t in SAMPLES:
        frame = morph_frame(canvas_a, canvas_b, placements_a, placements_b, match, t)
        frames.append(f"t={t}\n" + frame.text_grid())
    _check("morph_move", "\n\x1b[2J===FRAME===\n".join(frames))


def test_golden_session_morph_frames() -> None:
    """Session-driven morph frames (fake clock): FR-ANIM-05 wiring."""

    class FakeClock:
        def __init__(self) -> None:
            self.value = 1000.0

        def __call__(self) -> float:
            return self.value

    clock = FakeClock()
    body = MORPH_B.split("---\n", 2)[-1]
    deck = parse_text(
        MORPH_A + "\n---\n\n<!-- tpres transition=morph dur=400 -->\n\n" + body,
        file="sess-morph.md",
    )
    session = Session(deck, width=WIDTH, height=HEIGHT, clock=clock)
    session.feed_key("n")
    frames = []
    for _ in range(1, 4):
        clock.value += 100.0
        frames.append(session.current_canvas().text_grid())
    _check("session_morph", "\n\x1b[2J===FRAME===\n".join(frames))
