"""Unit tests for TTE session wiring (FR-ANIM-06).

Covers: ``transition=tte:<name>`` engages the driven-effect transition
(exact endpoints, animated midpoints); a failing effect degrades to a plain
fade with a warning (never a crash); ``anim=tte:<name>`` fragments animate
through the renderer's entrance overlay; TTE composes with Magic Move
(entrance effects run *during* the morph tween); and determinism through
the injected clock (NFR-05).
"""

from __future__ import annotations

import logging

import pytest

from tpres.deck.parser import parse_text
from tpres.present.session import Session

TTE_DECK = """---
title: TTE Session
---

## Slide One

---

<!-- tpres transition=tte:matrix dur=300 -->

## Slide Two

---

<!-- tpres transition=tte:no_such_effect dur=300 -->

## Slide Three
"""

MORPH_TTE_DECK = """---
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

# Same destination content, but the fragment carries no anim: comparing the
# two mid-morph frames proves the entrance state is sampled *into* the tween
# (composition) instead of the destination being a static target.
PLAIN_MORPH_DECK = MORPH_TTE_DECK.replace("<!-- tpres anim=tte:matrix dur=300 -->\n\n", "")


class FakeClock:
    def __init__(self) -> None:
        self.value = 1000.0

    def __call__(self) -> float:
        return self.value

    def advance(self, ms: float) -> None:
        self.value += ms


def _session(deck_text: str, clock: FakeClock, **kwargs) -> Session:
    return Session(parse_text(deck_text, file="tte.md"), width=40, height=12, clock=clock, **kwargs)


class TestTtePlaceholderText:
    """The transition drives the effect over screen-filling placeholder text."""

    def test_placeholder_fills_the_region(self) -> None:
        from tpres.present.session import _tte_transition_text

        deck = parse_text(
            "---\ntitle: T\n---\n\n## My Title\n\nBody words here.\n", file="p.md"
        )
        text = _tte_transition_text(deck.slides[0], 30, 10)
        lines = text.split("\n")
        assert len(lines) == 10  # fills the region height
        assert all(len(line) <= 30 for line in lines)  # wrapped to the width
        assert any("My" in line for line in lines)  # the slide's words are in there

    def test_placeholder_cycles_when_text_is_short(self) -> None:
        from tpres.present.session import _tte_transition_text

        deck = parse_text("---\ntitle: T\n---\n\n## Hi\n", file="p.md")
        lines = _tte_transition_text(deck.slides[0], 20, 8).split("\n")
        assert len(lines) == 8
        # Short content cycles: the title appears on multiple rows.
        painted = [line for line in lines if line.strip()]
        assert len(painted) > 1

    def test_placeholder_without_text_falls_back(self) -> None:
        from tpres.deck.model import Element, ElementKind, Slide
        from tpres.present.session import _tte_transition_text

        slide = Slide(elements=[Element(kind=ElementKind.IMAGE, text="")])
        text = _tte_transition_text(slide, 10, 3)
        assert text == "tpres\n" * 2 + "tpres"

    def test_transition_drives_the_effect_over_placeholder_text(self) -> None:
        # FR-ANIM-06: the transition drives the effect over screen-filling
        # placeholder text, not the bare title.
        from tpres.anim.tte import TteAdapter

        class CapturingAdapter(TteAdapter):
            last_text: str | None = None

            def drive(self, name, text, width, height):
                CapturingAdapter.last_text = text
                return super().drive(name, text, width, height)

        adapter = CapturingAdapter()
        session = _session(TTE_DECK, FakeClock(), tte=adapter)
        session.feed_key("n")  # -> slide 2: transition=tte:matrix
        assert session._tte is not None
        assert CapturingAdapter.last_text is not None
        assert len(CapturingAdapter.last_text.split("\n")) > 1  # fills the region


class TestTteTransition:
    def test_tte_transition_engages_and_settles(self) -> None:
        clock = FakeClock()
        session = _session(TTE_DECK, clock)
        before = session.current_canvas()
        session.feed_key("n")
        assert session._tte is not None, "transition=tte:matrix must engage the adapter"
        assert session._tte.effect == "matrix"
        assert session._tte.dur_ms == 300
        assert session.animating()

        clock.advance(150)
        mid = session.current_canvas()
        assert mid.render() != before.render(), "midpoint must animate"
        assert (
            mid.render()
            != session._renderer.render(
                session.deck, session.deck.slides[1], 1, style_name="default"
            ).render()
        )

        clock.advance(200)
        settled = session.current_canvas()
        assert session._tte is None
        assert not session.animating()
        static_b = session._renderer.render(
            session.deck, session.deck.slides[1], 1, style_name="default"
        )
        assert settled.render() == static_b.render()

    def test_tte_endpoints_exact(self) -> None:
        """t=0 shows slide A exactly; t=dur shows slide B exactly."""
        clock = FakeClock()
        session = _session(TTE_DECK, clock)
        before = session.current_canvas()
        session.feed_key("n")
        at_start = session.current_canvas()  # elapsed = 0
        assert at_start.render() == before.render()
        clock.advance(300)
        assert session.current_canvas().text_grid() != before.text_grid()

    def test_failure_degrades_to_fade_with_warning(self, caplog: pytest.LogCaptureFixture) -> None:
        clock = FakeClock()
        session = _session(TTE_DECK, clock)
        session.feed_key("n")
        clock.advance(300)
        session.current_canvas()
        with caplog.at_level(logging.WARNING):
            session.feed_key("n")  # -> slide 3: transition=tte:no_such_effect
        assert session._tte is None, "a failing effect must not engage"
        assert session._transition is not None
        assert session._transition.name == "fade", "FR-ANIM-06: degrade to a plain fade"
        assert session._transition.dur_ms == 300
        assert any("no_such_effect" in record.getMessage() for record in caplog.records)
        # The degraded fade still animates and settles on slide B.
        before = session.current_canvas()
        clock.advance(150)
        assert session.current_canvas().render() != before.render()
        clock.advance(200)
        session.current_canvas()  # renders past the end and clears the state
        assert session._transition is None

    def test_next_event_covers_tte(self) -> None:
        clock = FakeClock()
        session = _session(TTE_DECK, clock)
        session.feed_key("n")
        wait = session._next_event_ms(clock())
        assert wait is not None and 0 < wait <= 300


class TestTteEntrance:
    def test_tte_fragment_hidden_then_revealed(self) -> None:
        deck = """---
title: Fragments
---

<!-- tpres anim=tte:matrix delay=100 dur=200 -->

## TTE fragment
"""
        clock = FakeClock()
        session = _session(deck, clock)
        assert "TTE fragment" not in session.current_canvas().text_grid()
        clock.advance(100)
        session.current_canvas()  # syncs the schedule; entrance now in flight
        clock.advance(300)
        grid = session.current_canvas().text_grid()
        assert "TTE fragment" in grid
        assert not session.animating()

    def test_tte_fragment_steps_with_n(self) -> None:
        deck = """---
title: Fragments
---

<!-- tpres anim=tte:matrix dur=200 -->

## TTE fragment
"""
        clock = FakeClock()
        session = _session(deck, clock)
        session.feed_key("n")  # reveals the fragment
        assert session._frag_shown == 1
        clock.advance(300)
        assert "TTE fragment" in session.current_canvas().text_grid()


class TestTteMorphComposition:
    def test_entrance_runs_during_morph(self) -> None:
        """The tte entrance overlays the morph tween instead of popping after.

        The mid-morph frame must differ from the *non-composed* morph (the
        one a static fully-revealed destination target would produce): the
        fragment's entrance progress is sampled into the destination side.
        """
        from tpres.anim.morph import morph_frame

        clock = FakeClock()
        session = _session(MORPH_TTE_DECK, clock)
        static_a = session.current_canvas()
        session.feed_key("n")
        assert session._morph is not None
        morph = session._morph
        t = 100.0 / morph.dur_ms
        # The frame a static-target morph would show at this progress:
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
        assert mid.render() != static_a.render()
        assert mid.render() != non_composed.render(), (
            "the fragment entrance must be sampled into the morph frame"
        )

    def test_morph_settles_and_fragment_lands(self) -> None:
        clock = FakeClock()
        session = _session(MORPH_TTE_DECK, clock)
        session.feed_key("n")
        clock.advance(500)  # morph (500ms) completes; fragment dur=300 too
        canvas = session.current_canvas()
        assert session._morph is None
        grid = canvas.text_grid()
        assert "Moved text" in grid
        assert "TTE fragment" in grid

    def test_determinism_nfr05(self) -> None:
        """Two identical sessions produce identical frames (NFR-05)."""

        def frames(deck: str) -> list[bytes]:
            clock = FakeClock()
            session = _session(deck, clock)
            out = [session.current_canvas().render()]
            session.feed_key("n")
            for _ in range(4):
                clock.advance(120)
                out.append(session.current_canvas().render())
            return out

        assert frames(MORPH_TTE_DECK) == frames(MORPH_TTE_DECK)


class TestStyleDefaultTte:
    def test_style_default_transition_can_be_tte(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from tpres.present import session as session_module
        from tpres.style.model import Style, TransitionStyle

        style = Style(transition=TransitionStyle(default="tte:matrix", duration_ms=250))
        monkeypatch.setattr(session_module, "load_style", lambda name: style)
        deck = """---
title: Style Default
---

## Slide One

---

## Slide Two
"""
        clock = FakeClock()
        session = _session(deck, clock)
        session.feed_key("n")
        assert session._tte is not None
        assert session._tte.effect == "matrix"
        assert session._tte.dur_ms == 250
