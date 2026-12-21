"""Unit tests for the M10 session wiring: overlays, ink, jump prompt (FR-NAV-01, FR-ANIM-07)."""

from __future__ import annotations

import pytest

from tpres.deck.parser import parse_text
from tpres.present.ink import LASER_FADE_MS, TOOL_PEN
from tpres.present.input import MOUSE_OFF, MOUSE_ON
from tpres.present.session import ALT_SCREEN_OFF, ALT_SCREEN_ON, Session

DECK = """---
title: Test Deck
---

<!-- tpres notes=Remember the demo. -->

Slide one

---

Slide two

---

<!-- tpres skip=true -->

Slide three (skipped)
"""


def make_session(**kwargs) -> Session:
    kwargs.setdefault("width", 80)
    kwargs.setdefault("height", 24)
    return Session(parse_text(DECK, file="test.md"), **kwargs)


def mouse(button: int, x: int, y: int, *, press: bool = True, motion: bool = False) -> bytes:
    """One SGR 1006 mouse report as terminal bytes."""
    code = button | (32 if motion else 0)
    final = "M" if press else "m"
    return f"\x1b[<{code};{x};{y}{final}".encode()


class TestHelpOverlay:
    def test_f1_opens_and_esc_dismisses(self) -> None:
        session = make_session()
        session.feed_key("f1")
        assert session.overlay == "help"
        grid = session.current_canvas().text_grid()
        assert "tpres keys" in grid
        assert "Next slide" in grid  # the keymap table (FR-NAV-02)
        assert session.feed_key("esc")  # Esc dismisses, session continues
        assert session.overlay is None

    def test_question_mark_also_opens(self) -> None:
        session = make_session()
        session.feed_key("?")
        assert session.overlay == "help"
        session.feed_key("f1")  # F1 toggles it closed
        assert session.overlay is None

    def test_overlay_consumes_navigation_keys(self) -> None:
        session = make_session()
        session.feed_key("f1")
        session.feed_key("n")
        assert session.index == 0  # keys are consumed while the overlay is up
        session.feed_key("esc")
        session.feed_key("n")
        assert session.index == 1  # and work again after dismissal

    def test_status_bar_stays_visible_under_overlays(self) -> None:
        session = make_session()
        session.feed_key("f1")
        bar = session.current_canvas().text_grid().splitlines()[-1]
        assert "1/3" in bar  # owner decision 1: the status bar is always on


class TestSlideListOverlay:
    def test_opens_with_visible_slides_only(self) -> None:
        session = make_session()
        session.feed_key("ctrl+s")
        assert session.overlay == "slides"
        state = session._slide_list
        assert state is not None
        # FR-NAV-03: skip slides are excluded from the slide list.
        assert [entry.index for entry in state.entries] == [0, 1]
        assert state.pos == 0  # the current slide is selected

    def test_arrows_and_enter_jump(self) -> None:
        session = make_session()
        session.feed_key("ctrl+s")
        session.feed_key("down")
        assert session._slide_list.pos == 1
        session.feed_key("enter")
        assert session.overlay is None
        assert session.index == 1

    def test_ctrl_s_toggles_closed(self) -> None:
        session = make_session()
        session.feed_key("ctrl+s")
        session.feed_key("ctrl+s")
        assert session.overlay is None

    def test_selection_starts_on_current_slide(self) -> None:
        session = make_session()
        session.feed_key("end")  # slide 3 is skipped: lands on index 1
        session.feed_key("ctrl+s")
        assert session._slide_list.pos == 1


class TestNotesOverlay:
    def test_ctrl_n_shows_slide_notes(self) -> None:
        session = make_session()
        session.feed_key("ctrl+n")
        assert session.overlay == "notes"
        grid = session.current_canvas().text_grid()
        assert "Remember the demo." in grid
        assert session.feed_key("ctrl+n")  # toggles closed
        assert session.overlay is None

    def test_notes_overlay_on_slide_without_notes(self) -> None:
        session = make_session()
        session.feed_key("n")
        session.feed_key("n")  # slide two has no notes
        session.feed_key("ctrl+n")
        assert "no speaker notes" in session.current_canvas().text_grid()


class TestJumpPrompt:
    def test_digit_buffer_shown_in_status_bar(self) -> None:
        session = make_session()
        session.feed_key("2")
        bar = session.current_canvas().text_grid().splitlines()[-1]
        assert "→ 2_" in bar  # FR-NAV: digit buffer shown in the status bar
        session.feed_key("enter")
        assert session.index == 1

    def test_prompt_disappears_after_jump(self) -> None:
        session = make_session()
        session.feed_key("1")
        session.feed_key("enter")
        bar = session.current_canvas().text_grid().splitlines()[-1]
        assert "→" not in bar


class TestInkTools:
    def test_tool_keys_toggle_and_report(self) -> None:
        session = make_session()
        session.feed_key("ctrl+p")
        assert session.ink.active_tool == TOOL_PEN
        session.feed_key("ctrl+p")
        assert session.ink.active_tool is None

    def test_pen_stroke_via_raw_mouse_bytes(self) -> None:
        session = make_session()
        session.feed_key("ctrl+p")
        session.feed_bytes(mouse(0, 10, 5))  # press at cell (9, 4)
        session.feed_bytes(mouse(0, 12, 6, motion=True))  # drag
        session.feed_bytes(mouse(0, 12, 6, press=False))  # release
        assert len(session.ink.strokes) == 1
        stroke = session.ink.strokes[0]
        assert stroke.points == [(9, 4), (11, 5)]
        assert "•" in session.current_canvas().text_grid()

    def test_mouse_coordinates_clamp_to_canvas(self) -> None:
        session = make_session(width=40, height=10)
        session.feed_key("ctrl+p")
        session.feed_bytes(mouse(0, 999, 999))
        session.feed_bytes(mouse(0, 999, 999, press=False))
        assert session.ink.strokes[0].points[0] == (39, 9)

    def test_ink_survives_transitions(self) -> None:
        session = make_session()
        session.feed_key("ctrl+p")
        session.feed_bytes(mouse(0, 10, 5))
        session.feed_bytes(mouse(0, 10, 5, press=False))
        session.feed_key("n")  # start a transition (style default is cut... use morph deck)
        # The default style transitions with cut; force an animated transition:
        deck = parse_text(
            "---\nstyle: default\n---\n\n<!-- tpres transition=fade dur=5000 -->\n\nA\n\n"
            "---\n\nB\n",
            file="fade.md",
        )
        session = Session(deck, width=80, height=24, clock=lambda: 0.0)
        session.feed_key("ctrl+p")
        session.feed_bytes(mouse(0, 10, 5))
        session.feed_bytes(mouse(0, 10, 5, press=False))
        session.feed_key("n")
        mid = session.current_canvas().text_grid()  # mid-transition frame
        assert "•" in mid  # FR-ANIM-07: ink survives transitions
        session.clock = lambda: 6000.0  # transition done
        assert "•" in session.current_canvas().text_grid()

    def test_ink_survives_resize_via_reload(self) -> None:
        session = make_session()
        session.feed_key("ctrl+p")
        session.feed_bytes(mouse(0, 41, 13))  # middle of an 80x24 canvas
        session.feed_bytes(mouse(0, 41, 13, press=False))
        resized = parse_text(
            "---\nsize: 40x12\n---\n\nSlide one\n\n---\n\nSlide two\n", file="r.md"
        )
        session.install_deck(resized, 0)
        assert (session.width, session.height) == (40, 12)
        assert session.ink.strokes[0].points[0] == (20, 6)  # rescaled (FR-ANIM-07)
        assert "•" in session.current_canvas().text_grid()

    def test_erase_all_ink_key(self) -> None:
        session = make_session()
        session.feed_key("ctrl+p")
        session.feed_bytes(mouse(0, 10, 5))
        session.feed_bytes(mouse(0, 10, 5, press=False))
        session.feed_key("e")  # FR-NAV: E erases all ink
        assert session.ink.strokes == []
        assert "•" not in session.current_canvas().text_grid()

    def test_eraser_tool_removes_strokes(self) -> None:
        session = make_session()
        session.feed_key("ctrl+p")
        session.feed_bytes(mouse(0, 20, 10))
        session.feed_bytes(mouse(0, 20, 10, press=False))
        session.feed_key("ctrl+e")
        session.feed_bytes(mouse(0, 21, 10))  # erase within the radius
        assert session.ink.strokes == []

    def test_laser_fades_on_injected_clock(self) -> None:
        now = [0.0]
        session = make_session(clock=lambda: now[0])
        session.feed_key("ctrl+l")
        session.feed_bytes(mouse(0, 10, 5, motion=True))  # hover leaves a trail point
        assert session.ink.laser
        assert session.animating()  # the run loop keeps rendering while it fades
        now[0] += LASER_FADE_MS + 1
        session.current_canvas()  # frame after the fade completes
        assert session.ink.laser == []
        assert not session.animating()

    def test_pointer_hidden_toggle(self) -> None:
        session = make_session()
        session.feed_bytes(mouse(0, 10, 5, motion=True))  # establish a pointer position
        assert "◆" in session.current_canvas().text_grid()
        session.feed_key("ctrl+h")
        assert session.pointer_hidden
        assert "◆" not in session.current_canvas().text_grid()
        session.feed_key("ctrl+h")
        assert "◆" in session.current_canvas().text_grid()

    def test_wheel_reports_draw_nothing(self) -> None:
        session = make_session()
        session.feed_key("ctrl+p")
        session.feed_bytes(mouse(0, 10, 5))
        session.feed_bytes(mouse(3, 10, 5))  # wheel up press
        session.feed_bytes(mouse(0, 10, 5, press=False))
        assert len(session.ink.strokes) == 1  # the wheel did not start a stroke


class TestMouseModeSequences:
    def test_alt_screen_constants_carry_mouse_modes(self) -> None:
        assert MOUSE_ON in ALT_SCREEN_ON  # FR-ANIM-07 needs motion events
        assert MOUSE_OFF in ALT_SCREEN_OFF  # crash-safe restore (NFR-06)

    @pytest.mark.parametrize("key", ["b", "w", "q", "esc"])
    def test_existing_keys_unaffected(self, key: str) -> None:
        session = make_session()
        session.feed_key(key)  # no crash, no overlay opened
        assert session.overlay is None
