"""Drift-free frame-grid timeline scheduler (FR-ANIM-01).

The :class:`Timeline` is the pure frame-grid math (frame times, progress);
the :class:`Scheduler` drives it against a wall clock. Both are injectable
(clock/sleep callables) so tests and headless runs are deterministic (NFR-05).

Drift-free guarantee: frame *k* has deadline ``start + (k + 1) / fps``
computed from the session start — never accumulated per-frame sleeps. A slow
frame therefore delays only itself; subsequent deadlines are unaffected.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable

from tpres.anim.easing import clamp01

DEFAULT_FPS = 30  # FR-ANIM-01: animations run at configurable fps, default 30
_MIN_FPS = 1
_MAX_FPS = 240


class Timeline:
    """A fixed-cadence frame grid (FR-ANIM-01)."""

    def __init__(self, fps: int = DEFAULT_FPS) -> None:
        if not _MIN_FPS <= fps <= _MAX_FPS:
            raise ValueError(f"fps must be within {_MIN_FPS}..{_MAX_FPS}, got {fps}")
        self._fps = fps

    @property
    def fps(self) -> int:
        return self._fps

    @property
    def frame_interval_s(self) -> float:
        """Wall-clock seconds between frames."""
        return 1.0 / self._fps

    def frame_count(self, duration_ms: float) -> int:
        """Number of grid frames covering *duration_ms* (0 when non-positive)."""
        if duration_ms <= 0.0:
            return 0
        return max(1, math.ceil(duration_ms / 1000.0 * self._fps))

    def frame_times_ms(self, duration_ms: float) -> list[float]:
        """Grid timestamps (ms) ``1/fps, 2/fps, ...`` covering *duration_ms*."""
        return [(index + 1) * 1000.0 / self._fps for index in range(self.frame_count(duration_ms))]

    def progress(self, elapsed_ms: float, duration_ms: float) -> float:
        """Normalized, clamped progress of an animation of *duration_ms*."""
        if duration_ms <= 0.0:
            return 1.0
        return clamp01(elapsed_ms / duration_ms)


class Scheduler:
    """Drift-free frame scheduler (FR-ANIM-01, NFR-03).

    Emits ``on_frame(t_ms)`` once per grid frame until *duration_ms* of
    timeline time has elapsed. Deadlines come from the start time, so a slow
    frame is absorbed by skipping the next wait instead of shifting the grid.
    *clock* returns seconds; *sleep* blocks for a number of seconds.
    """

    def __init__(
        self,
        timeline: Timeline | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], object] = time.sleep,
    ) -> None:
        self._timeline = timeline or Timeline()
        self._clock = clock
        self._sleep = sleep

    @property
    def timeline(self) -> Timeline:
        return self._timeline

    def deadline(self, start: float, frame_index: int) -> float:
        """Wall-clock deadline of *frame_index* given the run *start*."""
        return start + (frame_index + 1) * self._timeline.frame_interval_s

    def run(self, duration_ms: float, on_frame: Callable[[float], None]) -> int:
        """Run the grid for *duration_ms*; returns the number of frames emitted."""
        if duration_ms <= 0.0:
            return 0
        start = self._clock()
        emitted = 0
        while True:
            wait = self.deadline(start, emitted) - self._clock()
            if wait > 0.0:
                self._sleep(wait)
            on_frame((emitted + 1) * 1000.0 / self._timeline.fps)
            emitted += 1
            if emitted * 1000.0 / self._timeline.fps >= duration_ms:
                break
        return emitted
