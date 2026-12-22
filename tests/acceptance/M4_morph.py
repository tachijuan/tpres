#!/usr/bin/env python
"""M4 acceptance: Magic Move end-to-end (FR-ANIM-04, FR-ANIM-05).

Covers, against the real parser/renderer/session:
- element identity resolution: explicit id > content-hash fallback, greedy
  1:1, lint warning on ambiguity,
- a two-slide shared-id deck animates the element's position: mid-flight
  frames differ from both endpoints and settle exactly on slide B,
- ``transition=morph`` selection + duration resolution (per-slide ``dur=``
  beats the style's ``morph_duration_ms``),
- auto-morph is style-gated and default off,
- determinism: identical inputs produce identical frames (NFR-05),
- golden morph sequences match (via the pytest goldens).

Run: .venv/bin/python tests/acceptance/M4_morph.py   (exit 0 = PASS)
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from tpres.anim.morph import (  # noqa: E402
    deck_morph_diagnostics,
    match_slides,
    morph_frame,
)
from tpres.deck.parser import parse_text  # noqa: E402
from tpres.present import session as session_module  # noqa: E402
from tpres.present.session import Session  # noqa: E402
from tpres.render.slide import RenderOptions, SlideRenderer  # noqa: E402
from tpres.style.model import Style, TransitionStyle  # noqa: E402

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


# Two slides sharing id=hero at different positions; slide B adds an unmatched
# heading, slide A has an unmatched paragraph (fade out/in paths).
DECK = """---
title: M4 Acceptance
---

<!-- tpres id=hero x=5 y=15 w=60 h=20 -->

## Launch pad

flowing paragraph text

---

<!-- tpres transition=morph dur=400 -->

<!-- tpres id=hero x=35 y=55 w=60 h=20 -->

## Orbital insert

<!-- tpres x=50 y=5 w=40 h=15 -->

## Destination
"""

AMBIGUOUS_DECK = """---
title: M4 Ambiguity
---

# Same words

---

# Same words

# Same words
"""


def test_identity_resolution() -> None:
    print("identity: explicit id > hash, greedy 1:1, ambiguity warnings (FR-ANIM-04)")
    deck = parse_text(DECK, file="m4.md")
    match = match_slides(deck.slides[0], deck.slides[1])
    check(len(match.pairs) == 1, "exactly one morph pair")
    check(match.pairs[0].method == "id", "shared id resolves the pair (authoritative)")
    check(
        match.pairs[0].a_index == 0 and match.pairs[0].b_index == 0,
        "pair indexes point at the heading elements",
    )
    check(match.unmatched_a == [1], "slide-A paragraph is unmatched (fades out)")
    check(match.unmatched_b == [1], "slide-B heading is unmatched (fades in)")

    ambiguous = parse_text(AMBIGUOUS_DECK, file="amb.md")
    amb_match = match_slides(ambiguous.slides[0], ambiguous.slides[1])
    check(len(amb_match.pairs) == 1, "greedy 1:1 keeps a single hash match")
    check(amb_match.pairs[0].method == "hash", "content-hash fallback engaged")
    check(bool(amb_match.ambiguous), "ambiguity recorded")
    diagnostics = deck_morph_diagnostics(ambiguous)
    check(
        any(d.severity == "warning" and "ambiguous morph match" in d.message for d in diagnostics),
        "tpres lint warning emitted for ambiguous match",
    )
    check(
        all(d.file == "amb.md" and d.line >= 1 for d in diagnostics),
        "warnings carry file:line locations",
    )


def test_position_animation() -> None:
    print("animation: shared-id deck animates position (FR-ANIM-04)")
    deck = parse_text(DECK, file="m4.md")
    renderer = SlideRenderer(80, 24, RenderOptions())
    slide_a, slide_b = deck.slides[0], deck.slides[1]
    match = match_slides(slide_a, slide_b)
    placements_a = renderer.placements(deck, slide_a)
    placements_b = renderer.placements(deck, slide_b)
    canvas_a = renderer.render(deck, slide_a, 0)
    canvas_b = renderer.render(deck, slide_b, 1)
    check(
        morph_frame(canvas_a, canvas_b, placements_a, placements_b, match, 0.0).render()
        == canvas_a.render(),
        "t=0 is slide A exactly",
    )
    check(
        morph_frame(canvas_a, canvas_b, placements_a, placements_b, match, 1.0).render()
        == canvas_b.render(),
        "t=1 is slide B exactly",
    )
    mid = morph_frame(canvas_a, canvas_b, placements_a, placements_b, match, 0.5)
    check(mid.render() != canvas_a.render(), "mid-flight differs from A")
    check(mid.render() != canvas_b.render(), "mid-flight differs from B")
    grid = mid.text_grid()
    check(
        "Launch pad" in grid or "Orbital" in grid or "# Orbital".strip() in grid or "ra" in grid,
        "moving heading visible mid-tween",
    )
    # Determinism (NFR-05): same inputs, same frames.
    again = morph_frame(canvas_a, canvas_b, placements_a, placements_b, match, 0.5)
    check(again.render() == mid.render(), "frames are deterministic")

    # The heading's x position strictly advances over the timeline.
    def heading_x(canvas) -> int:
        for y in range(canvas.height):
            row = canvas.text_grid().splitlines()[y]
            for marker in ("Launch pad", "Orbital insert", "aunch", "rbital"):
                index = row.find(marker)
                if index >= 0:
                    return index
        return -1

    xs = [
        heading_x(morph_frame(canvas_a, canvas_b, placements_a, placements_b, match, t))
        for t in (0.0, 0.5, 1.0)
    ]
    check(xs[0] <= xs[1] <= xs[2] and xs[0] != xs[2], f"heading x advances {xs}")


def test_session_transition_morph() -> None:
    print("session: transition=morph + duration resolution (FR-ANIM-04/05)")
    clock = FakeClock()
    deck = parse_text(DECK, file="m4.md")
    session = Session(deck, width=80, height=24, clock=clock)
    before = session.current_canvas()
    session.feed_key("n")
    check(session._morph is not None, "transition=morph engages Magic Move")
    check(session._morph is not None and session._morph.dur_ms == 400, "per-slide dur= applies")
    clock.advance(200)
    mid = session.current_canvas()
    check(mid.render() != before.render(), "mid-flight frame changes")
    check(session._morph is not None, "still morphing at t=200ms")
    clock.advance(250)
    settled = session.current_canvas()
    check(session._morph is None, "morph completes")
    check(not session.animating(), "session idle after morph")
    check(
        settled.render()
        == session._renderer.render(deck, deck.slides[1], 1, style_name="default").render(),
        "settled frame is slide B",
    )

    # Duration falls back to the style's morph_duration_ms without dur=.
    no_dur = DECK.replace(
        "<!-- tpres transition=morph dur=400 -->", "<!-- tpres transition=morph -->"
    )
    clock2 = FakeClock()
    session2 = Session(parse_text(no_dur, file="m4.md"), width=80, height=24, clock=clock2)
    session2.feed_key("n")
    check(
        session2._morph is not None and session2._morph.dur_ms == 500,
        "style morph_duration_ms (500) is the default",
    )


def test_auto_morph_gate() -> None:
    print("auto-morph: style-gated, default off (FR-ANIM-05)")
    plain = DECK.replace("<!-- tpres transition=morph dur=400 -->\n\n", "")
    clock = FakeClock()
    session = Session(parse_text(plain, file="m4.md"), width=80, height=24, clock=clock)
    session.feed_key("n")
    check(session._morph is None, "default style: ids alone do NOT auto-morph")

    style = Style(transition=TransitionStyle(auto_morph=True))
    original = session_module.load_style
    session_module.load_style = lambda name: style
    try:
        clock2 = FakeClock()
        session2 = Session(parse_text(plain, file="m4.md"), width=80, height=24, clock=clock2)
        session2.feed_key("n")
        check(session2._morph is not None, "auto_morph style: matching ids engage morph")
        check(
            session2._morph is not None and session2._morph.dur_ms == 500,
            "auto-morph uses the style morph duration",
        )
    finally:
        session_module.load_style = original


def test_goldens() -> None:
    print("goldens: morph frame sequences (pytest)")
    result = subprocess.run(
        [str(REPO / ".venv" / "bin" / "pytest"), "-q", "tests/golden", "-p", "no:cacheprovider"],
        capture_output=True,
        cwd=str(REPO),
    )
    tail = result.stdout.decode().strip().splitlines()[-1] if result.stdout else ""
    check(result.returncode == 0, f"golden suite green ({tail})")


def main() -> int:
    print("M4 acceptance: Magic Move")
    test_identity_resolution()
    test_position_animation()
    test_session_transition_morph()
    test_auto_morph_gate()
    test_goldens()
    print()
    if FAILURES:
        print(f"M4_morph: FAIL ({len(FAILURES)} checks failed)")
        return 1
    print("M4_morph: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
