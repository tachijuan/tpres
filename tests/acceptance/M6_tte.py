#!/usr/bin/env python
"""M6 acceptance: TTE integration end-to-end.

Covers FR-ANIM-06 (and NFR-05/07) against the real parser/renderer/session:

- the adapter drives TTE effects manually (frame_rate=0, ignore_terminal_
  dimensions), deterministically (NFR-05), and degrades on failure without
  crashing (unknown effect → None + warning; empty text; degenerate region),
- ``transition=tte:matrix`` engages through the Session: exact endpoints,
  animated midpoints, settled destination,
- a failing ``tte:`` transition degrades to a plain fade with a warning,
- ``anim=tte:matrix`` entrance fragments animate through the renderer and
  settle on the static render,
- TTE composes with Magic Move: the entrance is sampled *into* the morph
  tween (the mid-morph frame differs from the non-composed morph),
- the golden TTE sequences match (via the pytest goldens).

Run: .venv/bin/python tests/acceptance/M6_tte.py   (exit 0 = PASS)
"""

from __future__ import annotations

import logging
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from tpres.anim.tte import TteAdapter, tte_transition_frame  # noqa: E402
from tpres.canvas.canvas import Canvas, Rect  # noqa: E402
from tpres.canvas.cell import TextStyle  # noqa: E402
from tpres.deck.parser import parse_text  # noqa: E402
from tpres.present.session import Session  # noqa: E402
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
title: M6 Acceptance
---

## Slide One

---

<!-- tpres transition=tte:matrix dur=300 -->

## Slide Two

---

<!-- tpres transition=tte:no_such_effect dur=300 -->

## Slide Three

<!-- tpres anim=tte:matrix dur=200 -->

## TTE fragment
"""


def canvas_for(char_seed: str, fg=(0xFF, 0xFF, 0xFF), width: int = 40, height: int = 12) -> Canvas:
    canvas = Canvas(width, height, bg=(0x10, 0x10, 0x10))
    for y in range(height):
        for x in range(width):
            canvas.blit_text(char_seed, x, y, TextStyle(fg=fg))
    return canvas


def test_adapter() -> None:
    print("adapter: manual drive, determinism, degradation (FR-ANIM-06, NFR-05/07)")
    adapter = TteAdapter(max_frames=60)
    run = adapter.drive("tte:matrix", "Hello World", 40, 6)
    check(run is not None and len(run) > 0, "matrix effect drives into a bounded run")
    if run is not None:
        check(run.width == 40 and run.height == 6, "run geometry matches the region")
        check(all(len(frame) == 6 for frame in run.frames), "frames have the region height")
        glyphs = [
            cell
            for frame in run.frames
            for row in frame
            for cell in row
            if cell.char != " " and cell.fg is not None
        ]
        check(bool(glyphs), "frames carry truecolor glyphs")
    again = TteAdapter(max_frames=60).drive("tte:matrix", "Hello World", 40, 6)
    if run is not None and again is not None:
        sig_a = tuple((c.char, c.fg) for f in run.frames for r in f for c in r)
        sig_b = tuple((c.char, c.fg) for f in again.frames for r in f for c in r)
        check(sig_a == sig_b, "drives are deterministic across adapters (NFR-05)")
    check(adapter.drive("tte:matrix", "Hello World", 40, 6) is run, "runs are cached per region")

    records: list[str] = []

    class Capture(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(record.getMessage())

    handler = Capture()
    tte_logger = logging.getLogger("tpres.anim.tte")
    tte_logger.addHandler(handler)
    try:
        check(adapter.drive("tte:no_such_effect", "x", 10, 2) is None, "unknown effect → None")
        check(adapter.drive("tte:matrix", "   ", 10, 2) is None, "empty text → None")
        check(adapter.drive("tte:matrix", "hi", 0, 2) is None, "degenerate region → None")
    finally:
        tte_logger.removeHandler(handler)
    check(any("no_such_effect" in m for m in records), "failure logs a warning")
    check(any("nothing to animate" in m for m in records), "empty input logs a warning")

    a = canvas_for("A", fg=(0xFF, 0xFF, 0xFF))
    b = canvas_for("B", fg=(0x00, 0xFF, 0xFF))
    if run is not None:
        region = Rect(0, 0, 40, 12)
        check(tte_transition_frame(a, b, run, 0.0, region).render() == a.render(), "t=0 shows A")
        check(tte_transition_frame(a, b, run, 1.0, region).render() == b.render(), "t=1 shows B")
        mid = tte_transition_frame(a, b, run, 0.5, region)
        check(
            mid.render() != a.render() and mid.render() != b.render(),
            "midpoint is not an endpoint",
        )


def test_session_transition() -> None:
    print("session: transition=tte:matrix end-to-end (FR-ANIM-06)")
    clock = FakeClock()
    session = Session(parse_text(DECK, file="m6.md"), width=40, height=12, clock=clock)
    before = session.current_canvas()
    session.feed_key("n")
    check(session._tte is not None, "tte transition engaged")
    check(session._tte is not None and session._tte.effect == "matrix", "effect resolved")
    check(session.animating(), "session reports animating")
    clock.advance(150)
    mid = session.current_canvas()
    check(mid.render() != before.render(), "midpoint frame differs from slide A")
    clock.advance(200)
    settled = session.current_canvas()
    check(session._tte is None, "transition completes")
    check(not session.animating(), "session idle after the transition")
    static_b = session._renderer.render(
        session.deck, session.deck.slides[1], 1, style_name="default"
    )
    check(settled.render() == static_b.render(), "settled frame is slide B")


def test_failure_degrades_to_fade() -> None:
    print("session: failing tte transition degrades to a plain fade (FR-ANIM-06, NFR-07)")
    records: list[str] = []

    class Capture(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(record.getMessage())

    root = logging.getLogger("tpres")
    handler = Capture()
    root.addHandler(handler)
    try:
        clock = FakeClock()
        session = Session(parse_text(DECK, file="m6.md"), width=40, height=12, clock=clock)
        session.feed_key("n")
        clock.advance(300)
        session.current_canvas()
        session.feed_key("n")  # -> slide 3: transition=tte:no_such_effect
        check(session._tte is None, "failing effect does not engage")
        check(session._transition is not None, "degraded transition started")
        check(
            session._transition is not None and session._transition.name == "fade",
            "degraded to a plain fade",
        )
        check(any("no_such_effect" in m for m in records), "degradation logged a warning")
        before = session.current_canvas()
        clock.advance(150)
        check(session.current_canvas().render() != before.render(), "the fade animates")
        clock.advance(200)
        session.current_canvas()
        check(session._transition is None, "the fade settles")
    finally:
        root.removeHandler(handler)


def test_entrance_fragment() -> None:
    print("session: anim=tte:matrix entrance fragments (FR-ANIM-03/06)")
    # Session-level: slide 3 carries the fragment; after its transition
    # settles the fragment reveals per its schedule and the session goes idle.
    clock = FakeClock()
    session = Session(parse_text(DECK, file="m6.md"), width=40, height=12, clock=clock)
    session.feed_key("n")
    clock.advance(300)
    session.current_canvas()
    session.feed_key("n")  # -> slide 3 (fade degradation); fragment scheduled
    check(session._frag_shown == 0, "fragment starts hidden on slide entry")
    clock.advance(100)
    session.current_canvas()  # syncs the schedule; entrance now in flight
    clock.advance(300)
    grid = session.current_canvas().text_grid()
    check("TTE fragment" in grid, "fragment reveals through its TTE entrance")
    check(not session.animating(), "session idle after the entrance")

    # Renderer-level: the entrance overlays intermediate frames and the
    # settled render is byte-identical to the static path.
    renderer = SlideRenderer(40, 12, RenderOptions())
    deck = parse_text(DECK, file="m6.md")
    slide = deck.slides[2]
    hidden = renderer.render_anim(deck, slide, 2, reveals={1: 0.0})
    partial = renderer.render_anim(deck, slide, 2, reveals={1: 0.5})
    full = renderer.render_anim(deck, slide, 2, reveals={1: 1.0})
    check("TTE fragment" not in hidden.text_grid(), "fragment hidden at progress 0")
    check(partial.render() != full.render(), "partial entrance differs from settled")
    check(
        partial.render() != renderer.render(deck, slide, 2).render(),
        "mid-entrance frame differs from the static render",
    )
    check(full.render() == renderer.render(deck, slide, 2).render(), "settled == static")


def test_morph_composition() -> None:
    print("session: TTE composes with Magic Move (FR-ANIM-06 + FR-ANIM-04)")
    deck_text = """---
title: Morph TTE
---

<!-- tpres id=hero x=10 y=20 w=60 h=20 -->

## Moving text

---

<!-- tpres transition=morph -->

<!-- tpres id=hero x=40 y=50 w=60 h=20 -->

## Moved text

<!-- tpres anim=tte:matrix dur=300 -->

## TTE fragment
"""
    from tpres.anim.morph import morph_frame

    clock = FakeClock()
    session = Session(parse_text(deck_text, file="mt.md"), width=60, height=16, clock=clock)
    static_a = session.current_canvas()
    session.feed_key("n")
    check(session._morph is not None, "morph engaged")
    morph = session._morph
    assert morph is not None
    t = 100.0 / morph.dur_ms
    static_target = session._renderer.render(
        session.deck, session.deck.slides[1], 1, style_name="default"
    )
    non_composed = morph_frame(
        morph.source,
        static_target,
        morph.placements_a,
        morph.placements_b,
        morph.match,
        t,
    )
    clock.advance(100)
    mid = session.current_canvas()
    check(mid.render() != static_a.render(), "mid-morph frame differs from A")
    check(
        mid.render() != non_composed.render(),
        "the entrance is sampled into the morph frame (composition)",
    )
    clock.advance(600)
    canvas = session.current_canvas()
    check(session._morph is None, "morph completes")
    grid = canvas.text_grid()
    check("Moved text" in grid and "TTE fragment" in grid, "destination settles complete")


def test_frame_budget() -> None:
    print("perf: transition frame diffs stay inside the NFR-03 budget")
    a = canvas_for("A")
    b = canvas_for("B", fg=(0x00, 0xFF, 0xFF))
    adapter = TteAdapter()
    run = adapter.drive("tte:matrix", "Budget", 40, 12)
    check(run is not None, "drive succeeded")
    if run is None:
        return
    region = Rect(0, 0, 40, 12)
    previous = a
    worst = 0.0
    for t in (0.1, 0.2, 0.3, 0.4, 0.5, 0.6):
        frame = tte_transition_frame(a, b, run, t, region)
        start = time.perf_counter()
        frame.diff(previous)
        worst = max(worst, time.perf_counter() - start)
        previous = frame
    check(worst <= 0.100, f"worst-case TTE frame diff {worst * 1000:.1f} ms <= 100 ms")


def test_goldens() -> None:
    print("goldens: TTE transition/session/entrance sequences (pytest)")
    result = subprocess.run(
        [str(REPO / ".venv" / "bin" / "pytest"), "-q", "tests/golden", "-p", "no:cacheprovider"],
        capture_output=True,
        cwd=str(REPO),
    )
    tail = result.stdout.decode().strip().splitlines()[-1] if result.stdout else ""
    check(result.returncode == 0, f"golden suite green ({tail})")


def main() -> int:
    print("M6 acceptance: TTE integration")
    test_adapter()
    test_session_transition()
    test_failure_degrades_to_fade()
    test_entrance_fragment()
    test_morph_composition()
    test_frame_budget()
    test_goldens()
    print()
    if FAILURES:
        print(f"M6_tte: FAIL ({len(FAILURES)} checks failed)")
        return 1
    print("M6_tte: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
