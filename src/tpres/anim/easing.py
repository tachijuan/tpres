"""Easing functions for animation timing (FR-ANIM-01, FR-ANIM-04).

All functions map a normalized progress ``t`` in ``[0, 1]`` to an eased
progress. Inputs are clamped so out-of-range values can never produce
out-of-range output — animations sample these from wall-clock deltas and must
degrade gracefully (NFR-07).

Cubic ease-in-out is the Magic Move curve (FR-ANIM-04, consumed by M4); it is
defined here because the easing module is its architectural home (ARCH §2).
"""

from __future__ import annotations


def clamp01(t: float) -> float:
    """Clamp *t* into ``[0.0, 1.0]``."""
    if t <= 0.0:
        return 0.0
    if t >= 1.0:
        return 1.0
    return t


def linear(t: float) -> float:
    """Identity easing with clamping."""
    return clamp01(t)


def ease_in_out_cubic(t: float) -> float:
    """Cubic ease-in-out: slow start, slow end (FR-ANIM-04 tween curve)."""
    x = clamp01(t)
    if x < 0.5:
        return 4.0 * x * x * x
    return 1.0 - ((-2.0 * x + 2.0) ** 3) / 2.0


def ease_out_cubic(t: float) -> float:
    """Cubic ease-out: fast start, gentle settle."""
    x = clamp01(t)
    return 1.0 - ((1.0 - x) ** 3)
