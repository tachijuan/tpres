"""Unit tests for canvas sizing: full-terminal default, requests, clamping.

The presentation canvas fills the terminal window by default; a size request
(CLI ``--size``, then frontmatter ``size:``) is honoured but clamped to the
terminal per dimension. Terminal resizes re-resolve live (FR-PARSE-02,
FR-ANIM-07 ink survives resizes).
"""

from __future__ import annotations

from tpres.deck.parser import parse_text
from tpres.gfx.detect import DEFAULT_SIZE, GfxSupport, query_terminal_size, resolve_size
from tpres.present.session import Session

HALFBLOCK = GfxSupport(protocol="halfblock", truecolor=True)


def _deck(size: str | None = None):
    front = f"---\ntitle: Sizing\nsize: {size}\n---\n" if size else "---\ntitle: Sizing\n---\n"
    return parse_text(front + "\n## One\n\none body\n\n---\n\n## Two\n\ntwo body\n", file="s.md")


class TestResolveSize:
    def test_no_request_fills_the_terminal(self) -> None:
        assert resolve_size(None, (200, 50)) == (200, 50)

    def test_request_larger_than_terminal_clamps_down(self) -> None:
        assert resolve_size((120, 40), (80, 24)) == (80, 24)

    def test_request_per_dimension_clamp(self) -> None:
        # Wide-enough terminal, short one: width survives, height clamps.
        assert resolve_size((120, 40), (200, 30)) == (120, 30)

    def test_request_smaller_than_terminal_stands(self) -> None:
        assert resolve_size((60, 20), (200, 50)) == (60, 20)

    def test_headless_request_stands(self) -> None:
        assert resolve_size((120, 40), None) == (120, 40)

    def test_headless_without_request_is_the_default(self) -> None:
        assert resolve_size(None, None) == DEFAULT_SIZE == (80, 24)


class TestQueryTerminalSize:
    def test_headless_query_is_none(self, monkeypatch) -> None:
        # Under pytest the streams are pipes/capture objects, not ttys.
        assert query_terminal_size() is None

    def test_zero_dimensions_are_not_a_terminal(self, monkeypatch) -> None:
        import os

        class _Size:
            columns = 0
            lines = 0

        monkeypatch.setattr(os, "get_terminal_size", lambda fd: _Size())
        assert query_terminal_size() is None


class TestSessionSizeResolution:
    def test_default_is_the_default_size_headless(self) -> None:
        session = Session(_deck(), gfx=HALFBLOCK)
        assert (session.width, session.height) == (80, 24)

    def test_frontmatter_size_is_honoured_headless(self) -> None:
        session = Session(_deck("120x40"), gfx=HALFBLOCK)
        assert (session.width, session.height) == (120, 40)

    def test_cli_request_beats_frontmatter(self) -> None:
        session = Session(_deck("120x40"), size=(60, 20), gfx=HALFBLOCK)
        assert (session.width, session.height) == (60, 20)

    def test_run_start_fills_a_larger_terminal(self) -> None:
        session = Session(_deck(), gfx=HALFBLOCK, query_size=lambda: (200, 50))
        assert session._sync_terminal_size() is True
        assert (session.width, session.height) == (200, 50)
        # The renderer follows the new size.
        assert session._renderer.width == 200 and session._renderer.height == 50

    def test_run_start_clamps_a_request_to_a_smaller_terminal(self) -> None:
        session = Session(_deck("120x40"), gfx=HALFBLOCK, query_size=lambda: (80, 24))
        assert session._sync_terminal_size() is True
        assert (session.width, session.height) == (80, 24)

    def test_no_change_is_a_no_op(self) -> None:
        session = Session(_deck("80x24"), gfx=HALFBLOCK, query_size=lambda: (80, 24))
        assert session._sync_terminal_size() is False

    def test_headless_sync_is_a_no_op(self) -> None:
        session = Session(_deck(), gfx=HALFBLOCK, query_size=lambda: None)
        assert session._sync_terminal_size() is False
        assert (session.width, session.height) == (80, 24)

    def test_resize_keeps_ink_rescaled(self) -> None:
        session = Session(_deck(), gfx=HALFBLOCK, clock=lambda: 0.0)
        session.feed_key("ctrl+p")
        session.feed_bytes(b"\x1b[<0;41;13M")  # press at (40, 12): canvas middle
        session.feed_bytes(b"\x1b[<0;41;13m")  # release
        assert len(session.ink.strokes) == 1
        session.query_size = lambda: (160, 48)
        assert session._sync_terminal_size() is True
        assert (session.width, session.height) == (160, 48)
        # FR-ANIM-07: ink survives resizes, rescaled to the new geometry.
        x, y = session.ink.strokes[0].points[0]
        assert (x, y) == (80, 24)

    def test_resize_drops_in_flight_transitions(self) -> None:
        deck = parse_text(
            "---\ntitle: T\n---\n\n"
            "## A\n\na body\n\n---\n\n"
            "<!-- tpres transition=fade dur=5000 -->\n\n"
            "## B\n\nb body\n",
            file="t.md",
        )
        session = Session(deck, gfx=HALFBLOCK, clock=lambda: 0.0)
        session.feed_key("n")  # start the 5s fade
        assert session._transition is not None
        session.query_size = lambda: (120, 40)
        assert session._sync_terminal_size() is True
        assert session._transition is None  # old-size canvases dropped
        assert session.index == 1  # still on slide B


class TestReloadSizeResolution:
    def test_cli_request_outranks_reloaded_frontmatter(self) -> None:
        session = Session(_deck(), size=(60, 20), gfx=HALFBLOCK)
        session.install_deck(_deck("100x30"), 0)
        assert (session.width, session.height) == (60, 20)

    def test_reloaded_frontmatter_size_applies(self) -> None:
        session = Session(_deck(), gfx=HALFBLOCK)
        session.install_deck(_deck("100x30"), 0)
        assert (session.width, session.height) == (100, 30)

    def test_removed_frontmatter_size_falls_back_to_terminal(self) -> None:
        session = Session(_deck("100x30"), gfx=HALFBLOCK, query_size=lambda: (90, 27))
        session.install_deck(_deck(), 0)  # size: removed from the frontmatter
        assert (session.width, session.height) == (90, 27)

    def test_headless_reload_without_request_keeps_size(self) -> None:
        session = Session(_deck("100x30"), gfx=HALFBLOCK, query_size=lambda: None)
        session.install_deck(_deck(), 0)
        assert (session.width, session.height) == (100, 30)

    def test_reload_keeps_ink(self) -> None:
        # A deck reload is not a slide transition: ink survives it (FR-ANIM-07).
        session = Session(_deck(), gfx=HALFBLOCK, clock=lambda: 0.0)
        session.feed_key("ctrl+p")
        session.feed_bytes(b"\x1b[<0;21;7M")
        session.feed_bytes(b"\x1b[<0;21;7m")
        assert len(session.ink.strokes) == 1
        session.install_deck(_deck("40x12"), 0)
        assert len(session.ink.strokes) == 1  # not cleared by the reload
        assert session.ink.strokes[0].points[0] == (10, 3)  # rescaled 80x24 -> 40x12