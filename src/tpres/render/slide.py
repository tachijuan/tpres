"""Static slide rendering: elements → Canvas (FR-RENDER-01,08,09,10).

Turns a parsed :class:`~tpres.deck.model.Slide` into a fully painted canvas
including the status bar (FR-NAV-04). Palette, margins, and the title font come
from the style system (M2, FR-STYLE-*): the renderer consumes a validated
:class:`~tpres.style.model.Style` and never raw TOML (FR-STYLE-06). Animations
(M3) and image protocols (M5) layer on top of this static renderer; images and
diagrams currently draw placeholder boxes (FR-DIAGRAM-05-style graceful
degradation).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from tpres.anim.morph import ElementPlacement
from tpres.canvas.canvas import Canvas, Rect
from tpres.canvas.cell import RGB, Attrs, TextStyle, blend
from tpres.deck.model import Deck, Element, ElementKind, Slide
from tpres.render.layout import content_area, percent_rect, split_placed
from tpres.render.text import HighlightHook, highlight_lines, render_figlet, wrap_spans, wrap_text
from tpres.style.loader import load_style
from tpres.style.model import Style

# Baseline palette — identical to the builtin "default" style (FR-STYLE-04).
# Kept as module constants for backward compatibility; the Style object is
# the source of truth for rendering (FR-STYLE-06).
ACCENT: RGB = (0x5F, 0xAF, 0xD7)
CODE_FG: RGB = (0xAF, 0xD7, 0xFF)
PLACEHOLDER_FG: RGB = (0x9E, 0x9E, 0x9E)
ERROR_FG: RGB = (0xE1, 0x5C, 0x5C)
STATUS_FG: RGB = (0x1C, 0x1C, 0x1C)
STATUS_BG: RGB = (0xAF, 0xD7, 0xFF)

# Columns a `slide-in` element travels from the left (FR-ANIM-03).
SLIDE_IN_COLUMNS = 10


def _entrance_effect(element: Element) -> str | None:
    """Resolve an element's entrance effect name, or None when unanimated.

    ``tte:<name>`` effects are driven by the M6 adapter (FR-ANIM-06); until
    then they degrade to ``fade-in`` (NFR-07).
    """
    if element.anim is None:
        return None
    name = element.anim.name
    if name.startswith("tte:"):
        return "fade-in"
    return name


def _apply_entrance(
    element: Element, x: int, lines: list, progress: float
) -> tuple[int, list, float]:
    """Apply an entrance effect at *progress*; returns (x, lines, opacity).

    At ``progress >= 1.0`` or without ``anim:`` this is the identity, so the
    static render path stays byte-identical to pre-M3 output (M1/M2 goldens).
    """
    effect = _entrance_effect(element)
    if effect is None or progress >= 1.0:
        return x, lines, element.opacity
    if effect == "slide-in":
        # The element travels in from the left over its dur (FR-ANIM-03).
        return x + round((1.0 - progress) * SLIDE_IN_COLUMNS), lines, element.opacity
    opacity = element.opacity * max(progress, 0.0)
    if effect == "typewriter":
        lines = _reveal_prefix(lines, progress)
    return x, lines, opacity


def _reveal_prefix(lines: list, progress: float) -> list:
    """Typewriter effect: reveal only the first ``progress`` fraction of chars."""
    total = sum(len(text) for runs in lines for text, _ in runs)
    if total <= 0:
        return lines
    remaining = int(total * min(max(progress, 0.0), 1.0))
    out: list = []
    for runs in lines:
        revealed: list = []
        for text, style in runs:
            if remaining <= 0:
                break
            take = min(len(text), remaining)
            revealed.append((text[:take], style))
            remaining -= take
        out.append(revealed)
        if remaining <= 0:
            break
    return out


@dataclass
class RenderOptions:
    """Tunable rendering knobs; ``None`` defers to the style (FR-STYLE-07)."""

    margin: int | None = None
    title_font: str | None = None
    highlight: HighlightHook | None = None
    status_bar: bool | None = None
    gap: int | None = None


@dataclass(frozen=True)
class _Effective:
    """RenderOptions values after style resolution."""

    margin: int
    gap: int
    title_font: str
    status_bar: bool


@dataclass
class SlideRenderer:
    """Renders slides deterministically at a fixed virtual size (NFR-05).

    Without an explicit *style*, the builtin ``default`` style is used
    (FR-STYLE-04); :class:`~tpres.present.session.Session` resolves the deck's
    style (FR-STYLE-07) and passes it in.
    """

    width: int
    height: int
    options: RenderOptions = field(default_factory=RenderOptions)
    style: Style | None = None

    def __post_init__(self) -> None:
        style = self.style if self.style is not None else load_style("default")
        self.style = style
        palette = style.palette
        self._background = palette.background
        self._text_fg = palette.text
        self._heading_fg = palette.heading
        self._accent = palette.accent
        self._code_fg = palette.code
        self._placeholder_fg = palette.placeholder
        self._error_fg = palette.error
        self._status_fg = palette.status_fg
        self._status_bg = palette.status_bg
        options = self.options
        layout = style.layout
        self._effective = _Effective(
            margin=options.margin if options.margin is not None else layout.margin,
            gap=options.gap if options.gap is not None else layout.gap,
            title_font=options.title_font or style.typography.title_font,
            status_bar=(
                options.status_bar if options.status_bar is not None else layout.status_bar
            ),
        )

    def render(self, deck: Deck, slide: Slide, index: int, style_name: str = "default") -> Canvas:
        canvas = Canvas(self.width, self.height, bg=self._background)
        if self._background is not None:
            canvas.fill(" ", TextStyle(bg=self._background))
        area = content_area(self.width, self.height, margin=self._effective.margin)
        if slide.placeholder is not None:
            self._render_placeholder(canvas, slide, area)
        else:
            self._render_elements(canvas, slide, area)
        if self._effective.status_bar:
            self._render_status_bar(canvas, deck, slide, index, style_name)
        return canvas

    def render_anim(
        self,
        deck: Deck,
        slide: Slide,
        index: int,
        style_name: str = "default",
        reveals: Mapping[int, float] | None = None,
    ) -> Canvas:
        """Render a slide mid-build with per-element entrance progress (FR-ANIM-03).

        *reveals* maps element indices (positions in ``slide.elements``) to
        entrance progress in ``[0, 1]``: ``0`` hides the element, ``1`` renders
        it exactly like :meth:`render`. Elements absent from the mapping are
        fully revealed. Layout is static — hidden elements still reserve their
        space, so revealed content never jumps (deterministic, NFR-05).
        """
        reveals = reveals or {}
        canvas = Canvas(self.width, self.height, bg=self._background)
        if self._background is not None:
            canvas.fill(" ", TextStyle(bg=self._background))
        area = content_area(self.width, self.height, margin=self._effective.margin)
        if slide.placeholder is not None:
            self._render_placeholder(canvas, slide, area)
        else:
            placed = list(enumerate(slide.elements))
            absolute = [(i, el) for i, el in placed if el.rect is not None]
            flow = [(i, el) for i, el in placed if el.rect is None]
            for i, element in absolute:
                rect = percent_rect(element.rect, area)  # type: ignore[arg-type]
                self._render_element(
                    canvas,
                    element,
                    rect.x,
                    rect.y,
                    rect.w,
                    rect.h,
                    progress=reveals.get(i, 1.0),
                )
            cursor_y = area.y
            for i, element in flow:
                lines = self._element_lines(element, area.w)
                height = len(lines)
                if cursor_y + height > area.y + area.h:
                    break  # clipped: overflow content is dropped (static layout)
                self._blit_element(
                    canvas,
                    element,
                    area.x,
                    cursor_y,
                    lines,
                    progress=reveals.get(i, 1.0),
                )
                cursor_y += height + self._effective.gap
        if self._effective.status_bar:
            self._render_status_bar(canvas, deck, slide, index, style_name)
        return canvas

    def element_rects(self, deck: Deck, slide: Slide) -> list[Rect]:
        """Per-element cell rects under the static layout (M4 Magic Move).

        The same math as :meth:`_render_elements`: absolute rects go through
        :func:`~tpres.render.layout.percent_rect`; flow elements stack from
        the area top with the same clipping rule — a clipped element gets a
        zero-size rect (morph then treats it as "nothing to tween"). Flow
        widths are the longest rendered line, so tween regions stay tight
        around visible cells.
        """
        area = content_area(self.width, self.height, margin=self._effective.margin)
        rects: list[Rect] = [Rect(0, 0, 0, 0) for _ in slide.elements]
        cursor_y = area.y
        for index, element in enumerate(slide.elements):
            if element.rect is not None:
                rects[index] = percent_rect(element.rect, area)  # type: ignore[arg-type]
                continue
            lines = self._element_lines(element, area.w)
            height = len(lines)
            if cursor_y + height > area.y + area.h:
                continue  # clipped: overflow content is dropped (static layout)
            width = max(
                (sum(len(text) for text, _ in runs) for runs in lines),
                default=1,
            )
            rects[index] = Rect(area.x, cursor_y, max(width, 1), height)
            cursor_y += height + self._effective.gap
        return rects

    def placements(self, deck: Deck, slide: Slide) -> list[ElementPlacement]:
        """Element kind + cell rect per element, for :mod:`tpres.anim.morph`."""
        return [
            ElementPlacement(kind=element.kind, rect=rect)
            for element, rect in zip(slide.elements, self.element_rects(deck, slide), strict=True)
        ]

    # -- internals ---------------------------------------------------------

    def _on_bg(self, style: TextStyle) -> TextStyle:
        """Apply the style background to blits that do not set their own bg."""
        if self._background is None or style.bg is not None:
            return style
        return TextStyle(
            fg=style.fg, bg=self._background, attrs=style.attrs, truecolor=style.truecolor
        )

    def _render_placeholder(self, canvas: Canvas, slide: Slide, area) -> None:
        style = self._on_bg(TextStyle(fg=self._error_fg))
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
            self._on_bg(TextStyle(fg=self._placeholder_fg)),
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
            cursor_y += height + self._effective.gap

    def _element_lines(self, element: Element, width: int) -> list:
        """Pre-render an element into styled lines: list[(text, TextStyle)]."""
        if element.kind is ElementKind.FIGLET:
            figlet = render_figlet(element.text, font=self._effective.title_font)
            if figlet is not None:
                style = TextStyle(fg=self._accent, attrs=Attrs.BOLD)
                return [[(line, style)] for line in figlet]
            style = TextStyle(fg=self._accent, attrs=Attrs.BOLD)
            return [[(line, style)] for line in wrap_text(element.text, width)]
        if element.kind is ElementKind.TEXT:
            if element.level == 1:
                style = TextStyle(fg=self._accent, attrs=Attrs.BOLD)
                return [[(line, style)] for line in wrap_text(element.text, width)]
            if element.level > 0:
                style = TextStyle(fg=self._heading_fg, attrs=Attrs.BOLD)
                return [[(line, style)] for line in wrap_text(element.text, width)]
            if element.spans:
                wrapped = wrap_spans(element.spans, width)
                return [[(text, style) for text, style in runs] for runs in wrapped]
            body = TextStyle(fg=self._text_fg)
            return [[(line, body)] for line in wrap_text(element.text, width)]
        if element.kind is ElementKind.CODE:
            base = TextStyle(fg=self._code_fg)
            styled = highlight_lines(element.text, element.lang, self.options.highlight, base)
            return [[(text, style) for text, style in line] for line in styled]
        # IMAGE / DIAGRAM are measured as placeholder boxes (3 rows).
        return [[""] for _ in range(3)]

    def _blit_element(
        self,
        canvas: Canvas,
        element: Element,
        x: int,
        y: int,
        lines: list,
        progress: float = 1.0,
    ) -> None:
        if element.kind in (ElementKind.IMAGE, ElementKind.DIAGRAM):
            if progress <= 0.0:
                return
            label = self._placeholder_label(element)
            box_w = max(canvas.width - 2 * x - 2, 10)
            fg = self._placeholder_fg
            if progress < 1.0:
                base = self._background or (0, 0, 0)
                fg = blend(base, fg, progress, base)
            style = self._on_bg(TextStyle(fg=fg))
            canvas.blit_box(x, y, box_w, len(lines) + 2, style, title=label[: box_w - 4])
            hint = "renders in a later milestone"
            canvas.blit_text(hint, x + 2, y + (len(lines) + 2) // 2, style)
            return
        if progress <= 0.0:
            return
        x, lines, opacity = _apply_entrance(element, x, lines, progress)
        for row, runs in enumerate(lines):
            for text, style in runs:
                canvas.blit_text(text, x, y + row, self._on_bg(style), opacity=opacity)

    def _placeholder_label(self, element: Element) -> str:
        if element.kind is ElementKind.DIAGRAM:
            return f" diagram: {element.lang or 'unknown'} "
        name = element.image_raw or (str(element.image_path) if element.image_path else "?")
        alt = element.image_alt or "image"
        return f" {alt} ({name}) "[:60]

    def _render_element(
        self,
        canvas: Canvas,
        element: Element,
        x: int,
        y: int,
        w: int,
        h: int,
        progress: float = 1.0,
    ) -> None:
        lines = self._element_lines(element, max(w, 1))[: max(h - 2, 1)]
        if element.kind in (ElementKind.IMAGE, ElementKind.DIAGRAM):
            if progress <= 0.0:
                return
            label = self._placeholder_label(element)
            fg = self._placeholder_fg
            if progress < 1.0:
                base = self._background or (0, 0, 0)
                fg = blend(base, fg, progress, base)
            border = self._on_bg(TextStyle(fg=fg))
            canvas.blit_box(x, y, max(w, 6), max(h, 3), border, title=label)
            return
        self._blit_lines(canvas, element, x, y, lines, w, progress)

    def _blit_lines(
        self,
        canvas: Canvas,
        element: Element,
        x: int,
        y: int,
        lines: list,
        width: int,
        progress: float,
    ) -> None:
        """Blit styled lines with entrance-effect transforms (FR-ANIM-03).

        At ``progress=1.0`` (or for elements without ``anim:``) the blit is
        byte-identical to the unanimated path; partial progress shifts,
        fades, or reveals characters depending on the effect.
        """
        x, lines, opacity = _apply_entrance(element, x, lines, progress)
        for row, runs in enumerate(lines):
            for text, style in runs:
                canvas.blit_text(text[:width], x, y + row, self._on_bg(style), opacity=opacity)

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
        style = TextStyle(fg=self._status_fg, bg=self._status_bg)
        canvas.blit_text(" " * width, 0, canvas.height - 1, style)
        canvas.blit_text(left[: width - len(style_part) - 1], 0, canvas.height - 1, style)
        if width > len(style_part):
            canvas.blit_text(style_part, width - len(style_part), canvas.height - 1, style)
