"""Unit tests for the cell canvas (FR-RENDER-01,02,06,07)."""

from __future__ import annotations

import pytest

from tpres.canvas.canvas import Canvas
from tpres.canvas.cell import Attrs, TextStyle, blend


class TestCellAndStyle:
    def test_sgr_truecolor(self) -> None:
        style = TextStyle(fg=(255, 128, 0), attrs=Attrs.BOLD)
        assert style.sgr() == "\x1b[0;1;38;2;255;128;0m"  # leading 0 = SGR reset

    def test_sgr_256_degrade(self) -> None:
        style = TextStyle(fg=(255, 0, 0), truecolor=False)
        assert "38;5;" in style.sgr()

    def test_blend_full_and_partial(self) -> None:
        assert blend(None, (10, 20, 30), 1.0, (0, 0, 0)) == (10, 20, 30)
        mid = blend((0, 0, 0), (100, 100, 100), 0.5, (0, 0, 0))
        assert mid == (50, 50, 50)
        assert blend((10, 10, 10), (200, 0, 0), 0.0, (0, 0, 0)) == (10, 10, 10)


class TestCanvasBasics:
    def test_size_and_bounds(self) -> None:
        canvas = Canvas(10, 5)
        assert canvas.width == 10 and canvas.height == 5
        assert canvas.in_bounds(9, 4)
        assert not canvas.in_bounds(10, 0)
        with pytest.raises(ValueError):
            Canvas(0, 5)

    def test_fill_and_get(self) -> None:
        canvas = Canvas(4, 2, bg=(1, 2, 3))
        canvas.fill("#", TextStyle(fg=(9, 9, 9)))
        assert all(canvas.get(x, y).char == "#" for x in range(4) for y in range(2))
        assert canvas.get(0, 0).fg == (9, 9, 9)

    def test_blit_text_clips(self) -> None:
        canvas = Canvas(5, 2)
        rect = canvas.blit_text("abcdefgh", 3, 0)
        assert rect.w == 2  # clipped at the right edge
        assert canvas.get(3, 0).char == "a"
        assert canvas.get(4, 0).char == "b"
        assert canvas.get(0, 0).char == " "

    def test_blit_text_out_of_bounds_noop(self) -> None:
        canvas = Canvas(5, 2)
        rect = canvas.blit_text("hi", 10, 20)
        assert rect.w == 0
        assert canvas.text_grid().strip(" \n") == ""

    def test_blit_lines(self) -> None:
        canvas = Canvas(10, 4)
        canvas.blit_lines(["ab", "cd"], 1, 1)
        grid = canvas.text_grid().splitlines()
        assert grid[1] == " ab       "
        assert grid[2] == " cd       "

    def test_blit_box(self) -> None:
        canvas = Canvas(10, 5)
        canvas.blit_box(0, 0, 8, 4, title="hi")
        grid = canvas.text_grid().splitlines()
        assert grid[0].startswith("╭─ hi ")
        assert "│" in grid[1][:1]
        assert grid[3].startswith("╰")

    def test_opacity_blends_toward_background(self) -> None:
        canvas = Canvas(5, 1, bg=(0, 0, 0))
        canvas.fill(" ", TextStyle(bg=(0, 0, 0)))
        canvas.blit_text("A", 0, 0, TextStyle(fg=(200, 200, 200)), opacity=0.5)
        assert canvas.get(0, 0).fg == (100, 100, 100)

    def test_copy_is_independent(self) -> None:
        canvas = Canvas(3, 1)
        canvas.blit_text("abc", 0, 0)
        clone = canvas.copy()
        clone.blit_text("xyz", 0, 0)
        assert canvas.text_grid() == "abc"
        assert clone.text_grid() == "xyz"


class TestRenderAndDiff:
    def test_render_starts_with_erase_and_is_deterministic(self) -> None:
        canvas = Canvas(8, 2)
        canvas.blit_text("hello", 0, 0, TextStyle(fg=(1, 2, 3)))
        first = canvas.render()
        # ESC[2J first: inline images persist across cell writes, so every
        # repaint erases the screen before drawing (field report, v0.1.5).
        assert first.startswith(b"\x1b[2J\x1b[H")
        assert b"38;2;1;2;3" in first
        assert canvas.render() == first  # NFR-05 determinism

    def test_diff_identical_canvases_is_empty(self) -> None:
        canvas = Canvas(8, 2)
        canvas.blit_text("hello", 0, 0)
        assert canvas.diff(canvas.copy()) == b""

    def test_diff_contains_only_changed_cells(self) -> None:
        prev = Canvas(10, 2)
        prev.blit_text("aaaaaaaaaa", 0, 0)
        curr = prev.copy()
        curr.blit_text("B", 5, 0, TextStyle(fg=(7, 7, 7)))
        diff = curr.diff(prev)
        assert diff  # non-empty
        assert b"\x1b[1;6H" in diff  # cursor moved to row 1 col 6
        assert diff.count(b"B") == 1
        # Untouched cells are not emitted: only one character payload.
        payload = diff.split(b"\x1b[", 1)
        assert sum(1 for part in payload if b"a" in part) <= 1

    def test_diff_on_size_mismatch_is_full_render(self) -> None:
        a = Canvas(4, 2)
        b = Canvas(6, 2)
        assert b.diff(a) == b.render()

    def test_render_reset_trailing(self) -> None:
        canvas = Canvas(3, 1)
        canvas.blit_text("x", 0, 0, TextStyle(fg=(1, 1, 1)))
        assert canvas.render().endswith(b"\x1b[0m")

    def test_text_grid_shape(self) -> None:
        canvas = Canvas(4, 2)
        grid = canvas.text_grid()
        assert len(grid.splitlines()) == 2
        assert all(len(line) == 4 for line in grid.splitlines())
