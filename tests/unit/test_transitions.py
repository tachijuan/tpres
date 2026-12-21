"""Unit tests for slide transitions (FR-ANIM-02)."""

from __future__ import annotations

import pytest

from tpres.anim.timeline import Timeline
from tpres.anim.transitions import (
    ANIMATED_TRANSITIONS,
    is_animated,
    normalize_transition,
    solid,
    transition_frame,
    transition_frames,
)
from tpres.canvas.canvas import Canvas
from tpres.canvas.cell import Cell

ANIMATED = sorted(ANIMATED_TRANSITIONS)


def _slide_canvas(char: str, bg) -> Canvas:
    canvas = Canvas(10, 4, bg=bg)
    for y in range(4):
        for x in range(10):
            canvas.set(x, y, Cell(char=char, fg=bg, bg=bg))
    return canvas


A = _slide_canvas("A", (255, 0, 0))
B = _slide_canvas("B", (0, 0, 255))


class TestSelection:
    def test_builtins_present(self) -> None:
        """FR-ANIM-02: cut/fade/wipe/slide-left(+variants)/black/white exist."""
        for name in ("fade", "wipe", "slide-left", "slide-right", "slide-up", "slide-down"):
            assert name in ANIMATED_TRANSITIONS
        assert is_animated("fade") and is_animated("white")
        assert not is_animated("cut")

    def test_normalization(self) -> None:
        assert normalize_transition(" Fade ") == "fade"
        assert is_animated("SLIDE-LEFT")

    def test_unimplemented_names_degrade_to_cut(self) -> None:
        """FR-ANIM-05/06: morph (M4) and tte:* (M6) are cuts until they land."""
        assert not is_animated("morph")
        assert not is_animated("tte:matrix")
        assert not is_animated("bogus")
        assert transition_frame("morph", A, B, 0.5).text_grid() == B.text_grid()
        assert transition_frame("bogus", A, B, 0.0).text_grid() == B.text_grid()


class TestFrameFunctions:
    @pytest.mark.parametrize("name", ANIMATED)
    def test_endpoints(self, name: str) -> None:
        assert transition_frame(name, A, B, 0.0).text_grid() == A.text_grid()
        assert transition_frame(name, A, B, 1.0).text_grid() == B.text_grid()

    @pytest.mark.parametrize("name", ANIMATED)
    def test_progress_is_clamped(self, name: str) -> None:
        assert transition_frame(name, A, B, -1.0).text_grid() == A.text_grid()
        assert transition_frame(name, A, B, 2.0).text_grid() == B.text_grid()

    def test_wipe_edge_sweeps_left_to_right(self) -> None:
        early = transition_frame("wipe", A, B, 0.25)
        late = transition_frame("wipe", A, B, 0.9)
        assert early.get(0, 0).char == "B"  # revealed region shows B
        assert early.get(9, 0).char == "A"  # unrevealed region still A
        assert late.get(8, 0).char == "B"  # the edge advanced rightward
        assert late.get(0, 0).char == "B"
        revealed_early = sum(1 for x in range(10) if early.get(x, 0).char == "B")
        revealed_late = sum(1 for x in range(10) if late.get(x, 0).char == "B")
        assert revealed_early < revealed_late

    @pytest.mark.parametrize(
        "name,axis",
        [("slide-left", "x"), ("slide-right", "x"), ("slide-up", "y"), ("slide-down", "y")],
    )
    def test_slide_moves_content(self, name: str, axis: str) -> None:
        # A solid-canvas slide shifted by one frame: content moved along axis.
        frame = transition_frame(name, A, B, 0.5)
        start = transition_frame(name, A, B, 0.0)
        assert frame.text_grid() != start.text_grid()
        # The destination slides in: at t=0.5 roughly half the screen is B.
        chars = [
            frame.get(x, 0).char if axis == "x" else frame.get(0, x).char
            for x in range(10 if axis == "x" else 4)
        ]
        assert "B" in chars and "A" in chars

    def test_black_transition_passes_through_black(self) -> None:
        mid = transition_frame("black", A, B, 0.5)
        assert mid.get(5, 2).char == " "
        # At the midpoint the screen is the solid color itself.
        for y in range(4):
            for x in range(10):
                cell = mid.get(x, y)
                assert (cell.fg, cell.bg) == ((0, 0, 0), (0, 0, 0))

    def test_white_transition_passes_through_white(self) -> None:
        mid = transition_frame("white", A, B, 0.5)
        assert mid.get(5, 2).fg == (255, 255, 255)

    def test_fade_interpolates_colors(self) -> None:
        """FR-ANIM-02 fade: fg/bg lerp in RGB (FR-ANIM-04 lerp semantics)."""
        mid = transition_frame("fade", A, B, 0.5)
        cell = mid.get(5, 2)
        # Red (255,0,0) → blue (0,0,255) at half progress.
        assert cell.bg == (128, 0, 128)
        assert cell.fg == (128, 0, 128)


class TestSolid:
    def test_solid_fill(self) -> None:
        canvas = solid((1, 2, 3), 5, 3)
        assert canvas.width == 5 and canvas.height == 3
        assert all(
            canvas.get(x, y) == Cell(char=" ", fg=(1, 2, 3), bg=(1, 2, 3))
            for y in range(3)
            for x in range(5)
        )


class TestTransitionFrames:
    def test_grid_sampling_excludes_t0(self) -> None:
        frames = list(transition_frames("fade", A, B, 100.0, fps=10))
        assert len(frames) == 1  # ceil(0.1s * 10)
        assert frames[0].text_grid() != A.text_grid()

    def test_matches_manual_sampling(self) -> None:
        timeline = Timeline(fps=5)
        dur = 400.0
        frames = list(transition_frames("wipe", A, B, dur, fps=5))
        assert len(frames) == timeline.frame_count(dur)
        for index, frame in enumerate(frames):
            t = timeline.progress((index + 1) * 200.0, dur)
            assert frame.text_grid() == transition_frame("wipe", A, B, t).text_grid()
