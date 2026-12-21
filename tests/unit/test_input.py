"""Unit tests for the VT key decoder (FR-NAV-01)."""

from __future__ import annotations

from tpres.present.input import KeyDecoder


def names(*events) -> list[str]:
    return [event.name for event in events]


def test_printable_and_digits() -> None:
    decoder = KeyDecoder()
    assert names(*decoder.feed(b"nq123")) == ["n", "q", "1", "2", "3"]


def test_space_enter_backspace() -> None:
    decoder = KeyDecoder()
    events = decoder.feed(b" \r\n\x7f")
    assert names(*events) == ["space", "enter", "enter", "backspace"]


def test_control_combinations() -> None:
    decoder = KeyDecoder()
    events = decoder.feed(b"\x0c\x10\x01\x05\x08\x13\x0e\x03")
    assert names(*events) == [
        "ctrl+l",
        "ctrl+p",
        "ctrl+a",
        "ctrl+e",
        "ctrl+h",
        "ctrl+s",
        "ctrl+n",
        "ctrl+c",
    ]


def test_arrow_keys() -> None:
    decoder = KeyDecoder()
    events = decoder.feed(b"\x1b[A\x1b[B\x1b[C\x1b[D")
    assert names(*events) == ["up", "down", "right", "left"]


def test_pgup_pgdn_home_end() -> None:
    decoder = KeyDecoder()
    events = decoder.feed(b"\x1b[5~\x1b[6~\x1b[H\x1b[4~\x1b[F")
    assert names(*events) == ["pgup", "pgdn", "home", "end", "end"]


def test_function_keys() -> None:
    decoder = KeyDecoder()
    events = decoder.feed(b"\x1bOP\x1b[15~\x1b[24~")
    assert names(*events) == ["f1", "f5", "f12"]


def test_split_sequence_buffers_until_complete() -> None:
    decoder = KeyDecoder()
    assert decoder.feed(b"\x1b[") == []
    assert decoder.pending == 2
    assert names(*decoder.feed(b"5~")) == ["pgup"]
    assert decoder.pending == 0


def test_lone_esc_flushes_as_esc() -> None:
    decoder = KeyDecoder()
    assert decoder.feed(b"\x1b") == []
    assert names(*decoder.flush()) == ["esc"]


def test_esc_esc_yields_esc_then_pending_esc() -> None:
    decoder = KeyDecoder()
    assert names(*decoder.feed(b"\x1b\x1b")) == ["esc"]
    # The trailing lone ESC resolves on flush (or becomes Alt+<next key>).
    assert names(*decoder.flush()) == ["esc"]


def test_alt_key() -> None:
    decoder = KeyDecoder()
    assert names(*decoder.feed(b"\x1bx")) == ["alt-x"]


def test_utf8_multibyte_including_split_reads() -> None:
    decoder = KeyDecoder()
    payload = "é☃".encode()
    events = []
    for byte in payload:
        events.extend(decoder.feed(bytes([byte])))
    assert names(*events) == ["é", "☃"]


def test_question_mark_is_help_key() -> None:
    decoder = KeyDecoder()
    assert names(*decoder.feed(b"?")) == ["?"]


# -- SGR mouse reports (M10 ink, FR-ANIM-07) -----------------------------------


def test_sgr_mouse_press_and_release() -> None:
    decoder = KeyDecoder()
    events = decoder.feed(b"\x1b[<0;10;5M")
    assert len(events) == 1
    mouse = events[0].mouse
    assert events[0].name == "mouse"
    assert mouse is not None
    assert (mouse.button, mouse.x, mouse.y, mouse.press, mouse.motion) == (0, 10, 5, True, False)
    release = decoder.feed(b"\x1b[<0;10;5m")[0].mouse
    assert release is not None and release.press is False


def test_sgr_mouse_motion_and_buttons() -> None:
    decoder = KeyDecoder()
    hover = decoder.feed(b"\x1b[<32;3;4M")[0].mouse  # motion bit, no button
    assert hover is not None and hover.motion and hover.button == 0
    drag = decoder.feed(b"\x1b[<34;3;4M")[0].mouse  # motion + right button
    assert drag is not None and drag.motion and drag.button == 2


def test_sgr_mouse_split_across_reads() -> None:
    decoder = KeyDecoder()
    assert decoder.feed(b"\x1b[<0;") == []
    events = decoder.feed(b"12;7M")
    assert len(events) == 1
    mouse = events[0].mouse
    assert mouse is not None and (mouse.x, mouse.y) == (12, 7) and mouse.press


def test_malformed_sgr_mouse_falls_back_to_csi_event() -> None:
    decoder = KeyDecoder()
    events = decoder.feed(b"\x1b[<0;1M")  # only two fields: not a mouse report
    assert len(events) == 1
    assert events[0].mouse is None
    assert events[0].name == "csi-<0;1M"


def test_plain_csi_m_is_not_mouse() -> None:
    decoder = KeyDecoder()
    events = decoder.feed(b"\x1b[m")  # SGR reset, no "<" prefix
    assert len(events) == 1
    assert events[0].mouse is None
