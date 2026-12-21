"""Layout engine: geometry for element placement (FR-RENDER-01,05).

Percent-of-slide directive rects (FR-PARSE-05 x/y/w/h) map onto the content
area; elements without rects flow vertically with margins. Layout is pure
geometry — no canvas writes happen here.
"""

from __future__ import annotations

from dataclasses import dataclass

from tpres.canvas.canvas import Rect as CanvasRect
from tpres.deck.model import Element


@dataclass(frozen=True)
class ContentArea:
    """The usable slide area inside margins, above the status bar."""

    x: int
    y: int
    w: int
    h: int


def content_area(width: int, height: int, margin: int = 2, status_rows: int = 1) -> ContentArea:
    """Compute the content rectangle for a slide of *width*×*height* cells."""
    x = margin
    y = 0
    w = max(width - 2 * margin, 1)
    h = max(height - status_rows - margin // 2, 1)
    return ContentArea(x=x, y=y, w=w, h=h)


def percent_rect(rect, area: ContentArea) -> CanvasRect:
    """Convert a percent-of-slide :class:`~tpres.deck.model.Rect` to cells."""
    x = area.x + round(rect.x / 100.0 * area.w)
    y = area.y + round(rect.y / 100.0 * area.h)
    w = max(round(rect.w / 100.0 * area.w), 1)
    h = max(round(rect.h / 100.0 * area.h), 1)
    x = min(max(x, area.x), area.x + area.w)
    y = min(max(y, area.y), area.y + area.h)
    w = min(w, area.x + area.w - x)
    h = min(h, area.y + area.h - y)
    return CanvasRect(x=max(x, 0), y=max(y, 0), w=max(w, 0), h=max(h, 0))


@dataclass
class FlowCursor:
    """Vertical flow state for stacking elements."""

    area: ContentArea
    gap: int = 1

    def next_block(self, height: int) -> tuple[int, int] | None:
        """Reserve *height* rows at the cursor; None when the area is full."""
        if self.cursor_y + height > self.area.y + self.area.h:
            return None
        y = self.cursor_y
        self.cursor_y += height + self.gap
        return self.area.x, y

    cursor_y: int = 0

    def __post_init__(self) -> None:
        if self.cursor_y == 0:
            self.cursor_y = self.area.y


def split_placed(elements: list[Element]) -> tuple[list[Element], list[Element]]:
    """Partition elements into (absolutely-placed, flow) lists."""
    absolute = [el for el in elements if el.rect is not None]
    flow = [el for el in elements if el.rect is None]
    return absolute, flow
