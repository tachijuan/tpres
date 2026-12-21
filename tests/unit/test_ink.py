"""Unit tests for the ink annotation layer (FR-ANIM-07)."""

from __future__ import annotations

from tpres.canvas.canvas import Canvas
from tpres.canvas.cell import Attrs
from tpres.present.ink import (
    DEFAULT_INK_COLORS,
    LASER_FADE_MS,
    POINTER_CHAR,
    TOOL_ARROW,
    TOOL_LASER,
    TOOL_PEN,
    InkLayer,
    Stroke,
    bresenham,
)
from tpres.style.loader import load_style


class TestBresenham:
    def test_horizontal(self) -> None:
        assert bresenham(0, 0, 4, 0) == [(0, 0), (1, 0), (2, 0), (3, 0), (4, 0)]

    def test_vertical(self) -> None:
        assert bresenham(2, 0, 2, 3) == [(2, 0), (2, 1), (2, 2), (2, 3)]

    def test_diagonal(self) -> None:
        assert bresenham(0, 0, 3, 3) == [(0, 0), (1, 1), (2, 2), (3, 3)]

    def test_single_point(self) -> None:
        assert bresenham(5, 5, 5, 5) == [(5, 5)]

    def test_reversed_direction(self) -> None:
        assert bresenham(4, 2, 0, 2) == [(4, 2), (3, 2), (2, 2), (1, 2), (0, 2)]

    def test_every_step_is_adjacent(self) -> None:
        points = bresenham(1, 9, 37, 3)
        for (x0, y0), (x1, y1) in zip(points, points[1:], strict=False):
            assert abs(x1 - x0) <= 1 and abs(y1 - y0) <= 1
        assert points[0] == (1, 9) and points[-1] == (37, 3)


class TestToolSelection:
    def test_toggle_selects_and_deselects(self) -> None:
        ink = InkLayer()
        assert ink.toggle_tool(TOOL_PEN) == TOOL_PEN
        assert ink.active_tool == TOOL_PEN
        assert ink.toggle_tool(TOOL_PEN) is None
        assert ink.active_tool is None

    def test_switching_tool_finishes_active_stroke(self) -> None:
        ink = InkLayer()
        ink.toggle_tool(TOOL_PEN)
        ink.pointer_press(3, 3, 0.0)
        ink.pointer_move(4, 4, 1.0)
        ink.toggle_tool(TOOL_ARROW)  # switch: the pen stroke must be kept
        assert len(ink.strokes) == 1
        assert ink.strokes[0].tool == TOOL_PEN
        assert ink.strokes[0].points == [(3, 3), (4, 4)]


class TestStrokes:
    def test_pen_freehand_polyline(self) -> None:
        ink = InkLayer()
        ink.toggle_tool(TOOL_PEN)
        ink.pointer_press(1, 1, 0.0)
        ink.pointer_move(2, 2, 1.0)
        ink.pointer_move(3, 1, 2.0)
        ink.pointer_release(3, 1, 3.0)
        assert len(ink.strokes) == 1
        stroke = ink.strokes[0]
        assert stroke.tool == TOOL_PEN
        assert stroke.points == [(1, 1), (2, 2), (3, 1)]
        cells = ink.stroke_cells(stroke)
        assert cells[0] == (1, 1, "•")
        assert (3, 1, "•") in cells  # the polyline is connected

    def test_in_flight_stroke_previews_before_release(self) -> None:
        ink = InkLayer()
        ink.toggle_tool(TOOL_PEN)
        ink.pointer_press(2, 2, 0.0)
        canvas = Canvas(10, 10)
        ink.draw(canvas, 0.0)
        assert "•" in canvas.text_grid()  # live preview, not just on release

    def test_arrow_drag_previews_line_and_renders_arrowhead(self) -> None:
        ink = InkLayer()
        ink.toggle_tool(TOOL_ARROW)
        ink.pointer_press(0, 0, 0.0)
        ink.pointer_move(4, 0, 1.0)
        assert ink._active is not None and len(ink._active.points) == 2
        ink.pointer_move(9, 0, 2.0)  # endpoint tracks the drag
        assert ink._active.points[-1] == (9, 0)
        ink.pointer_release(9, 0, 3.0)
        stroke = ink.strokes[0]
        assert stroke.tool == TOOL_ARROW
        canvas = Canvas(20, 10)
        ink.draw(canvas, 3.0)
        grid = canvas.text_grid()
        assert "▶" in grid  # directional arrowhead on the final cell
        assert "─" in grid

    def test_single_click_pen_stroke_is_a_dot(self) -> None:
        ink = InkLayer()
        ink.toggle_tool(TOOL_PEN)
        ink.pointer_press(4, 4, 0.0)
        ink.pointer_release(4, 4, 1.0)
        assert ink.stroke_cells(ink.strokes[0]) == [(4, 4, "•")]


class TestEraser:
    def test_erase_removes_only_nearby_strokes(self) -> None:
        ink = InkLayer()
        ink.toggle_tool(TOOL_PEN)
        ink.pointer_press(5, 5, 0.0)
        ink.pointer_release(5, 5, 1.0)
        ink.toggle_tool(TOOL_ARROW)
        ink.pointer_press(5, 9, 2.0)  # far from (5,5)
        ink.pointer_move(5, 12, 3.0)
        ink.pointer_release(5, 12, 4.0)
        assert len(ink.strokes) == 2
        removed = ink.erase_at(5, 5)
        assert removed == 1
        assert [s.tool for s in ink.strokes] == [TOOL_ARROW]

    def test_erase_tool_erases_on_press(self) -> None:
        ink = InkLayer()
        ink.toggle_tool(TOOL_PEN)
        ink.pointer_press(7, 7, 0.0)
        ink.pointer_release(7, 7, 1.0)
        ink.toggle_tool("eraser")
        ink.pointer_press(8, 7, 2.0)  # within the eraser radius
        assert ink.strokes == []

    def test_clear_erases_everything(self) -> None:
        ink = InkLayer()
        ink.toggle_tool(TOOL_PEN)
        ink.pointer_press(1, 1, 0.0)
        ink.pointer_release(1, 1, 1.0)
        ink.toggle_tool(TOOL_LASER)
        ink.pointer_move(2, 2, 2.0)
        ink.clear()
        assert not ink.strokes and not ink.laser
        assert not ink  # falsy when empty


class TestLaser:
    def test_laser_trail_fades_and_prunes(self) -> None:
        ink = InkLayer()
        ink.toggle_tool(TOOL_LASER)
        ink.pointer_move(3, 3, 1000.0)
        assert len(ink.laser) == 1
        canvas = Canvas(10, 10)
        ink.draw(canvas, 1000.0)
        assert "●" in canvas.text_grid()  # fresh point is visible
        ink.draw(canvas, 1000.0 + LASER_FADE_MS - 1)
        assert len(ink.laser) == 1  # still fading
        ink.draw(canvas, 1000.0 + LASER_FADE_MS + 1)
        assert ink.laser == []  # pruned once fully faded
        fresh = Canvas(10, 10)  # a re-composed frame carries no laser anymore
        ink.draw(fresh, 1000.0 + LASER_FADE_MS + 1)
        assert "●" not in fresh.text_grid()

    def test_laser_deadline_drives_animation_scheduler(self) -> None:
        ink = InkLayer()
        ink.toggle_tool(TOOL_LASER)
        assert ink.laser_deadline(0.0) is None
        ink.pointer_move(1, 1, 500.0)
        assert ink.laser_deadline(500.0) == 500.0 + LASER_FADE_MS
        assert ink.laser_deadline(500.0 + LASER_FADE_MS) is None

    def test_laser_point_cap_bounds_memory(self) -> None:
        ink = InkLayer()
        ink.toggle_tool(TOOL_LASER)
        for i in range(700):
            ink.pointer_move(i % 10, i % 10, float(i))
        assert len(ink.laser) <= 512


class TestResizeSurvival:
    def test_strokes_rescale_proportionally(self) -> None:
        ink = InkLayer()
        ink.toggle_tool(TOOL_PEN)
        ink.pointer_press(40, 12, 0.0)
        ink.pointer_move(60, 18, 1.0)
        ink.pointer_release(60, 18, 2.0)
        ink.resize(80, 24, 40, 12)
        assert ink.strokes[0].points == [(20, 6), (30, 9)]

    def test_resize_clamps_into_bounds(self) -> None:
        ink = InkLayer()
        ink.strokes.append(Stroke(tool=TOOL_PEN, color=(1, 2, 3), points=[(79, 23)]))
        ink.resize(80, 24, 10, 5)
        x, y = ink.strokes[0].points[0]
        assert 0 <= x < 10 and 0 <= y < 5

    def test_same_size_is_a_noop(self) -> None:
        ink = InkLayer()
        ink.strokes.append(Stroke(tool=TOOL_PEN, color=(1, 2, 3), points=[(10, 10)]))
        ink.resize(80, 24, 80, 24)
        assert ink.strokes[0].points == [(10, 10)]


class TestDrawing:
    def test_draw_uses_style_colors(self) -> None:
        ink = InkLayer.from_style(load_style("default"))
        assert ink.colors[TOOL_PEN] == DEFAULT_INK_COLORS[TOOL_PEN]
        ink.toggle_tool(TOOL_PEN)
        ink.pointer_press(2, 2, 0.0)
        ink.pointer_release(2, 2, 1.0)
        canvas = Canvas(10, 10)
        ink.draw(canvas, 1.0)
        cell = canvas.get(2, 2)
        assert cell.char == "•"
        assert cell.fg == ink.colors[TOOL_PEN]

    def test_laser_draws_bold_glow(self) -> None:
        ink = InkLayer()
        ink.toggle_tool(TOOL_LASER)
        ink.pointer_move(4, 4, 0.0)
        canvas = Canvas(10, 10)
        ink.draw(canvas, 0.0)
        cell = canvas.get(4, 4)
        assert cell.char == "●"
        assert cell.attrs & Attrs.BOLD

    def test_pointer_marker(self) -> None:
        ink = InkLayer()
        ink.pointer = (3, 2)
        canvas = Canvas(10, 10)
        ink.draw_pointer(canvas, (0xFF, 0x00, 0x00))
        cell = canvas.get(3, 2)
        assert cell.char == POINTER_CHAR
        assert cell.fg == (0xFF, 0x00, 0x00)

    def test_draw_is_deterministic(self) -> None:
        def render() -> str:
            ink = InkLayer()
            ink.toggle_tool(TOOL_ARROW)
            ink.pointer_press(1, 1, 0.0)
            ink.pointer_move(8, 5, 10.0)
            ink.pointer_release(8, 5, 20.0)
            ink.toggle_tool(TOOL_LASER)
            ink.pointer_move(2, 8, 30.0)
            canvas = Canvas(40, 20, bg=(10, 10, 10))
            ink.draw(canvas, 100.0)
            return canvas.text_grid() + repr(ink.strokes)

        assert render() == render()  # NFR-05

    def test_out_of_bounds_cells_are_clipped(self) -> None:
        ink = InkLayer()
        ink.strokes.append(Stroke(tool=TOOL_PEN, color=(1, 2, 3), points=[(-5, -5), (50, 50)]))
        canvas = Canvas(10, 10)
        ink.draw(canvas, 0.0)  # must not raise


class TestSetTool:
    def test_set_tool_switches_and_finishes(self) -> None:
        ink = InkLayer()
        ink.set_tool(TOOL_PEN)
        ink.pointer_press(1, 1, 0.0)
        ink.set_tool(TOOL_LASER)  # finishes the pen stroke
        assert ink.active_tool == TOOL_LASER
        assert len(ink.strokes) == 1
        ink.set_tool(None)
        assert ink.active_tool is None
