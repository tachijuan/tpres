"""Unit tests for Magic Move session wiring (FR-ANIM-04/05).

Covers: ``transition=morph`` engages element-aware morphing; duration
resolution (per-slide ``dur=`` beats the style's ``morph_duration_ms``);
auto-morph is style-gated and default **off**; morph settles exactly on the
destination slide; morph endpoints and determinism through the Session clock.
"""

from __future__ import annotations

import pytest

from tpres.deck.parser import parse_text
from tpres.present import session as session_module
from tpres.present.session import Session
from tpres.style.model import Style, TransitionStyle

MOVING_DECK = """---
title: Morph
---

<!-- tpres id=hero x=10 y=20 w=60 h=20 -->

# Moving text

---

{transition}

<!-- tpres id=hero x=40 y=50 w=60 h=20 -->

# Moving text
"""

PLAIN_DECK = MOVING_DECK.replace("{transition}\n\n", "")


class FakeClock:
    def __init__(self) -> None:
        self.value = 1000.0

    def __call__(self) -> float:
        return self.value

    def advance(self, ms: float) -> None:
        self.value += ms


def _deck(text: str):
    return parse_text(text, file="morph.md")


class TestMorphTransition:
    def test_explicit_morph_engages(self) -> None:
        deck = _deck(MOVING_DECK.replace("{transition}", "<!-- tpres transition=morph -->"))
        clock = FakeClock()
        session = Session(deck, width=60, height=16, clock=clock)
        before = session.current_canvas()
        session.feed_key("n")
        assert session._morph is not None, "transition=morph must engage Magic Move"
        assert session._morph.dur_ms == 500  # style default morph_duration_ms
        at_start = session.current_canvas()  # elapsed=0 → slide A exactly
        assert at_start.render() == before.render()
        clock.advance(250)
        mid = session.current_canvas()
        assert mid.render() != before.render()
        clock.advance(100)
        later = session.current_canvas()
        assert later.render() != mid.render()  # frames actually animate
        clock.advance(300)
        settled = session.current_canvas()
        assert session._morph is None
        assert not session.animating()
        # Settled frame is the destination slide's static render.
        assert (
            settled.render()
            == session._renderer.render(deck, deck.slides[1], 1, style_name="default").render()
        )

    def test_explicit_dur_overrides_style(self) -> None:
        deck = _deck(MOVING_DECK.replace("{transition}", "<!-- tpres transition=morph dur=300 -->"))
        clock = FakeClock()
        session = Session(deck, width=60, height=16, clock=clock)
        session.feed_key("n")
        assert session._morph is not None
        assert session._morph.dur_ms == 300

    def test_transition_for_morph_duration(self) -> None:
        deck = _deck(MOVING_DECK.replace("{transition}", "<!-- tpres transition=morph -->"))
        session = Session(deck, width=60, height=16)
        resolved = session.transition_for(deck.slides[1])
        assert resolved.name == "morph"
        assert resolved.dur_ms == 500  # style morph_duration_ms default

    def test_morph_matches_ids_and_tweens(self) -> None:
        deck = _deck(MOVING_DECK.replace("{transition}", "<!-- tpres transition=morph -->"))
        clock = FakeClock()
        session = Session(deck, width=60, height=16, clock=clock)
        session.feed_key("n")
        assert session._morph is not None
        match = session._morph.match
        assert len(match.pairs) == 1
        assert match.pairs[0].method == "id"  # FR-ANIM-04: ids authoritative
        assert match.unmatched_a == [] and match.unmatched_b == []


class TestAutoMorph:
    """FR-ANIM-05: auto-morph is style-gated, default off."""

    def test_default_style_does_not_auto_morph(self) -> None:
        deck = _deck(PLAIN_DECK)
        clock = FakeClock()
        session = Session(deck, width=60, height=16, clock=clock)
        session.feed_key("n")
        assert session._morph is None, "auto-morph defaults to off"
        assert session._transition is None  # default style transition is cut

    def test_style_gate_enables_auto_morph(self, monkeypatch: pytest.MonkeyPatch) -> None:
        style = Style(transition=TransitionStyle(auto_morph=True))
        monkeypatch.setattr(session_module, "load_style", lambda name: style)
        deck = _deck(PLAIN_DECK)
        clock = FakeClock()
        session = Session(deck, width=60, height=16, clock=clock)
        session.feed_key("n")
        assert session._morph is not None, "ids matching + auto_morph on ⇒ morph"
        assert session._morph.dur_ms == 500  # style morph_duration_ms

    def test_auto_morph_requires_id_match(self, monkeypatch: pytest.MonkeyPatch) -> None:
        style = Style(transition=TransitionStyle(auto_morph=True))
        monkeypatch.setattr(session_module, "load_style", lambda name: style)
        deck = _deck(
            PLAIN_DECK.replace("<!-- tpres id=hero x=10 y=20 w=60 h=20 -->\n\n", "").replace(
                "<!-- tpres id=hero x=40 y=50 w=60 h=20 -->\n\n", ""
            )
        )
        clock = FakeClock()
        session = Session(deck, width=60, height=16, clock=clock)
        session.feed_key("n")
        # No ids: the hash fallback still matches identical content, but
        # auto-morph requires an *id* match (FR-ANIM-05).
        assert session._morph is None

    def test_explicit_transition_wins_over_auto_morph(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        style = Style(transition=TransitionStyle(auto_morph=True, default="fade"))
        monkeypatch.setattr(session_module, "load_style", lambda name: style)
        deck = _deck(MOVING_DECK.replace("{transition}", "<!-- tpres transition=fade dur=300 -->"))
        clock = FakeClock()
        session = Session(deck, width=60, height=16, clock=clock)
        session.feed_key("n")
        assert session._morph is None
        assert session._transition is not None
        assert session._transition.name == "fade"


class TestAutoMorphStyleSchema:
    def test_auto_morph_parsed_strictly(self) -> None:
        from tpres.style.loader import build_style

        style = build_style({"transition": {"auto_morph": True}})
        assert style.transition.auto_morph is True
        assert Style().transition.auto_morph is False  # default off

        with pytest.raises(Exception, match="auto_morph"):
            build_style({"transition": {"auto_morph": "yes-please"}})

    def test_builtin_styles_carry_the_gate(self) -> None:
        from tpres.style.loader import load_style

        for name in ("default", "dark-lead", "tech"):
            assert load_style(name).transition.auto_morph is False
