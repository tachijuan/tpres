"""Static slide rendering: elements → Canvas (FR-RENDER-01,08,09,10).

Turns a parsed :class:`~tpres.deck.model.Slide` into a fully painted canvas
including the status bar (FR-NAV-04). Palette, margins, and the title font come
from the style system (M2, FR-STYLE-*): the renderer consumes a validated
:class:`~tpres.style.model.Style` and never raw TOML (FR-STYLE-06). Animations
(M3) and image protocols (M5) layer on top of this static renderer. Diagrams
render through the plugin registry (M7, FR-DIAGRAM-*): capability negotiation
owns the format (FR-DIAGRAM-07), renders are disk-cached (FR-DIAGRAM-03), and
a missing plugin or binary degrades to a placeholder box naming the gap
(FR-DIAGRAM-05, NFR-07).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from tpres.anim.morph import ElementPlacement
from tpres.anim.tte import TteAdapter, overlay_tte, tte_effect_name
from tpres.canvas.canvas import Canvas, Rect
from tpres.canvas.cell import RGB, Attrs, TextStyle, blend
from tpres.canvas.image import (
    CELL_H_PX,
    CELL_W_PX,
    ImageCache,
    RasterImage,
    composite_opacity,
    crop_raster,
    fit_cells,
    scale_raster,
)
from tpres.deck.model import Deck, Element, ElementKind, Slide
from tpres.diagrams.registry import DiagramRegistry, DiagramRender, default_registry
from tpres.gfx.halfblock import rasterize_halfblock
from tpres.gfx.protocol import get_protocol
from tpres.render.layout import ContentArea, content_area, percent_rect, split_placed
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

    ``tte:<name>`` effects are driven by the :mod:`tpres.anim.tte` adapter
    (FR-ANIM-06): the underlying text fades in via ``fade-in`` while the
    adapter overlays the effect. When the drive fails (unknown effect, no
    TTE install) the fade-in *is* the degradation (NFR-07).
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

    *protocol* selects the image path (FR-RENDER-03): ``halfblock`` (default)
    rasterizes images into cells; ``iterm2``/``kitty``/``sixel`` additionally
    store payload references for the frame serializer. *truecolor* degrades
    SGR colors to 256 approximations (FR-RENDER-02). *tte* is the FR-ANIM-06
    effect adapter for ``anim=tte:<name>`` entrances; one is created when not
    injected (sessions share theirs so drives are cached once per process).
    *diagrams* is the FR-DIAGRAM-02 plugin registry driving diagram elements;
    the process-wide default is used when not injected (tests inject fakes).
    """

    width: int
    height: int
    options: RenderOptions = field(default_factory=RenderOptions)
    style: Style | None = None
    protocol: str = "halfblock"
    truecolor: bool = True
    tte: TteAdapter | None = None
    diagrams: DiagramRegistry | None = None

    def __post_init__(self) -> None:
        self._payload_protocol = get_protocol(self.protocol)
        self._truecolor = self.truecolor
        self._image_cache = ImageCache()
        self._tte = self.tte if self.tte is not None else TteAdapter()
        self._diagrams = self.diagrams if self.diagrams is not None else default_registry()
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
        canvas = Canvas(self.width, self.height, bg=self._background, truecolor=self._truecolor)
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
        canvas = Canvas(self.width, self.height, bg=self._background, truecolor=self._truecolor)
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
                if element.kind is ElementKind.IMAGE:
                    placement = self._flow_place(element, area, cursor_y)
                    if placement is not None:
                        img, ix, iy, iw, ih = placement
                        self._draw_image(
                            canvas,
                            element,
                            img,
                            ix,
                            iy,
                            iw,
                            ih,
                            progress=reveals.get(i, 1.0),
                        )
                        cursor_y += ih + self._effective.gap
                        continue
                elif element.kind is ElementKind.DIAGRAM:
                    progress = reveals.get(i, 1.0)
                    result, placement = self._place_flow_diagram(element, area, cursor_y)
                    if placement is not None:
                        img, ix, iy, iw, ih = placement
                        self._draw_image(
                            canvas,
                            element,
                            img,
                            ix,
                            iy,
                            iw,
                            ih,
                            progress=progress,
                        )
                        cursor_y += ih + self._effective.gap
                        continue
                    # FR-DIAGRAM-05: placeholder naming the plugin gap (NFR-07).
                    lines = self._element_lines(element, area.w)
                    if cursor_y + len(lines) > area.y + area.h:
                        break  # clipped: overflow content is dropped
                    self._draw_diagram_placeholder(
                        canvas, element, area.x, cursor_y, result.reason, progress=progress
                    )
                    cursor_y += len(lines) + self._effective.gap
                    continue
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

    def content_rect(self) -> Rect:
        """The content-area rect under the effective style (FR-RENDER-01).

        Exposed for animation code that needs a stable overlay region
        (M6 TTE transitions, FR-ANIM-06).
        """
        area = content_area(self.width, self.height, margin=self._effective.margin)
        return Rect(area.x, area.y, area.w, area.h)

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
            if element.kind is ElementKind.IMAGE:
                placement = self._flow_place(element, area, cursor_y)
                if placement is not None:
                    _, ix, iy, iw, ih = placement
                    rects[index] = Rect(ix, iy, iw, ih)
                    cursor_y += ih + self._effective.gap
                    continue
            elif element.kind is ElementKind.DIAGRAM:
                _, placement = self._place_flow_diagram(element, area, cursor_y)
                if placement is not None:
                    _, ix, iy, iw, ih = placement
                    rects[index] = Rect(ix, iy, iw, ih)
                    cursor_y += ih + self._effective.gap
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
            if element.kind is ElementKind.IMAGE:
                placement = self._flow_place(element, area, cursor_y)
                if placement is not None:
                    img, ix, iy, iw, ih = placement
                    self._draw_image(canvas, element, img, ix, iy, iw, ih)
                    cursor_y += ih + self._effective.gap
                    continue
            elif element.kind is ElementKind.DIAGRAM:
                result, placement = self._place_flow_diagram(element, area, cursor_y)
                if placement is not None:
                    img, ix, iy, iw, ih = placement
                    self._draw_image(canvas, element, img, ix, iy, iw, ih)
                    cursor_y += ih + self._effective.gap
                    continue
                # FR-DIAGRAM-05: placeholder naming the plugin gap (NFR-07);
                # the M1 3-row reservation geometry is unchanged.
                lines = self._element_lines(element, area.w)
                if cursor_y + len(lines) > area.y + area.h:
                    break  # clipped: overflow content is dropped (static layout)
                self._draw_diagram_placeholder(canvas, element, area.x, cursor_y, result.reason)
                cursor_y += len(lines) + self._effective.gap
                continue
            lines = self._element_lines(element, area.w)
            height = len(lines)
            if cursor_y + height > area.y + area.h:
                break  # clipped: overflow content is dropped (static layout)
            self._blit_element(canvas, element, area.x, cursor_y, lines)
            cursor_y += height + self._effective.gap

    def _element_lines(self, element: Element, width: int) -> list:
        """Pre-render an element into styled lines: list[(text, TextStyle)]."""
        if element.kind is ElementKind.FIGLET:
            # pyfiglet's -w: format the art to the content width so long
            # titles wrap into stacked blocks instead of clipping.
            figlet = render_figlet(element.text, font=self._effective.title_font, width=width)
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
        # IMAGE / DIAGRAM degrade to placeholder boxes: the 3-row reservation
        # below is the M1 placeholder geometry (FR-DIAGRAM-05). Rendered
        # diagrams take the image path instead (_place_flow_diagram).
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
        if element.kind is ElementKind.IMAGE:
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
            col = x
            for text, style in runs:
                canvas.blit_text(text, col, y + row, self._on_bg(style), opacity=opacity)
                col += len(text)
        self._tte_overlay(canvas, element, x, y, lines, progress)

    def _placeholder_label(self, element: Element) -> str:
        if element.kind is ElementKind.DIAGRAM:
            return f" diagram: {element.lang or 'unknown'} "
        name = element.image_raw or (str(element.image_path) if element.image_path else "?")
        alt = element.image_alt or "image"
        return f" {alt} ({name}) "[:60]

    # -- images (FR-RENDER-05) ------------------------------------------------

    def _flow_place(
        self, element: Element, area: ContentArea, cursor_y: int
    ) -> tuple[RasterImage, int, int, int, int] | None:
        """Place a flow-positioned image; None when it degrades to a placeholder.

        FR-RENDER-05 default: an image with no ``x/y/w/h`` directives is
        centered (horizontally within the content area, vertically within its
        flow slot), aspect-preserved (``fit=contain``), and clamped to the
        slide.
        """
        box_h = max(area.y + area.h - cursor_y, 1)
        return self._place_image(element, area.x, cursor_y, area.w, box_h)

    def _place_image(
        self, element: Element, box_x: int, box_y: int, box_w: int, box_h: int
    ) -> tuple[RasterImage, int, int, int, int] | None:
        """Scale *element*'s image into a ``box_w``×``box_h`` cell box.

        Returns ``(scaled_raster, x, y, w_cells, h_cells)`` or ``None`` when
        the image cannot be decoded — the caller then draws the placeholder
        box (NFR-07 graceful degradation). Sizing is directive-driven:
        ``fit=contain|cover|stretch`` over the box (FR-RENDER-05).
        """
        if element.image_path is None:
            return None
        img = self._image_cache.get(element.image_path)
        if img is None:
            return None
        box_w = max(box_w, 1)
        box_h = max(box_h, 1)
        fit = element.fit or "contain"
        if fit == "cover":
            scale = max(box_w * CELL_W_PX / img.width, box_h * CELL_H_PX / img.height)
            scaled = scale_raster(
                img, max(1, round(img.width * scale)), max(1, round(img.height * scale))
            )
            crop_x = (scaled.width - box_w * CELL_W_PX) // 2
            crop_y = (scaled.height - box_h * CELL_H_PX) // 2
            scaled = crop_raster(scaled, crop_x, crop_y, box_w * CELL_W_PX, box_h * CELL_H_PX)
            return scaled, box_x, box_y, box_w, box_h
        off_x, off_y, w_cells, h_cells = fit_cells(img.width, img.height, box_w, box_h, fit)
        scaled = scale_raster(img, w_cells * CELL_W_PX, h_cells * CELL_H_PX)
        return scaled, box_x + off_x, box_y + off_y, w_cells, h_cells

    def _draw_image(
        self,
        canvas: Canvas,
        element: Element,
        img: RasterImage,
        x: int,
        y: int,
        w: int,
        h: int,
        progress: float = 1.0,
    ) -> None:
        """Paint a placed image: raster cells always, payload when protocol.

        The half-block raster is written into the canvas cells unconditionally
        — it is the degradation path when the terminal ignores the payload
        (NFR-07) and the tweenable representation Magic Move animates
        (FR-ANIM-04: moving images tween boxes smoothly). On iterm2/kitty/
        sixel an additional payload reference is stored for the frame
        serializer (FR-RENDER-03), with the entrance opacity baked in so all
        paths fade identically (FR-ANIM-03).
        """
        if progress <= 0.0:
            return
        opacity = element.opacity
        effect = _entrance_effect(element)
        if effect is not None and progress < 1.0:
            # slide-in travels; fade-in and typewriter ramp opacity (the
            # typewriter character reveal has no per-glyph meaning for a
            # raster — it degrades to a fade, NFR-07).
            if effect == "slide-in":
                x += round((1.0 - progress) * SLIDE_IN_COLUMNS)
            else:
                opacity *= max(progress, 0.0)
        base = self._background or (0, 0, 0)
        if self._payload_protocol is not None:
            # Protocol image path (iTerm2/kitty/sixel): emit the payload and skip
            # the half-block rasterization — the terminal paints the image over
            # the cells, so rendering both is redundant and can cause the
            # half-block layer to show through (field report, v0.1.3).
            payload = img if opacity >= 1.0 else composite_opacity(img, opacity, base)
            canvas.blit_image(payload, x, y, w, h, base=self._background)
        else:
            # Half-block fallback: rasterize into cells.
            rows = rasterize_halfblock(img, w, h, base=base, opacity=opacity)
            for row_offset, row in enumerate(rows):
                for col_offset, cell in enumerate(row):
                    if canvas.in_bounds(x + col_offset, y + row_offset):
                        canvas.set(x + col_offset, y + row_offset, cell)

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
        if element.kind is ElementKind.IMAGE:
            placement = self._place_image(element, x, y, max(w, 1), max(h, 1))
            if placement is not None:
                img, ix, iy, iw, ih = placement
                self._draw_image(canvas, element, img, ix, iy, iw, ih, progress=progress)
                return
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
        if element.kind is ElementKind.DIAGRAM:
            if progress <= 0.0:
                return
            result, placement = self._place_diagram(element, x, y, max(w, 1), max(h, 1))
            if placement is not None:
                img, ix, iy, iw, ih = placement
                self._draw_image(canvas, element, img, ix, iy, iw, ih, progress=progress)
                return
            # FR-DIAGRAM-05: placeholder naming the plugin gap (NFR-07).
            label = self._placeholder_label(element)
            if result.reason:
                label = f"{label}({result.reason})"
            fg = self._placeholder_fg
            if progress < 1.0:
                base = self._background or (0, 0, 0)
                fg = blend(base, fg, progress, base)
            border = self._on_bg(TextStyle(fg=fg))
            canvas.blit_box(x, y, max(w, 6), max(h, 3), border, title=label)
            return
        self._blit_lines(canvas, element, x, y, lines, w, progress)

    # -- diagrams (FR-DIAGRAM-05, -07) ------------------------------------------

    def _diagram_flow_box(
        self, element: Element, area: ContentArea, cursor_y: int
    ) -> tuple[int, int, int, int]:
        """Default cell box for a flow-positioned diagram.

        The style's ``[diagram]`` size (FR-STYLE-01) clamped to the content
        area and the remaining flow space; a plugin's ``preferred_aspect``
        hint (FR-DIAGRAM-01) biases the width when the diagram has no rect.
        """
        width = self.style.diagram.width_cells
        height = self.style.diagram.height_cells
        hints = self._diagrams.hints_for(element.lang or "")
        if hints.preferred_aspect is not None:
            width = max(hints.min_width_cells, round(height * hints.preferred_aspect))
        width = min(max(width, 1), area.w)
        height = min(max(height, 1), max(area.y + area.h - cursor_y, 1))
        return area.x, cursor_y, width, max(height, 1)

    def _place_flow_diagram(
        self, element: Element, area: ContentArea, cursor_y: int
    ) -> tuple[DiagramRender, tuple[RasterImage, int, int, int, int] | None]:
        """:meth:`_place_diagram` over the element's default flow box."""
        return self._place_diagram(element, *self._diagram_flow_box(element, area, cursor_y))

    def _place_diagram(
        self, element: Element, box_x: int, box_y: int, box_w: int, box_h: int
    ) -> tuple[DiagramRender, tuple[RasterImage, int, int, int, int] | None]:
        """Render *element*'s diagram and fit it into a cell box.

        Returns ``(result, placement)``: *placement* is
        ``(raster, x, y, w_cells, h_cells)`` on success, ``None`` when the
        render failed — the caller then draws the placeholder box naming the
        gap in *result.reason* (FR-DIAGRAM-05, NFR-07). Capability
        negotiation owns the format (FR-DIAGRAM-07) and the registry caches
        renders on disk (FR-DIAGRAM-03).
        """
        result = self._diagrams.render(
            element.text,
            element.lang or "",
            box_w,
            box_h,
            protocol=self.protocol,
        )
        if result.image is None:
            return result, None
        img = result.image
        off_x, off_y, w_cells, h_cells = fit_cells(
            img.width, img.height, box_w, box_h, element.fit or "contain"
        )
        scaled = scale_raster(img, w_cells * CELL_W_PX, h_cells * CELL_H_PX)
        return result, (scaled, box_x + off_x, box_y + off_y, w_cells, h_cells)

    def _draw_diagram_placeholder(
        self,
        canvas: Canvas,
        element: Element,
        x: int,
        y: int,
        reason: str,
        progress: float = 1.0,
    ) -> None:
        """Placeholder box naming the plugin gap (FR-DIAGRAM-05, NFR-07).

        The M1 flow-placeholder geometry is preserved (full-width box, 5
        rows, reason line at row +2); only the hint text is now the
        actionable gap instead of a milestone notice.
        """
        if progress <= 0.0:
            return
        label = self._placeholder_label(element)
        if reason:
            label = f"{label}({reason})"
        box_w = max(canvas.width - 2 * x - 2, 10)
        box_h = 5
        fg = self._placeholder_fg
        if progress < 1.0:
            base = self._background or (0, 0, 0)
            fg = blend(base, fg, progress, base)
        style = self._on_bg(TextStyle(fg=fg))
        canvas.blit_box(x, y, box_w, box_h, style, title=label[: box_w - 4])
        canvas.blit_text(reason or "no diagram plugin", x + 2, y + 2, style)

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
            col = x
            for text, style in runs:
                # Runs are laid out left-to-right: each blit advances the
                # cursor by the previous run's width, and the row is clipped
                # at the element's box width (FR-PARSE-07 mixed styling).
                remaining = width - (col - x)
                if remaining <= 0:
                    break
                piece = text[:remaining]
                canvas.blit_text(piece, col, y + row, self._on_bg(style), opacity=opacity)
                col += len(piece)
        self._tte_overlay(canvas, element, x, y, lines, progress)

    def _tte_overlay(
        self, canvas: Canvas, element: Element, x: int, y: int, lines: list, progress: float
    ) -> None:
        """Overlay a driven TTE entrance effect on an element's region (FR-ANIM-06).

        The element's own text has already faded in underneath (``tte:`` maps
        to ``fade-in`` in :func:`_entrance_effect`); the TTE frame sampled at
        *progress* composites over the element's rect. The overlay is skipped
        at ``progress >= 1.0`` so settled renders stay byte-identical to the
        static path, and any drive failure is a no-op — the fade-in *is* the
        degradation (NFR-07); the adapter logs the warning (FR-ANIM-06).
        """
        if element.anim is None or progress <= 0.0 or progress >= 1.0:
            return
        effect = tte_effect_name(element.anim.name)
        if effect is None:
            return
        text = element.text
        width = max((sum(len(run_text) for run_text, _ in runs) for runs in lines), default=0)
        height = len(lines)
        if width < 1 or height < 1 or not text.strip():
            return
        run = self._tte.drive(effect, text, width, height)
        if run is None:
            return  # adapter warned; fade-in remains the graceful path
        overlay_tte(canvas, run, progress, Rect(x, y, width, height), opacity=element.opacity)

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
