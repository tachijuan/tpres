"""Unit tests for easing functions (FR-ANIM-01, FR-ANIM-04)."""

from __future__ import annotations

import pytest

from tpres.anim.easing import clamp01, ease_in_out_cubic, ease_out_cubic, linear


class TestClamp:
    def test_clamps(self) -> None:
        assert clamp01(-1.0) == 0.0
        assert clamp01(0.5) == 0.5
        assert clamp01(2.0) == 1.0

    @pytest.mark.parametrize("t", [-10.0, -0.001, 0.0, 0.5, 1.0, 1.001, 10.0])
    def test_linear_is_clamped_identity(self, t: float) -> None:
        assert linear(t) == clamp01(t)


class TestEasings:
    @pytest.mark.parametrize("fn", [ease_in_out_cubic, ease_out_cubic])
    def test_endpoints(self, fn) -> None:
        assert fn(0.0) == 0.0
        assert fn(1.0) == 1.0

    @pytest.mark.parametrize("t", [-5.0, 5.0])
    def test_out_of_range_clamped(self, t: float) -> None:
        assert 0.0 <= ease_in_out_cubic(t) <= 1.0
        assert 0.0 <= ease_out_cubic(t) <= 1.0

    def test_cubic_in_out_symmetry(self) -> None:
        """FR-ANIM-04: the Magic Move curve is symmetric about the midpoint."""
        for t in (0.1, 0.25, 0.4):
            assert ease_in_out_cubic(t) == pytest.approx(1.0 - ease_in_out_cubic(1.0 - t))
        assert ease_in_out_cubic(0.5) == pytest.approx(0.5)

    def test_cubic_in_out_is_slow_at_ends(self) -> None:
        assert ease_in_out_cubic(0.25) < 0.25  # ease-in: lags early
        assert ease_in_out_cubic(0.75) > 0.75  # ease-out: leads late

    def test_monotonic(self) -> None:
        previous = -1.0
        step = 0.01
        t = 0.0
        while t <= 1.0 + 1e-9:
            value = ease_in_out_cubic(t)
            assert value >= previous
            previous = value
            t += step
