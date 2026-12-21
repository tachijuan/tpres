"""Unit tests for the FrameSink split (FR-RECORD-06 groundwork)."""

from __future__ import annotations

from tpres.record.sink import CollectSink, FrameSink, TerminalSink


class TestFrameSinkProtocol:
    def test_sinks_satisfy_the_protocol(self) -> None:
        assert isinstance(TerminalSink(lambda _: None), FrameSink)
        assert isinstance(CollectSink(), FrameSink)


class TestTerminalSink:
    def test_full_repaint_writes_full_payload(self) -> None:
        out = bytearray()
        sink = TerminalSink(out.extend)
        sink.begin(80, 24)
        sink.frame(b"FULL", None)
        assert bytes(out) == b"FULL"

    def test_delta_takes_precedence(self) -> None:
        out = bytearray()
        sink = TerminalSink(out.extend)
        sink.frame(b"FULL", b"DELTA")
        assert bytes(out) == b"DELTA"

    def test_empty_payloads_write_nothing(self) -> None:
        out = bytearray()
        sink = TerminalSink(out.extend)
        sink.frame(None, b"")
        sink.frame(None, None)
        assert bytes(out) == b""
        assert sink.writes == 0

    def test_end_is_safe(self) -> None:
        TerminalSink(lambda _: None).end()


class TestCollectSink:
    def test_captures_frames_in_order(self) -> None:
        sink = CollectSink()
        sink.begin(10, 5)
        assert sink.size == (10, 5)
        sink.frame(b"FIRST", None)
        sink.frame(None, b"SECOND")
        sink.frame(None, b"")  # empty deltas are kept (they are still events)
        sink.end()
        assert sink.frames == [b"FIRST", b"SECOND", b""]
        assert sink.output == b"FIRSTSECOND"
