#!/usr/bin/env python
"""M3 acceptance: animation timeline + transitions end-to-end.

Covers FR-ANIM-01..03 and NFR-03 against the real parser/renderer/session:
- every built-in transition produces correct endpoint + midpoint frames
  (style default and per-slide override selection),
- per-element `anim:` fragments build slide-by-slide: hidden on entry,
  revealed on delay/dur, stepped by N/P before slide navigation,
- the FrameSink split delivers full repaints + diffs,
- the NFR-03 stress gate: worst-case 80×24 frame diff ≤ 100 ms,
- golden transition/entrance sequences match (via the pytest goldens).

Run: .venv/bin/python tests/acceptance/M3_anim.py   (exit 0 = PASS)
"""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from tpres.anim.timeline import Timeline  # noqa: E402
from tpres.anim.transitions import ANIMATED_TRANSITIONS, transition_frame  # noqa: E402
from tpres.canvas.canvas import Canvas  # noqa: E402
from tpres.canvas.cell import Attrs, TextStyle  # noqa: E402
from tpres.deck.parser import parse_text  # noqa: E402
from tpres.present.session import Session  # noqa: E402
from tpres.record.sink import CollectSink, TerminalSink  # noqa: E402
from tpres.render.slide import RenderOptions, SlideRenderer  # noqa: E402

FAILURES: list[str] = []


def check(condition: bool, label: str) -> None:
    status = "ok" if condition else "FAIL"
    print(f"  [{status}] {label}")
    if not condition:
        FAILURES.append(label)


class FakeClock:
    def __init__(self, start: float = 5000.0) -> None:
        self.value = start

    def __call__(self) -> float:
        return self.value

    def advance(self, ms: float) -> None:
        self.value += ms


DECK = """---
title: M3 Acceptance
---

## Slide One

---

<!-- tpres transition=fade dur=300 -->

## Slide Two

<!-- tpres anim=fade-in delay=100 dur=200 -->

## Fragment one

<!-- tpres anim=typewriter delay=300 dur=400 -->

## Fragment two
"""


def canvas_for(char_seed: str, fg=(0xFF, 0xFF, 0xFF), width: int = 40, height: int = 12) -> Canvas:
    canvas = Canvas(width, height, bg=(0x10, 0x10, 0x10))
    for y in range(height):
        for x in range(width):
            canvas.blit_text(char_seed, x, y, TextStyle(fg=fg))
    return canvas


def test_transition_endpoints() -> None:
    print("transitions: endpoints and midpoints (FR-ANIM-02)")
    a = canvas_for("A", fg=(0xFF, 0xFF, 0xFF))
    b = canvas_for("B", fg=(0x00, 0xFF, 0xFF))  # distinct color: fade midpoints differ
    for name in sorted(ANIMATED_TRANSITIONS):
        start = transition_frame(name, a, b, 0.0)
        end = transition_frame(name, a, b, 1.0)
        mid = transition_frame(name, a, b, 0.5)
        check(start.render() == a.render(), f"{name}: t=0 shows slide A")
        check(end.render() == b.render(), f"{name}: t=1 shows slide B")
        check(
            mid.render() not in (a.render(), b.render()) or name in ("black", "white"),
            f"{name}: midpoint is not an endpoint",
        )


def test_transition_selection() -> None:
    print("transitions: style default + per-slide override (FR-ANIM-02)")
    clock = FakeClock()
    deck = parse_text(DECK, file="m3.md")
    session = Session(deck, width=40, height=12, clock=clock)
    before = session.current_canvas()
    session.feed_key("n")
    check(session.index == 1, "n moves to slide 2")
    check(session._transition is not None, "fade transition started on slide change")
    check(session._transition.name == "fade", "per-slide transition= directive selected")
    check(session._transition.dur_ms == 300, "per-slide dur= applied")
    clock.advance(200)
    mid = session.current_canvas()
    check(mid.render() != before.render(), "midpoint frame differs from slide A")
    clock.advance(100)
    settled = session.current_canvas()
    check(session._transition is None, "transition completes")
    check(settled.text_grid() != before.text_grid(), "settled frame is slide B")

    # Style default: tech resolves wipe/400 for slides without a directive.
    clock2 = FakeClock()
    session2 = Session(deck, width=40, height=12, clock=clock2, style_name="tech")
    session2.feed_key("end")  # slide 3 (explicit wipe dur=200)
    clock2.advance(200)
    session2.current_canvas()
    session2.feed_key("home")  # slide 1: no directive → tech default
    check(session2._transition is not None, "style default transition engages")
    check(
        session2._transition.name == "wipe" and session2._transition.dur_ms == 400,
        "tech style default (wipe 400ms) applies without a directive",
    )


def test_fragments() -> None:
    print("fragments: delay/dur scheduling + N/P stepping (FR-ANIM-03, FR-NAV-01)")
    clock = FakeClock()
    deck = parse_text(DECK, file="m3.md")
    session = Session(deck, width=40, height=12, clock=clock)
    session.feed_key("n")  # enter slide 2 (fade 300 in flight)
    check(session._frag_shown == 0, "fragments start hidden on slide entry")
    check("Fragment one" not in session.current_canvas().text_grid(), "fragment 1 hidden at entry")
    clock.advance(100)
    session.current_canvas()  # renders now, which syncs the fragment schedule
    check(session._frag_shown >= 1, "fragment 1 reveals at delay=100")
    clock.advance(200)  # t=300: transition done; fragment 1 settled; fragment 2 starts
    grid = session.current_canvas().text_grid()
    check("Fragment one" in grid, "fragment 1 entrance complete (dur=200)")
    check("Fragment two" not in grid, "fragment 2 not yet visible (just revealed, progress 0)")
    clock.advance(400)
    grid = session.current_canvas().text_grid()
    check("Fragment one" in grid and "Fragment two" in grid, "all fragments settled")
    check(not session.animating(), "session idle after entrances complete")

    # N/P stepping: fragments reveal/hide by key before slide navigation.
    clock3 = FakeClock()
    session3 = Session(deck, width=40, height=12, clock=clock3)
    session3.feed_key("n")  # slide 1 → slide 2 (fragments pending)
    session3.feed_key("n")  # reveals fragment 1 — no slide change
    check(session3.index == 1, "N stepped a fragment, not the slide")
    check(session3._frag_shown == 1, "N revealed fragment 1")
    clock3.advance(200)  # let the entrance finish (dur=200)
    check("Fragment one" in session3.current_canvas().text_grid(), "revealed fragment visible")
    session3.feed_key("p")
    check(session3._frag_shown == 0, "P hides the fragment again")
    check("Fragment one" not in session3.current_canvas().text_grid(), "hidden fragment gone")


def test_frame_sinks() -> None:
    print("frame sinks: TerminalSink + CollectSink (FR-RECORD-06 groundwork)")
    out = bytearray()
    sink: TerminalSink = TerminalSink(out.extend)
    sink.begin(40, 12)
    first = canvas_for("X")
    second = canvas_for("Y")
    sink.frame(first.render(), None)
    sink.frame(None, second.diff(first))
    check(bytes(out) == first.render() + second.diff(first), "sink writes full then delta")

    collect = CollectSink()
    collect.begin(40, 12)
    collect.frame(first.render(), None)
    collect.frame(None, second.diff(first))
    collect.end()
    check(len(collect.frames) == 2, "collect sink captured both frames")
    check(collect.output == first.render() + second.diff(first), "collect output concatenates")


def test_stress() -> None:
    print("stress: worst-case 80x24 frame diff <= 100 ms (NFR-03)")
    a = Canvas(80, 24, bg=(0, 0, 0))
    a.fill(" ", TextStyle(fg=(255, 255, 255), bg=(0, 0, 0), attrs=Attrs.BOLD))
    b = Canvas(80, 24, bg=(10, 20, 30))
    b.fill("█", TextStyle(fg=(0x5F, 0xAF, 0xD7), bg=(0x1C, 0x1C, 0x1C)))
    worst = 0.0
    for _ in range(20):
        a, b = b, a
        start = time.perf_counter()
        payload = b.diff(a)
        worst = max(worst, time.perf_counter() - start)
        assert payload, "worst-case diff must actually emit updates"
    check(worst <= 0.100, f"worst-case diff {worst * 1000:.1f} ms <= 100 ms")

    # A live transition at 30 fps also stays inside the budget.
    timeline = Timeline(fps=30)
    deck = parse_text(DECK, file="m3.md")
    renderer = SlideRenderer(80, 24, RenderOptions())
    canvas_a = renderer.render(deck, deck.slides[0], 0)
    canvas_b = renderer.render(deck, deck.slides[1], 1)
    previous = canvas_a
    worst = 0.0
    for t_ms in timeline.frame_times_ms(300.0):
        frame = transition_frame("fade", canvas_a, canvas_b, t_ms / 300.0)
        start = time.perf_counter()
        frame.diff(previous)
        worst = max(worst, time.perf_counter() - start)
        previous = frame
    check(worst <= 0.100, f"transition frame diffs {worst * 1000:.1f} ms <= 100 ms")


def test_goldens() -> None:
    print("goldens: transition + entrance sequences (pytest)")
    result = subprocess.run(
        [str(REPO / ".venv" / "bin" / "pytest"), "-q", "tests/golden", "-p", "no:cacheprovider"],
        capture_output=True,
        cwd=str(REPO),
    )
    tail = result.stdout.decode().strip().splitlines()[-1] if result.stdout else ""
    check(result.returncode == 0, f"golden suite green ({tail})")


def main() -> int:
    print("M3 acceptance: animation timeline + transitions")
    test_transition_endpoints()
    test_transition_selection()
    test_fragments()
    test_frame_sinks()
    test_stress()
    test_goldens()
    print()
    if FAILURES:
        print(f"M3_anim: FAIL ({len(FAILURES)} checks failed)")
        return 1
    print("M3_anim: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
