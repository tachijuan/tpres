"""Cast replay: ``tpres play`` and the virtual-terminal diff harness (FR-RECORD-04, -05).

Three pieces, per ARCH §8:

- :func:`read_cast` parses an asciicast v2 NDJSON file into a header and a
  list of events (strict: a malformed line is a :class:`CastError` with the
  1-based line number — never a bare traceback).
- :func:`play_cast` replays a recording's output events into a terminal
  writer at their recorded timestamps (FR-RECORD-04: review/CI playback of
  ``tpres export`` output in the current terminal).
- :class:`VirtualTerminal` + :func:`diff_against` form the renderer
  regression gate (FR-RECORD-05): casts are fed through a minimal VT parser
  (cursor addressing, SGR, UTF-8 text; image payloads and OSC/DCS/APC are
  skipped — the raster cells underneath are what the canvas diffs assert),
  and the resulting cell grid is diffed against a directly rendered
  :class:`~tpres.canvas.canvas.Canvas`.

The virtual terminal implements only what tpres itself emits: full repaints
(``ESC[H`` + per-row ``ESC[r;1H``), minimal diffs (``ESC[r;cH`` + SGR +
chars), the alt-screen/cursor sequences of
:class:`~tpres.present.session.TerminalController`, tmux passthrough DCS
wrapping, and the iterm2/kitty/sixel image payloads (FR-RENDER-03) — enough
to replay any tpres recording without a real terminal.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import BinaryIO

from tpres.canvas.canvas import Canvas
from tpres.canvas.cell import Cell, TextStyle

_ALT_SCREEN_ON = "\x1b[?1049h\x1b[?25l"
_ALT_SCREEN_OFF = "\x1b[0m\x1b[?25h\x1b[?1049l"
_RESIZE_ESCAPE = "\x1b[8;{rows};{cols}t"


class CastError(ValueError):
    """A malformed ``.cast`` file (line number in the message)."""


@dataclass(frozen=True)
class CastHeader:
    """The asciicast v2 header line (FR-RECORD-03)."""

    version: int
    width: int
    height: int
    timestamp: float = 0.0
    title: str = ""
    command: str = ""


@dataclass(frozen=True)
class CastEvent:
    """One NDJSON event: ``t`` seconds since start, ``kind`` o/r/m/resize."""

    t: float
    kind: str
    data: object = ""


def read_cast(source: str | Path | BinaryIO | str) -> tuple[CastHeader, list[CastEvent]]:
    """Parse an asciicast v2 file into ``(header, events)`` (FR-RECORD-03).

    Accepts a path or an open binary/text stream. Every line must be a JSON
    object; the first line is the header. Malformed input raises
    :class:`CastError` with the 1-based line number.
    """
    if isinstance(source, (str, Path)):
        text = Path(source).read_text(encoding="utf-8")
    elif hasattr(source, "read"):
        raw = source.read()  # type: ignore[union-attr]
        text = raw.decode("utf-8") if isinstance(raw, bytes) else raw
    else:  # pragma: no cover — typing guard
        raise CastError(f"unsupported cast source: {source!r}")
    return parse_cast(text)


def parse_cast(text: str) -> tuple[CastHeader, list[CastEvent]]:
    """Parse cast NDJSON *text* (see :func:`read_cast` for the contract)."""
    lines = text.splitlines()
    if not lines or not lines[0].strip():
        raise CastError("line 1: empty cast file (expected a v2 header)")
    header = _parse_header(lines[0], 1)
    events: list[CastEvent] = []
    for number, line in enumerate(lines[1:], start=2):
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError as exc:
            raise CastError(f"line {number}: invalid JSON ({exc.msg})") from exc
        event = _parse_event(obj, number)
        if event is not None:
            events.append(event)
    return header, events


#: Event codes tpres acts on. Others are skipped, not errors: the v2 spec
#: tells players to ignore unrecognized codes for forward compatibility
#: (asciinema 3.x, for one, writes an "x" exit notification).
_EVENT_CODES = ("o", "r", "m", "H", "resize")


def _parse_event(obj: object, number: int) -> CastEvent | None:
    """One event line → a :class:`CastEvent`, or ``None`` to skip it.

    The spec form is the 3-tuple ``[time, code, data]``; tpres pre-v0.3.4
    wrote objects (``{"t": ..., "type": ..., "data": ...}``) — old recordings
    still replay. Unknown event codes are skipped per the spec.
    """
    if isinstance(obj, list):
        if len(obj) < 2:
            raise CastError(f"line {number}: event tuple needs [time, code, ...]")
        try:
            t = float(obj[0])
        except (TypeError, ValueError) as exc:
            raise CastError(f"line {number}: event time is not a number") from exc
        kind = str(obj[1])
        data: object = obj[2] if len(obj) > 2 else ""
    elif isinstance(obj, dict):
        if "t" not in obj or "type" not in obj:
            raise CastError(f"line {number}: event missing 't' or 'type'")
        try:
            t = float(obj["t"])
        except (TypeError, ValueError) as exc:
            raise CastError(f"line {number}: event 't' is not a number") from exc
        kind = str(obj["type"])
        data = obj.get("data", "")
    else:
        raise CastError(f"line {number}: expected a JSON object or event tuple")
    if kind not in _EVENT_CODES:
        return None
    return CastEvent(t=t, kind=kind, data=data)


def _parse_header(line: str, number: int) -> CastHeader:
    try:
        obj = json.loads(line)
    except json.JSONDecodeError as exc:
        raise CastError(f"line {number}: invalid header JSON ({exc.msg})") from exc
    if not isinstance(obj, dict):
        raise CastError(f"line {number}: header is not a JSON object")
    if obj.get("version") != 2:
        raise CastError(f"line {number}: unsupported cast version {obj.get('version')!r}")
    try:
        width = int(obj["width"])
        height = int(obj["height"])
    except (KeyError, TypeError, ValueError) as exc:
        raise CastError(f"line {number}: header missing width/height") from exc
    timestamp = obj.get("timestamp", 0.0)
    return CastHeader(
        version=2,
        width=width,
        height=height,
        timestamp=float(timestamp) if timestamp is not None else 0.0,
        title=str(obj.get("title", "")),
        command=str(obj.get("command", "")),
    )


# ---------------------------------------------------------------------------
# FR-RECORD-04: playback in the current terminal
# ---------------------------------------------------------------------------


def play_cast(
    source: str | Path,
    write: Callable[[bytes], None],
    *,
    sleep: Callable[[float], object] = time.sleep,
) -> CastHeader:
    """Replay a recording's events into *write* at their timestamps (FR-RECORD-04).

    Output events are written as raw bytes after sleeping the gap to their
    recorded ``t``; resize events become ``ESC[8;rows;colst``. Pass a no-op
    *sleep* for instant headless replay (CI review). Returns the header.
    """
    header, events = read_cast(source)
    previous_t = 0.0
    for event in events:
        if event.kind in ("o", "r"):
            data = str(event.data)
            if not data:
                continue
            wait = event.t - previous_t
            if wait > 0:
                sleep(wait)
            write(data.encode("utf-8", errors="surrogateescape"))
        elif event.kind == "resize" and isinstance(event.data, dict):
            try:
                cols = int(event.data["width"])  # type: ignore[index]
                rows = int(event.data["height"])  # type: ignore[index]
            except (KeyError, TypeError, ValueError):
                continue
            write(_RESIZE_ESCAPE.format(rows=rows, cols=cols).encode("ascii"))
        previous_t = max(previous_t, event.t)
    return header


def alt_screen_on() -> bytes:
    """Alt-screen + hidden-cursor entry (matches TerminalController, FR-RENDER-10)."""
    return _ALT_SCREEN_ON.encode("ascii")


def alt_screen_off() -> bytes:
    """SGR reset + visible cursor + leave alt screen."""
    return _ALT_SCREEN_OFF.encode("ascii")


# ---------------------------------------------------------------------------
# FR-RECORD-05: virtual terminal + diff harness
# ---------------------------------------------------------------------------


@dataclass
class TermCell:
    """One virtual-terminal cell: character + the raw SGR parameters in effect.

    *sgr* is the exact integer parameter list the encoder emitted for this
    cell (empty = terminal default style), which makes byte-exact comparison
    against :class:`~tpres.canvas.cell.Cell` styles possible without
    re-deriving color models (FR-RECORD-05).
    """

    char: str = " "
    sgr: tuple[int, ...] = field(default=())

    def sgr_escape(self) -> str:
        if not self.sgr:
            return ""
        return "\x1b[" + ";".join(str(p) for p in self.sgr) + "m"


class VirtualTerminal:
    """Minimal VT parser sufficient for tpres frame output (FR-RECORD-05).

    Implements cursor addressing (``ESC[r;cH``), SGR (reset, attributes,
    truecolor ``38;2;r;g;b`` / ``48;2;...``, 256-color ``38;5;n`` /
    ``48;5;n``), UTF-8 text with cursor advance, and ``ESC[8;rows;colst``
    resize. OSC (iTerm2 payloads, titles), DCS (sixel, tmux passthrough), and
    APC (kitty) sequences are skipped: image payloads ride over raster cells
    that the canvas already painted (FR-RENDER-03/06), so the cell grid the
    diff harness asserts is protocol-independent.
    """

    def __init__(self, width: int = 80, height: int = 24) -> None:
        if width <= 0 or height <= 0:
            raise ValueError(f"virtual terminal size must be positive, got {width}x{height}")
        self._width = width
        self._height = height
        self._cells = [TermCell() for _ in range(width * height)]
        self._cx = 0
        self._cy = 0
        self._sgr: tuple[int, ...] = ()
        # Parser state: 0 normal, 1 escape, 2 CSI params, 3 OSC, 4 DCS/APC.
        self._state = 0
        self._params = ""

    @property
    def width(self) -> int:
        return self._width

    @property
    def height(self) -> int:
        return self._height

    def cell(self, x: int, y: int) -> TermCell:
        if not (0 <= x < self._width and 0 <= y < self._height):
            return TermCell()
        return self._cells[y * self._width + x]

    def text_grid(self) -> str:
        """Plain-character view of the grid (golden/diff comparisons)."""
        return "\n".join(
            "".join(self._cells[y * self._width + x].char for x in range(self._width))
            for y in range(self._height)
        )

    def resize(self, width: int, height: int) -> None:
        """Resize the grid, preserving the top-left region (like a real VT)."""
        if width <= 0 or height <= 0:
            raise ValueError(f"virtual terminal size must be positive, got {width}x{height}")
        cells = [TermCell() for _ in range(width * height)]
        for y in range(min(height, self._height)):
            for x in range(min(width, self._width)):
                cells[y * width + x] = self._cells[y * self._width + x]
        self._width, self._height = width, height
        self._cells = cells
        self._cx = min(self._cx, width - 1)
        self._cy = min(self._cy, height - 1)

    def feed(self, data: bytes | str) -> None:
        """Feed recorded terminal bytes through the parser."""
        text = data.decode("utf-8", errors="replace") if isinstance(data, bytes) else data
        index = 0
        length = len(text)
        while index < length:
            char = text[index]
            state = self._state
            if state == 0:
                if char == "\x1b":
                    self._state = 1
                else:
                    self._print(char)
                index += 1
            elif state == 1:
                index = self._escape_body(text, index)
            elif state == 2:
                index = self._csi_body(text, index)
            elif state == 3:
                index = self._osc_body(text, index)
            else:
                index = self._dcs_body(text, index)

    # -- parser states ------------------------------------------------------

    def _escape_body(self, text: str, index: int) -> int:
        """Handle the byte after ESC."""
        if index >= len(text):
            return index + 1
        char = text[index]
        if char == "[":
            self._state = 2
            self._params = ""
            return index + 1
        if char == "]":
            self._state = 3
            return index + 1
        if char in "P^_":  # DCS, SOS/PM, APC: skip the payload until ST
            self._state = 4
            return index + 1
        if char == "\\":  # bare ST with no opener: inert
            self._state = 0
            return index + 1
        if char in "()#%*":  # charset designators consume one more byte
            return index + 2
        self._state = 0  # any other two-byte escape (e.g. ESC M): consume both
        return index + 1

    def _csi_body(self, text: str, index: int) -> int:
        """Collect CSI parameters until the final byte (0x40–0x7E)."""
        while index < len(text):
            char = text[index]
            if "\x20" <= char <= "\x2f" or char == "?":
                self._params += char
                index += 1
                continue
            if "\x30" <= char <= "\x3f" or char == ":":
                self._params += char
                index += 1
                continue
            if "\x40" <= char <= "\x7e":
                self._state = 0
                self._csi_dispatch(char)
                return index + 1
            # A stray control byte (e.g. ESC inside a payload): abort the CSI.
            self._state = 0
            return index
        return index

    def _osc_body(self, text: str, index: int) -> int:
        """Skip an OSC payload until BEL or ST (iTerm2 images, window titles)."""
        while index < len(text):
            char = text[index]
            if char == "\x07":
                self._state = 0
                return index + 1
            if char == "\x1b":
                # ST (ESC \) ends it; anything else aborts and re-processes.
                if index + 1 < len(text) and text[index + 1] == "\\":
                    self._state = 0
                    return index + 2
                self._state = 1
                return index
            index += 1
        return index

    def _dcs_body(self, text: str, index: int) -> int:
        """Skip a DCS/APC payload (sixel, kitty, tmux passthrough) until ST."""
        while index < len(text):
            char = text[index]
            if char == "\x1b":
                if index + 1 < len(text) and text[index + 1] == "\\":
                    self._state = 0
                    return index + 2
                # Embedded escape inside the payload (e.g. sixel's ESC " q):
                # keep skipping — DCS content is inert for the cell grid.
                index += 1
                continue
            index += 1
        return index

    # -- dispatch -----------------------------------------------------------

    def _csi_dispatch(self, final: str) -> None:
        params = self._params
        if final == "H" or final == "f":
            self._cursor_position(params)
        elif final == "m":
            self._apply_sgr(params)
        elif final == "J":
            self._erase_display(params)
        elif final == "K":
            self._erase_line(params)
        elif final == "t":
            self._maybe_resize(params)
        # h/l (modes: alt screen, cursor visibility), and every other CSI:
        # inert for the cell grid.

    def _cursor_position(self, params: str) -> None:
        values = _csi_ints(params)
        row = values[0] if len(values) >= 1 and values[0] else 1
        col = values[1] if len(values) >= 2 and values[1] else 1
        self._cy = min(max(row - 1, 0), self._height - 1)
        self._cx = min(max(col - 1, 0), self._width - 1)

    def _apply_sgr(self, params: str) -> None:
        """Parse an SGR parameter list into the cell's stored style.

        Parameters are preserved *verbatim* (including the leading reset the
        tpres serializer always emits), so :meth:`TermCell.sgr_escape`
        reproduces the encoder's bytes exactly for the diff harness
        (FR-RECORD-05).
        """
        codes = _csi_ints(params) or [0]
        index = 0
        current: list[int] = []
        while index < len(codes):
            code = codes[index]
            index += 1
            if code == 0:
                current = [0]  # reset; kept verbatim for byte-exact comparison
            elif code in (
                1,
                2,
                3,
                4,
                7,
                22,
                23,
                24,
                27,
                53,
                25,
                28,
                39,
                49,
                *range(30, 38),
                *range(40, 48),
                *range(90, 98),
                *range(100, 108),
            ):
                current.append(code)
            elif code in (38, 48, 58):
                prefix = code
                if index < len(codes) and codes[index] == 2 and index + 3 < len(codes):
                    current.extend(
                        (prefix, 2, codes[index + 1], codes[index + 2], codes[index + 3])
                    )
                    index += 4
                elif index < len(codes) and codes[index] == 5 and index + 1 < len(codes):
                    current.extend((prefix, 5, codes[index + 1]))
                    index += 2
                elif index < len(codes) and codes[index] in (4, 6):
                    index += 1  # color-space suffix without operands: drop it
                # Truncated extended color: dropped.
            # Unknown SGR codes: dropped (inert for the diff harness).
        self._sgr = tuple(current)

    def _erase_display(self, params: str) -> None:
        mode = _csi_ints(params)[0] if _csi_ints(params) else 0
        if mode == 2:
            for position in range(self._width * self._height):
                self._cells[position] = TermCell(sgr=self._sgr)
        elif mode == 0:
            for y in range(self._cy, self._height):
                start = y * self._width
                end = start + (self._cx if y == self._cy else self._width)
                for position in range(start, end):
                    self._cells[position] = TermCell(sgr=self._sgr)
        elif mode == 1:
            for y in range(0, self._cy + 1):
                end = (y + 1) * self._width if y < self._cy else self._cx + 1
                for position in range(y * self._width, min(end, self._width * self._height)):
                    self._cells[position] = TermCell(sgr=self._sgr)

    def _erase_line(self, params: str) -> None:
        codes = _csi_ints(params)
        mode = codes[0] if codes else 0
        row = self._cy * self._width
        if mode == 0:  # cursor to end of line
            start, end = row + min(self._cx, self._width), row + self._width
        elif mode == 1:  # start of line to cursor
            start, end = row, row + min(self._cx + 1, self._width)
        else:  # whole line
            start, end = row, row + self._width
        for position in range(start, end):
            self._cells[position] = TermCell(sgr=self._sgr)

    def _maybe_resize(self, params: str) -> None:
        codes = _csi_ints(params)
        if codes and codes[0] == 8 and len(codes) >= 3:
            rows, cols = codes[1], codes[2]
            if rows > 0 and cols > 0 and (rows, cols) != (self._height, self._width):
                self.resize(cols, rows)

    # -- text output ---------------------------------------------------------

    def _print(self, char: str) -> None:
        if char == "\n":
            self._cy = min(self._cy + 1, self._height - 1)
            return
        if char == "\r":
            self._cx = 0
            return
        if char == "\b":
            self._cx = max(self._cx - 1, 0)
            return
        if char == "\t":
            self._cx = min(((self._cx // 8) + 1) * 8, self._width - 1)
            return
        if char == "\x00" or char == "\x7f" or char < " ":
            return  # other control bytes are inert
        if 0 <= self._cx < self._width and 0 <= self._cy < self._height:
            self._cells[self._cy * self._width + self._cx] = TermCell(char=char, sgr=self._sgr)
        self._cx = min(self._cx + 1, self._width - 1)


def _csi_ints(params: str) -> list[int]:
    """Parse CSI parameter bytes into ints (private ``?`` prefixes ignored)."""
    body = params.lstrip("?<>=")
    out: list[int] = []
    for part in body.split(";"):
        part = part.strip()
        if not part:
            out.append(0)
            continue
        digits = ""
        for char in part:
            if char.isdigit():
                digits += char
            else:
                break
        out.append(int(digits) if digits else 0)
    return out


# ---------------------------------------------------------------------------
# FR-RECORD-05: the diff harness
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CellMismatch:
    """One cell where a replayed recording disagrees with a direct render."""

    x: int
    y: int
    expected_char: str
    got_char: str
    expected_sgr: str
    got_sgr: str


def replay_snapshots(
    source: str | Path,
    *,
    width: int | None = None,
    height: int | None = None,
) -> tuple[CastHeader, list[tuple[float, str]]]:
    """Replay a cast through a VirtualTerminal, snapshotting after each write.

    Returns ``(header, [(t, grid), ...])`` — one ``(timestamp, text grid)``
    snapshot per output event, each the cell grid a terminal would have shown
    at that instant (grids are copies, safe to keep). This is the
    FR-RECORD-05 harness entry point: feed an exported ``.cast`` in, get the
    grids out for diffing against directly rendered canvases.
    """
    header, events = read_cast(source)
    terminal = VirtualTerminal(width or header.width, height or header.height)
    snapshots: list[tuple[float, str]] = []
    for event in events:
        if event.kind in ("o", "r"):
            data = str(event.data)
            if data:
                terminal.feed(data.encode("utf-8", errors="surrogateescape"))
                snapshots.append((event.t, terminal.text_grid()))
        elif event.kind == "resize" and isinstance(event.data, dict):
            try:
                terminal.resize(int(event.data["width"]), int(event.data["height"]))  # type: ignore[arg-type]
            except (KeyError, TypeError, ValueError):
                pass
    return header, snapshots


def replay_terminal(source: str | Path) -> tuple[CastHeader, VirtualTerminal]:
    """Replay a cast and return the *live* terminal state after the last event.

    Use with :func:`diff_against` for the full cell-level (characters + SGR)
    regression gate; :func:`replay_snapshots` for per-instant grid copies.
    """
    header, events = read_cast(source)
    terminal = VirtualTerminal(header.width, header.height)
    for event in events:
        if event.kind in ("o", "r"):
            data = str(event.data)
            if data:
                terminal.feed(data.encode("utf-8", errors="surrogateescape"))
        elif event.kind == "resize" and isinstance(event.data, dict):
            try:
                terminal.resize(int(event.data["width"]), int(event.data["height"]))  # type: ignore[arg-type]
            except (KeyError, TypeError, ValueError):
                pass
    return header, terminal


def diff_against(terminal: VirtualTerminal, canvas: Canvas) -> list[CellMismatch]:
    """Diff a replayed :class:`VirtualTerminal` against a rendered Canvas.

    Every cell is compared on character *and* on the exact SGR parameters the
    canvas serializer emits for it (FR-RENDER-02 truecolor/256 included), so
    a color regression fails the gate, not just a glyph regression
    (FR-RECORD-05).
    """
    mismatches: list[CellMismatch] = []
    width = min(terminal.width, canvas.width)
    height = min(terminal.height, canvas.height)
    for y in range(height):
        for x in range(width):
            cell = canvas.get(x, y)
            expected_sgr = _expected_sgr(cell, canvas)
            got = terminal.cell(x, y)
            if got.char == cell.char and got.sgr_escape() == expected_sgr:
                continue
            mismatches.append(
                CellMismatch(
                    x=x,
                    y=y,
                    expected_char=cell.char,
                    got_char=got.char,
                    expected_sgr=expected_sgr,
                    got_sgr=got.sgr_escape(),
                )
            )
    return mismatches


def _expected_sgr(cell: Cell, canvas: Canvas) -> str:
    """The SGR escape the canvas serializer would emit for *cell*."""
    style = TextStyle(
        fg=cell.fg,
        bg=cell.bg,
        attrs=cell.attrs,
        truecolor=canvas.truecolor,
    )
    return style.sgr()


def iter_events(events: Iterable[CastEvent], kind: str) -> Iterable[CastEvent]:
    """Filter cast events by kind (helper for tooling and tests)."""
    return (event for event in events if event.kind == kind)
