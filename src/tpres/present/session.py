"""Presentation session: state machine + live run loop (FR-NAV-*, FR-RENDER-10).

:class:`Session` is the pure state machine — feed canonical key names, get
canvases back. It is driven by synthetic keys in tests/CI (no TTY needed) and
by :class:`TerminalSession`'s raw-input loop in production.

Terminal entry/exit (FR-RENDER-10): alt-screen on, real cursor hidden, own
pointer drawn; full restore on exit *including crash* via atexit + signal
handlers.
"""

from __future__ import annotations

import atexit
import os
import signal
import sys
from collections.abc import Callable
from dataclasses import dataclass, field

from tpres.canvas.canvas import Canvas
from tpres.canvas.cell import RGB, Cell, TextStyle
from tpres.deck.model import Deck, Slide, Transition
from tpres.present.input import KeyDecoder, RawInput
from tpres.present.keymap import action_for_key
from tpres.render.slide import RenderOptions, SlideRenderer
from tpres.style.loader import load_style
from tpres.style.model import Style

ALT_SCREEN_ON = "\x1b[?1049h\x1b[?25l"  # alt screen + hide real cursor
ALT_SCREEN_OFF = "\x1b[0m\x1b[?25h\x1b[?1049l"  # SGR reset + show cursor + leave

# Keys that are not yet wired to behavior (later milestones) report politely.
_LATER_MILESTONE = {
    "laser": "M10",
    "pen": "M10",
    "arrow": "M10",
    "eraser": "M10",
    "erase-ink": "M10",
    "help": "M10",
    "slide-list": "M10",
    "notes": "M10",
}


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

    style: Style = field(init=False)
    index: int = 0
    black: bool = False
    white: bool = False
    pointer_hidden: bool = False
    digits: str = ""
    _pending_exit: bool = False
    _message: str = ""
    _decoder: KeyDecoder = field(default_factory=KeyDecoder)
    _renderer: SlideRenderer = field(init=False)

    def __post_init__(self) -> None:
        if self.deck.size is not None:
            self.width, self.height = self.deck.size  # FR-PARSE-02 virtual size
        self.style = load_style(self.style_name)
        self._renderer = SlideRenderer(
            self.width, self.height, self.render_options, style=self.style
        )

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
        """
        current = slide.transition
        name = current.name if current.explicit else self.style.transition.default
        dur_ms = current.dur_ms if current.dur_ms is not None else self.style.transition.duration_ms
        return Transition(name=name, dur_ms=dur_ms)

    def current_canvas(self) -> Canvas:
        """Render the current slide; B/W screens layer over it (FR-NAV-01)."""
        canvas = self._renderer.render(
            self.deck, self.slide, self.index, style_name=self.style_name
        )
        if self._message:
            self._draw_message(canvas)
        if self.black:
            self._draw_screen(canvas, (0, 0, 0), " ")
        elif self.white:
            self._draw_screen(canvas, (255, 255, 255), " ")
        return canvas

    def _draw_screen(self, canvas: Canvas, color: RGB, char: str) -> None:
        cell = Cell(char=char, fg=color, bg=color)
        for y in range(canvas.height):
            for x in range(canvas.width):
                canvas.set(x, y, cell)

    def _draw_message(self, canvas: Canvas) -> None:
        style = TextStyle(fg=(0x1C, 0x1C, 0x1C), bg=(0xFF, 0xD7, 0x5F))
        text = f" {self._message} "[: canvas.width]
        canvas.blit_text(text.ljust(canvas.width), 0, max(canvas.height - 2, 0), style)

    # -- input -------------------------------------------------------------

    def feed_bytes(self, data: bytes) -> bool:
        """Feed raw terminal bytes; ``False`` ends the session."""
        ended = False
        for event in self._decoder.feed(data):
            ended = self._dispatch(event.name) or ended
        return not ended

    def feed_key(self, name: str) -> bool:
        """Feed one canonical key name; ``False`` ends the session."""
        return not self._dispatch(name)

    def _dispatch(self, name: str) -> bool:
        """Apply one key; returns True when the session should end."""
        self._message = ""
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

    def _jump_to(self, number: int) -> None:
        """Jump to deck index (skipped slides remain reachable, FR-NAV-03)."""
        target = min(max(number - 1, 0), len(self.deck.slides) - 1)
        self.index = target
        self._pending_exit = False

    def _do_action(self, action: str) -> bool:
        if action == "next":
            self._move(+1)
        elif action == "prev":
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
                self._message = "Press Esc again to end the presentation"
                return False
            return True
        elif action == "quit":
            return True
        elif action == "pointer":
            self.pointer_hidden = not self.pointer_hidden
        elif action in _LATER_MILESTONE:
            self._message = f"{action} arrives in {_LATER_MILESTONE[action]}"
        return False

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
            self.index = target
            self._pending_exit = False

    def _move_to_edge(self, forward: bool) -> None:
        if forward:
            for index in range(len(self.deck.slides) - 1, -1, -1):
                if not self.deck.slides[index].skip:
                    self.index = index
                    break
        else:
            for index in range(len(self.deck.slides)):
                if not self.deck.slides[index].skip:
                    self.index = index
                    break
        self._pending_exit = False

    # -- live run loop -----------------------------------------------------

    def run(self, out: Callable[[bytes], None] | None = None) -> None:
        """Present interactively on the controlling terminal (FR-NAV-01).

        Non-TTY stdin: renders the first slide once and returns (headless CI
        smoke; deterministic export arrives in M8).
        """
        write = out or _stdout_writer()
        terminal = TerminalController(write)
        if not sys.stdin.isatty():
            # Headless smoke: first slide rendered once, no alt-screen churn.
            write(self.current_canvas().render())
            return
        terminal.enter()
        try:
            with RawInput() as raw:
                prev: Canvas | None = None
                while True:
                    canvas = self.current_canvas()
                    write(canvas.render() if prev is None else canvas.diff(prev))
                    prev = canvas
                    data = raw.read(timeout=0.05)
                    if data:
                        for event in self._decoder.feed(data):
                            if self._dispatch(event.name):
                                return
                    elif self._decoder.pending == 1:
                        # A lone ESC followed by quiet is Esc, not Alt+nothing.
                        for event in self._decoder.flush():
                            if self._dispatch(event.name):
                                return
        finally:
            terminal.exit()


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
