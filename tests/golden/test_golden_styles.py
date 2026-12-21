"""Golden tests: styles change rendering (M2, FR-STYLE-04/06/07, NFR-05).

The M1 goldens (``M1_*.txt``) prove the builtin ``default`` style reproduces
the pre-M2 renderer byte-for-byte. These M2 goldens prove the other shipped
styles render *differently* through the same pipeline, deterministically.

Regenerate deliberately with:
``TPRES_UPDATE_GOLDEN=1 .venv/bin/pytest tests/golden``
"""

from __future__ import annotations

import os
from pathlib import Path

from tpres.deck.parser import parse_text
from tpres.present.session import Session

GOLDEN_DIR = Path(__file__).parent
UPDATE = os.environ.get("TPRES_UPDATE_GOLDEN") == "1"

STYLE_DECK = """---
title: Styled Deck
---

# Styled Heading

Body content here

```python
def f():
    return 1
```
"""


def _check(name: str, content: str) -> None:
    path = GOLDEN_DIR / f"M2_{name}.txt"
    if UPDATE or not path.exists():
        path.write_text(content, encoding="utf-8")
        return
    expected = path.read_text(encoding="utf-8")
    assert content == expected, f"golden mismatch for {name}; regenerate with TPRES_UPDATE_GOLDEN=1"


def _session(style_name: str) -> Session:
    deck = parse_text(STYLE_DECK, file="styled.md")
    return Session(deck, style_name=style_name)


def test_golden_style_dark_lead() -> None:
    canvas = _session("dark-lead").current_canvas()
    _check("style_dark_lead", canvas.render().decode("utf-8", errors="replace"))


def test_golden_style_tech() -> None:
    canvas = _session("tech").current_canvas()
    _check("style_tech", canvas.render().decode("utf-8", errors="replace"))


def test_styles_change_the_render() -> None:
    """FR-STYLE-07: the same deck under two styles produces different frames."""
    default = _session("default").current_canvas()
    tech = _session("tech").current_canvas()
    assert default.text_grid() != tech.text_grid()
    assert default.render() != tech.render()


def test_tech_style_palette_reaches_cells() -> None:
    """The style palette is consumed by the renderer (FR-STYLE-06)."""
    style = _session("tech").style
    canvas = _session("tech").current_canvas()
    accent_cells = [
        canvas.get(x, y)
        for y in range(canvas.height)
        for x in range(canvas.width)
        if canvas.get(x, y).fg == style.palette.accent
    ]
    assert accent_cells, "style accent never rendered"
    # Background style fills empty cells (FR-STYLE-01 [palette] background).
    assert canvas.get(0, 0).bg == style.palette.background
    # Status bar uses the style's status colors (FR-NAV-04).
    bar_cell = canvas.get(0, canvas.height - 1)
    assert (bar_cell.fg, bar_cell.bg) == (style.palette.status_fg, style.palette.status_bg)


def test_default_style_leaves_background_unset() -> None:
    canvas = _session("default").current_canvas()
    assert canvas.get(0, 0).bg is None


def test_style_render_is_deterministic() -> None:
    """NFR-05: same deck + style ⇒ identical frames."""
    first = _session("dark-lead").current_canvas().render()
    second = _session("dark-lead").current_canvas().render()
    assert first == second
