"""Tween primitives: color/cell interpolation and canvas cross-fade.

Shared by M3 slide transitions (FR-ANIM-02) and M4 Magic Move (FR-ANIM-04:
"fg/bg colors lerp in RGB", matched elements tween their cell rect). All
interpolation is deterministic: identical inputs produce identical cells
(NFR-05).
"""

from __future__ import annotations

from tpres.anim.easing import clamp01
from tpres.canvas.canvas import Canvas
from tpres.canvas.cell import RGB, Attrs, Cell


def lerp(a: float, b: float, t: float) -> float:
    """Linear interpolation from *a* to *b* at clamped progress *t*."""
    return a + (b - a) * clamp01(t)


def lerp_rgb(a: RGB, b: RGB, t: float) -> RGB:
    """Lerp two RGB colors component-wise (FR-ANIM-04 color tweening)."""
    return (round(lerp(a[0], b[0], t)), round(lerp(a[1], b[1], t)), round(lerp(a[2], b[2], t)))


def lerp_color(a: RGB | None, b: RGB | None, t: float, base: RGB = (0, 0, 0)) -> RGB | None:
    """Lerp optional colors; ``None`` means "terminal default".

    A missing endpoint fades toward *base* so a colorless cell still visibly
    cross-fades; when both sides are ``None`` the result stays ``None``.
    """
    t = clamp01(t)
    if a is None and b is None:
        return None
    if a is None:
        return lerp_rgb(base, b, t)  # type: ignore[arg-type]
    if b is None:
        return lerp_rgb(a, base, t)
    return lerp_rgb(a, b, t)


def lerp_cell(a: Cell, b: Cell, t: float, base: RGB = (0, 0, 0)) -> Cell:
    """Interpolate one cell toward another at progress *t*.

    Colors lerp continuously (FR-ANIM-04); the glyph and attributes switch at
    the midpoint — a cell grid cannot blend two characters, and a midpoint
    switch is the deterministic cross-fade approximation.
    """
    t = clamp01(t)
    if t >= 1.0:
        return b
    if t <= 0.0:
        return a
    return Cell(
        char=b.char if t >= 0.5 else a.char,
        fg=lerp_color(a.fg, b.fg, t, base),
        bg=lerp_color(a.bg, b.bg, t, base),
        attrs=blend_attrs(a.attrs, b.attrs, t),
    )


def crossfade(a: Canvas, b: Canvas, t: float) -> Canvas:
    """Cross-fade canvas *a* into *b* at progress *t* (FR-ANIM-02 fade).

    Both canvases must share dimensions; mismatched sizes fall back to the
    endpoints (graceful degradation, NFR-07).
    """
    t = clamp01(t)
    if t >= 1.0:
        return b.copy()
    if t <= 0.0:
        return a.copy()
    if (a.width, a.height) != (b.width, b.height):
        return b.copy() if t >= 0.5 else a.copy()
    base = a.bg if a.bg is not None else (0, 0, 0)
    out = Canvas(a.width, a.height, bg=b.bg)
    for y in range(a.height):
        for x in range(a.width):
            out.set(x, y, lerp_cell(a.get(x, y), b.get(x, y), t, base))
    return out


def blend_attrs(a: Attrs, b: Attrs, t: float) -> Attrs:
    """Midpoint attribute switch (kept explicit for readability/goldens)."""
    return b if clamp01(t) >= 0.5 else a
