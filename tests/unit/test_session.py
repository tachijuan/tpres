"""Unit tests for the presentation session state machine (FR-NAV-01..04)."""

from __future__ import annotations

from tpres.deck.parser import parse_text
from tpres.present.session import ALT_SCREEN_OFF, ALT_SCREEN_ON, Session, TerminalController

DECK = """---
title: Test Deck
---

Slide one

---

<!-- tpres skip=true -->

Slide two (skipped)

---

Slide three
"""


def make_session(**kwargs) -> Session:
    return Session(parse_text(DECK, file="test.md"), width=40, height=10, **kwargs)


class TestNavigation:
    def test_next_prev(self) -> None:
        session = make_session()
        assert session.feed_key("n")
        assert session.index == 2  # slide 1 is skipped (FR-NAV-03)
        assert session.feed_key("p")
        assert session.index == 0

    def test_next_stops_at_end_prev_at_start(self) -> None:
        session = make_session()
        for _ in range(10):
            session.feed_key("n")
        assert session.index == 2
        for _ in range(10):
            session.feed_key("p")
        assert session.index == 0

    def test_arrow_and_space_keys(self) -> None:
        session = make_session()
        session.feed_key("right")
        assert session.index == 2
        session.feed_key("space")
        assert session.index == 2  # already at end
        session.feed_key("left")
        assert session.index == 0

    def test_home_end(self) -> None:
        session = make_session()
        session.feed_key("end")
        assert session.index == 2
        session.feed_key("home")
        assert session.index == 0

    def test_number_jump(self) -> None:
        session = make_session()
        session.feed_key("2")
        assert session.digits == "2"
        session.feed_key("enter")
        assert session.index == 1  # skipped slides reachable by jump (FR-NAV-03)

    def test_jump_clamps_out_of_range(self) -> None:
        session = make_session()
        session.feed_key("9")
        session.feed_key("9")
        session.feed_key("enter")
        assert session.index == 2

    def test_other_key_cancels_digit_buffer(self) -> None:
        session = make_session()
        session.feed_key("2")
        session.feed_key("n")  # cancels the buffer; the key itself is consumed
        assert session.digits == ""
        assert session.index == 0
        assert session.feed_key("n") and session.index == 2

    def test_quit_keys(self) -> None:
        for key in ("q", "ctrl+c"):
            session = make_session()
            assert session.feed_key(key) is False

    def test_esc_at_start_quits_immediately(self) -> None:
        session = make_session()
        assert session.feed_key("esc") is False

    def test_esc_mid_deck_confirms_then_quits(self) -> None:
        session = make_session()
        session.feed_key("n")
        assert session.feed_key("esc") is True  # first Esc: confirmation shown
        assert session._pending_exit
        assert session.feed_key("esc") is False  # second Esc: end

    def test_feed_bytes_end_to_end(self) -> None:
        session = make_session()
        assert session.feed_bytes(b"n")
        assert session.index == 2
        assert session.feed_bytes(b"q") is False


class TestScreens:
    def test_black_white_toggle(self) -> None:
        session = make_session()
        assert session.feed_key("b")
        assert session.black and not session.white
        assert session.feed_key("b")
        assert not session.black
        session.feed_key("w")
        assert session.white and not session.black

    def test_bw_screens_cover_canvas(self) -> None:
        session = make_session()
        session.feed_key("b")
        canvas = session.current_canvas()
        chars = set(canvas.text_grid()) - {"\n"}
        assert chars == {" "}

    def test_esc_with_black_screen_asks_confirmation(self) -> None:
        session = make_session()
        session.feed_key("w")
        assert session.feed_key("esc") is True  # confirm (white active)
        assert session._pending_exit


class TestStatusBar:
    def test_status_bar_contents(self) -> None:
        session = make_session(style_name="tech")
        canvas = session.current_canvas()
        bar = canvas.text_grid().splitlines()[-1]
        assert "1/3" in bar  # FR-NAV-04: slide i/N
        assert "Test Deck" in bar  # deck title
        assert "tech" in bar  # style name

    def test_status_bar_tracks_index(self) -> None:
        session = make_session()
        session.feed_key("n")
        bar = session.current_canvas().text_grid().splitlines()[-1]
        assert "3/3" in bar


class TestVirtualSize:
    def test_frontmatter_size_sets_canvas(self) -> None:
        deck = parse_text("---\nsize: 100x30\n---\n\nX\n")
        session = Session(deck)
        assert session.width == 100 and session.height == 30
        assert session.current_canvas().width == 100


class TestTerminalController:
    def test_enter_exit_sequences(self) -> None:
        out = bytearray()
        controller = TerminalController(out.extend)
        controller.enter()
        assert bytes(out) == ALT_SCREEN_ON.encode()
        assert b"\x1b[?1049h" in bytes(out)  # alt screen
        assert b"\x1b[?25l" in bytes(out)  # cursor hidden (FR-RENDER-10)
        controller.exit()
        assert bytes(out).endswith(ALT_SCREEN_OFF.encode())
        assert b"\x1b[?25h" in bytes(out)  # cursor restored

    def test_exit_is_idempotent(self) -> None:
        out = bytearray()
        controller = TerminalController(out.extend)
        controller.enter()
        controller.exit()
        length = len(out)
        controller.exit()
        assert len(out) == length

    def test_crash_restore_via_atexit(self) -> None:
        out = bytearray()
        controller = TerminalController(out.extend)
        controller.enter()
        # The atexit-registered crash path is _safe_exit.
        controller._safe_exit()
        assert b"\x1b[?1049l" in bytes(out)
        controller.exit()  # cleanup (idempotent)
