"""Unit tests for session-level animation (FR-ANIM-01..03, FR-NAV-01)."""

from __future__ import annotations

from tpres.deck.parser import parse_text
from tpres.present.session import Session
from tpres.style.loader import load_style

TRANSITION_DECK = """---
title: Transition Deck
---

# Slide One

---

<!-- tpres transition=fade dur=300 -->

# Slide Two

---

<!-- tpres transition=wipe dur=200 -->

# Slide Three
"""

FRAGMENT_DECK = """---
title: Fragment Deck
---

<!-- tpres anim=fade-in delay=100 dur=200 -->

# Fragment one

<!-- tpres anim=typewriter delay=300 dur=400 -->

# Fragment two

---

# Later slide
"""


class FakeClock:
    def __init__(self, start: float = 5000.0) -> None:
        self.value = start

    def __call__(self) -> float:
        return self.value

    def advance(self, ms: float) -> None:
        self.value += ms


def _session(deck_text: str, clock: FakeClock, **kwargs) -> Session:
    deck = parse_text(deck_text, file="anim.md")
    return Session(deck, width=40, height=12, clock=clock, **kwargs)


class TestTransitions:
    def test_fade_transition_runs_on_slide_change(self) -> None:
        clock = FakeClock()
        session = _session(TRANSITION_DECK, clock)
        before = session.current_canvas().text_grid()
        session.feed_key("n")
        assert session.index == 1
        assert session.animating()
        clock.advance(150)  # halfway through dur=300
        mid = session.current_canvas().text_grid()
        assert mid != before  # interpolated frame, not an endpoint
        clock.advance(150)
        settled = session.current_canvas().text_grid()
        assert not session.animating()
        assert settled != before  # slide 2 is a different slide

    def test_transition_completes_and_clears(self) -> None:
        clock = FakeClock()
        session = _session(TRANSITION_DECK, clock)
        session.feed_key("n")
        clock.advance(299)
        assert session.animating()  # 1ms before the end
        clock.advance(1)
        assert not session.animating()
        session.current_canvas()  # renders the settled frame and clears state
        assert session._transition is None

    def test_cut_transition_is_instant(self) -> None:
        clock = FakeClock()
        session = _session(TRANSITION_DECK, clock)
        session.feed_key("end")  # slide 3 uses wipe...
        assert session.animating()
        clock.advance(200)
        session.current_canvas()
        session.feed_key("home")  # slide 1: no directive → style default cut
        assert not session.animating()
        assert session.index == 0

    def test_style_default_transition_applies(self) -> None:
        """FR-ANIM-02: the style sets the deck default (tech = wipe 400ms)."""
        clock = FakeClock()
        session = _session(TRANSITION_DECK, clock, style_name="tech")
        session.feed_key("end")  # slide 3: explicit wipe dur=200
        clock.advance(200)
        session.current_canvas()
        session.feed_key("home")  # slide 1: no directive → tech default wipe 400
        assert session._transition is not None
        assert session._transition.name == "wipe"
        assert session._transition.dur_ms == 400
        assert session.animating()

    def test_directive_overrides_style(self) -> None:
        clock = FakeClock()
        session = _session(TRANSITION_DECK, clock, style_name="tech")
        session.feed_key("end")  # slide 3: explicit wipe dur=200 beats style 400
        assert session._transition is not None
        assert session._transition.dur_ms == 200

    def test_transition_frames_are_deterministic(self) -> None:
        """NFR-05: same clock ⇒ same frame bytes."""

        def sample() -> bytes:
            clock = FakeClock()
            session = _session(TRANSITION_DECK, clock)
            session.feed_key("n")
            clock.advance(150)
            return session.current_canvas().render()

        assert sample() == sample()

    def test_bw_screen_layers_over_transition(self) -> None:
        clock = FakeClock()
        session = _session(TRANSITION_DECK, clock)
        session.feed_key("n")
        session.feed_key("b")
        canvas = session.current_canvas()
        chars = set(canvas.text_grid()) - {"\n"}
        assert chars == {" "}


class TestFragments:
    def test_fragments_start_hidden_and_reveal_on_delay(self) -> None:
        clock = FakeClock()
        session = _session(FRAGMENT_DECK, clock)
        grid = session.current_canvas().text_grid()
        assert "Fragment one" not in grid  # delay=100 not reached
        assert session._frag_shown == 0
        clock.advance(100)
        grid = session.current_canvas().text_grid()
        assert session._frag_shown == 1
        # Mid-entrance (fade-in dur=200, 0ms elapsed): partial, not full.
        clock.advance(100)
        grid = session.current_canvas().text_grid()
        assert session._frag_shown == 1  # second fragment waits for delay=300
        clock.advance(100)
        grid = session.current_canvas().text_grid()
        assert session._frag_shown == 2
        clock.advance(400)
        assert not session.animating()
        grid = session.current_canvas().text_grid()
        assert "Fragment one" in grid and "Fragment two" in grid

    def test_next_reveals_fragments_before_slides(self) -> None:
        """FR-NAV-01 + FR-ANIM-03: N steps fragments, then slides."""
        clock = FakeClock()
        session = _session(FRAGMENT_DECK, clock)
        session.feed_key("n")  # reveals fragment 1 (not a slide change)
        assert session.index == 0
        assert session._frag_shown == 1
        session.feed_key("n")  # reveals fragment 2
        assert session.index == 0
        assert session._frag_shown == 2
        session.feed_key("n")  # fragments exhausted: now the slide advances
        assert session.index == 1
        assert session._frag_shown == 0

    def test_prev_hides_fragments(self) -> None:
        clock = FakeClock()
        session = _session(FRAGMENT_DECK, clock)
        clock.advance(1000)
        session.current_canvas()  # sync: both fragments revealed
        assert session._frag_shown == 2
        session.feed_key("p")
        assert session._frag_shown == 1
        grid = session.current_canvas().text_grid()
        assert "Fragment two" not in grid  # hidden and its schedule cancelled
        assert "Fragment one" in grid
        session.feed_key("p")
        assert session._frag_shown == 0
        # N pulls the hidden fragment back, animating its entrance from now.
        session.feed_key("n")
        assert session._frag_shown == 1
        assert session._frag_revealed_at[0] == clock()

    def test_key_reveal_starts_entrance_now(self) -> None:
        clock = FakeClock()
        session = _session(FRAGMENT_DECK, clock)
        session.feed_key("n")  # pulls fragment 1 forward at t=0
        assert session._frag_revealed_at[0] == clock()
        assert session.animating()  # entrance in flight
        clock.advance(session.style.anim.duration_ms)
        assert not session.animating()

    def test_slide_entry_resets_fragments(self) -> None:
        clock = FakeClock()
        session = _session(FRAGMENT_DECK, clock)
        clock.advance(1000)
        session.current_canvas()
        assert session._frag_shown == 2
        session.feed_key("n")
        session.feed_key("n")
        session.feed_key("n")  # slides advance (fragments exhausted)
        assert session.index == 1
        assert session._frag_shown == 0  # reset for the new slide
        assert session._frag_order == []  # second slide has no fragments

    def test_typewriter_fragment_progress(self) -> None:
        clock = FakeClock()
        session = _session(FRAGMENT_DECK, clock)
        clock.advance(300)  # fragment 2 reveals; entrance just started
        session.current_canvas()
        grid = session.current_canvas().text_grid()
        assert "Fragment" in grid  # typewriter prefix visible
        assert "Fragment two" not in grid


class TestRunLoopPacing:
    def test_idle_session_polls_slowly(self) -> None:
        clock = FakeClock()
        session = _session(TRANSITION_DECK, clock)
        clock.advance(10_000)
        session.current_canvas()
        assert session._frame_wait_s() == 0.05

    def test_animating_session_paces_at_frame_rate(self) -> None:
        clock = FakeClock()
        session = _session(TRANSITION_DECK, clock)
        session.feed_key("n")
        wait = session._frame_wait_s()
        assert 0.0 < wait <= 1.0 / 30 + 1e-9  # FR-ANIM-01 cadence
