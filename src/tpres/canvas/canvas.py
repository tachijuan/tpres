"""Cell canvas: cells, blits, full repaint, and minimal diffs.

Implements FR-RENDER-01 (cell canvas sized to the terminal), FR-RENDER-02
(truecolor), FR-RENDER-06 (full repaint semantics — ``render()`` is the frame-0
repaint), and FR-RENDER-07 (frame updates are minimal diffs: cursor motion +
SGR batched into a single byte string per frame).

The canvas is pure data: rendering produces bytes, never writes to a terminal.
The Renderer (``tpres.gfx.protocol.Renderer``) decides *whether* to emit
``render()`` or ``diff()`` (full repaint at frame 0 and whenever the image
payload set changes, FR-RENDER-06).

Protocol image payloads (FR-RENDER-03): :meth:`Canvas.blit_image` stores an
:class:`~tpres.canvas.image.ImageBlit` reference; when frames are serialized
with a :class:`~tpres.gfx.protocol.FrameEncoder` whose protocol is not
half-block, each *new or changed* blit emits its protocol payload **after all
cell writes** (iTerm2 clips inline images when cell content is written over
their lines afterwards — field test matrix, v0.1.4). An unchanged payload
persists in the terminal and is not re-emitted by later diffs.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from tpres.canvas.cell import BLANK, RGB, Cell, TextStyle, blend
from tpres.canvas.image import ImageBlit, RasterImage

if TYPE_CHECKING:  # pragma: no cover — type-only, avoids an import cycle
    from tpres.gfx.protocol import FrameEncoder


@dataclass(frozen=True)
class Rect:
    """Affected cell rectangle (x, y inclusive; w, h extents)."""

    x: int
    y: int
    w: int
    h: int


class Canvas:
    """A width×height grid of cells with terminal-escape serialization."""

    def __init__(
        self,
        width: int,
        height: int,
        bg: RGB | None = None,
        truecolor: bool = True,
    ) -> None:
        if width <= 0 or height <= 0:
            raise ValueError(f"canvas size must be positive, got {width}x{height}")
        self._width = width
        self._height = height
        self.bg = bg  # slide background color (None = terminal default)
        # FR-RENDER-02: False degrades every SGR color to its 256-color
        # approximation at serialization time.
        self._truecolor = truecolor
        self._cells: list[Cell] = [BLANK] * (width * height)
        self._images: list[ImageBlit] = []

    # -- geometry ---------------------------------------------------------

    @property
    def width(self) -> int:
        return self._width

    @property
    def height(self) -> int:
        return self._height

    @property
    def truecolor(self) -> bool:
        """Whether this canvas serializes SGR colors as 24-bit (FR-RENDER-02)."""
        return self._truecolor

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

    # -- image payloads (FR-RENDER-03/05) -----------------------------------

    def blit_image(
        self,
        img: RasterImage,
        x: int,
        y: int,
        w: int,
        h: int,
        base: RGB | None = None,
    ) -> None:
        """Store a protocol image reference at the cell rect (x, y, w, h).

        ARCH §3: the canvas stores the reference; the frame serializer emits
        the protocol payload when a non-half-block encoder is active. The
        caller is responsible for the raster cells underneath (degradation
        path and morph tweening, FR-ANIM-04).
        """
        if base is None:
            base = self.bg or (0, 0, 0)
        self._images.append(ImageBlit(image=img, x=x, y=y, w=w, h=h, base=base))

    def image_payloads(self) -> bool:
        """True when this canvas carries protocol image payload references."""
        return bool(self._images)

    def payload_fingerprint(self) -> tuple[tuple[object, ...], ...]:
        """Content identity of this canvas's payload set (FR-RENDER-06 policy).

        Canvases with equal fingerprints carry equivalent images: a payload
        already emitted to the terminal persists across frames, so the run
        loop diffs incrementally instead of re-emitting it every frame
        (see :meth:`tpres.gfx.protocol.Renderer.draw`).
        """
        return tuple(
            sorted(
                (
                    b.x,
                    b.y,
                    b.w,
                    b.h,
                    b.base,
                    b.image.width,
                    b.image.height,
                    hash(b.image.pixels),
                )
                for b in self._images
            )
        )

    def without_image_payloads(self) -> Canvas:
        """A copy whose image payload references are dropped (cells kept).

        Magic Move uses this for mid-flight frames: the raster cells tween
        (FR-ANIM-04 image box tweens) while payloads are re-emitted only at
        the exact endpoints (FR-RENDER-06 keeps mid-morph diffs incremental).
        """
        clone = self.copy()
        clone._images = []
        return clone

    def _images_by_row(self, blits: list[ImageBlit] | None = None) -> dict[int, list[ImageBlit]]:
        grouped: dict[int, list[ImageBlit]] = {}
        source = self._images if blits is None else blits
        for blit in sorted(source, key=lambda b: (b.y, b.x)):
            grouped.setdefault(blit.y, []).append(blit)
        return grouped

    def copy(self) -> Canvas:
        clone = Canvas(self._width, self._height, bg=self.bg, truecolor=self._truecolor)
        clone._cells = list(self._cells)
        clone._images = list(self._images)
        return clone

    # -- serialization -----------------------------------------------------

    def text_grid(self) -> str:
        """Plain-character view of the canvas (debugging and golden tests)."""
        rows = [
            "".join(self._cells[self._index(x, y)].char for x in range(self._width))
            for y in range(self._height)
        ]
        return "\n".join(rows)

    def _sgr(self, cell: Cell) -> str:
        """Cell SGR with the canvas truecolor flag applied (FR-RENDER-02)."""
        style = TextStyle(fg=cell.fg, bg=cell.bg, attrs=cell.attrs, truecolor=self._truecolor)
        return style.sgr()

    def render(self, encoder: FrameEncoder | None = None) -> bytes:
        """Full repaint: home cursor, then every row with batched SGR (FR-RENDER-06).

        Deterministic output: identical canvas ⇒ identical bytes (NFR-05).
        With a protocol *encoder* and stored image blits, payloads are emitted
        **after every row write** (FR-RENDER-03): iTerm2 clips an inline image
        when cell content is written over the lines it occupies afterwards —
        an image emitted inline mid-row-stream is cut to the rows written
        after it, even seconds later (field test matrix, v0.1.4). Each payload
        repositions the cursor to its own rect, so emitting last is
        position-safe.

        The repaint opens with ``ESC[2J``: inline images persist in the
        terminal across cell writes (writing spaces over an image's lines
        does not remove it), so a repaint whose payload set shrank — e.g. a
        text-only slide after an image slide — must erase the screen first
        or the stale image survives (field report, v0.1.5 slide 6).
        """
        out = bytearray(b"\x1b[2J\x1b[H")
        current = ""  # active SGR sequence, "" means "unknown/reset"
        payloads = self._payload_rows(encoder)
        for y in range(self._height):
            out += f"\x1b[{y + 1};1H".encode()
            row_start = self._index(0, y)
            for x in range(self._width):
                cell = self._cells[row_start + x]
                sgr = self._sgr(cell)
                if sgr != current:
                    out += sgr.encode()
                    current = sgr
                char = cell.char if cell.char else " "
                out += char.encode()
        if current:
            out += b"\x1b[0m"
        for y in sorted(payloads):
            out += self._payload_bytes(encoder, payloads[y])
        return bytes(out)

    def diff(self, prev: Canvas, encoder: FrameEncoder | None = None) -> bytes:
        """Minimal update vs *prev*: cursor motion + SGR batched (FR-RENDER-07).

        Cells that match are skipped. A single ``bytes`` object is returned —
        one terminal write per frame. Returns ``b""`` when nothing changed.

        FR-RENDER-06: protocol payloads are emitted for image blits that are
        new or changed vs *prev*; a payload the terminal already shows
        persists across frames, so unchanged images are not re-emitted.
        Payloads are emitted after all cell writes — see :meth:`render` for
        why (iTerm2 clips images when cells are written over them later).
        """
        if prev._width != self._width or prev._height != self._height:
            return self.render(encoder)
        payloads: dict[int, list[ImageBlit]] = {}
        if encoder is not None and encoder.protocol is not None:
            new_blits = [b for b in self._images if not any(b == old for old in prev._images)]
            if new_blits:
                payloads = self._images_by_row(new_blits)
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
                sgr = self._sgr(cell)
                if sgr != current:
                    out += sgr.encode()
                    current = sgr
                char = cell.char if cell.char else " "
                out += char.encode()
                cursor_x = x + 1
                cursor_y = y
        if out and current:
            out += b"\x1b[0m"
        for y in sorted(payloads):
            out += self._payload_bytes(encoder, payloads[y])
        return bytes(out)

    def _payload_rows(self, encoder: FrameEncoder | None) -> dict[int, list[ImageBlit]]:
        if encoder is None or encoder.protocol is None:
            return {}
        return self._images_by_row()

    def _payload_bytes(self, encoder: FrameEncoder | None, blits: list[ImageBlit]) -> bytes:
        if encoder is None or not blits:
            return b""
        out = bytearray()
        for blit in blits:
            out += f"\x1b[{blit.y + 1};{blit.x + 1}H".encode()
            out += encoder.encode_image(blit.image, blit.w, blit.h, blit.base)
        return bytes(out)
