"""Asciicast v2 NDJSON writer — the ``CastSink`` (FR-RECORD-03).

An asciicast v2 file is one JSON value per line (the asciinema v2 spec,
https://docs.asciinema.org/manual/asciicast/v2/):

- a header object ``{"version": 2, "width": W, "height": H,
  "timestamp": T, "title": ..., "command": ...}``,
- then events as 3-tuples ``[<seconds since start>, "o", <data>]``.

:class:`CastSink` implements the same :class:`~tpres.record.sink.FrameSink`
protocol as :class:`~tpres.record.sink.TerminalSink`, so interactive mode and
deterministic export share 100% of rendering code through the sink split
(FR-RECORD-06): the render path is unchanged, only the destination differs.

The writer owns **all** JSON escaping (FR-RECORD-03): frame payloads are
decoded from bytes and serialized with :func:`json.dumps`
(``ensure_ascii=True``), so every control character, quote, backslash, and
non-ASCII byte becomes a valid JSON escape — the NDJSON stream never carries
a raw newline or quote inside a value. The escaping is fuzz-tested
(``tests/unit/test_cast_fuzz.py``).

Timestamps come from an injectable clock (seconds since recording start),
defaulting to :func:`time.monotonic`; the deterministic export run injects
its virtual frame-grid clock so the same deck + style + size produces an
identical ``.cast`` (NFR-05).
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from typing import BinaryIO

CAST_VERSION = 2  # FR-RECORD-03


def encode_event(t_seconds: float, data: str) -> str:
    """One output event as an NDJSON line (the writer owns escaping, FR-RECORD-03).

    The v2 spec's event form is the 3-tuple ``[time, code, data]`` — object
    events (``{"t": ..., "type": ...}``) parse under tpres but are rejected
    by ``asciinema play``, so the writer emits tuples.

    ``json.dumps`` with the default ``ensure_ascii=True`` escapes every
    control character (``\\n``, ``\\t``, ``\\x00``, ...), quotes, backslashes,
    and non-ASCII code points, so the line is always single-line valid JSON
    regardless of the payload's content.
    """
    return json.dumps([t_seconds, "o", data])


def encode_header(
    width: int,
    height: int,
    *,
    timestamp: float,
    title: str = "",
    command: str = "tpres export",
) -> str:
    """The asciicast v2 header line (FR-RECORD-03).

    The timestamp is an integer unix time: asciinema's v2 parser types it
    ``u64`` and rejects a float literal ("not a v1, v2, v3 file"), so the
    float clock value is truncated here.
    """
    return json.dumps(
        {
            "version": CAST_VERSION,
            "width": width,
            "height": height,
            "timestamp": int(timestamp),
            "title": title,
            "command": command,
        }
    )


class CastSink:
    """Frame sink writing asciicast v2 NDJSON (FR-RECORD-03, FR-RECORD-06).

    *out* is a binary file-like object (the caller owns opening/closing it,
    matching :class:`~tpres.record.sink.TerminalSink`'s write-into-someone's-
    else's-stream contract). *clock* returns recording time in seconds for
    event timestamps — the export run injects a virtual frame-grid clock for
    determinism (NFR-05). *timestamp* is the header's wall-clock start time
    (``time.time()`` when ``None``); export injects a fixed value so a
    recording is byte-reproducible.

    Empty frame payloads write no event (an empty write is a no-op on any
    terminal, so it carries no information in a recording).
    """

    def __init__(
        self,
        out: BinaryIO,
        clock: Callable[[], float] | None = None,
        *,
        title: str = "",
        command: str = "tpres export",
        timestamp: float | None = None,
    ) -> None:
        self._out = out
        self._clock = clock if clock is not None else time.monotonic
        self._title = title
        self._command = command
        self._timestamp = timestamp
        self.events = 0

    def begin(self, width: int, height: int) -> None:
        """Write the v2 header line (FR-RECORD-03)."""
        timestamp = self._timestamp if self._timestamp is not None else time.time()
        self._write_line(
            encode_header(
                width,
                height,
                timestamp=timestamp,
                title=self._title,
                command=self._command,
            )
        )

    def frame(self, full: bytes | None, delta: bytes | None) -> None:
        """Record one frame as an output event at the current clock time."""
        data = delta if delta is not None else full
        if not data:
            return
        text = data.decode("utf-8", errors="surrogateescape")
        self._write_line(encode_event(self._clock(), text))
        self.events += 1

    def end(self) -> None:
        """Flush; the caller closes the underlying stream."""
        flush = getattr(self._out, "flush", None)
        if flush is not None:
            flush()

    def _write_line(self, line: str) -> None:
        self._out.write((line + "\n").encode("utf-8"))
