"""Unit tests for the modal overlay layers (FR-NAV-01, M10)."""

from __future__ import annotations

from tpres.canvas.canvas import Canvas
from tpres.present.keymap import help_rows
from tpres.present.overlays import (
    BOX_H,
    BOX_W,
    SlideListEntry,
    SlideListState,
    blit_canvas,
    draw_help,
    draw_notes,
    draw_slide_list,
    slide_list_geometry,
)
from tpres.style.loader import load_style

STYLE = load_style("default")


def make_entries(count: int) -> list[SlideListEntry]:
    return [SlideListEntry(index=i, title=f"Slide {i + 1}") for i in range(count)]


class TestHelpOverlay:
    def test_shows_every_binding_when_it_fits(self) -> None:
        canvas = Canvas(80, 30)
        draw_help(canvas, STYLE)
        grid = canvas.text_grid()
        for _keys, description in help_rows():
            assert description in grid, f"missing binding row: {description}"
        assert "tpres keys" in grid

    def test_overflow_hint_on_small_canvas(self) -> None:
        canvas = Canvas(60, 10)
        draw_help(canvas, STYLE)
        grid = canvas.text_grid()
        rows = help_rows()
        # Some rows must be replaced by the "+N more" hint.
        assert "more" in grid
        shown = sum(1 for _, description in rows if description in grid)
        assert shown < len(rows)

    def test_extremely_small_canvas_does_not_raise(self) -> None:
        draw_help(Canvas(12, 4), STYLE)
        draw_help(Canvas(4, 2), STYLE)


class TestSlideList:
    def test_geometry_fits_canvas(self) -> None:
        cols, rows = slide_list_geometry(80, 24)
        assert cols >= 1 and rows >= 1
        assert cols * (BOX_W + 2) <= 80 + 2
        assert rows * (BOX_H + 1) <= 24 + 2

    def test_draws_titles_and_selection(self) -> None:
        state = SlideListState(entries=make_entries(4))
        canvas = Canvas(80, 24)
        draw_slide_list(canvas, state, STYLE)
        grid = canvas.text_grid()
        assert "Slide 1" in grid
        assert "1/4" in grid  # position marker of the selected entry
        assert "▶" in grid

    def test_selection_moves_and_pages(self) -> None:
        state = SlideListState(entries=make_entries(10))
        state.move(+1)
        assert state.pos == 1
        state.move(-5)
        assert state.pos == 0  # clamped
        state.move(+99)
        assert state.pos == 9  # clamped to the last entry
        state.pos = 0
        canvas = Canvas(80, 24)
        cols, rows = slide_list_geometry(80, 24)
        state.pos = cols * rows  # second page
        draw_slide_list(canvas, state, STYLE)
        grid = canvas.text_grid()
        assert "page 2/" in grid

    def test_jump_to_slide_selects_matching_entry(self) -> None:
        state = SlideListState(entries=make_entries(5))
        state.jump_to_slide(3)
        assert state.pos == 3
        state.jump_to_slide(99)  # not visible: selection unchanged
        assert state.pos == 3

    def test_empty_state_draws_nothing(self) -> None:
        canvas = Canvas(40, 12)
        draw_slide_list(canvas, SlideListState(), STYLE)
        assert set(canvas.text_grid()) <= {" ", "\n"}

    def test_mini_renders_are_blitted(self) -> None:
        mini = Canvas(BOX_W - 4, BOX_H - 3)
        mini.blit_text("HELLO", 0, 0)
        state = SlideListState(entries=[SlideListEntry(index=0, title="T", mini=mini)])
        canvas = Canvas(80, 24)
        draw_slide_list(canvas, state, STYLE)
        assert "HELLO" in canvas.text_grid()


class TestNotesOverlay:
    def test_shows_notes_text(self) -> None:
        canvas = Canvas(80, 24)
        draw_notes(canvas, "Remember to demo the ink layer.", STYLE)
        grid = canvas.text_grid()
        assert "speaker notes" in grid
        assert "ink layer" in grid

    def test_empty_notes_placeholder(self) -> None:
        canvas = Canvas(80, 24)
        draw_notes(canvas, "", STYLE)
        assert "no speaker notes" in canvas.text_grid()

    def test_long_notes_wrap_and_truncate(self) -> None:
        canvas = Canvas(60, 12)
        draw_notes(canvas, "word " * 200, STYLE)
        grid = canvas.text_grid()
        assert "more lines" in grid  # overflow hint
        assert grid.count("\n") == canvas.height - 1  # stays inside the canvas

    def test_tiny_canvas_does_not_raise(self) -> None:
        draw_notes(Canvas(10, 3), "text", STYLE)


class TestBlitCanvas:
    def test_blit_clips_to_destination(self) -> None:
        src = Canvas(10, 10)
        for row in range(6):
            src.blit_text(f"row{row}xxxx", 0, row)
        dst = Canvas(6, 4)
        blit_canvas(dst, src, 0, 0)
        lines = dst.text_grid().splitlines()
        assert lines[0] == "row0xx"  # clipped to the destination width
        assert lines[3] == "row3xx"
        assert len(lines) == 4  # clipped to the destination height

    def test_blit_offset(self) -> None:
        src = Canvas(4, 2)
        src.blit_text("AB", 0, 0)
        dst = Canvas(10, 10)
        blit_canvas(dst, src, 3, 2)
        assert "AB" in dst.text_grid().splitlines()[2][3:5]


def test_pointer_color_is_the_style_accent() -> None:
    from tpres.present.overlays import pointer_color

    assert pointer_color(STYLE) == STYLE.palette.accent
