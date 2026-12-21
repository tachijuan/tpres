"""Deterministic headless deck export — ``tpres export`` (FR-RECORD-02).

The export run drives the *same* :class:`~tpres.present.session.Session`
state machine as interactive mode, through the *same*
:class:`~tpres.gfx.protocol.Renderer`, pushing frames into a
:class:`~tpres.record.cast.CastSink` instead of a terminal (FR-RECORD-06):
export is a different *sink*, not a second code path (ARCH §1/§8).

Determinism (NFR-05): wall-clock time is replaced by a virtual clock that
advances only on the export frame grid (``1/fps``). Each slide renders at
t=0, its transitions and fragment entrances are sampled on the frame grid,
then the settled slide is held for ``--hold`` seconds before the run advances
(``N``). Same deck + style + size ⇒ identical frames.

CLI surface: ``tpres export deck.md -o out.cast [--size WxH] [--fps N]
[--hold D] [--style NAME]`` (FR-RECORD-02, FR-CLI-01/02).
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from tpres.anim.timeline import _MAX_FPS, _MIN_FPS, DEFAULT_FPS
from tpres.deck.model import Deck
from tpres.gfx.detect import GfxSupport, detect_gfx
from tpres.gfx.protocol import FrameEncoder, Renderer, get_protocol
from tpres.record.cast import CastSink

_LOG = logging.getLogger("tpres.record.export")

DEFAULT_HOLD_S = 5.0  # FR-RECORD-02: per-slide hold, default 5s

# Virtual-time safety net: a slide whose animations never settle (a bug, not
# a deck) stops exporting after this many virtual seconds instead of looping
# forever. Far beyond any authored transition/fragment duration.
_MAX_ANIM_S = 600.0

_SIZE_RE = re.compile(r"^(\d+)[xX](\d+)$")
_HOLD_RE = re.compile(r"^(\d+(?:\.\d+)?)\s*(ms|s)?$", re.IGNORECASE)


def parse_size(text: str) -> tuple[int, int]:
    """Parse ``WxH`` (FR-RECORD-02 ``--size``); ValueError on bad input."""
    match = _SIZE_RE.match(text.strip())
    if match is None:
        raise ValueError(f"invalid size {text!r}: expected WxH, e.g. 80x24")
    width, height = int(match.group(1)), int(match.group(2))
    if width <= 0 or height <= 0:
        raise ValueError(f"invalid size {text!r}: dimensions must be positive")
    return width, height


def parse_fps(fps: int) -> int:
    """Validate the frame rate against the timeline bounds (FR-ANIM-01)."""
    if not _MIN_FPS <= fps <= _MAX_FPS:
        raise ValueError(f"invalid fps {fps}: must be within {_MIN_FPS}..{_MAX_FPS}")
    return fps


def parse_hold(text: str | float) -> float:
    """Parse a hold duration (FR-RECORD-02 ``--hold``): ``5``, ``5s``, ``500ms``."""
    if isinstance(text, (int, float)):
        value = float(text)
    else:
        match = _HOLD_RE.match(str(text).strip())
        if match is None:
            raise ValueError(f"invalid hold {text!r}: expected seconds (5s) or ms (500ms)")
        value = float(match.group(1))
        if (match.group(2) or "s").lower() == "ms":
            value /= 1000.0
    if value < 0:
        raise ValueError(f"invalid hold {text!r}: must not be negative")
    return value


class VirtualClock:
    """Injectable wall clock (ms) for deterministic export runs (NFR-05).

    Session consumes milliseconds; the cast sink consumes seconds. Both come
    from one virtual timeline that only :meth:`advance` moves — the export
    loop, never the host clock, decides when time passes.
    """

    def __init__(self, start_ms: float = 0.0) -> None:
        self._ms = start_ms

    def ms(self) -> float:
        return self._ms

    def seconds(self) -> float:
        return self._ms / 1000.0

    def advance(self, ms: float) -> None:
        self._ms += ms


@dataclass(frozen=True)
class ExportResult:
    """Summary of one export run (for CLI reporting and tests)."""

    output: str
    width: int
    height: int
    frames: int
    duration_s: float


def export_deck(
    deck: Deck,
    output: str | Path | BinaryIO,
    *,
    width: int = 80,
    height: int = 24,
    fps: int = DEFAULT_FPS,
    hold_s: float = DEFAULT_HOLD_S,
    style_name: str | None = None,
    gfx: GfxSupport | None = None,
) -> ExportResult:
    """Export *deck* as a deterministic asciicast v2 recording (FR-RECORD-02).

    *output* is a path or an open binary stream. *style_name* overrides the
    deck's frontmatter style (FR-STYLE-07); ``None`` keeps the deck's own.
    *gfx* overrides capability detection (tests); by default capabilities are
    detected from the environment at the fixed virtual size, so ``TPRES_GFX``
    forces the recorded protocol path (FR-RENDER-04).

    The virtual size is authoritative for the recording: the deck's
    frontmatter ``size`` (FR-PARSE-02) is overridden by ``--size`` so a
    recording's dimensions always match its header (NFR-05).
    """
    if isinstance(output, Path) or isinstance(output, str):
        path = Path(output)  # type: ignore[arg-type]
        stream: BinaryIO = path.open("wb")
        owns_stream = True
        target = str(path)
    else:
        stream = output
        owns_stream = False
        target = getattr(output, "name", "<stream>")

    parse_fps(fps)
    if width <= 0 or height <= 0:
        raise ValueError(f"invalid export size: {width}x{height}")

    deck.size = (width, height)  # --size is authoritative for a recording
    if gfx is None:
        gfx = detect_gfx(size=(width, height))
    from tpres.present.session import Session  # local: avoids an import cycle at module load

    clock = VirtualClock()
    session = Session(
        deck,
        width=width,
        height=height,
        style_name=style_name if style_name is not None else (deck.style or "default"),
        clock=clock.ms,
        gfx=gfx,
    )
    frame_renderer = Renderer(FrameEncoder(get_protocol(gfx.protocol), tmux=gfx.tmux))
    frame_ms = 1000.0 / fps
    sink = CastSink(
        stream,
        clock=clock.seconds,
        title=deck.title,
        command="tpres export",
        timestamp=0.0,  # byte-reproducible recordings (NFR-05)
    )
    frames = 0
    slide_anchor_ms = 0.0  # virtual time when the current slide phase started
    try:
        sink.begin(width, height)
        prev = None
        while True:
            canvas = session.current_canvas()
            data = frame_renderer.draw(canvas, prev)
            prev = canvas
            if data:
                sink.frame(data, None)
                frames += 1
            if session.animating():
                anim_ms = clock.ms() - slide_anchor_ms
                if anim_ms > _MAX_ANIM_S * 1000.0:
                    # Safety net (NFR-07): never spin forever on a pathological
                    # deck — log and treat the slide as settled.
                    _LOG.warning(
                        "slide %d: animations did not settle within %.0fs of virtual time",
                        session.index + 1,
                        _MAX_ANIM_S,
                    )
                else:
                    clock.advance(frame_ms)
                    continue
            # Settled: hold this slide, then advance (FR-RECORD-02).
            clock.advance(hold_s * 1000.0)
            slide_anchor_ms = clock.ms()
            before = session.index
            if not session.feed_key("n") or session.index == before:
                break
        sink.end()
    finally:
        if owns_stream:
            stream.close()
    return ExportResult(
        output=target,
        width=width,
        height=height,
        frames=frames,
        duration_s=clock.seconds(),
    )
