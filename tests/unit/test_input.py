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
