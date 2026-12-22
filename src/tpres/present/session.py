"""Presentation session: state machine + live run loop (FR-NAV-*, FR-RENDER-10).

:class:`Session` is the pure state machine — feed canonical key names, get
canvases back. It is driven by synthetic keys in tests/CI (no TTY needed) and
by :class:`TerminalSession`'s raw-input loop in production.

M3 animation layer (FR-ANIM-01..03):
- Slide changes run the destination slide's resolved transition
  (:mod:`tpres.anim.transitions`) over its duration on a drift-free frame
  grid (FR-ANIM-01, FR-ANIM-02).
- Elements carrying ``anim:`` are *fragments*: they start hidden on slide
  entry, reveal per their ``delay=``, and animate in over ``dur=``
  (FR-ANIM-03). ``N``/``P`` step fragments before/after slides (FR-NAV-01).
- All time comes from the injectable ``clock`` (monotonic ms by default), so
  tests and headless runs are deterministic (NFR-05).

Frames flow through a :class:`~tpres.record.sink.FrameSink`
(:class:`~tpres.record.sink.TerminalSink` live; M8's CastSink drops in beside
it — FR-RECORD-06 groundwork).

Terminal entry/exit (FR-RENDER-10): alt-screen on, real cursor hidden, own
pointer drawn; full restore on exit *including crash* via atexit + signal
handlers.

M10 polish (FR-NAV-01, FR-ANIM-07): modal overlays (help F1/?, slide list
Ctrl+S, speaker notes Ctrl+N — :mod:`tpres.present.overlays`), the digit-buffer
jump prompt in the status bar, and the ink annotation layer
(:mod:`tpres.present.ink`: laser/pen/arrow/eraser driven by SGR mouse
reports, stored as cell-space stroke data re-drawn every frame so it survives
transitions, morphs, and resizes).
"""

from __future__ import annotations

import atexit
import logging
import math
import os
import signal
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace

from tpres.anim.morph import ElementPlacement, MorphMatch, match_slides, morph_frame
from tpres.anim.timeline import DEFAULT_FPS
from tpres.anim.transitions import is_animated, transition_frame
from tpres.anim.tte import (
    TteAdapter,
    TteRun,
    is_tte,
    tte_effect_name,
    tte_transition_frame,
)
from tpres.canvas.canvas import Canvas, Rect
from tpres.canvas.cell import RGB, Attrs, Cell, TextStyle
from tpres.deck.model import Deck, ElementKind, Slide, Transition
from tpres.gfx.detect import GfxSupport, detect_gfx, query_terminal_size, resolve_size
from tpres.gfx.protocol import FrameEncoder, Renderer, get_protocol
from tpres.present.ink import InkLayer
from tpres.present.input import (
    MOUSE_OFF,
    MOUSE_ON,
    KeyDecoder,
    KeyEvent,
    MouseEvent,
    RawInput,
)
from tpres.present.keymap import action_for_key
from tpres.present.overlays import (
    OVERLAY_HELP,
    OVERLAY_NOTES,
    OVERLAY_SLIDES,
    SlideListEntry,
    SlideListState,
    draw_help,
    draw_notes,
    draw_slide_list,
    pointer_color,
    slide_list_geometry,
)
from tpres.present.watch import DeckWatcher, reload_preserving_slide
from tpres.record.sink import FrameSink, TerminalSink
from tpres.render.slide import RenderOptions, SlideRenderer
from tpres.render.text import wrap_text
from tpres.style.loader import load_style
from tpres.style.model import Style, StyleError

# Default entrance duration for `anim:` elements without `dur=` (FR-ANIM-03);
# matches the style transition default so decks animate at one consistent cadence.
DEFAULT_ANIM_DUR_MS = 500


_LOG = logging.getLogger("tpres.present.session")


def _monotonic_ms() -> float:
    return time.monotonic() * 1000.0


@dataclass
class _TransitionState:
    """An in-flight slide transition (FR-ANIM-02)."""

    name: str
    dur_ms: int
    source: Canvas  # fully-rendered canvas of the slide being left
    start_ms: float


@dataclass
class _MorphState:
    """An in-flight Magic Move transition (FR-ANIM-04).

    Element identity was resolved once at slide entry (:func:`match_slides`);
    placements are captured then too, so every sampled frame is a pure
    function of elapsed time (NFR-05 determinism).
    """

    dur_ms: int
    source: Canvas  # fully-rendered canvas of the slide being left
    target: Canvas  # fully-rendered canvas of the destination slide
    placements_a: list[ElementPlacement]
    placements_b: list[ElementPlacement]
    match: MorphMatch
    start_ms: float


@dataclass
class _TteState:
    """An in-flight TTE transition (FR-ANIM-06).

    The effect run was driven once at slide entry through the shared
    :class:`~tpres.anim.tte.TteAdapter`, so frames are pure functions of
    elapsed time (NFR-05 determinism).
    """

    effect: str
    dur_ms: int
    source: Canvas  # fully-rendered canvas of the slide being left
    run: TteRun
    region: Rect  # overlay region (content area) on the transition canvas
    start_ms: float


# Alt screen + hide real cursor + mouse reporting on entry (M10 ink needs
# motion events, FR-ANIM-07); full restore — SGR, cursor, mouse modes, alt
# screen — on exit *including crash* (FR-RENDER-10, NFR-06).
ALT_SCREEN_ON = "\x1b[?1049h\x1b[?25l" + MOUSE_ON  # alt screen + cursor + mouse
ALT_SCREEN_OFF = "\x1b[0m\x1b[?25h\x1b[?1049l" + MOUSE_OFF  # SGR + cursor + mouse + leave

# Action → overlay name (FR-NAV-01: help F1/?, slide list Ctrl+S, notes Ctrl+N).
_OVERLAY_FOR_ACTION = {
    "help": OVERLAY_HELP,
    "slide-list": OVERLAY_SLIDES,
    "notes": OVERLAY_NOTES,
}

# Keys that are not yet wired to behavior report politely. M10 wired every
# FR-NAV action; the table is kept as the extension point for future ones.
_LATER_MILESTONE: dict[str, str] = {}


def _tte_transition_text(slide: Slide, width: int, height: int) -> str:
    """Placeholder text for TTE transitions: fills the whole effect region.

    A short title barely moves most effects — the animation only has a few
    characters to work with. This packs the destination slide's text (title,
    then body/code/figlet text) into lines wrapped to *width* and cycles it
    until the region's *height* is filled, so effects like matrix rain or
    burn have a full screen to act on.

    Only the effect's frames carry the text: the transition settles into the
    real slide exactly (``t=1`` is the target canvas), so the placeholder
    disappears the moment the real content is presented.
    """
    parts: list[str] = []
    if slide.title and slide.title.strip():
        parts.append(slide.title.strip())
    for element in slide.elements:
        if element.kind in (ElementKind.TEXT, ElementKind.CODE, ElementKind.FIGLET):
            if element.text and element.text.strip():
                parts.append(element.text.strip())
    if not parts:
        parts.append("tpres")
    lines: list[str] = []
    for part in parts:
        wrapped = wrap_text(part, width)
        lines.extend(wrapped if wrapped else [part[:width]])
    filled: list[str] = []
    index = 0
    while len(filled) < height:
        filled.append(lines[index % len(lines)])
        index += 1
    return "\n".join(filled)


@dataclass
class Session:
    """Presentation state machine over a parsed deck (FR-NAV-01..04).

    Feed key names via :meth:`feed_key` (returns ``False`` when the session
    should end) or raw bytes via :meth:`feed_bytes`. :meth:`current_canvas`
    renders the visible slide including the status bar (FR-NAV-04).

    The deck's style (FR-STYLE-07: frontmatter ``style:``, overridden by the
    ``--style`` CLI flag baked into *style_name*) is resolved to a validated
    :class:`~tpres.style.model.Style` at construction; an unknown style raises
    :class:`~tpres.style.model.StyleNotFoundError` listing the available names.
    """

    deck: Deck
    width: int = 80
    height: int = 24
    style_name: str = "default"
    render_options: RenderOptions = field(default_factory=RenderOptions)
    # Injectable wall clock in milliseconds (NFR-05 determinism; tests inject).
    clock: Callable[[], float] = field(default_factory=lambda: _monotonic_ms)
    # Terminal graphics capabilities (FR-RENDER-04); detected from the
    # environment when not injected (tests and headless runs inject).
    gfx: GfxSupport | None = None
    # TTE effect adapter (FR-ANIM-06); one is created when not injected.
    # Injected so a session and its renderer share a single drive cache.
    tte: TteAdapter | None = None
    # Deck index the session starts on (FR-EDIT-03: `tpres edit`/`present`
    # track the position through $TPRES_SLIDE); clamped to the deck.
    start_index: int = 0
    # Requested canvas size (CLI ``--size``), WxH. Beats the frontmatter
    # ``size:`` and is clamped to the real terminal when a live run starts
    # (and on every terminal resize); with no request the full terminal is
    # used. ``None`` = no request (frontmatter, if any, applies).
    size: tuple[int, int] | None = None
    # Injectable terminal-size query (tests fake it to drive resizes);
    # defaults to a real TIOCGWINSZ query of stdout/stdin.
    query_size: Callable[[], tuple[int, int] | None] = field(
        default_factory=lambda: query_terminal_size
    )

    style: Style = field(init=False)
    index: int = 0
    black: bool = False
    white: bool = False
    pointer_hidden: bool = False
    digits: str = ""
    # M10 (FR-ANIM-07): the ink annotation layer — cell-space stroke data
    # re-drawn from data on every frame, surviving transitions and resizes.
    ink: InkLayer = field(init=False, repr=False)
    # M10 (FR-NAV-01): modal overlay state — one of None/OVERLAYS plus the
    # slide-list selection state when the slide-list overlay is open.
    _open_overlay: str | None = field(default=None, init=False)
    _slide_list: SlideListState | None = field(default=None, init=False, repr=False)
    _pending_exit: bool = False
    _message: str = ""
    _message_clear_ms: float = 0.0  # when to auto-clear the status message
    _decoder: KeyDecoder = field(default_factory=KeyDecoder)
    _renderer: SlideRenderer = field(init=False)
    _tte_adapter: TteAdapter = field(init=False, repr=False)
    # Animation state (FR-ANIM-01..06).
    _transition: _TransitionState | None = field(default=None, init=False, repr=False)
    _morph: _MorphState | None = field(default=None, init=False, repr=False)
    _tte: _TteState | None = field(default=None, init=False, repr=False)
    _frag_order: list[int] = field(default_factory=list, init=False, repr=False)
    _frag_shown: int = field(default=0, init=False, repr=False)
    _frag_revealed_at: list[float] = field(default_factory=list, init=False, repr=False)
    _slide_entered_ms: float = field(default=0.0, init=False, repr=False)
    # The size the deck/CLI asked for (CLI beats frontmatter); re-resolved
    # against the live terminal on run start, resize, and deck reload.
    _size_request: tuple[int, int] | None = field(default=None, init=False, repr=False)

    def __post_init__(self) -> None:
        # FR-PARSE-02 virtual size: a CLI ``--size`` request beats the
        # frontmatter ``size:``. Clamping to the real terminal happens at
        # run start / on resize (``_sync_terminal_size``) — headless and
        # test sessions keep the request unclamped.
        self._size_request = self.size if self.size is not None else self.deck.size
        if self._size_request is not None:
            self.width, self.height = self._size_request
        if self.gfx is None:
            self.gfx = detect_gfx(size=(self.width, self.height))
        self.style = load_style(self.style_name)
        self.ink = InkLayer.from_style(self.style)
        self._tte_adapter = self.tte if self.tte is not None else TteAdapter()
        self._renderer = SlideRenderer(
            self.width,
            self.height,
            self.render_options,
            style=self.style,
            protocol=self.gfx.protocol,
            truecolor=self.gfx.truecolor,
            tte=self._tte_adapter,
        )
        if self.deck.slides:
            # FR-EDIT-03: start at the tracked slide (clamped to the deck).
            self.index = min(max(self.start_index, 0), len(self.deck.slides) - 1)
            self._enter_slide(self.index, source=None)

    # -- rendering ---------------------------------------------------------

    @property
    def slide(self):
        return self.deck.slides[self.index]

    def transition_for(self, slide: Slide) -> Transition:
        """Resolve a slide's transition: directive beats style default (FR-ANIM-02).

        The style sets the deck's default transition (``cut`` unless the style
        overrides it); a per-slide ``transition=`` directive (explicit) wins,
        and a per-slide ``dur=`` overrides the duration either way. M3's
        transition engine consumes this.

        ``morph`` transitions fall back to the style's ``morph_duration_ms``
        (FR-ANIM-04: default 500 ms, style-overridable) when no per-slide
        ``dur=`` is set.
        """
        current = slide.transition
        name = current.name if current.explicit else self.style.transition.default
        if current.dur_ms is not None:
            dur_ms = current.dur_ms
        elif name == "morph":
            dur_ms = self.style.transition.morph_duration_ms
        else:
            dur_ms = self.style.transition.duration_ms
        return Transition(name=name, dur_ms=dur_ms)

    def current_canvas(self) -> Canvas:
        """Render the current slide; B/W screens layer over it (FR-NAV-01).

        While a transition is in flight (FR-ANIM-02) this returns the
        interpolated A→B frame; fragment entrance progress (FR-ANIM-03) is
        sampled from the injectable clock, so every frame is deterministic.
        """
        now = self._now_ms()
        self._sync_fragments(now)
        if self._morph is not None:
            elapsed = now - self._morph.start_ms
            if elapsed < self._morph.dur_ms:
                # TTE+morph composition (FR-ANIM-06): when destination
                # fragments are in flight, the target side is rendered with
                # their current reveals, so entrance effects — including
                # driven TTE effects — animate *during* the Magic Move tween
                # instead of popping after it (ARCH §5: both timelines are
                # sampled from one clock into one frame). With no fragments
                # the pre-rendered static target is used unchanged.
                reveals = self._fragment_reveals(now)
                target = self._slide_canvas(reveals) if reveals else self._morph.target
                canvas = morph_frame(
                    self._morph.source,
                    target,
                    self._morph.placements_a,
                    self._morph.placements_b,
                    self._morph.match,
                    elapsed / self._morph.dur_ms,
                )
                return self._overlay(canvas)
            self._morph = None
        if self._tte is not None:
            elapsed = now - self._tte.start_ms
            if elapsed < self._tte.dur_ms:
                target = self._slide_canvas(self._fragment_reveals(now))
                canvas = tte_transition_frame(
                    self._tte.source,
                    target,
                    self._tte.run,
                    elapsed / self._tte.dur_ms,
                    self._tte.region,
                )
                return self._overlay(canvas)
            self._tte = None
        if self._transition is not None:
            elapsed = now - self._transition.start_ms
            if elapsed < self._transition.dur_ms:
                target = self._slide_canvas(self._fragment_reveals(now))
                canvas = transition_frame(
                    self._transition.name,
                    self._transition.source,
                    target,
                    elapsed / self._transition.dur_ms,
                )
                return self._overlay(canvas)
            self._transition = None
        return self._overlay(self._slide_canvas(self._fragment_reveals(now)))

    def _overlay(self, canvas: Canvas) -> Canvas:
        """Layer ink, overlays, status messages, and B/W screens over a canvas.

        Z-order (ARCH §1): slide content → ink → overlays → messages → B/W.
        Ink is re-drawn **from stroke data on every frame** — including
        transition, morph, and TTE frames — so annotations survive slide
        changes and resizes (FR-ANIM-07). tpres's own pointer (FR-RENDER-10)
        tracks the mouse and hides with ``Ctrl+H``.
        """
        now = self._now_ms()
        if not self.pointer_hidden and self.ink.pointer is not None:
            self.ink.draw_pointer(canvas, pointer_color(self.style))
        # Ink draws over the pointer marker: the laser's glowing head dot
        # *is* the pointer while the laser tool is active (FR-ANIM-07).
        self.ink.draw(canvas, now)
        if self._open_overlay == OVERLAY_HELP:
            draw_help(canvas, self.style)
        elif self._open_overlay == OVERLAY_SLIDES and self._slide_list:
            draw_slide_list(canvas, self._slide_list, self.style)
        elif self._open_overlay == OVERLAY_NOTES:
            notes = self.slide.notes.text if self.slide.notes else ""
            draw_notes(canvas, notes, self.style)
        if self._message:
            self._draw_message(canvas)
        if self.digits:
            self._draw_jump_prompt(canvas)
        if self.black:
            self._draw_screen(canvas, (0, 0, 0), " ")
        elif self.white:
            self._draw_screen(canvas, (255, 255, 255), " ")
        return canvas

    def _draw_jump_prompt(self, canvas: Canvas) -> None:
        """Show the digit buffer in the status bar (FR-NAV: jump to slide N).

        The ``<digits>`` buffer is visible while typing, just left of the
        style segment; ``Enter`` confirms, any other key cancels.
        """
        prompt = f" → {self.digits}_"
        style_part_w = len(f" {self.style_name} ")
        x = max(canvas.width - style_part_w - len(prompt) - 1, 0)
        style = TextStyle(
            fg=self.style.palette.status_fg,
            bg=self.style.palette.status_bg,
            attrs=Attrs.BOLD,
        )
        canvas.blit_text(prompt[: max(canvas.width - x, 0)], x, canvas.height - 1, style)

    def _slide_canvas(self, reveals: dict[int, float]) -> Canvas:
        """Render the current slide with fragment entrance progress."""
        if reveals:
            return self._renderer.render_anim(
                self.deck,
                self.slide,
                self.index,
                style_name=self.style_name,
                reveals=reveals,
            )
        return self._renderer.render(self.deck, self.slide, self.index, style_name=self.style_name)

    # -- animation timing (FR-ANIM-01..03) ----------------------------------

    def _now_ms(self) -> float:
        return self.clock()

    def _enter_slide(
        self,
        index: int,
        source: Canvas | None,
        prev_index: int | None = None,
        clear_ink: bool = True,
    ) -> None:
        """Start a slide's fragment schedule and transition (FR-ANIM-02..04).

        *source* is the canvas of the slide being left; *prev_index* is its
        deck index. When both are present and the destination's resolved
        transition is animated, an in-flight transition is started from it.

        Magic Move (FR-ANIM-04/05): an explicit ``transition=morph`` always
        engages element-aware morphing; otherwise auto-morph applies when the
        style enables it (``[transition] auto_morph``, default off) and element
        ids match across the pair without an explicit transition.
        """
        now = self._now_ms()
        self._slide_entered_ms = now
        if clear_ink:
            self.ink.clear()  # clear ink on slide transition
        slide = self.deck.slides[index]
        self._frag_order = [i for i, el in enumerate(slide.elements) if el.anim is not None]
        self._frag_shown = 0
        # Calculate reveal times iteratively (each may depend on previous)
        self._frag_revealed_at = []
        for order in range(len(self._frag_order)):
            self._frag_revealed_at.append(self._scheduled_reveal_ms(order))
        transition = self.transition_for(slide)
        self._transition = None
        self._morph = None
        self._tte = None
        if source is not None and prev_index is not None:
            prev = self.deck.slides[prev_index]
            match = match_slides(prev, slide)
            morph_wanted = transition.name == "morph" or (
                not slide.transition.explicit
                and self.style.transition.auto_morph
                and any(pair.method == "id" for pair in match.pairs)
            )
            if morph_wanted and transition.dur_ms is not None and transition.dur_ms > 0:
                dur_ms = self.style.transition.morph_duration_ms
                if slide.transition.dur_ms is not None:
                    dur_ms = slide.transition.dur_ms
                self._morph = _MorphState(
                    dur_ms=dur_ms,
                    source=source,
                    target=self._renderer.render(
                        self.deck, slide, index, style_name=self.style_name
                    ),
                    placements_a=self._renderer.placements(self.deck, prev),
                    placements_b=self._renderer.placements(self.deck, slide),
                    match=match,
                    start_ms=now,
                )
                return
        if (
            source is not None
            and is_tte(transition.name)
            and transition.dur_ms is not None
            and transition.dur_ms > 0
        ):
            tte_started = self._start_tte(source, slide, transition, now)
            if tte_started:
                return
            # FR-ANIM-06: a failing TTE effect degrades to a plain fade.
            transition = Transition(name="fade", dur_ms=transition.dur_ms)
        if (
            source is not None
            and is_animated(transition.name)
            and transition.dur_ms is not None
            and transition.dur_ms > 0
        ):
            self._transition = _TransitionState(
                name=transition.name, dur_ms=transition.dur_ms, source=source, start_ms=now
            )

    def _start_tte(self, source: Canvas, slide: Slide, transition: Transition, now: float) -> bool:
        """Start a ``tte:<name>`` transition (FR-ANIM-06); False on failure.

        The effect is driven once here — over placeholder text that fills
        the whole content region with the destination slide's words
        (:func:`_tte_transition_text`), so the animation is visible across
        the screen instead of a short title — through the shared adapter, so
        every sampled frame is a pure function of elapsed time (NFR-05). A
        failed drive (unknown effect, no text, TTE error) returns False and
        the caller degrades the transition to a plain fade, with the
        adapter's warning as the report (NFR-07: never crash a live
        presentation).
        """
        effect = tte_effect_name(transition.name) or ""
        region = self._renderer.content_rect()
        text = (
            _tte_transition_text(slide, region.w, region.h)
            if region.w > 0 and region.h > 0
            else ""
        )
        run = (
            self._tte_adapter.drive(effect, text, region.w, region.h) if text else None
        )
        if run is None or transition.dur_ms is None:
            if run is None:
                _LOG.warning("transition %r unavailable — degrading to fade", transition.name)
            return False
        self._tte = _TteState(
            effect=effect,
            dur_ms=transition.dur_ms,
            source=source,
            run=run,
            region=region,
            start_ms=now,
        )
        return True

    def _scheduled_reveal_ms(self, order: int) -> float:
        """Wall-clock ms at which fragment *order* reveals on slide entry.

        Three timing modes (FR-ANIM-03):
        - "independent": delay from slide entry (default)
        - "with-previous": start at same time as previous fragment
        - "after-previous": start after previous fragment completes

        ``N`` pulls a fragment forward regardless of mode.
        """
        element = self.slide.elements[self._frag_order[order]]

        # First fragment always starts from slide entry
        if order == 0:
            if element.anim and element.anim.delay_ms is not None:
                delay = element.anim.delay_ms
            else:
                delay = self.style.anim.delay_ms
            return self._slide_entered_ms + delay

        # Get the previous fragment's timing
        prev_start = self._frag_revealed_at[order - 1]
        prev_dur = self._fragment_dur_ms(order - 1)
        prev_end = prev_start + prev_dur

        # Determine this fragment's start mode
        start_mode = "independent"
        if element.anim:
            start_mode = element.anim.start

        if start_mode == "with-previous":
            # Start at the same time as previous fragment
            return prev_start
        elif start_mode == "after-previous":
            # Start after previous fragment completes
            return prev_end
        else:
            # Independent: delay from slide entry
            if element.anim and element.anim.delay_ms is not None:
                delay = element.anim.delay_ms
            else:
                delay = self.style.anim.delay_ms
            return self._slide_entered_ms + delay

    def _fragment_dur_ms(self, order: int) -> int:
        element = self.slide.elements[self._frag_order[order]]
        if element.anim and element.anim.dur_ms is not None:
            return element.anim.dur_ms
        return self.style.anim.duration_ms

    def _sync_fragments(self, now: float) -> None:
        """Reveal every fragment whose scheduled time has passed (FR-ANIM-03)."""
        while (
            self._frag_shown < len(self._frag_order)
            and now >= self._frag_revealed_at[self._frag_shown]
        ):
            self._frag_shown += 1

    def _fragment_reveals(self, now: float) -> dict[int, float]:
        """Entrance progress per animated element index (FR-ANIM-03)."""
        reveals: dict[int, float] = {}
        for order, element_index in enumerate(self._frag_order):
            if order >= self._frag_shown:
                reveals[element_index] = 0.0
                continue
            dur = self._fragment_dur_ms(order)
            elapsed = now - self._frag_revealed_at[order]
            reveals[element_index] = 1.0 if dur <= 0 else min(max(elapsed / dur, 0.0), 1.0)
        return reveals

    def animating(self) -> bool:
        """True while a transition or fragment entrance is in progress."""
        return self._next_event_ms(self._now_ms()) is not None

    def _next_event_ms(self, now: float) -> float | None:
        """Ms until the next animation state change; None when idle.

        Used by the run loop to pace frame delivery at the animation fps
        (FR-ANIM-01, NFR-03) and to wake exactly at animation boundaries.
        """
        candidates: list[float] = []
        if self._transition is not None:
            end = self._transition.start_ms + self._transition.dur_ms
            if end > now:
                candidates.append(end)
        if self._morph is not None:
            end = self._morph.start_ms + self._morph.dur_ms
            if end > now:
                candidates.append(end)
        if self._tte is not None:
            end = self._tte.start_ms + self._tte.dur_ms
            if end > now:
                candidates.append(end)
        if self._frag_shown < len(self._frag_order):
            reveal_at = self._frag_revealed_at[self._frag_shown]
            if math.isfinite(reveal_at) and reveal_at > now:
                candidates.append(reveal_at)
        for order in range(self._frag_shown):
            end = self._frag_revealed_at[order] + self._fragment_dur_ms(order)
            if end > now:
                candidates.append(end)
        laser_end = self.ink.laser_deadline(now)
        if laser_end is not None:
            # Keep rendering while a laser glow fades (FR-ANIM-07).
            candidates.append(laser_end)
        future = [value for value in candidates if value > now]
        return min(future) - now if future else None

    def _reveal_next_fragment(self) -> None:
        """``N`` on a slide with pending fragments reveals the next one."""
        self._frag_shown += 1
        self._frag_revealed_at[self._frag_shown - 1] = self._now_ms()

    def _draw_screen(self, canvas: Canvas, color: RGB, char: str) -> None:
        cell = Cell(char=char, fg=color, bg=color)
        for y in range(canvas.height):
            for x in range(canvas.width):
                canvas.set(x, y, cell)

    def _draw_message(self, canvas: Canvas) -> None:
        now = self._now_ms()
        # Auto-clear message after 1 second (1000ms)
        if self._message and now >= self._message_clear_ms:
            self._message = ""
        if not self._message:
            return
        style = TextStyle(fg=(0x1C, 0x1C, 0x1C), bg=(0xFF, 0xD7, 0x5F))
        text = f" {self._message} "[: canvas.width]
        canvas.blit_text(text.ljust(canvas.width), 0, max(canvas.height - 2, 0), style)

    def _set_message(self, message: str) -> None:
        """Set a status message that auto-clears after 1 second."""
        self._message = message
        self._message_clear_ms = self._now_ms() + 1000.0

    # -- input -------------------------------------------------------------

    def feed_bytes(self, data: bytes) -> bool:
        """Feed raw terminal bytes; ``False`` ends the session.

        Mouse reports (SGR 1006, M10) drive the ink layer (FR-ANIM-07);
        every other event goes through the keymap dispatch.
        """
        return not self._apply_events(self._decoder.feed(data))

    def _apply_events(self, events: list[KeyEvent]) -> bool:
        """Apply decoded events; True when the session should end.

        Shared by :meth:`feed_bytes` (tests/CI) and the live run loop, so
        mouse ink behaves identically in both (FR-ANIM-07, FR-NAV-01).
        """
        ended = False
        for event in events:
            if event.mouse is not None:
                self._handle_mouse(event.mouse)
                continue
            ended = self._dispatch(event.name) or ended
        return ended

    def feed_key(self, name: str) -> bool:
        """Feed one canonical key name; ``False`` ends the session."""
        return not self._dispatch(name)

    def _handle_mouse(self, event: MouseEvent) -> None:
        """Apply one decoded mouse report to the ink layer (FR-ANIM-07).

        Coordinates convert from 1-based terminal cells to canvas space and
        clamp to the canvas; wheel reports (buttons 3/4) draw nothing.
        """
        if event.button in (3, 4):
            return
        x = min(max(event.x - 1, 0), max(self.width - 1, 0))
        y = min(max(event.y - 1, 0), max(self.height - 1, 0))
        now = self._now_ms()
        if not event.press:
            self.ink.pointer_release(x, y, now)
        elif event.motion or event.button != 0:
            # Motion report (hover under 1003, or a drag): the ink layer
            # decides whether this extends a stroke, erases, or leaves a
            # laser trail point.
            self.ink.pointer_move(x, y, now)
        else:
            self.ink.pointer_press(x, y, now)

    def _dispatch(self, name: str) -> bool:
        """Apply one key; returns True when the session should end."""
        self._message = ""
        if self._open_overlay is not None:
            # A modal overlay consumes input (FR-NAV-01: Esc dismisses).
            return self._overlay_key(name)
        # Digit buffer (FR-NAV-01: <digits> then Enter jumps to slide N).
        if name.isdigit():
            if len(self.digits) < 4:
                self.digits += name
            return False
        if self.digits:
            # Enter confirms the jump; any other key cancels it (consumed).
            if name == "enter":
                self._jump_to(int(self.digits))
            self.digits = ""
            return False
        action = action_for_key(name)
        if action is None:
            return False
        return self._do_action(action)

    # -- overlays (FR-NAV-01: help, slide list, notes) -----------------------

    @property
    def overlay(self) -> str | None:
        """The open modal overlay name, or None (``help``/``slides``/``notes``)."""
        return self._open_overlay

    def _toggle_overlay(self, name: str) -> None:
        """Open *name*, or close it when it is already open."""
        if self._open_overlay == name:
            self._close_overlay()
            return
        self._close_overlay()
        self._open_overlay = name
        if name == OVERLAY_SLIDES:
            self._open_slide_list()

    def _close_overlay(self) -> None:
        self._open_overlay = None
        self._slide_list = None

    def _open_slide_list(self) -> None:
        """Build the slide-list state: visible slides, pre-rendered minis.

        ``skip`` slides are excluded (FR-NAV-03) but remain reachable by
        number jump. Mini renders happen once, here — the overlay then costs
        only blits per frame.
        """
        entries: list[SlideListEntry] = []
        for index, slide in enumerate(self.deck.slides):
            if slide.skip:
                continue
            entries.append(
                SlideListEntry(
                    index=index,
                    title=_slide_title(slide, index),
                    mini=self._render_mini(index),
                )
            )
        state = SlideListState(entries=entries)
        state.jump_to_slide(self.index)
        self._slide_list = state

    def _render_mini(self, index: int) -> Canvas | None:
        """A small static render of one slide for the slide-list overlay."""
        from tpres.present.overlays import MINI_H, MINI_W

        try:
            renderer = SlideRenderer(
                MINI_W,
                MINI_H,
                RenderOptions(status_bar=False),
                style=self.style,
                protocol=self.gfx.protocol if self.gfx else "halfblock",
                truecolor=self.gfx.truecolor if self.gfx else True,
            )
            return renderer.render(
                self.deck, self.deck.slides[index], index, style_name=self.style_name
            )
        except Exception:  # a mini render must never break the overlay (NFR-07)
            _LOG.warning("slide-list: mini render failed for slide %d", index + 1)
            return None

    def _overlay_key(self, name: str) -> bool:
        """Key routing while a modal overlay is open (FR-NAV-01).

        ``Esc`` always dismisses (and does *not* end the presentation); the
        slide list additionally navigates with arrows/PgUp/PgDn/Home/End and
        jumps with ``Enter``. Any other key is consumed.
        """
        overlay = self._open_overlay
        if overlay == OVERLAY_HELP:
            if name in ("esc", "f1", "?"):
                self._close_overlay()
            return False
        if overlay == OVERLAY_NOTES:
            if name in ("esc", "ctrl+n"):
                self._close_overlay()
            return False
        if overlay == OVERLAY_SLIDES:
            self._slide_list_key(name)
        return False

    def _slide_list_key(self, name: str) -> None:
        state = self._slide_list
        if state is None:
            self._close_overlay()
            return
        if name in ("esc", "ctrl+s"):
            self._close_overlay()
            return
        cols, rows = slide_list_geometry(self.width, self.height)
        page = cols * rows
        if name in ("up", "left"):
            state.move(-1)
        elif name in ("down", "right"):
            state.move(+1)
        elif name == "pgup":
            state.move(-page)
        elif name == "pgdn":
            state.move(+page)
        elif name == "home":
            state.pos = 0
        elif name == "end":
            state.pos = max(len(state.entries) - 1, 0)
        elif name == "enter":
            entry = state.selected
            self._close_overlay()
            if entry is not None:
                self._goto(entry.index)

    def _jump_to(self, number: int) -> None:
        """Jump to deck index (skipped slides remain reachable, FR-NAV-03)."""
        target = min(max(number - 1, 0), len(self.deck.slides) - 1)
        self._goto(target)

    def _goto(self, target: int) -> None:
        """Move to deck index *target*, starting the transition (FR-ANIM-02).

        The slide being left is snapshotted as the transition's source canvas
        (its fully-revealed static render); the destination slide's resolved
        transition then animates A→B over its duration.
        """
        if target == self.index or not (0 <= target < len(self.deck.slides)):
            return
        source = self._renderer.render(
            self.deck,
            self.deck.slides[self.index],
            self.index,
            style_name=self.style_name,
        )
        prev_index = self.index
        self.index = target
        self._pending_exit = False
        self._enter_slide(target, source, prev_index=prev_index)

    def _do_action(self, action: str) -> bool:
        if action == "next":
            # FR-NAV-01: N advances fragments first, then slides (FR-ANIM-03).
            if self._frag_shown < len(self._frag_order):
                self._reveal_next_fragment()
            else:
                self._move(+1)
        elif action == "prev":
            if self._frag_shown > 0:
                self._frag_shown -= 1
                # P cancels the fragment's scheduled reveal (it stays hidden
                # until N pulls it forward; re-entering the slide reschedules).
                self._frag_revealed_at[self._frag_shown] = math.inf
            else:
                self._move(-1)
        elif action == "first":
            self._move_to_edge(forward=False)
        elif action == "last":
            self._move_to_edge(forward=True)
        elif action == "black":
            self.black = not self.black
            self.white = False
        elif action == "white":
            self.white = not self.white
            self.black = False
        elif action == "escape":
            if self.digits:
                self.digits = ""
                return False
            if self._pending_exit:
                return True
            if self.index > 0 or self.black or self.white:
                self._pending_exit = True
                self._set_message("Press Esc again to end the presentation")
                return False
            return True
        elif action == "quit":
            return True
        elif action == "pointer":
            self.pointer_hidden = not self.pointer_hidden
        elif action in _OVERLAY_FOR_ACTION:
            # FR-NAV-01: F1/? help, Ctrl+S slide list, Ctrl+N speaker notes.
            self._toggle_overlay(_OVERLAY_FOR_ACTION[action])
        elif action in ("laser", "pen", "arrow", "eraser"):
            # FR-NAV-01 + FR-ANIM-07: select/deselect the ink tool.
            tool = self.ink.toggle_tool(action)
            self._set_message(f"{action} {'on' if tool else 'off'}")
        elif action == "erase-ink":
            # FR-NAV-01: E erases all ink.
            self.ink.clear()
            self._set_message("ink erased")
        elif action in _LATER_MILESTONE:
            self._set_message(f"{action} arrives in {_LATER_MILESTONE[action]}")
        return False

    # -- live reload (FR-EDIT-04) -------------------------------------------

    def install_deck(self, deck: Deck, index: int = 0) -> None:
        """Swap in a freshly parsed deck and jump to *index* (FR-EDIT-04).

        Honours frontmatter changes (``size`` resizes, ``style`` re-resolves
        the style when it follows the deck — a CLI ``--style``/``--size``
        override is never clobbered); a style that fails to load keeps the
        previous one (NFR-07). In-flight animation state is dropped: the
        reloaded deck renders fresh.
        """
        prev_style = self.deck.style
        old_size = (self.width, self.height)
        # A CLI --size request outranks the frontmatter; the request is
        # re-resolved against the live terminal (clamped, or full-terminal
        # when no size is requested anywhere). Headless with no request:
        # the current size stands.
        self._size_request = self.size if self.size is not None else deck.size
        terminal = self.query_size()
        if self._size_request is not None or terminal is not None:
            new_size = resolve_size(self._size_request, terminal)
            if new_size != old_size:
                self.width, self.height = new_size
        if deck.style != prev_style and self.style_name == prev_style:
            try:
                candidate = load_style(deck.style)
            except StyleError:
                candidate = None
                _LOG.warning(
                    "reload: style %r failed to load — keeping %r", deck.style, self.style_name
                )
            if candidate is not None:
                self.style_name = deck.style
                self.style = candidate
                self.ink = InkLayer.from_style(candidate)
        self.deck = deck
        self.index = min(max(index, 0), max(len(deck.slides) - 1, 0))
        self.digits = ""
        self._pending_exit = False
        self._message = ""
        self._transition = None
        self._morph = None
        self._tte = None
        self._close_overlay()
        if (self.width, self.height) != old_size:
            # FR-ANIM-07: ink survives resizes — rescale stroke geometry so
            # annotations stay over the content they marked.
            self.ink.resize(old_size[0], old_size[1], self.width, self.height)
        self._rebuild_renderer()
        if deck.slides:
            # A deck reload is not a slide transition: ink survives it
            # (rescaled above), per FR-ANIM-07.
            self._enter_slide(self.index, source=None, clear_ink=False)

    def _rebuild_renderer(self) -> None:
        """Recreate the slide renderer at the current size/style (FR-EDIT-04)."""
        self._renderer = SlideRenderer(
            self.width,
            self.height,
            self.render_options,
            style=self.style,
            protocol=self.gfx.protocol,
            truecolor=self.gfx.truecolor,
            tte=self._tte_adapter,
        )

    # -- terminal resize (default: full terminal, request clamped) -----------

    def _sync_terminal_size(self) -> bool:
        """Re-resolve the canvas against the live terminal; True if changed.

        With no size request the presentation fills the terminal window; a
        request (CLI ``--size`` or frontmatter ``size:``) is clamped to it
        per dimension (:func:`~tpres.gfx.detect.resolve_size`). Headless
        (no terminal): nothing changes. The caller forces a full repaint
        when this returns True.
        """
        terminal = self.query_size()
        if terminal is None:
            return False
        new = resolve_size(self._size_request, terminal)
        if new == (self.width, self.height):
            return False
        self._resize_to(new[0], new[1])
        return True

    def _resize_to(self, width: int, height: int) -> None:
        """Re-lay the session out at a new canvas size (FR-ANIM-07).

        Ink survives: strokes are rescaled proportionally to the new
        geometry. In-flight transition/morph/TTE state is dropped — its
        captured canvases are at the old size — and the current slide
        re-enters fresh (its fragment schedule restarts).
        """
        old = (self.width, self.height)
        if old == (width, height) or width <= 0 or height <= 0:
            return
        self.width, self.height = width, height
        if self.gfx is not None:
            self.gfx = replace(self.gfx, width=width, height=height)
        self._transition = None
        self._morph = None
        self._tte = None
        self._rebuild_renderer()
        self.ink.resize(old[0], old[1], width, height)
        if self.deck.slides:
            self._enter_slide(self.index, source=None, clear_ink=False)

    # -- navigation (FR-NAV-03: skip slides excluded from next/prev) -------

    def _next_visible(self, start: int, step: int) -> int | None:
        index = start + step
        while 0 <= index < len(self.deck.slides):
            if not self.deck.slides[index].skip:
                return index
            index += step
        return None

    def _move(self, step: int) -> None:
        target = self._next_visible(self.index, step)
        if target is not None:
            self._goto(target)

    def _move_to_edge(self, forward: bool) -> None:
        self._pending_exit = False
        indices = (
            range(len(self.deck.slides) - 1, -1, -1) if forward else range(len(self.deck.slides))
        )
        for index in indices:
            if not self.deck.slides[index].skip:
                self._goto(index)
                return

    # -- live run loop -----------------------------------------------------

    def run(
        self,
        out: Callable[[bytes], None] | None = None,
        watch: DeckWatcher | None = None,
    ) -> None:
        """Present interactively on the controlling terminal (FR-NAV-01).

        Frames flow through a :class:`~tpres.record.sink.FrameSink`
        (FR-RECORD-06): full repaint at frame 0, minimal diffs afterwards.
        While animating (FR-ANIM-01..03), input is polled at the frame
        cadence and the loop also wakes at animation boundaries.

        *watch* (FR-EDIT-04, ``--watch``): each idle poll also checks the
        deck watcher; a debounced change reloads the deck in place,
        preserving the current slide.

        Non-TTY stdin: renders the current slide once and returns (headless
        CI smoke; deterministic export arrives in M8).
        """
        write = out or _stdout_writer()
        terminal = TerminalController(write)
        frame_renderer = Renderer(FrameEncoder(get_protocol(self.gfx.protocol), tmux=self.gfx.tmux))
        # A live run defaults to the full terminal window (a --size or
        # frontmatter request clamps to it); a headless run keeps its size.
        self._sync_terminal_size()
        if not sys.stdin.isatty():
            # Headless smoke: first slide rendered once, no alt-screen churn.
            write(frame_renderer.draw(self.current_canvas(), None))
            return
        terminal.enter()
        sink: FrameSink = TerminalSink(write)
        sink.begin(self.width, self.height)
        try:
            with RawInput() as raw:
                prev: Canvas | None = None
                while True:
                    canvas = self.current_canvas()
                    # Renderer picks full repaint vs minimal diff: full at
                    # frame 0 and when the image payload set changes; stable
                    # payloads are not re-emitted (FR-RENDER-06/07).
                    sink.frame(frame_renderer.draw(canvas, prev), None)
                    prev = canvas
                    data = raw.read(timeout=self._frame_wait_s())
                    if data:
                        # Keys and mouse reports share one dispatch path
                        # (FR-ANIM-07 ink works identically live and in CI).
                        if self._apply_events(self._decoder.feed(data)):
                            return
                    elif self._decoder.pending == 1:
                        # A lone ESC followed by quiet is Esc, not Alt+nothing.
                        if self._apply_events(self._decoder.flush()):
                            return
                    if self._sync_terminal_size():
                        # The window changed size (SIGWINCH): the canvas was
                        # re-laid out; force a full repaint at the new size.
                        prev = None
                    if watch is not None and watch.poll():
                        # FR-EDIT-04: debounced deck change — reload in place.
                        _LOG.info("watch: reloading %s", watch.path)
                        reload_preserving_slide(self, watch.path)
                        prev = None  # full repaint after the swap (FR-RENDER-06)
        finally:
            sink.end()
            terminal.exit()

    def _frame_wait_s(self) -> float:
        """Input-poll timeout: frame cadence while animating, else 50 ms.

        Polling at ``1/fps`` during animation sustains the FR-ANIM-01 frame
        rate (NFR-03); clamping to the next event boundary wakes the loop
        exactly when an animation completes.
        """
        wait_ms = self._next_event_ms(self._now_ms())
        if wait_ms is None:
            return 0.05
        return max(0.0, min(wait_ms / 1000.0, 1.0 / DEFAULT_FPS))


def _slide_title(slide: Slide, index: int) -> str:
    """Display title for the slide-list overlay: heading, else first text."""
    if slide.title:
        return slide.title
    for element in slide.elements:
        if element.kind is ElementKind.TEXT and element.text.strip():
            line = element.text.strip().splitlines()[0]
            return line
    return f"slide {index + 1}"


def _stdout_writer() -> Callable[[bytes], None]:
    """A flushing stdout writer: every frame must hit the terminal at once.

    ``sys.stdout.buffer`` is block-buffered on pipes/ptys; without the flush a
    live session (and ``asciinema rec`` capture, FR-RECORD-01) sees nothing.
    """
    stream = getattr(sys.stdout, "buffer", None)
    if stream is None:
        return _print_write

    def write(data: bytes) -> None:
        stream.write(data)
        stream.flush()

    return write


def _print_write(data: bytes) -> None:
    sys.stdout.write(data.decode("utf-8", errors="replace"))
    sys.stdout.flush()


class TerminalController:
    """Alt-screen/cursor/SGR entry+exit, crash-safe (FR-RENDER-10, NFR-06).

    Restore is idempotent and registered with ``atexit`` plus SIGINT/SIGTERM
    (and SIGHUP where available) so a crash still leaves a usable terminal.
    """

    def __init__(self, write: Callable[[bytes], None]) -> None:
        self._write = write
        self._active = False
        self._installed = False
        self._prev_handlers: dict[int, object] = {}

    def enter(self) -> None:
        if self._active:
            return
        self._active = True
        self._write(ALT_SCREEN_ON.encode())
        self._install_handlers()

    def exit(self) -> None:
        if not self._active:
            return
        self._active = False
        self._write(ALT_SCREEN_OFF.encode())
        self._remove_handlers()
        atexit.unregister(self._safe_exit)

    # -- internals ---------------------------------------------------------

    def _safe_exit(self) -> None:
        self.exit()

    def _install_handlers(self) -> None:
        if self._installed:
            return
        self._installed = True
        atexit.register(self._safe_exit)
        for sig in (signal.SIGINT, signal.SIGTERM, getattr(signal, "SIGHUP", None)):
            if sig is None:
                continue
            try:
                self._prev_handlers[sig] = signal.getsignal(sig)
                signal.signal(sig, self._on_signal)
            except (ValueError, OSError):  # not the main thread / unsupported
                pass

    def _remove_handlers(self) -> None:
        for sig, handler in self._prev_handlers.items():
            try:
                signal.signal(sig, handler)  # type: ignore[arg-type]
            except (ValueError, OSError, TypeError):
                pass
        self._prev_handlers.clear()
        self._installed = False

    def _on_signal(self, signum: int, frame: object) -> None:
        previous = self._prev_handlers.get(signum)
        self.exit()
        if callable(previous):
            previous(signum, frame)  # type: ignore[operator]
        else:
            try:
                signal.signal(signum, signal.SIG_DFL)
                os.kill(os.getpid(), signum)
            except (ValueError, OSError):
                pass
