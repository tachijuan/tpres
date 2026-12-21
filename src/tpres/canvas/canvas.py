"""Cell canvas: cells, blits, full repaint, and minimal diffs.

Implements FR-RENDER-01 (cell canvas sized to the terminal), FR-RENDER-02
(truecolor), FR-RENDER-06 (full repaint semantics — ``render()`` is the frame-0
repaint), and FR-RENDER-07 (frame updates are minimal diffs: cursor motion +
SGR batched into a single byte string per frame).

The canvas is pure data: rendering produces bytes, never writes to a terminal.
M5's Renderer decides *whether* to emit ``render()`` or ``diff()`` (e.g. full
repaint after a protocol image payload).
"""

from __future__ import annotations

from dataclasses import dataclass

from tpres.canvas.cell import BLANK, RGB, Cell, TextStyle, blend


@dataclass(frozen=True)
class Rect:
    """Affected cell rectangle (x, y inclusive; w, h extents)."""

    x: int
    y: int
    w: int
    h: int


class Canvas:
    """A width×height grid of cells with terminal-escape serialization."""

    def __init__(self, width: int, height: int, bg: RGB | None = None) -> None:
        if width <= 0 or height <= 0:
            raise ValueError(f"canvas size must be positive, got {width}x{height}")
        self._width = width
        self._height = height
        self.bg = bg  # slide background color (None = terminal default)
        self._cells: list[Cell] = [BLANK] * (width * height)

    # -- geometry ---------------------------------------------------------

    @property
    def width(self) -> int:
        return self._width

    @property
    def height(self) -> int:
        return self._height

    def _index(self, x: int, y: int) -> int:
        return y * self._width + x

    def in_bounds(self, x: int, y: int) -> bool:
        return 0 <= x < self._width and 0 <= y < self._height

    # -- cell access ------------------------------------------------------

    def get(self, x: int, y: int) -> Cell:
        if not self.in_bounds(x, y):
            return BLANK
        return self._cells[self._index(x, y)]

    def set(self, x: int, y: int, cell: Cell) -> None:
        if self.in_bounds(x, y):
            self._cells[self._index(x, y)] = cell

    # -- bulk operations ---------------------------------------------------

    def clear(self) -> None:
        """Reset every cell to blank (background style preserved)."""
        blank = Cell(bg=self.bg)
        self._cells = [blank] * (self._width * self._height)

    def fill(self, char: str = " ", style: TextStyle | None = None) -> None:
        """Fill the whole canvas (FR-RENDER-01 background screens)."""
        style = style or TextStyle()
        cell = Cell(
            char=char if len(char) == 1 else " ",
            fg=style.fg,
            bg=style.bg or self.bg,
            attrs=style.attrs,
        )
        self._cells = [cell] * (self._width * self._height)

    def blit_text(
        self,
        text: str,
        x: int,
        y: int,
        style: TextStyle | None = None,
        opacity: float = 1.0,
    ) -> Rect:
        """Blit single-line text at (x, y), clipped to the canvas.

        Returns the affected rectangle. ``opacity`` blends the style colors
        toward the existing cell background (FR-ANIM cross-fade groundwork).
        """
        style = style or TextStyle()
        if not text or not self.in_bounds(x, y):
            return Rect(x, y, 0, 0)
        count = min(len(text), self._width - x)
        for offset in range(count):
            char = text[offset]
            if char == "\t":
                char = " "
            fg = style.fg
            if fg is not None and opacity < 1.0:
                existing = self._cells[self._index(x + offset, y)]
                fg = blend(existing.fg, fg, opacity, self.bg or (0, 0, 0))
            bg = style.bg
            if bg is not None and opacity < 1.0:
                existing = self._cells[self._index(x + offset, y)]
                bg = blend(existing.bg, bg, opacity, self.bg or (0, 0, 0))
            self.set(
                x + offset,
                y,
                Cell(char=char, fg=fg, bg=bg, attrs=style.attrs),
            )
        return Rect(x, y, count, 1)

    def blit_lines(
        self,
        lines: list[str],
        x: int,
        y: int,
        style: TextStyle | None = None,
        opacity: float = 1.0,
        line_styles: list[TextStyle | None] | None = None,
    ) -> Rect:
        """Blit multiple lines starting at (x, y). Returns the affected rect."""
        if not lines:
            return Rect(x, y, 0, 0)
        width = 0
        height = 0
        for row, line in enumerate(lines):
            target_y = y + row
            if not self.in_bounds(x, target_y):
                continue
            style_row = line_styles[row] if line_styles is not None else style
            rect = self.blit_text(line, x, target_y, style_row, opacity)
            width = max(width, rect.w)
            height = max(height, row + 1)
        return Rect(x, y, width, height)

    def blit_box(
        self,
        x: int,
        y: int,
        w: int,
        h: int,
        style: TextStyle | None = None,
        title: str = "",
    ) -> Rect:
        """Draw a rounded box border with an optional title (placeholders)."""
        style = style or TextStyle()
        if w < 2 or h < 2:
            return Rect(x, y, max(w, 0), max(h, 0))
        border = style.fg
        border_style = TextStyle(fg=border, bg=style.bg, attrs=style.attrs)
        self._put(x, y, "╭", border_style)
        self._put(x + w - 1, y, "╮", border_style)
        self._put(x, y + h - 1, "╰", border_style)
        self._put(x + w - 1, y + h - 1, "╯", border_style)
        for cx in range(x + 1, x + w - 1):
            self._put(cx, y, "─", border_style)
            self._put(cx, y + h - 1, "─", border_style)
        for cy in range(y + 1, y + h - 1):
            self._put(x, cy, "│", border_style)
            self._put(x + w - 1, cy, "│", border_style)
        if title:
            label = f"─ {title} "
            self.blit_text(label[: max(w - 2, 0)], x + 1, y, border_style)
        return Rect(x, y, w, h)

    def _put(self, x: int, y: int, char: str, style: TextStyle) -> None:
        if self.in_bounds(x, y):
            self.set(x, y, Cell(char=char, fg=style.fg, bg=style.bg, attrs=style.attrs))

    def copy(self) -> Canvas:
        clone = Canvas(self._width, self._height, bg=self.bg)
        clone._cells = list(self._cells)
        return clone

    # -- serialization -----------------------------------------------------

    def text_grid(self) -> str:
        """Plain-character view of the canvas (debugging and golden tests)."""
        rows = [
            "".join(self._cells[self._index(x, y)].char for x in range(self._width))
            for y in range(self._height)
        ]
        return "\n".join(rows)

    def render(self) -> bytes:
        """Full repaint: home cursor, then every row with batched SGR (FR-RENDER-06).

        Deterministic output: identical canvas ⇒ identical bytes (NFR-05).
        """
        out = bytearray(b"\x1b[H")
        current = ""  # active SGR sequence, "" means "unknown/reset"
        for y in range(self._height):
            out += f"\x1b[{y + 1};1H".encode()
            row_start = self._index(0, y)
            for x in range(self._width):
                cell = self._cells[row_start + x]
                sgr = cell.style().sgr()
                if sgr != current:
                    out += sgr.encode()
                    current = sgr
                char = cell.char if cell.char else " "
                out += char.encode()
        if current:
            out += b"\x1b[0m"
        return bytes(out)

    def diff(self, prev: Canvas) -> bytes:
        """Minimal update vs *prev*: cursor motion + SGR batched (FR-RENDER-07).

        Cells that match are skipped. A single ``bytes`` object is returned —
        one terminal write per frame. Returns ``b""`` when nothing changed.
        """
        if prev._width != self._width or prev._height != self._height:
            return self.render()
        out = bytearray()
        current = ""
        cursor_x = -1
        cursor_y = -1
        for y in range(self._height):
            row = y * self._width
            for x in range(self._width):
                cell = self._cells[row + x]
                old = prev._cells[row + x]
                if cell.equals(old):
                    continue
                if x != cursor_x or y != cursor_y:
                    out += f"\x1b[{y + 1};{x + 1}H".encode()
                sgr = cell.style().sgr()
                if sgr != current:
                    out += sgr.encode()
                    current = sgr
                char = cell.char if cell.char else " "
                out += char.encode()
                cursor_x = x + 1
                cursor_y = y
        if out and current:
            out += b"\x1b[0m"
        return bytes(out)
