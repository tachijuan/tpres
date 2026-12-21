"""Static slide rendering: elements → Canvas (FR-RENDER-01,08,09,10).

Turns a parsed :class:`~tpres.deck.model.Slide` into a fully painted canvas
including the status bar (FR-NAV-04). Animations (M3) and image protocols
(M5) layer on top of this static renderer; images and diagrams currently draw
placeholder boxes (FR-DIAGRAM-05-style graceful degradation).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from tpres.canvas.canvas import Canvas
from tpres.canvas.cell import RGB, Attrs, TextStyle
from tpres.deck.model import Deck, Element, ElementKind, Slide
from tpres.render.layout import content_area, percent_rect, split_placed
from tpres.render.text import HighlightHook, highlight_lines, render_figlet, wrap_spans, wrap_text

# Default palette until the style system lands (M2, FR-STYLE-*).
ACCENT: RGB = (0x5F, 0xAF, 0xD7)
CODE_FG: RGB = (0xAF, 0xD7, 0xFF)
PLACEHOLDER_FG: RGB = (0x9E, 0x9E, 0x9E)
ERROR_FG: RGB = (0xE1, 0x5C, 0x5C)
STATUS_FG: RGB = (0x1C, 0x1C, 0x1C)
STATUS_BG: RGB = (0xAF, 0xD7, 0xFF)


@dataclass
class RenderOptions:
    """Tunable rendering knobs (style-overridable in M2)."""

    margin: int = 2
    title_font: str = "standard"
    highlight: HighlightHook | None = None
    status_bar: bool = True
    gap: int = 1


@dataclass
class SlideRenderer:
    """Renders slides deterministically at a fixed virtual size (NFR-05)."""

    width: int
    height: int
    options: RenderOptions = field(default_factory=RenderOptions)

    def render(self, deck: Deck, slide: Slide, index: int, style_name: str = "default") -> Canvas:
        canvas = Canvas(self.width, self.height)
        area = content_area(self.width, self.height, margin=self.options.margin)
        if slide.placeholder is not None:
            self._render_placeholder(canvas, slide, area)
        else:
            self._render_elements(canvas, slide, area)
        if self.options.status_bar:
            self._render_status_bar(canvas, deck, slide, index, style_name)
        return canvas

    # -- internals ---------------------------------------------------------

    def _render_placeholder(self, canvas: Canvas, slide: Slide, area) -> None:
        style = TextStyle(fg=ERROR_FG)
        title = " slide parse error "
        box_w = min(area.w, max(len(title) + 4, 40))
        canvas.blit_box(
            area.x + (area.w - box_w) // 2,
            area.y + 1,
            box_w,
            5,
            style,
            title=title,
        )
        message = wrap_text(slide.placeholder or "", box_w - 4)[:2]
        for row, line in enumerate(message):
            canvas.blit_text(line, area.x + (area.w - len(line)) // 2, area.y + 3 + row, style)
        loc = f"{slide.file}:{slide.line}"
        canvas.blit_text(
            loc,
            area.x + (area.w - len(loc)) // 2,
            area.y + 2,
            TextStyle(fg=PLACEHOLDER_FG),
        )

    def _render_elements(self, canvas: Canvas, slide: Slide, area) -> None:
        absolute, flow = split_placed(slide.elements)
        for element in absolute:
            rect = percent_rect(element.rect, area)  # type: ignore[arg-type]
            self._render_element(canvas, element, rect.x, rect.y, rect.w, rect.h)
        cursor_y = area.y
        for element in flow:
            lines = self._element_lines(element, area.w)
            height = len(lines)
            if cursor_y + height > area.y + area.h:
                break  # clipped: overflow content is dropped (static layout)
            self._blit_element(canvas, element, area.x, cursor_y, lines)
            cursor_y += height + self.options.gap

    def _element_lines(self, element: Element, width: int) -> list:
        """Pre-render an element into styled lines: list[(text, TextStyle)]."""
        if element.kind is ElementKind.FIGLET:
            figlet = render_figlet(element.text, font=self.options.title_font)
            if figlet is not None:
                style = TextStyle(fg=ACCENT, attrs=Attrs.BOLD)
                return [[(line, style)] for line in figlet]
            style = TextStyle(fg=ACCENT, attrs=Attrs.BOLD)
            return [[(line, style)] for line in wrap_text(element.text, width)]
        if element.kind is ElementKind.TEXT:
            if element.level == 1:
                style = TextStyle(fg=ACCENT, attrs=Attrs.BOLD)
                return [[(line, style)] for line in wrap_text(element.text, width)]
            if element.level > 0:
                style = TextStyle(attrs=Attrs.BOLD)
                return [[(line, style)] for line in wrap_text(element.text, width)]
            if element.spans:
                wrapped = wrap_spans(element.spans, width)
                return [[(text, style) for text, style in runs] for runs in wrapped]
            return [[(line, TextStyle())] for line in wrap_text(element.text, width)]
        if element.kind is ElementKind.CODE:
            base = TextStyle(fg=CODE_FG)
            styled = highlight_lines(element.text, element.lang, self.options.highlight, base)
            return [[(text, style) for text, style in line] for line in styled]
        # IMAGE / DIAGRAM are measured as placeholder boxes (3 rows).
        return [[""] for _ in range(3)]

    def _blit_element(self, canvas: Canvas, element: Element, x: int, y: int, lines: list) -> None:
        if element.kind in (ElementKind.IMAGE, ElementKind.DIAGRAM):
            label = self._placeholder_label(element)
            box_w = max(canvas.width - 2 * x - 2, 10)
            style = TextStyle(fg=PLACEHOLDER_FG)
            canvas.blit_box(x, y, box_w, len(lines) + 2, style, title=label[: box_w - 4])
            hint = "renders in a later milestone"
            canvas.blit_text(hint, x + 2, y + (len(lines) + 2) // 2, style)
            return
        for row, runs in enumerate(lines):
            for text, style in runs:
                canvas.blit_text(text, x, y + row, style, opacity=element.opacity)

    def _placeholder_label(self, element: Element) -> str:
        if element.kind is ElementKind.DIAGRAM:
            return f" diagram: {element.lang or 'unknown'} "
        name = element.image_raw or (str(element.image_path) if element.image_path else "?")
        alt = element.image_alt or "image"
        return f" {alt} ({name}) "[:60]

    def _render_element(
        self, canvas: Canvas, element: Element, x: int, y: int, w: int, h: int
    ) -> None:
        lines = self._element_lines(element, max(w, 1))[: max(h - 2, 1)]
        if element.kind in (ElementKind.IMAGE, ElementKind.DIAGRAM):
            label = self._placeholder_label(element)
            canvas.blit_box(x, y, max(w, 6), max(h, 3), TextStyle(fg=PLACEHOLDER_FG), title=label)
            return
        for row, runs in enumerate(lines):
            for text, style in runs:
                canvas.blit_text(text[:w], x, y + row, style, opacity=element.opacity)

    def _render_status_bar(
        self, canvas: Canvas, deck: Deck, slide: Slide, index: int, style_name: str
    ) -> None:
        """One-line status bar: ``slide i/N``, deck title, style name (FR-NAV-04)."""
        total = len(deck.slides)
        left = f" {index + 1}/{total} "
        title = deck.title or slide.title or ""
        if title:
            left += f" {title} "
        style_part = f" {style_name} "
        width = canvas.width
        style = TextStyle(fg=STATUS_FG, bg=STATUS_BG)
        canvas.blit_text(" " * width, 0, canvas.height - 1, style)
        canvas.blit_text(left[: width - len(style_part) - 1], 0, canvas.height - 1, style)
        if width > len(style_part):
            canvas.blit_text(style_part, width - len(style_part), canvas.height - 1, style)
