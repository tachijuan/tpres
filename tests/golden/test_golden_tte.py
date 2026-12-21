"""Golden frame sequences for M6 TTE integration (FR-ANIM-06).

Three deterministic layers are captured:

1. pure ``tte_transition_frame`` compositing between two slide renders,
2. session-driven ``transition=tte:matrix`` frames on a fake clock,
3. ``anim=tte:matrix`` entrance overlays via ``render_anim``.

Determinism (NFR-05) comes from the adapter's fixed RNG seed: TTE frames are
a pure function of (effect, text, region, seed), so these goldens hold across
machines and processes.

Regenerate deliberately with:
``TPRES_UPDATE_GOLDEN=1 .venv/bin/pytest tests/golden``
"""

from __future__ import annotations

import os
from pathlib import Path

from tpres.anim.tte import TteAdapter, tte_transition_frame
from tpres.canvas.canvas import Rect
from tpres.deck.parser import parse_text
from tpres.present.session import Session
from tpres.render.slide import RenderOptions, SlideRenderer

GOLDEN_DIR = Path(__file__).parent
UPDATE = os.environ.get("TPRES_UPDATE_GOLDEN") == "1"

# Two placed headings (left + right) so the cross-fade base of the TTE
# transition shows both A and B content in its mid-frames.
SLIDE_A = """---
title: Golden TTE
---

<!-- tpres x=4 y=20 w=42 h=30 -->

# alpha-left

<!-- tpres x=54 y=20 w=42 h=30 -->

# alpha-right
"""

SLIDE_B = """---
title: Golden TTE
---

<!-- tpres x=4 y=20 w=42 h=30 -->

# beta-left

<!-- tpres x=54 y=20 w=42 h=30 -->

# beta-right
"""

TTE_TRANSITION_DECK = (
    SLIDE_A
    + """
---

<!-- tpres transition=tte:matrix dur=400 -->

"""
    + SLIDE_B.split("---\n", 2)[-1]
)

ENTRANCE_DECK = """---
title: Golden TTE
---

<!-- tpres anim=tte:matrix dur=400 -->

# TTE fragment
"""

SAMPLES = (0.25, 0.5, 0.75)
WIDTH, HEIGHT = 60, 16


def _check(name: str, content: str) -> None:
    path = GOLDEN_DIR / f"M6_{name}.txt"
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


def test_golden_tte_transition_frames() -> None:
    """Pure TTE transition frames: cross-fade base + effect overlay (FR-ANIM-06)."""
    a, b = _canvases()
    adapter = TteAdapter()
    run = adapter.drive("tte:matrix", "Golden TTE", WIDTH, HEIGHT - 1)
    assert run is not None
    region = Rect(0, 0, WIDTH, HEIGHT - 1)
    frames = [f"t={t}\n" + tte_transition_frame(a, b, run, t, region).text_grid() for t in SAMPLES]
    _check("transition_tte-matrix", "\n\x1b[2J===FRAME===\n".join(frames))


def test_golden_session_tte_frames() -> None:
    """Session-driven ``transition=tte:matrix`` frames (fake clock)."""

    class FakeClock:
        def __init__(self) -> None:
            self.value = 1000.0

        def __call__(self) -> float:
            return self.value

    clock = FakeClock()
    deck = parse_text(TTE_TRANSITION_DECK, file="sess-tte.md")
    session = Session(deck, width=WIDTH, height=HEIGHT, clock=clock)
    session.feed_key("n")
    frames = []
    for _ in range(1, 4):
        clock.value += 100.0
        frames.append(session.current_canvas().text_grid())
    _check("session_tte", "\n\x1b[2J===FRAME===\n".join(frames))


def test_golden_tte_entrance_frames() -> None:
    """``anim=tte:matrix`` entrance overlays sampled at fixed progress."""
    renderer = SlideRenderer(WIDTH, HEIGHT, RenderOptions())
    deck = parse_text(ENTRANCE_DECK, file="entrance.md")
    slide = deck.slides[0]
    assert slide.elements[0].anim is not None
    frames = []
    for t in SAMPLES:
        canvas = renderer.render_anim(deck, slide, 0, reveals={0: t})
        frames.append(f"tte:matrix t={t}\n" + canvas.text_grid())
    _check("entrance_tte-matrix", "\n\x1b[2J===FRAME===\n".join(frames))


def test_golden_tte_endpoints_exact() -> None:
    """Sanity: the TTE transition goldens are not endpoint copies."""
    a, b = _canvases()
    adapter = TteAdapter()
    run = adapter.drive("tte:matrix", "Golden TTE", WIDTH, HEIGHT - 1)
    assert run is not None
    region = Rect(0, 0, WIDTH, HEIGHT - 1)
    assert tte_transition_frame(a, b, run, 0.0, region).text_grid() == a.text_grid()
    assert tte_transition_frame(a, b, run, 1.0, region).text_grid() == b.text_grid()
    for t in SAMPLES:
        mid = tte_transition_frame(a, b, run, t, region).text_grid()
        assert mid != a.text_grid() and mid != b.text_grid()
