"""Unit tests for cast replay and the virtual-terminal diff harness
(FR-RECORD-04, FR-RECORD-05)."""

from __future__ import annotations

import io

import pytest

from tpres.canvas.canvas import Canvas
from tpres.canvas.cell import Attrs, TextStyle
from tpres.record.replay import (
    CastError,
    VirtualTerminal,
    diff_against,
    parse_cast,
    play_cast,
    read_cast,
    replay_snapshots,
    replay_terminal,
)

SIMPLE_CAST = (
    '{"version": 2, "width": 10, "height": 3, "timestamp": 0.0, "title": "T", "command": "c"}\n'
    '{"t": 0.0, "type": "o", "data": "\\u001b[1;1HHALO"}\n'
    '{"t": 1.0, "type": "o", "data": "\\u001b[2;1HRE"}\n'
)


class TestReadCast:
    def test_parses_header_and_events(self) -> None:
        header, events = parse_cast(SIMPLE_CAST)
        assert header.version == 2
        assert (header.width, header.height) == (10, 3)
        assert header.title == "T"
        assert len(events) == 2
        assert events[0].t == 0.0 and events[0].data == "\x1b[1;1HHALO"
        assert events[1].t == 1.0 and events[1].data == "\x1b[2;1HRE"

    def test_read_cast_from_path_and_stream(self, tmp_path) -> None:
        path = tmp_path / "x.cast"
        path.write_text(SIMPLE_CAST, encoding="utf-8")
        assert read_cast(path)[0].width == 10
        header, events = read_cast(io.BytesIO(SIMPLE_CAST.encode()))
        assert header.version == 2 and len(events) == 2

    def test_blank_lines_between_events_are_skipped(self) -> None:
        _, events = parse_cast(SIMPLE_CAST + "\n\n")
        assert len(events) == 2

    @pytest.mark.parametrize(
        "text, needle",
        [
            ("", "empty"),
            ('{"version": 1, "width": 1, "height": 1}\n', "version"),
            ('{"version": 2, "width": 1}\n', "width"),
            ("not json\n", "header"),
            ('{"version": 2, "width": 4, "height": 2}\n{"type": "o"}\n', "'t'"),
            ('{"version": 2, "width": 4, "height": 2}\n{"t": null, "type": "o"}\n', "'t'"),
            ('{"version": 2, "width": 4, "height": 2}\n{"t": "z", "type": "o"}\n', "'t'"),
            ('{"version": 2, "width": 4, "height": 2}\n[1]\n', "tuple"),
            ('{"version": 2, "width": 4, "height": 2}\n5\n', "object"),
        ],
    )
    def test_malformed_casts_raise_cast_error(self, text: str, needle: str) -> None:
        with pytest.raises(CastError) as excinfo:
            parse_cast(text)
        assert needle in str(excinfo.value)

    def test_unknown_event_codes_are_skipped(self) -> None:
        # The v2 spec tells players to ignore unrecognized codes; asciinema
        # 3.x writes an "x" exit notification into v2 output.
        text = (
            '{"version": 2, "width": 4, "height": 2}\n'
            '[0.0, "o", "hi"]\n'
            '[0.5, "x", "0"]\n'
        )
        _header, events = parse_cast(text)
        assert [event.kind for event in events] == ["o"]

    def test_error_reports_the_line_number(self) -> None:
        with pytest.raises(CastError, match="line 5"):
            parse_cast(SIMPLE_CAST + "\n" + "{broken}\n")


class TestPlayCast:
    def test_writes_events_at_their_timestamps(self) -> None:
        out = bytearray()
        slept: list[float] = []
        header = play_cast(
            io.BytesIO(SIMPLE_CAST.encode()),
            out.extend,
            sleep=slept.append,  # type: ignore[arg-type]
        )
        assert header.width == 10
        assert bytes(out) == b"\x1b[1;1HHALO\x1b[2;1HRE"
        assert slept == [1.0]  # the gap to the second event

    def test_resize_events_become_resize_escapes(self) -> None:
        cast = (
            '{"version": 2, "width": 10, "height": 3, "timestamp": 0}\n'
            '{"t": 0.5, "type": "resize", "data": {"width": 20, "height": 6}}\n'
        )
        out = bytearray()
        play_cast(io.BytesIO(cast.encode()), out.extend, sleep=lambda _: None)
        assert bytes(out) == b"\x1b[8;6;20t"

    def test_missing_file_raises_oserror(self, tmp_path) -> None:
        with pytest.raises(OSError):
            play_cast(tmp_path / "nope.cast", lambda _: None)


class TestVirtualTerminal:
    def test_full_repaint_positions_every_row(self) -> None:
        vt = VirtualTerminal(10, 3)
        vt.feed("\x1b[H\x1b[1;1HAB\x1b[2;1HCD\x1b[3;1HEF")
        assert vt.text_grid().splitlines() == ["AB        ", "CD        ", "EF        "]

    def test_cursor_addressing(self) -> None:
        vt = VirtualTerminal(10, 3)
        vt.feed("\x1b[2;5HZ")
        assert vt.cell(4, 1).char == "Z"

    def test_sgr_truecolor_and_reset(self) -> None:
        vt = VirtualTerminal(10, 3)
        vt.feed("\x1b[0;1;38;2;95;175;215mA\x1b[0mB")
        assert vt.cell(0, 0).sgr == (0, 1, 38, 2, 95, 175, 215)
        assert vt.cell(0, 0).sgr_escape() == "\x1b[0;1;38;2;95;175;215m"
        assert vt.cell(1, 0).sgr == (0,)

    def test_sgr_256_color(self) -> None:
        vt = VirtualTerminal(10, 3)
        vt.feed("\x1b[0;48;5;236mX")
        assert vt.cell(0, 0).sgr == (0, 48, 5, 236)

    def test_image_payloads_are_skipped(self) -> None:
        vt = VirtualTerminal(10, 3)
        # OSC 1337 (iTerm2), APC (kitty), DCS (sixel/tmux) payloads must not
        # touch the cell grid; text around them still lands.
        vt.feed("A\x1b]1337;File=inline=1;aGVsbG8qd29ybGQ=\x07B")
        vt.feed("C\x1b_Ga=T,f=100;QUJD\x1b\\D")
        vt.feed('E\x1bPtmux;\x1bPq\x1b"q#0;2;1;1;1$~\x1b\\F')
        grid = vt.text_grid()
        assert "A" in grid and "B" in grid and "C" in grid and "D" in grid
        assert "E" in grid and "F" in grid
        assert "aGVsbG8" not in grid
        assert "QUJD" not in grid
        assert "#" not in grid

    def test_alt_screen_sequences_are_inert(self) -> None:
        vt = VirtualTerminal(10, 3)
        vt.feed("\x1b[?1049h\x1b[?25lHI\x1b[0m\x1b[?25h\x1b[?1049l")
        assert "HI" in vt.text_grid()

    def test_resize_event_resizes_the_grid(self) -> None:
        vt = VirtualTerminal(10, 3)
        vt.feed("AB\x1b[8;6;20t")
        assert (vt.width, vt.height) == (20, 6)

    def test_control_bytes_are_inert(self) -> None:
        vt = VirtualTerminal(10, 3)
        vt.feed("A\x00\x7f\x01B")
        assert "AB" in vt.text_grid()


class TestDiffHarness:
    def test_canvas_round_trip_through_render_bytes(self) -> None:
        """Canvas.render() bytes replayed into the VT reproduce the canvas
        exactly — characters and SGR (FR-RECORD-05 gate, cell level)."""
        canvas = Canvas(12, 4, bg=(0x10, 0x10, 0x10))
        canvas.fill(" ", TextStyle(bg=(0x10, 0x10, 0x10)))
        canvas.blit_text("hello", 1, 0, TextStyle(fg=(0xAF, 0xD7, 0xFF), attrs=Attrs.BOLD))
        canvas.blit_text("▀▄█", 1, 2, TextStyle(fg=(0x5F, 0xAF, 0xD7)))
        vt = VirtualTerminal(12, 4)
        vt.feed(canvas.render())
        assert diff_against(vt, canvas) == []

    def test_diff_frames_round_trip(self) -> None:
        before = Canvas(12, 4, bg=(0x10, 0x10, 0x10))
        before.fill(" ", TextStyle(bg=(0x10, 0x10, 0x10)))
        before.blit_text("stable", 0, 0, TextStyle(fg=(0xAF, 0xD7, 0xFF)))
        after = before.copy()
        after.blit_text("moved!", 4, 2, TextStyle(fg=(0xE1, 0x5C, 0x5C), attrs=Attrs.BOLD))
        vt = VirtualTerminal(12, 4)
        vt.feed(before.render())
        vt.feed(after.diff(before))
        assert diff_against(vt, after) == []

    def test_mismatch_is_reported_with_location(self) -> None:
        canvas = Canvas(12, 4)
        canvas.blit_text("abc", 0, 0, TextStyle(fg=(1, 2, 3)))
        vt = VirtualTerminal(12, 4)
        vt.feed(canvas.render())
        vt.feed("\x1b[1;1Hxyz")  # corrupt the first three cells
        mismatches = diff_against(vt, canvas)
        assert {(m.x, m.y) for m in mismatches} == {(0, 0), (1, 0), (2, 0)}
        assert mismatches[0].expected_char != mismatches[0].got_char

    def test_256color_canvas_round_trip(self) -> None:
        canvas = Canvas(12, 4, truecolor=False)
        canvas.blit_text("deg", 0, 1, TextStyle(fg=(0xAF, 0xD7, 0xFF)))
        vt = VirtualTerminal(12, 4)
        vt.feed(canvas.render())
        assert diff_against(vt, canvas) == []

    def test_snapshots_track_time(self) -> None:
        _, snapshots = replay_snapshots(io.BytesIO(SIMPLE_CAST.encode()))
        assert [t for t, _ in snapshots] == [0.0, 1.0]
        first = snapshots[0][1].splitlines()
        assert first[0].startswith("HALO")
        assert not first[1].startswith("RE")  # the second event has not happened
        header, final = replay_terminal(io.BytesIO(SIMPLE_CAST.encode()))
        assert header.width == 10
        grid = final.text_grid().splitlines()
        assert grid[0].startswith("HALO")
        assert grid[1].startswith("RE")
