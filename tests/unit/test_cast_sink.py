"""Unit tests for the CastSink asciicast v2 writer (FR-RECORD-03, FR-RECORD-06)."""

from __future__ import annotations

import io
import json

from tpres.record.cast import CAST_VERSION, CastSink, encode_event, encode_header
from tpres.record.sink import FrameSink


class TestFrameSinkProtocol:
    def test_cast_sink_satisfies_the_protocol(self) -> None:
        assert isinstance(CastSink(io.BytesIO()), FrameSink)


class TestHeader:
    def test_begin_writes_a_valid_v2_header(self) -> None:
        out = io.BytesIO()
        CastSink(out, timestamp=1.5).begin(80, 24)
        header = json.loads(out.getvalue().decode())
        assert header == {
            "version": CAST_VERSION,
            "width": 80,
            "height": 24,
            "timestamp": 1,  # integer unix time — asciinema types it u64
            "title": "",
            "command": "tpres export",
        }
        assert header["version"] == 2

    def test_header_carries_title_and_command(self) -> None:
        out = io.BytesIO()
        CastSink(
            out,
            timestamp=0.0,
            title="My Deck",
            command="tpres export deck.md",
        ).begin(100, 30)
        header = json.loads(out.getvalue().decode())
        assert header["title"] == "My Deck"
        assert header["command"] == "tpres export deck.md"
        assert (header["width"], header["height"]) == (100, 30)


class TestEvents:
    def test_frame_writes_one_ndjson_event(self) -> None:
        out = io.BytesIO()
        sink = CastSink(out, clock=lambda: 0.5)
        sink.begin(10, 5)
        sink.frame(b"\x1b[HK", None)
        sink.end()
        lines = out.getvalue().decode().splitlines()
        assert len(lines) == 2
        event = json.loads(lines[1])
        assert event == [0.5, "o", "\x1b[HK"]  # v2 spec: [time, code, data]

    def test_delta_takes_precedence(self) -> None:
        out = io.BytesIO()
        sink = CastSink(out, clock=lambda: 1.0)
        sink.frame(b"FULL", b"DELTA")
        event = json.loads(out.getvalue().decode())
        assert event[2] == "DELTA"

    def test_empty_payloads_write_nothing(self) -> None:
        out = io.BytesIO()
        sink = CastSink(out, clock=lambda: 0.0)
        sink.frame(None, b"")
        sink.frame(None, None)
        sink.frame(b"", None)
        assert out.getvalue() == b""
        assert sink.events == 0

    def test_clock_default_is_monotonic(self) -> None:
        out = io.BytesIO()
        sink = CastSink(out)
        sink.frame(b"X", None)
        event = json.loads(out.getvalue().decode())
        assert event[0] > 0

    def test_every_line_is_single_line_ndjson(self) -> None:
        out = io.BytesIO()
        sink = CastSink(out, clock=lambda: 0.0)
        sink.begin(10, 5)
        sink.frame(b"line1\nline2\r\n\ttab", None)
        sink.end()
        raw = out.getvalue().decode()
        lines = raw.split("\n")
        assert lines[-1] == ""  # trailing newline only
        for line in lines[:-1]:
            assert "\n" not in line and "\r" not in line
            json.loads(line)  # parses

    def test_end_flushes(self) -> None:
        class CountingStream(io.BytesIO):
            def __init__(self) -> None:
                super().__init__()
                self.flushes = 0

            def flush(self) -> None:
                self.flushes += 1
                super().flush()

        stream = CountingStream()
        sink = CastSink(stream)
        sink.frame(b"X", None)
        sink.end()
        assert stream.flushes == 1


class TestHelpers:
    def test_encode_event_shape(self) -> None:
        line = encode_event(1.25, "hello")
        assert json.loads(line) == [1.25, "o", "hello"]

    def test_encode_header_shape(self) -> None:
        header = json.loads(encode_header(10, 5, timestamp=2.0, title="T", command="C"))
        assert header["version"] == 2
        assert (header["width"], header["height"]) == (10, 5)
        assert header["timestamp"] == 2.0
        assert header["title"] == "T"
        assert header["command"] == "C"
