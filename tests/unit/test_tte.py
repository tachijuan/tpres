"""Unit tests for the TTE integration adapter (FR-ANIM-06).

Covers: name parsing/resolution, the manual drive (``frame_rate=0``,
``ignore_terminal_dimensions=True``), determinism (NFR-05), run caching,
failure degradation (unknown effect / empty text / degenerate region →
``None`` + warning, never an exception), frame parsing, region blit
compositing (neighbour cells untouched), and exact transition endpoints.
"""

from __future__ import annotations

import logging

import pytest

from tpres.anim.tte import (
    TteAdapter,
    TteRun,
    blit_grid,
    is_tte,
    overlay_tte,
    parse_tte_frame,
    resolve_effect,
    tte_effect_name,
    tte_transition_frame,
)
from tpres.canvas.canvas import Canvas, Rect
from tpres.canvas.cell import Cell, TextStyle

WIDTH, HEIGHT = 30, 4


class TestNameParsing:
    def test_is_tte(self) -> None:
        assert is_tte("tte:matrix")
        assert is_tte(" TTE:Matrix ")
        assert not is_tte("fade")
        assert not is_tte("morph")
        assert not is_tte("tte:")

    def test_tte_effect_name(self) -> None:
        assert tte_effect_name("tte:matrix") == "matrix"
        assert tte_effect_name("tte: Matrix ") == "matrix"
        assert tte_effect_name("fade") is None

    def test_resolve_known_and_unknown(self) -> None:
        assert resolve_effect("matrix") is not None
        # Case/separator-insensitive: MiddleOut matches "middle-out".
        assert resolve_effect("middle-out") is resolve_effect("middleout")
        assert resolve_effect("middleout") is not None
        assert resolve_effect("no_such_effect") is None
        assert resolve_effect("") is None


class TestDrive:
    def test_drive_returns_bounded_run(self) -> None:
        adapter = TteAdapter(max_frames=25)
        run = adapter.drive("tte:matrix", "Hello", WIDTH, HEIGHT)
        assert isinstance(run, TteRun)
        assert len(run) <= 25
        assert run.width == WIDTH and run.height == HEIGHT
        for frame in run.frames:
            assert len(frame) == HEIGHT
            for row in frame:
                assert len(row) == WIDTH

    def test_drive_is_deterministic(self) -> None:
        """NFR-05: identical inputs give identical frames across adapters."""

        def signature(adapter: TteAdapter) -> tuple:
            run = adapter.drive("tte:matrix", "Determinism", WIDTH, HEIGHT)
            assert run is not None
            return tuple(
                (cell.char, cell.fg) for frame in run.frames for row in frame for cell in row
            )

        assert signature(TteAdapter(max_frames=20)) == signature(TteAdapter(max_frames=20))

    def test_drive_caches_runs(self) -> None:
        adapter = TteAdapter(max_frames=10)
        first = adapter.drive("tte:matrix", "Cached", WIDTH, HEIGHT)
        second = adapter.drive("matrix", "Cached", WIDTH, HEIGHT)
        assert first is second  # same run object — no re-drive per frame

    def test_sample_endpoints(self) -> None:
        adapter = TteAdapter(max_frames=12)
        run = adapter.drive("tte:matrix", "Sample", WIDTH, HEIGHT)
        assert run is not None
        assert run.sample(0.0) is run.frames[0]
        assert run.sample(1.0) is run.frames[-1]
        assert run.sample(-1.0) is run.frames[0]  # clamped
        assert run.sample(2.0) is run.frames[-1]  # clamped

    def test_unknown_effect_degrades_with_warning(self, caplog: pytest.LogCaptureFixture) -> None:
        adapter = TteAdapter(max_frames=10)
        with caplog.at_level(logging.WARNING, logger="tpres.anim.tte"):
            assert adapter.drive("tte:no_such_effect", "text", WIDTH, HEIGHT) is None
        assert any("no_such_effect" in record.message for record in caplog.records)

    def test_empty_text_degrades(self, caplog: pytest.LogCaptureFixture) -> None:
        adapter = TteAdapter(max_frames=10)
        with caplog.at_level(logging.WARNING, logger="tpres.anim.tte"):
            assert adapter.drive("tte:matrix", "   ", WIDTH, HEIGHT) is None
        assert caplog.records

    def test_degenerate_region_degrades(self) -> None:
        adapter = TteAdapter(max_frames=10)
        assert adapter.drive("tte:matrix", "text", 0, HEIGHT) is None
        assert adapter.drive("tte:matrix", "text", WIDTH, 0) is None

    def test_random_state_restored(self) -> None:
        """The drive must not leak its seeded RNG stream to the caller."""
        import random

        adapter = TteAdapter(max_frames=10)
        random.seed(999)
        expected = [random.random() for _ in range(5)]
        random.seed(999)
        adapter.drive("tte:matrix", "RNG", WIDTH, HEIGHT)
        assert [random.random() for _ in range(5)] == expected


class TestParseFrame:
    def test_parses_sgr_colors_and_chars(self) -> None:
        frame = "a\x1b[38;2;1;2;3mb\x1b[0mc" + " " * (WIDTH - 3)
        grid = parse_tte_frame(frame, WIDTH, HEIGHT)
        assert len(grid) == HEIGHT
        assert grid[0][0] == Cell(char="a", fg=None)
        assert grid[0][1] == Cell(char="b", fg=(1, 2, 3))
        assert grid[0][2] == Cell(char="c", fg=None)  # reset clears fg

    def test_pads_and_truncates_to_region(self) -> None:
        grid = parse_tte_frame("x" * (WIDTH + 5), WIDTH, HEIGHT)
        assert len(grid) == HEIGHT
        assert all(len(row) == WIDTH for row in grid)
        assert grid[0][0].char == "x"
        # Short frame bodies pad with blank cells.
        grid2 = parse_tte_frame("only one row", WIDTH, 3)
        assert len(grid2) == 3
        assert grid2[1] == [Cell() for _ in range(WIDTH)]


class TestBlitGrid:
    def _canvas(self) -> Canvas:
        canvas = Canvas(WIDTH, HEIGHT, bg=(0x10, 0x10, 0x10))
        canvas.fill(" ", TextStyle(fg=(0xAA, 0xAA, 0xAA), bg=(0x10, 0x10, 0x10)))
        return canvas

    def test_blank_cells_show_through_and_neighbors_untouched(self) -> None:
        canvas = self._canvas()
        grid = [[Cell() for _ in range(WIDTH)] for _ in range(HEIGHT)]
        grid[1][2] = Cell(char="#", fg=(0xFF, 0x00, 0x00))
        rect = blit_grid(canvas, grid, 5, 1)
        # The written cell landed at the blit origin.
        assert canvas.get(5 + 2, 1 + 1).char == "#"
        assert canvas.get(5 + 2, 1 + 1).fg == (0xFF, 0x00, 0x00)
        # Neighbour cells (blank effect cells) kept the slide background.
        assert canvas.get(5, 1).bg == (0x10, 0x10, 0x10)
        assert canvas.get(5, 1).fg == (0xAA, 0xAA, 0xAA)
        # The returned rect is the grid extent clipped to the canvas.
        assert rect == Rect(5, 1, WIDTH - 5, HEIGHT - 1)

    def test_clip_bounds_the_write(self) -> None:
        canvas = self._canvas()
        grid = [[Cell(char="Z", fg=(1, 2, 3)) for _ in range(WIDTH)] for _ in range(HEIGHT)]
        blit_grid(canvas, grid, 0, 0, clip=Rect(0, 0, 4, 2))
        assert canvas.get(3, 1).char == "Z"
        assert canvas.get(4, 1).char == " "  # outside the clip
        assert canvas.get(0, 2).char == " "

    def test_opacity_blends(self) -> None:
        canvas = self._canvas()
        grid = [[Cell() for _ in range(WIDTH)] for _ in range(HEIGHT)]
        grid[0][0] = Cell(char="#", fg=(0xFF, 0xFF, 0xFF))
        blit_grid(canvas, grid, 0, 0, opacity=0.0)
        # opacity 0 keeps the existing colour — the effect is invisible.
        assert canvas.get(0, 0).fg == (0xAA, 0xAA, 0xAA)

    def test_overlay_tte_respects_region(self) -> None:
        adapter = TteAdapter(max_frames=8)
        run = adapter.drive("tte:matrix", "Overlay", 8, 3)
        assert run is not None
        canvas = self._canvas()
        overlay_tte(canvas, run, 0.5, Rect(10, 1, 8, 3))
        # Cells far outside the region are untouched.
        assert canvas.get(0, 0).char == " "
        assert canvas.get(29, 3).char == " "


class TestTteTransitionFrame:
    def _pair(self) -> tuple[Canvas, Canvas, TteRun]:
        a = Canvas(WIDTH, HEIGHT, bg=(0x10, 0x10, 0x10))
        a.fill("A", TextStyle(fg=(0xFF, 0xFF, 0xFF), bg=(0x10, 0x10, 0x10)))
        b = Canvas(WIDTH, HEIGHT, bg=(0x10, 0x10, 0x10))
        b.fill("B", TextStyle(fg=(0x00, 0xFF, 0xFF), bg=(0x10, 0x10, 0x10)))
        adapter = TteAdapter(max_frames=16)
        run = adapter.drive("tte:matrix", "Transition", WIDTH, HEIGHT)
        assert run is not None
        return a, b, run

    def test_endpoints_exact(self) -> None:
        a, b, run = self._pair()
        region = Rect(0, 0, WIDTH, HEIGHT)
        assert tte_transition_frame(a, b, run, 0.0, region).render() == a.render()
        assert tte_transition_frame(a, b, run, -0.5, region).render() == a.render()
        assert tte_transition_frame(a, b, run, 1.0, region).render() == b.render()
        assert tte_transition_frame(a, b, run, 1.5, region).render() == b.render()

    def test_midpoint_differs_from_both_endpoints(self) -> None:
        a, b, run = self._pair()
        mid = tte_transition_frame(a, b, run, 0.5, Rect(0, 0, WIDTH, HEIGHT))
        assert mid.render() != a.render()
        assert mid.render() != b.render()

    def test_region_clips_the_overlay(self) -> None:
        """Neighbour compositing: cells outside the region follow the base fade."""
        a, b, run = self._pair()
        region = Rect(0, 0, 10, 2)
        mid = tte_transition_frame(a, b, run, 0.5, region)
        base = tte_transition_frame(a, b, run, 0.5, Rect(0, 0, 1, 0))  # empty region
        # Below/right of the region the frame equals the plain cross-fade base:
        # the effect overlay contributed nothing there.
        for y in range(HEIGHT):
            for x in range(WIDTH):
                if y < region.h and x < region.w:
                    continue
                assert mid.get(x, y) == base.get(x, y)
