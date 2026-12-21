"""Golden-frame tests for the canvas pipeline (FR-RENDER-06/07, NFR-05).

Goldens live in tests/golden/. Regenerate deliberately with:
``TPRES_UPDATE_GOLDEN=1 .venv/bin/pytest tests/golden``
"""

from __future__ import annotations

import os
from pathlib import Path

from tpres.canvas.canvas import Canvas
from tpres.canvas.cell import TextStyle
from tpres.deck.parser import parse_text
from tpres.present.session import Session
from tpres.render.slide import RenderOptions

GOLDEN_DIR = Path(__file__).parent
UPDATE = os.environ.get("TPRES_UPDATE_GOLDEN") == "1"

GOLDEN_DECK = """---
title: Golden Deck
style: default
---

<!-- tpres layout=title -->
# Golden

A deterministic slide

---

## Content

- one
- two

```python
def f():
    return 1
```

<!-- tpres id:hero x=10 y=60 w=50 h=30 -->
![pic](pic.png)
"""


def _check(name: str, content: str) -> None:
    path = GOLDEN_DIR / f"M1_{name}.txt"
    if UPDATE or not path.exists():
        path.write_text(content, encoding="utf-8")
        return
    expected = path.read_text(encoding="utf-8")
    assert content == expected, f"golden mismatch for {name}; regenerate with TPRES_UPDATE_GOLDEN=1"


def _render_session() -> Session:
    deck = parse_text(GOLDEN_DECK, file="golden.md")
    return Session(deck, style_name=deck.style, render_options=RenderOptions())


def test_golden_slide_frames() -> None:
    session = _render_session()
    frames = []
    for index in range(len(session.deck.slides)):
        session.index = index
        frames.append(session.current_canvas().text_grid())
    _check("slide_frames", "\n\x1b[2J===FRAME===\n".join(frames))


def test_golden_render_bytes() -> None:
    session = _render_session()
    canvas = session.current_canvas()
    _check("render_bytes", canvas.render().decode("utf-8", errors="replace"))


def test_golden_diff_bytes() -> None:
    session = _render_session()
    first = session.current_canvas()
    second = first.copy()
    second.blit_text("MUTATED", 5, 5, TextStyle(fg=(255, 0, 0)))
    _check("diff_bytes", second.diff(first).decode("utf-8", errors="replace"))


def test_golden_canvas_fill() -> None:
    canvas = Canvas(20, 5, bg=(10, 20, 30))
    canvas.fill("·", TextStyle(fg=(200, 100, 50)))
    canvas.blit_text(
        "hello",
        2,
        2,
        TextStyle(
            fg=(0, 255, 0), attrs=__import__("tpres.canvas.cell", fromlist=["Attrs"]).Attrs.BOLD
        ),
    )
    _check("fill", canvas.render().decode("utf-8", errors="replace"))


def test_diff_is_single_batched_write() -> None:
    """FR-RENDER-07: diff() returns one bytes object (one terminal write)."""
    session = _render_session()
    first = session.current_canvas()
    second = first.copy()
    second.blit_text("X", 0, 0)
    diff = second.diff(first)
    assert isinstance(diff, bytes)
    assert diff  # non-empty: something changed
