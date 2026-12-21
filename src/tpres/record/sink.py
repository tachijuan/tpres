"""Frame sinks: the ``FrameSink`` split (FR-RECORD-06 groundwork).

Interactive mode and deterministic export share 100% of rendering code by
pushing frames into a :class:`FrameSink` — never into a terminal directly:

- :class:`TerminalSink` writes frames to a terminal writer (FR-RECORD-01:
  plain escape sequences on stdout, so ``asciinema rec`` captures a live run).
- :class:`CollectSink` is the headless sink: it captures frames in memory for
  tests and for M8's deterministic ``tpres export`` run.

M8 adds ``CastSink`` (asciicast v2 NDJSON) beside these; the render path does
not change (FR-RECORD-06).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Protocol, runtime_checkable


@runtime_checkable
class FrameSink(Protocol):
    """Destination for rendered frames (ARCH §3).

    ``frame(full, delta)``: when *delta* is not ``None`` it is the minimal
    update to write; otherwise *full* (a complete repaint) is written. Empty
    payloads write nothing.
    """

    def begin(self, width: int, height: int) -> None: ...

    def frame(self, full: bytes | None, delta: bytes | None) -> None: ...

    def end(self) -> None: ...


class TerminalSink:
    """Writes frame bytes to a terminal writer (FR-RECORD-01, FR-RECORD-06).

    The sink deliberately does not touch alt-screen/cursor state: the
    :class:`~tpres.present.session.TerminalController` owns terminal entry and
    crash-safe exit (FR-RENDER-10, NFR-06).
    """

    def __init__(self, write: Callable[[bytes], None]) -> None:
        self._write = write
        self.writes = 0

    def begin(self, width: int, height: int) -> None:
        """No terminal state to change here (see class docstring)."""

    def frame(self, full: bytes | None, delta: bytes | None) -> None:
        data = delta if delta is not None else full
        if data:
            self._write(data)
            self.writes += 1

    def end(self) -> None:
        """No terminal state to change here (see class docstring)."""


class CollectSink:
    """Headless sink capturing every frame in memory (tests; M8 groundwork)."""

    def __init__(self) -> None:
        self.frames: list[bytes] = []
        self.size: tuple[int, int] | None = None

    def begin(self, width: int, height: int) -> None:
        self.size = (width, height)

    def frame(self, full: bytes | None, delta: bytes | None) -> None:
        data = delta if delta is not None else full
        if data is not None:
            self.frames.append(data)

    def end(self) -> None:
        """Nothing to finalize; frames remain readable after ``end()``."""

    @property
    def output(self) -> bytes:
        """All captured frame payloads concatenated."""
        return b"".join(self.frames)
