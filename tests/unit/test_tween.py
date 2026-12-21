"""Unit tests for tween primitives (FR-ANIM-02/04 groundwork)."""

from __future__ import annotations

from tpres.anim.tween import crossfade, lerp, lerp_cell, lerp_color, lerp_rgb
from tpres.canvas.canvas import Canvas
from tpres.canvas.cell import Attrs, Cell


class TestLerp:
    def test_endpoints(self) -> None:
        assert lerp(0.0, 10.0, 0.0) == 0.0
        assert lerp(0.0, 10.0, 1.0) == 10.0
        assert lerp(0.0, 10.0, 0.5) == 5.0

    def test_clamped(self) -> None:
        assert lerp(0.0, 10.0, -1.0) == 0.0
        assert lerp(0.0, 10.0, 2.0) == 10.0

    def test_rgb_rounds(self) -> None:
        assert lerp_rgb((0, 0, 0), (100, 200, 250), 0.5) == (50, 100, 125)
        assert lerp_rgb((10, 20, 30), (10, 20, 30), 0.3) == (10, 20, 30)


class TestLerpColor:
    def test_both_none_stays_none(self) -> None:
        assert lerp_color(None, None, 0.5) is None

    def test_fade_from_base(self) -> None:
        assert lerp_color(None, (100, 100, 100), 1.0) == (100, 100, 100)
        assert lerp_color(None, (100, 100, 100), 0.5, base=(0, 0, 0)) == (50, 50, 50)

    def test_fade_to_base(self) -> None:
        assert lerp_color((200, 100, 0), None, 0.5, base=(0, 0, 0)) == (100, 50, 0)


class TestLerpCell:
    def test_endpoints(self) -> None:
        a = Cell(char="A", fg=(255, 0, 0), attrs=Attrs.BOLD)
        b = Cell(char="B", fg=(0, 0, 255))
        assert lerp_cell(a, b, 0.0) == a
        assert lerp_cell(a, b, 1.0) == b

    def test_midpoint_switches_glyph_and_attrs(self) -> None:
        a = Cell(char="A", attrs=Attrs.BOLD)
        b = Cell(char="B", attrs=Attrs.UNDERLINE)
        below = lerp_cell(a, b, 0.49)
        above = lerp_cell(a, b, 0.5)
        assert below.char == "A" and below.attrs == Attrs.BOLD
        assert above.char == "B" and above.attrs == Attrs.UNDERLINE


def _canvas_with(char: str, fg) -> Canvas:
    canvas = Canvas(4, 2)
    for y in range(2):
        for x in range(4):
            canvas.set(x, y, Cell(char=char, fg=fg))
    return canvas


class TestCrossfade:
    def test_endpoints_copy(self) -> None:
        a = _canvas_with("A", (255, 0, 0))
        b = _canvas_with("B", (0, 255, 0))
        assert crossfade(a, b, 0.0).text_grid() == a.text_grid()
        assert crossfade(a, b, 1.0).text_grid() == b.text_grid()
        # Endpoints return copies — mutating them must not touch the inputs.
        out = crossfade(a, b, 1.0)
        out.set(0, 0, Cell(char="X"))
        assert a.get(0, 0).char == "A"

    def test_midpoint_blends_colors(self) -> None:
        a = _canvas_with("A", (200, 0, 0))
        b = _canvas_with("A", (0, 0, 200))
        mid = crossfade(a, b, 0.5)
        assert mid.get(0, 0).fg == (100, 0, 100)

    def test_mismatched_sizes_degrade(self) -> None:
        """NFR-07: mismatched canvases fall back to endpoints, no crash."""
        a = _canvas_with("A", (255, 0, 0))
        b = Canvas(8, 4)
        assert crossfade(a, b, 0.25).text_grid() == a.text_grid()
        assert crossfade(a, b, 0.75).text_grid() == b.text_grid()

    def test_deterministic(self) -> None:
        a = _canvas_with("A", (10, 20, 30))
        b = _canvas_with("B", (240, 200, 100))
        first = crossfade(a, b, 0.37).render()
        second = crossfade(a, b, 0.37).render()
        assert first == second
