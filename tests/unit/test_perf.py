"""30 fps stress tests (NFR-03): worst-case frame diff ≤ 100 ms at 80×24.

The render loop must sustain ≥30 fps at 80×24, so a single frame's diff (and
full repaint) has a hard 100 ms budget. These tests measure the worst case —
every cell of an 80×24 canvas changing at once — plus a simulated transition
run at the FR-ANIM-01 default fps.
"""

from __future__ import annotations

import time

from tpres.anim.timeline import Timeline
from tpres.anim.transitions import transition_frame
from tpres.canvas.canvas import Canvas
from tpres.canvas.cell import Attrs, TextStyle
from tpres.deck.parser import parse_text
from tpres.present.session import Session
from tpres.render.slide import SlideRenderer

WIDTH, HEIGHT = 80, 24  # NFR-03 reference size
BUDGET_S = 0.100  # worst-case frame diff ≤ 100 ms

STRESS_DECK = """---
title: Stress Deck
---

<!-- tpres transition=fade dur=500 -->

# Transition Stress

- one
- two
- three

```python
def hot_loop():
    while True:
        pass
```
"""


def _worst_case_pair() -> tuple[Canvas, Canvas]:
    """Two 80×24 canvases where *every* cell differs."""
    a = Canvas(WIDTH, HEIGHT, bg=(0, 0, 0))
    a.fill(" ", TextStyle(fg=(255, 255, 255), bg=(0, 0, 0), attrs=Attrs.BOLD))
    b = Canvas(WIDTH, HEIGHT, bg=(10, 20, 30))
    b.fill("█", TextStyle(fg=(0x5F, 0xAF, 0xD7), bg=(0x1C, 0x1C, 0x1C), attrs=Attrs.UNDERLINE))
    return a, b


def _time_diff(a: Canvas, b: Canvas) -> float:
    start = time.perf_counter()
    payload = b.diff(a)
    elapsed = time.perf_counter() - start
    assert payload  # the diff actually does work
    return elapsed


class TestFrameDiffBudget:
    def test_worst_case_full_screen_diff_under_budget(self) -> None:
        a, b = _worst_case_pair()
        worst = 0.0
        for _ in range(20):
            a, b = b, a  # alternate direction; every cell differs each time
            worst = max(worst, _time_diff(a, b))
        assert worst <= BUDGET_S, f"worst-case diff {worst * 1000:.1f} ms exceeds 100 ms"

    def test_worst_case_full_repaint_under_budget(self) -> None:
        a, _ = _worst_case_pair()
        start = time.perf_counter()
        payload = a.render()
        elapsed = time.perf_counter() - start
        assert payload
        assert elapsed <= BUDGET_S, f"full repaint {elapsed * 1000:.1f} ms exceeds 100 ms"

    def test_random_cells_diff_under_budget(self) -> None:
        """Mixed content (text + colors) keeps the diff small too."""
        renderer_a = SlideRenderer(WIDTH, HEIGHT)
        renderer_b = SlideRenderer(WIDTH, HEIGHT)
        deck = parse_text(STRESS_DECK, file="stress.md")
        first = renderer_a.render(deck, deck.slides[0], 0)
        second = renderer_b.render(deck, deck.slides[0], 0)
        second.blit_text("MUTATED ROW", 0, HEIGHT // 2, TextStyle(fg=(255, 0, 0)))
        second.blit_box(2, 2, 40, 10, TextStyle(fg=(0, 255, 0)), title="x")
        worst = 0.0
        for _ in range(10):
            worst = max(worst, _time_diff(first, second))
        assert worst <= BUDGET_S


class TestSustainedFrameRate:
    def test_transition_frames_sustain_30fps(self) -> None:
        """A full 500 ms fade at 30 fps: 15 frames, each diff ≤ 100 ms."""
        deck = parse_text(STRESS_DECK, file="stress.md")
        renderer = SlideRenderer(WIDTH, HEIGHT)
        slide_a = deck.slides[0]
        deck.slides.append(
            parse_text("Follow-up slide with different content\n", file="s2.md").slides[0]
        )
        canvas_a = renderer.render(deck, slide_a, 0)
        canvas_b = renderer.render(deck, deck.slides[1], 1)
        timeline = Timeline(fps=30)
        durations = timeline.frame_times_ms(500.0)
        assert len(durations) == 15
        previous = canvas_a
        worst = 0.0
        for t_ms in durations:
            frame = transition_frame("fade", canvas_a, canvas_b, t_ms / 500.0)
            worst = max(worst, _time_diff(previous, frame))
            previous = frame
        assert worst <= BUDGET_S

    def test_live_session_stays_within_budget_while_animating(self) -> None:
        """End-to-end: navigate a real deck mid-transition and render frames."""

        class FakeClock:
            def __init__(self) -> None:
                self.value = 0.0

            def __call__(self) -> float:
                return self.value

        clock = FakeClock()
        deck = parse_text(STRESS_DECK, file="stress.md")
        session = Session(deck, clock=clock)
        session.feed_key("n")  # starts the 500 ms fade
        previous: Canvas | None = None
        worst = 0.0
        for _ in range(15):
            clock.value += 1000.0 / 30
            canvas = session.current_canvas()
            if previous is not None:
                start = time.perf_counter()
                canvas.diff(previous)
                worst = max(worst, time.perf_counter() - start)
            previous = canvas
        assert worst <= BUDGET_S
