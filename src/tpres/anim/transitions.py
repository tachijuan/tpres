"""Slide transitions A→B (FR-ANIM-02).

Built-in transitions: ``cut``, ``fade``, ``wipe``, ``slide-left`` (plus the
directional variants ``slide-right``/``slide-up``/``slide-down``), ``black``,
``white``. A transition is a pure function ``(a, b, t) -> Canvas`` sampled on
the :class:`~tpres.anim.timeline.Timeline` grid — no clock inside, so every
frame is deterministic (NFR-05).

Selection (FR-ANIM-02): per-slide ``transition=`` directives choose the
transition; the style sets the deck default; the model default is ``cut``.
Resolution happens in
:class:`~tpres.present.session.Session.transition_for`.

``morph`` (FR-ANIM-04/05) is element-aware and lives in
:mod:`tpres.anim.morph` — the session drives it with resolved element
identity, so through this generic canvas-only path it degrades to ``cut``
(NFR-07). ``tte:<name>`` (FR-ANIM-06) is driven by the session through
:mod:`tpres.anim.tte` (a driven effect needs input text, which canvases
alone do not carry), so through this generic path it likewise degrades to
``cut`` (NFR-07).
"""

from __future__ import annotations

from collections.abc import Iterator

from tpres.anim.easing import clamp01
from tpres.anim.timeline import DEFAULT_FPS, Timeline
from tpres.anim.tween import crossfade
from tpres.canvas.canvas import Canvas
from tpres.canvas.cell import RGB, Cell

# Transitions that produce intermediate frames; everything else is a cut.
ANIMATED_TRANSITIONS = frozenset(
    {
        "fade",
        "wipe",
        "slide-left",
        "slide-right",
        "slide-up",
        "slide-down",
        "black",
        "white",
    }
)

_BLACK: RGB = (0, 0, 0)
_WHITE: RGB = (255, 255, 255)


def normalize_transition(name: str) -> str:
    """Canonicalize a transition name (trim + lowercase)."""
    return name.strip().lower()


def is_animated(name: str) -> bool:
    """True when *name* selects a transition with intermediate frames."""
    return normalize_transition(name) in ANIMATED_TRANSITIONS


def solid(color: RGB, width: int = 80, height: int = 24) -> Canvas:
    """A canvas completely filled with one color (black/white screens)."""
    canvas = Canvas(width, height, bg=color)
    cell = Cell(char=" ", fg=color, bg=color)
    for y in range(height):
        for x in range(width):
            canvas.set(x, y, cell)
    return canvas


def transition_frame(name: str, a: Canvas, b: Canvas, t: float) -> Canvas:
    """Render the transition frame at progress *t* from slide *a* to *b*.

    Unknown names (including ``morph`` until M4 and ``tte:*`` until M6)
    degrade to ``cut``: the destination slide immediately (NFR-07).
    """
    t = clamp01(t)
    normalized = normalize_transition(name)
    if normalized not in ANIMATED_TRANSITIONS:
        return b.copy()  # cut (and every not-yet-implemented name)
    if normalized == "fade":
        return crossfade(a, b, t)
    if normalized == "wipe":
        return _wipe(a, b, t)
    if normalized in ("slide-left", "slide-right", "slide-up", "slide-down"):
        return _slide(a, b, t, normalized)
    color = _BLACK if normalized == "black" else _WHITE
    return _through_color(a, b, t, color)


def transition_frames(
    name: str, a: Canvas, b: Canvas, dur_ms: float, fps: int = DEFAULT_FPS
) -> Iterator[Canvas]:
    """Sample the transition on the frame grid (goldens and headless export).

    The frame at ``t=0`` is slide *a* itself, so only grid points after the
    start are yielded.
    """
    timeline = Timeline(fps)
    for t_ms in timeline.frame_times_ms(dur_ms):
        yield transition_frame(name, a, b, timeline.progress(t_ms, dur_ms))


# -- individual transitions --------------------------------------------------


def _wipe(a: Canvas, b: Canvas, t: float) -> Canvas:
    """Hard vertical edge sweeping left→right reveals *b* over *a*."""
    edge = round(t * a.width)
    if edge >= a.width:
        return b.copy()
    out = Canvas(a.width, a.height, bg=b.bg)
    for y in range(a.height):
        for x in range(a.width):
            out.set(x, y, b.get(x, y) if x < edge else a.get(x, y))
    return out


def _slide(a: Canvas, b: Canvas, t: float, direction: str) -> Canvas:
    """Directional slide: *a* moves out, *b* moves in along *direction*."""
    horizontal = direction in ("slide-left", "slide-right")
    span = a.width if horizontal else a.height
    offset = round(t * span)
    out = Canvas(a.width, a.height, bg=b.bg)
    for y in range(a.height):
        for x in range(a.width):
            if direction == "slide-left":
                # a exits left, b enters from the right
                if x < a.width - offset:
                    out.set(x, y, a.get(x + offset, y))
                else:
                    out.set(x, y, b.get(x - (a.width - offset), y))
            elif direction == "slide-right":
                # a exits right, b enters from the left
                if x < offset:
                    out.set(x, y, b.get(x + (a.width - offset), y))
                else:
                    out.set(x, y, a.get(x - offset, y))
            elif direction == "slide-up":
                # a exits up, b enters from below
                if y < a.height - offset:
                    out.set(x, y, a.get(x, y + offset))
                else:
                    out.set(x, y, b.get(x, y - (a.height - offset)))
            else:  # slide-down: a exits down, b enters from above
                if y < offset:
                    out.set(x, y, b.get(x, y + (a.height - offset)))
                else:
                    out.set(x, y, a.get(x, y - offset))
    return out


def _through_color(a: Canvas, b: Canvas, t: float, color: RGB) -> Canvas:
    """Fade *a* out to *color*, then fade *b* in (black/white transitions)."""
    mid = solid(color, a.width, a.height)
    if t < 0.5:
        return crossfade(a, mid, t * 2.0)
    return crossfade(mid, b, (t - 0.5) * 2.0)
