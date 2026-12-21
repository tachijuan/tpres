"""Ink annotation layer: laser / pen / arrow / eraser (FR-ANIM-07).

Ink is stored as **cell-space polylines** on a top layer and re-drawn from
stroke data every frame — never baked into slide canvases. That is what makes
it survive slide transitions, Magic Move morphs, and terminal resizes
(FR-ANIM-07): every frame is composed as ``slide → ink → overlays → B/W``
(ARCH §1), and :meth:`InkLayer.resize` rescales stroke geometry when the
virtual size changes. Recordings replay strokes on a timer for free: frames
carry the re-drawn ink as plain escapes, so ``asciinema rec`` and
``tpres export`` capture exactly what was on screen (FR-RECORD-01).

Tool semantics follow the normative FR-NAV keymap:

- ``Ctrl+L`` laser — a glowing dot that follows the pointer; each trail point
  fades out over :data:`LASER_FADE_MS` (1.5 s) and is then pruned.
- ``Ctrl+P`` pen — freehand stroke in the style's pen colour.
- ``Ctrl+A`` arrow — drag draws a Bresenham line in cell space, with a
  directional arrowhead on the final cell.
- ``Ctrl+E`` eraser — removes any stroke whose drawn cells come within the
  eraser radius of the pointer.
- ``E`` — erase all ink (:meth:`InkLayer.clear`).

Colors come from the style's ``[ink]`` section (FR-STYLE-01); built-in
defaults match the builtin ``default`` style.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from tpres.canvas.canvas import Canvas
from tpres.canvas.cell import RGB, Attrs, Cell, blend

#: Laser trail points fade over this long after the pointer leaves them
#: (FR-NAV keymap: "glowing dot, fades after 1.5 s").
LASER_FADE_MS = 1500.0

#: Hard cap on stored laser points (bounds memory under 1003 any-motion).
_MAX_LASER_POINTS = 512

#: Tool names (the FR-NAV keymap action names double as tool ids).
TOOL_LASER = "laser"
TOOL_PEN = "pen"
TOOL_ARROW = "arrow"
TOOL_ERASER = "eraser"
TOOLS = (TOOL_LASER, TOOL_PEN, TOOL_ARROW, TOOL_ERASER)

#: Default ink colors — the builtin ``default`` style's ``[ink]`` values.
DEFAULT_INK_COLORS: dict[str, RGB] = {
    TOOL_PEN: (0xFF, 0xD7, 0x5F),
    TOOL_LASER: (0xFF, 0x5F, 0x5F),
    TOOL_ARROW: (0x5F, 0xD7, 0xFF),
}

#: Cell drawn for the tpres pointer marker (FR-RENDER-10: tpres draws its
#: own pointer; ``Ctrl+H`` hides/shows it).
POINTER_CHAR = "◆"

#: Eraser radius in cells (Chebyshev distance).
ERASER_RADIUS = 1


@dataclass
class Stroke:
    """One committed (or in-flight) annotation stroke.

    ``points`` are cell coordinates in canvas space. Pen strokes are the
    freehand polyline itself; arrow strokes keep every drag sample but render
    as a single Bresenham line from the first to the last point, so a live
    drag previews the final line.
    """

    tool: str
    color: RGB
    points: list[tuple[int, int]] = field(default_factory=list)


def bresenham(x0: int, y0: int, x1: int, y1: int) -> list[tuple[int, int]]:
    """Integer Bresenham line between two cell coordinates (FR-NAV: arrow).

    Returns every cell on the line from ``(x0, y0)`` inclusive to
    ``(x1, y1)`` inclusive; a single point when the endpoints coincide.
    """
    points: list[tuple[int, int]] = []
    dx = abs(x1 - x0)
    dy = -abs(y1 - y0)
    sx = 1 if x0 < x1 else -1
    sy = 1 if y0 < y1 else -1
    err = dx + dy
    x, y = x0, y0
    while True:
        points.append((x, y))
        if x == x1 and y == y1:
            return points
        err2 = 2 * err
        if err2 >= dy:
            err += dy
            x += sx
        if err2 <= dx:
            err += dx
            y += sy


def _line_char(x0: int, y0: int, x1: int, y1: int) -> str:
    """Box-drawing character approximating the segment direction."""
    dx = x1 - x0
    dy = y1 - y0
    if abs(dx) >= 2 * abs(dy):
        return "─"
    if abs(dy) >= 2 * abs(dx):
        return "│"
    return "╲" if dx * dy > 0 else "╱"


def _arrowhead_char(dx: int, dy: int) -> str:
    """Directional arrowhead for an arrow stroke's final cell."""
    if abs(dx) >= 2 * abs(dy):
        return "▶" if dx > 0 else "◀"
    if abs(dy) >= 2 * abs(dx):
        return "▼" if dy > 0 else "▲"
    if dx * dy > 0:
        return "▶" if dx > 0 else "◀"
    return "▼" if dy < 0 else "▲"


class InkLayer:
    """Cell-space annotation strokes re-drawn from stroke data (FR-ANIM-07).

    The layer is pure data plus drawing: the session feeds it pointer
    events (from the mouse decoder) and key actions, and calls :meth:`draw`
    on every frame before overlays and B/W screens. All timing comes from
    the injectable clock the caller passes in, so frames stay deterministic
    (NFR-05).
    """

    def __init__(self, colors: dict[str, RGB] | None = None) -> None:
        self.colors: dict[str, RGB] = dict(DEFAULT_INK_COLORS)
        if colors:
            self.colors.update(colors)
        self.tool: str | None = None
        self.pointer: tuple[int, int] | None = None
        self.strokes: list[Stroke] = []
        self.laser: list[tuple[int, int, float]] = []  # (x, y, ts_ms)
        self._active: Stroke | None = None

    @classmethod
    def from_style(cls, style) -> InkLayer:  # noqa: ANN001 — Style, avoid import cycle
        """Build the layer with a style's ``[ink]`` colors (FR-STYLE-01)."""
        ink = getattr(style, "ink", None)
        colors: dict[str, RGB] = {}
        for tool in (TOOL_PEN, TOOL_LASER, TOOL_ARROW):
            color = getattr(ink, tool, None) if ink is not None else None
            if color is not None:
                colors[tool] = color
        return cls(colors)

    # -- tool selection ------------------------------------------------------

    @property
    def active_tool(self) -> str | None:
        """The currently selected ink tool, or None."""
        return self.tool

    def toggle_tool(self, tool: str) -> str | None:
        """Select *tool*, or deselect it when already active; returns state.

        Switching tools finishes any in-flight stroke first, so a half-drawn
        pen stroke is never lost.
        """
        self._finish_active()
        self.tool = None if self.tool == tool else tool
        return self.tool

    def set_tool(self, tool: str | None) -> None:
        """Force the active tool (None clears it)."""
        if tool != self.tool:
            self._finish_active()
        self.tool = tool

    # -- pointer events (FR-ANIM-07) ------------------------------------------

    def pointer_move(self, x: int, y: int, now_ms: float) -> None:
        """Pointer moved to cell (x, y).

        With the laser tool active this leaves a fading trail point; while a
        pen stroke is in flight it extends the polyline; while an arrow is
        being dragged it moves the line's endpoint; with the eraser it
        erases along the path.
        """
        self.pointer = (x, y)
        if self.tool == TOOL_LASER:
            self._add_laser(x, y, now_ms)
            return
        if self.tool == TOOL_ERASER:
            self.erase_at(x, y)
            return
        active = self._active
        if active is not None and active.tool == TOOL_PEN:
            if not active.points or active.points[-1] != (x, y):
                active.points.append((x, y))
        elif active is not None and active.tool == TOOL_ARROW:
            # The arrow previews its final line: keep exactly two points
            # (anchor + live endpoint) while dragging.
            if len(active.points) < 2:
                active.points.append((x, y))
            else:
                active.points[-1] = (x, y)

    def pointer_press(self, x: int, y: int, now_ms: float) -> None:
        """Left-button press at cell (x, y)."""
        self.pointer = (x, y)
        if self.tool == TOOL_LASER:
            self._add_laser(x, y, now_ms)
        elif self.tool == TOOL_ERASER:
            self.erase_at(x, y)
        elif self.tool in (TOOL_PEN, TOOL_ARROW) and self._active is None:
            color = self.colors.get(self.tool or "", DEFAULT_INK_COLORS[TOOL_PEN])
            self._active = Stroke(tool=self.tool or TOOL_PEN, color=color, points=[(x, y)])

    def pointer_release(self, x: int, y: int, now_ms: float) -> None:
        """Left-button release: commit the in-flight stroke."""
        self.pointer = (x, y)
        self._finish_active()

    def _finish_active(self) -> None:
        if self._active is not None:
            if self._active.points:
                self.strokes.append(self._active)
            self._active = None

    def _add_laser(self, x: int, y: int, now_ms: float) -> None:
        self.laser.append((x, y, now_ms))
        if len(self.laser) > _MAX_LASER_POINTS:
            del self.laser[: len(self.laser) - _MAX_LASER_POINTS]

    # -- erasing ----------------------------------------------------------------

    def erase_at(self, x: int, y: int, radius: int = ERASER_RADIUS) -> int:
        """Remove strokes whose drawn cells come within *radius* of (x, y).

        Returns the number of strokes removed. Laser points near the pointer
        are cleared too; committed stroke data stays intact for the rest.
        """

        def _near(cells: list[tuple[int, int, str]]) -> bool:
            return any(abs(cx - x) <= radius and abs(cy - y) <= radius for cx, cy, _ in cells)

        removed = 0
        kept: list[Stroke] = []
        for stroke in self.strokes:
            if _near(self.stroke_cells(stroke)):
                removed += 1
            else:
                kept.append(stroke)
        self.strokes = kept
        active = self._active
        if active is not None and _near(self.stroke_cells(active)):
            self._active = None
            removed += 1
        self.laser = [
            (lx, ly, ts)
            for lx, ly, ts in self.laser
            if abs(lx - x) > radius or abs(ly - y) > radius
        ]
        return removed

    def clear(self) -> None:
        """Erase all ink (FR-NAV: ``E``) — strokes, the active stroke, laser."""
        self.strokes = []
        self._active = None
        self.laser = []

    def cancel(self) -> None:
        """Drop the in-flight stroke without committing it."""
        self._active = None

    # -- resize survival (FR-ANIM-07) ------------------------------------------

    def resize(self, old_w: int, old_h: int, new_w: int, new_h: int) -> None:
        """Rescale stroke geometry proportionally to a new virtual size.

        Ink survives terminal resizes: cell coordinates map through
        ``(new / old)`` so annotations stay over the content they marked.
        """
        if old_w <= 0 or old_h <= 0 or (old_w, old_h) == (new_w, new_h):
            return
        sx = new_w / old_w
        sy = new_h / old_h

        def scale(point: tuple[int, int]) -> tuple[int, int]:
            x = min(max(round(point[0] * sx), 0), max(new_w - 1, 0))
            y = min(max(round(point[1] * sy), 0), max(new_h - 1, 0))
            return (x, y)

        for stroke in self.strokes:
            stroke.points = [scale(p) for p in stroke.points]
        if self._active is not None:
            self._active.points = [scale(p) for p in self._active.points]
        if self.pointer is not None:
            self.pointer = scale(self.pointer)
        self.laser = [(*scale((x, y)), ts) for x, y, ts in self.laser]

    # -- timing ------------------------------------------------------------------

    def laser_deadline(self, now_ms: float) -> float | None:
        """When the newest laser trail point finishes fading; None when idle.

        The session feeds this into its animation scheduler so the run loop
        keeps rendering while a laser glow is fading and goes idle after.
        """
        deadlines = [ts + LASER_FADE_MS for _, _, ts in self.laser if ts + LASER_FADE_MS > now_ms]
        return max(deadlines) if deadlines else None

    def prune_laser(self, now_ms: float) -> None:
        """Drop laser points whose fade has completed."""
        self.laser = [p for p in self.laser if p[2] + LASER_FADE_MS > now_ms]

    # -- drawing (FR-ANIM-07: re-drawn from stroke data every frame) -------------

    def stroke_cells(self, stroke: Stroke) -> list[tuple[int, int, str]]:
        """The (x, y, char) cells a stroke paints, in draw order."""
        if stroke.tool == TOOL_ARROW:
            return self._arrow_cells(stroke)
        cells: list[tuple[int, int, str]] = []
        points = stroke.points
        if not points:
            return cells
        cells.append((*points[0], "•"))
        for x0, y0, x1, y1 in _pairs(points):
            for cx, cy in bresenham(x0, y0, x1, y1)[1:]:
                cells.append((cx, cy, "•"))
        return cells

    def _arrow_cells(self, stroke: Stroke) -> list[tuple[int, int, str]]:
        points = stroke.points
        if len(points) < 2:
            return [(*points[0], "•")] if points else []
        (x0, y0), (x1, y1) = points[0], points[-1]
        line = bresenham(x0, y0, x1, y1)
        cells = [(cx0, cy0, _line_char(cx0, cy0, cx1, cy1)) for cx0, cy0, cx1, cy1 in _pairs(line)]
        if cells:
            hx, hy = cells[-1][0], cells[-1][1]
            cells[-1] = (hx, hy, _arrowhead_char(x1 - x0, y1 - y0))
        return cells

    def draw(self, canvas: Canvas, now_ms: float) -> None:
        """Re-draw every stroke and the laser trail over *canvas*.

        Called by the session after slide/transition/morph compositing and
        before overlays and B/W screens (ARCH §1 z-order). Expired laser
        points are pruned as a side effect, so a settled presentation with a
        dead laser trail is byte-stable (NFR-05 determinism).
        """
        self.prune_laser(now_ms)
        for stroke in self.strokes:
            self._draw_cells(canvas, stroke.color, self.stroke_cells(stroke), bold=False)
        if self._active is not None:
            self._draw_cells(
                canvas, self._active.color, self.stroke_cells(self._active), bold=False
            )
        laser_color = self.colors.get(TOOL_LASER, DEFAULT_INK_COLORS[TOOL_LASER])
        for x, y, ts in self.laser:
            age = now_ms - ts
            opacity = 1.0 - age / LASER_FADE_MS
            if opacity <= 0.0:
                continue
            # The glow fades toward the cell it sits on (NFR: visible on any
            # slide background), bold for the "glowing" look.
            self._draw_cells(canvas, laser_color, [(x, y, "●")], bold=True, opacity=opacity)

    def draw_pointer(self, canvas: Canvas, color: RGB) -> None:
        """Draw tpres's own pointer at the last known mouse cell (FR-RENDER-10).

        The session calls this only when the pointer is not hidden
        (``Ctrl+H``) and a mouse position is known.
        """
        if self.pointer is None:
            return
        x, y = self.pointer
        self._draw_cells(canvas, color, [(x, y, POINTER_CHAR)], bold=True)

    def _draw_cells(
        self,
        canvas: Canvas,
        color: RGB,
        cells: list[tuple[int, int, str]],
        bold: bool,
        opacity: float = 1.0,
    ) -> None:
        base = canvas.bg or (0, 0, 0)
        attrs = Attrs.BOLD if bold else Attrs.NONE
        for x, y, char in cells:
            if not canvas.in_bounds(x, y):
                continue
            existing = canvas.get(x, y)
            fg = blend(existing.bg, color, opacity, base) if opacity < 1.0 else color
            canvas.set(
                x,
                y,
                Cell(char=char, fg=fg, bg=existing.bg, attrs=attrs),
            )

    def __bool__(self) -> bool:
        """True when any ink exists (strokes, in-flight stroke, or laser)."""
        return bool(self.strokes or self._active or self.laser)


def _pairs(points: list[tuple[int, int]]) -> list[tuple[int, int, int, int]]:
    """Consecutive point pairs for direction classification."""
    return [(x0, y0, x1, y1) for (x0, y0), (x1, y1) in zip(points, points[1:], strict=False)]


__all__ = [
    "DEFAULT_INK_COLORS",
    "ERASER_RADIUS",
    "LASER_FADE_MS",
    "POINTER_CHAR",
    "TOOLS",
    "TOOL_ARROW",
    "TOOL_ERASER",
    "TOOL_LASER",
    "TOOL_PEN",
    "InkLayer",
    "Stroke",
    "bresenham",
]
