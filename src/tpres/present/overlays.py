"""Modal overlays drawn as canvas layers (FR-NAV-01, ARCH §1/§2).

Three overlays ship, all dismissed with ``Esc`` (FR-NAV keymap) and layered
*above* slide content and ink but *below* the B/W screens (ARCH §1 z-order):

- **Help** (``F1`` / ``?``): the keymap table from :mod:`tpres.present.keymap`
  — the bindings are data (FR-NAV-02), so the overlay always matches them.
- **Slide list** (``Ctrl+S``): mini text renders + titles of the visible
  slides (``skip`` slides are excluded, FR-NAV-03); arrows move the selection,
  ``Enter`` jumps. Mini renders are pre-rendered once when the overlay opens,
  so per-frame cost is a blit.
- **Speaker notes** (``Ctrl+N``, FR-NAV stretch): the current slide's
  ``notes=`` text (FR-PARSE-05).

The status bar stays visible under overlays (owner decision 1: always on).
Every draw function degrades gracefully at small virtual sizes: boxes clamp
to the canvas and overflowing rows are replaced by a ``+N more`` hint.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from tpres.canvas.canvas import Canvas
from tpres.canvas.cell import RGB, Attrs, TextStyle
from tpres.present.keymap import help_rows
from tpres.render.text import wrap_text
from tpres.style.model import Style

OVERLAY_HELP = "help"
OVERLAY_SLIDES = "slides"
OVERLAY_NOTES = "notes"
OVERLAYS = (OVERLAY_HELP, OVERLAY_SLIDES, OVERLAY_NOTES)

# Slide-list mini-render geometry (cells). Boxes are border + title row +
# mini render; page geometry is derived from the live canvas at draw time.
MINI_W = 28
MINI_H = 4
BOX_W = MINI_W + 4
BOX_H = MINI_H + 4


@dataclass
class SlideListEntry:
    """One slide-list row: deck index, title, and a pre-rendered mini canvas."""

    index: int  # deck index (FR-NAV-03: skip slides never appear here)
    title: str
    mini: Canvas | None = None


@dataclass
class SlideListState:
    """Selection state for the slide-list overlay (Ctrl+S).

    ``pos`` indexes :attr:`entries` (visible slides only). Paging is a pure
    function of ``pos`` and the live canvas geometry, so the same state
    renders correctly at any terminal size.
    """

    entries: list[SlideListEntry] = field(default_factory=list)
    pos: int = 0

    def __bool__(self) -> bool:
        return bool(self.entries)

    def move(self, step: int) -> None:
        """Move the selection by *step*, clamped to the entry list."""
        if not self.entries:
            return
        self.pos = min(max(self.pos + step, 0), len(self.entries) - 1)

    def jump_to_slide(self, deck_index: int) -> None:
        """Move the selection onto a deck index when it is visible."""
        for pos, entry in enumerate(self.entries):
            if entry.index == deck_index:
                self.pos = pos
                return

    @property
    def selected(self) -> SlideListEntry | None:
        if not self.entries:
            return None
        return self.entries[min(max(self.pos, 0), len(self.entries) - 1)]


def _panel_style(style: Style) -> tuple[TextStyle, TextStyle, TextStyle]:
    """(border, title, body) text styles derived from the style palette."""
    palette = style.palette
    # Use a dark background to make overlays opaque (block text behind)
    overlay_bg = (0x1C, 0x1C, 0x1C)  # dark gray background
    border = TextStyle(fg=palette.placeholder, bg=overlay_bg)
    title = TextStyle(fg=palette.accent, bg=overlay_bg, attrs=Attrs.BOLD)
    body = TextStyle(fg=palette.text, bg=overlay_bg)
    return border, title, body


def _centered_box(canvas: Canvas, box_w: int, box_h: int) -> tuple[int, int]:
    """Top-left of a box centered in the canvas, keeping the status row free."""
    x = max((canvas.width - box_w) // 2, 0)
    usable_h = max(canvas.height - 1, 1)  # bottom row stays: status bar (FR-NAV-04)
    y = max((usable_h - box_h) // 2, 0)
    return x, y


# -- help overlay (F1 / ?) -----------------------------------------------------


def draw_help(canvas: Canvas, style: Style) -> None:
    """Draw the keymap table (FR-NAV-01/02): every binding, from the data table."""
    border, title, body = _panel_style(style)
    rows = help_rows()
    key_width = min(max((len(keys) for keys, _ in rows), default=8) + 1, 18)
    inner_w = max(min(canvas.width - 8, 66) - 4, 20)
    box_w = min(canvas.width - 2, inner_w + 4)
    max_rows = max(min(canvas.height - 4, len(rows) + 2), 1)
    box_h = max_rows + 2
    x, y = _centered_box(canvas, box_w, box_h)
    canvas.blit_box(x, y, box_w, box_h, border, title=" tpres keys ")
    visible = max_rows - 1
    overflow = max(len(rows) - visible, 0)
    for row, (keys, description) in enumerate(rows[:visible]):
        line = f" {keys:<{key_width}} {description}"[: box_w - 4]
        canvas.blit_text(line, x + 2, y + 1 + row, body)
    if overflow:
        hint = f" +{overflow} more — Esc closes "
        canvas.blit_text(hint[: box_w - 4], x + 2, y + box_h - 2, title)


# -- slide-list overlay (Ctrl+S) -------------------------------------------------


def slide_list_geometry(width: int, height: int) -> tuple[int, int]:
    """(columns, rows) of mini boxes that fit a *width*×*height* canvas (min 1×1)."""
    cols = max((width - 4) // (BOX_W + 2), 1)
    rows = max((height - 4) // (BOX_H + 1), 1)
    return cols, rows


def draw_slide_list(canvas: Canvas, state: SlideListState, style: Style) -> None:
    """Draw the slide-list overlay: mini text renders + titles (FR-NAV-01).

    The selected entry is highlighted; ``Enter`` jumps to it (the session
    owns that), arrows move the selection, ``Esc``/``Ctrl+S`` closes.
    """
    if not state:
        return
    border, title, body = _panel_style(style)
    cols, rows = slide_list_geometry(canvas.width, canvas.height)
    page_size = cols * rows
    page = state.pos // page_size
    start = page * page_size
    page_entries = state.entries[start : start + page_size]
    grid_w = cols * (BOX_W + 2) - 2
    grid_h = rows * (BOX_H + 1) - 1
    box_w = min(BOX_W, max((canvas.width - 4) // max(cols, 1) - 1, 10))
    box_h = min(BOX_H, max((canvas.height - 3) // max(rows, 1) - 1, 5))
    x0 = max((canvas.width - grid_w) // 2, 1)
    y0 = max((max(canvas.height - 1, 1) - grid_h) // 2, 1)
    for slot, entry in enumerate(page_entries):
        col, row = slot % cols, slot // cols
        bx = x0 + col * (BOX_W + 2)
        by = y0 + row * (BOX_H + 1)
        selected = start + slot == state.pos
        entry_border = title if selected else border
        marker = "▶ " if selected else "  "
        label = f"{marker}{entry.index + 1}/{len(state.entries)} {entry.title}"
        canvas.blit_box(bx, by, box_w, box_h, entry_border, title=label[: box_w - 4])
        if entry.mini is not None:
            blit_canvas(canvas, entry.mini, bx + 2, by + 2, max_w=box_w - 4, max_h=box_h - 3)
        elif entry.title:
            for r, line in enumerate(wrap_text(entry.title, box_w - 4)[: max(box_h - 4, 1)]):
                canvas.blit_text(line, bx + 2, by + 2 + r, body)
    if len(state.entries) > page_size:
        pages = (len(state.entries) + page_size - 1) // page_size
        hint = f" page {page + 1}/{pages} — Enter jumps, Esc closes "
        canvas.blit_text(hint[: grid_w + 2], x0, min(y0 + grid_h, canvas.height - 2), body)


def blit_canvas(
    dst: Canvas,
    src: Canvas,
    x: int,
    y: int,
    max_w: int | None = None,
    max_h: int | None = None,
) -> None:
    """Copy *src*'s cells into *dst* at (x, y), clipped to both canvases."""
    limit_w = min(src.width, max_w) if max_w else src.width
    limit_h = min(src.height, max_h) if max_h else src.height
    for row in range(limit_h):
        for col in range(limit_w):
            if dst.in_bounds(x + col, y + row):
                dst.set(x + col, y + row, src.get(col, row))


# -- speaker-notes overlay (Ctrl+N, stretch) --------------------------------------


def draw_notes(canvas: Canvas, text: str, style: Style) -> None:
    """Draw the speaker-notes overlay for the current slide (FR-NAV stretch)."""
    border, title, body = _panel_style(style)
    content = text.strip() or "(no speaker notes)"
    box_w = min(max(canvas.width - 8, 20), 72)
    inner_w = box_w - 4
    lines = wrap_text(content, inner_w)
    max_lines = max(canvas.height - 6, 1)
    overflow = max(len(lines) - (max_lines - 1), 0)
    lines = lines[: max_lines - 1]
    box_h = min(len(lines) + 3, max(canvas.height - 3, 3))
    x, y = _centered_box(canvas, box_w, box_h)
    canvas.blit_box(x, y, box_w, box_h, border, title=" speaker notes ")
    for row, line in enumerate(lines):
        canvas.blit_text(line[:inner_w], x + 2, y + 1 + row, body)
    if overflow:
        hint = f" +{overflow} more lines — Ctrl+N/Esc closes "
        canvas.blit_text(hint[: box_w - 4], x + 2, y + box_h - 2, title)


def pointer_color(style: Style) -> RGB:
    """The color used for tpres's pointer marker (style accent, FR-RENDER-10)."""
    return style.palette.accent


__all__ = [
    "BOX_H",
    "BOX_W",
    "MINI_H",
    "MINI_W",
    "OVERLAY_HELP",
    "OVERLAY_NOTES",
    "OVERLAY_SLIDES",
    "OVERLAYS",
    "SlideListEntry",
    "SlideListState",
    "blit_canvas",
    "draw_help",
    "draw_notes",
    "draw_slide_list",
    "pointer_color",
    "slide_list_geometry",
]
