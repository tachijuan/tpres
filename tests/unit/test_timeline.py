"""Unit tests for the drift-free timeline scheduler (FR-ANIM-01, NFR-03)."""

from __future__ import annotations

import pytest

from tpres.anim.timeline import DEFAULT_FPS, Scheduler, Timeline


class FakeClock:
    """Injectable clock + sleep: sleeping advances the clock (optionally badly)."""

    def __init__(self, start: float = 100.0, overshoot: float = 1.0) -> None:
        self.value = start
        self.overshoot = overshoot
        self.sleeps: list[float] = []

    def now(self) -> float:
        return self.value

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.value += seconds * self.overshoot


class TestTimeline:
    def test_default_fps_is_30(self) -> None:
        assert DEFAULT_FPS == 30  # FR-ANIM-01
        assert Timeline().fps == 30

    def test_fps_validation(self) -> None:
        with pytest.raises(ValueError):
            Timeline(fps=0)
        with pytest.raises(ValueError):
            Timeline(fps=1000)

    def test_frame_grid(self) -> None:
        timeline = Timeline(fps=30)
        times = timeline.frame_times_ms(1000.0)
        assert len(times) == 30
        assert times[0] == pytest.approx(1000.0 / 30)
        assert times[-1] == pytest.approx(1000.0)

    def test_frame_count(self) -> None:
        timeline = Timeline(fps=10)
        assert timeline.frame_count(0.0) == 0
        assert timeline.frame_count(-5.0) == 0
        assert timeline.frame_count(1.0) == 1  # sub-frame durations still animate once
        assert timeline.frame_count(350.0) == 4  # ceil

    def test_progress_is_clamped(self) -> None:
        timeline = Timeline(fps=30)
        assert timeline.progress(-100.0, 500.0) == 0.0
        assert timeline.progress(250.0, 500.0) == 0.5
        assert timeline.progress(900.0, 500.0) == 1.0
        assert timeline.progress(10.0, 0.0) == 1.0  # zero-duration is done


class TestScheduler:
    def test_emits_every_grid_frame(self) -> None:
        clock = FakeClock()
        scheduler = Scheduler(Timeline(fps=30), clock=clock.now, sleep=clock.sleep)
        seen: list[float] = []
        emitted = scheduler.run(500.0, seen.append)
        assert emitted == 15  # ceil(0.5s * 30)
        assert seen == pytest.approx([(i + 1) * 1000.0 / 30 for i in range(15)])

    def test_non_positive_duration_emits_nothing(self) -> None:
        clock = FakeClock()
        scheduler = Scheduler(clock=clock.now, sleep=clock.sleep)
        assert scheduler.run(0.0, lambda _: None) == 0
        assert scheduler.run(-10.0, lambda _: None) == 0

    def test_waits_are_from_start_not_accumulated(self) -> None:
        """FR-ANIM-01 drift-free: exact clock ⇒ deadlines from the start."""
        clock = FakeClock()
        scheduler = Scheduler(Timeline(fps=30), clock=clock.now, sleep=clock.sleep)
        scheduler.run(33.0, lambda _: None)  # exactly one frame
        assert clock.sleeps == pytest.approx([1.0 / 30])

    def test_slow_frames_do_not_shift_the_grid(self) -> None:
        """A machine that oversleeps absorbs the delay without drifting: the
        number of emitted frames is exactly the grid count, and overshoot is
        compensated by skipped waits — never by pushing later deadlines out.
        """
        clock = FakeClock(overshoot=3.0)  # every sleep runs 3x long
        scheduler = Scheduler(Timeline(fps=30), clock=clock.now, sleep=clock.sleep)
        seen: list[float] = []
        emitted = scheduler.run(300.0, seen.append)
        assert emitted == 9  # ceil(0.3s * 30) — grid count, not fewer
        assert seen == pytest.approx([(i + 1) * 1000.0 / 30 for i in range(9)])
        # With 3x overshoot the clock races ahead, so later waits collapse:
        # drift is absorbed by skipping waits, never by shifting deadlines.
        assert len(clock.sleeps) < emitted
        assert clock.value - 100.0 < 3.0 * 9 / 30 + 1.0  # bounded overshoot

    def test_deadline_helper(self) -> None:
        scheduler = Scheduler(Timeline(fps=10))
        assert scheduler.deadline(5.0, 0) == pytest.approx(5.1)
        assert scheduler.deadline(5.0, 4) == pytest.approx(5.5)
