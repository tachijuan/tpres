"""Raw-mode terminal input and VT key-sequence decoder (FR-NAV-01, ARCH §1).

The decoder is pure and incremental: :meth:`KeyDecoder.feed` accepts arbitrary
byte chunks (including sequences split across reads) and emits canonical key
names. :meth:`KeyDecoder.flush` resolves a trailing bare ``ESC`` as ``esc``.
:class:`RawInput` wraps termios raw mode for the live session loop.

Mouse reporting (M10 ink, FR-ANIM-07) uses the SGR extended protocol
(``CSI < b;x;y M/m``, mode 1006) with any-motion tracking (1003), decoded
into :class:`MouseEvent` payloads on ``name == "mouse"`` key events.
:data:`MOUSE_ON` / :data:`MOUSE_OFF` are the mode sequences the live session
writes on terminal entry/exit.
"""

from __future__ import annotations

import os
import select
import sys
import termios
import tty
from dataclasses import dataclass


@dataclass(frozen=True)
class MouseEvent:
    """One decoded mouse report (SGR extended mode, 1006).

    Coordinates are 1-based terminal cells, matching the wire protocol; the
    session converts to canvas space. ``press`` is False only for releases —
    motion reports carry ``press=True`` with ``motion=True`` and the button
    bits of the held buttons (0 when hovering, mode 1003).
    """

    button: int  # 0 left, 1 middle, 2 right, 3/4 wheel (SGR low bits)
    x: int  # 1-based column
    y: int  # 1-based row
    press: bool
    motion: bool


@dataclass(frozen=True)
class KeyEvent:
    """A decoded key press (or mouse report; see :class:`MouseEvent`)."""

    name: str  # canonical keymap name: "n", "enter", "right", "ctrl+l", "1", ...
    text: str = ""  # printable character payload, when any
    mouse: MouseEvent | None = None  # set when name == "mouse"


# Mouse-reporting mode sequences for the live session (FR-ANIM-07): 1003
# any-motion + 1006 SGR extended coordinates.
MOUSE_ON = "\x1b[?1003h\x1b[?1006h"
MOUSE_OFF = "\x1b[?1003l\x1b[?1006l"


# CSI/SS3 sequences → canonical names.
_CSI_MAP = {"A": "up", "B": "down", "C": "right", "D": "left", "H": "home", "F": "end"}
_TILDE_MAP = {
    "1": "home",
    "2": "insert",
    "3": "delete",
    "4": "end",
    "5": "pgup",
    "6": "pgdn",
    "7": "home",
    "8": "end",
    "11": "f1",
    "12": "f2",
    "13": "f3",
    "14": "f4",
    "15": "f5",
    "17": "f6",
    "18": "f7",
    "19": "f8",
    "20": "f9",
    "21": "f10",
    "23": "f11",
    "24": "f12",
}
_SS3_MAP = {"P": "f1", "Q": "f2", "R": "f3", "S": "f4", "H": "home", "F": "end"}

_CONTROL_MAP = {
    b"\r": "enter",
    b"\n": "enter",
    b"\t": "tab",
    b"\x7f": "backspace",  # DEL is Backspace; \x08 is Ctrl+H (FR-NAV table)
}

_INCOMPLETE = object()  # sentinel: need more bytes


def _utf8_sequence_length(byte: int) -> int:
    if byte < 0xC0:
        return 1
    if byte < 0xE0:
        return 2
    if byte < 0xF0:
        return 3
    return 4


class KeyDecoder:
    """Incremental VT parser: bytes in, canonical key events out."""

    def __init__(self) -> None:
        self._buf = bytearray()

    @property
    def pending(self) -> int:
        """Number of buffered bytes not yet resolved to events."""
        return len(self._buf)

    def feed(self, data: bytes) -> list[KeyEvent]:
        """Decode as much of *data* as is unambiguous; buffer the rest."""
        return self._pump(data, force=False)

    def flush(self) -> list[KeyEvent]:
        """Resolve whatever remains: a trailing lone ``ESC`` becomes ``esc``."""
        return self._pump(b"", force=True)

    # -- internals ---------------------------------------------------------

    def _pump(self, data: bytes, force: bool) -> list[KeyEvent]:
        events: list[KeyEvent] = []
        self._buf.extend(data)
        while self._buf:
            result = self._decode_one(force=force)
            if result is _INCOMPLETE:
                if not force:
                    break
                # Force mode on a stuck sequence: drop the whole buffer.
                self._buf.clear()
                break
            event, consumed = result
            if consumed <= 0:
                consumed = 1
            if event is not None:
                events.append(event)
            self._buf = self._buf[consumed:]
        return events

    def _decode_one(self, force: bool) -> object:
        """Decode one event. Returns ``_INCOMPLETE`` or ``(event, consumed)``."""
        buf = self._buf
        first = buf[0]
        if first == 0x1B:
            return self._decode_escape(force)
        if first < 0x20 or first == 0x7F:
            raw = bytes(buf[:1])
            if raw in _CONTROL_MAP:
                return KeyEvent(_CONTROL_MAP[raw]), 1
            if first < 0x20 and 1 <= first <= 26:
                return KeyEvent(f"ctrl+{chr(first + 96)}"), 1
            return _INCOMPLETE if not force else (None, 1)
        if first < 0x80:
            ch = chr(first)
            if ch.isprintable() and ch != " ":
                return KeyEvent(ch, text=ch), 1
            if ch == " ":
                return KeyEvent("space", text=" "), 1
            return _INCOMPLETE if not force else (None, 1)
        # Multibyte UTF-8.
        needed = _utf8_sequence_length(first)
        if len(buf) < needed:
            return _INCOMPLETE
        try:
            text = bytes(buf[:needed]).decode("utf-8")
        except UnicodeDecodeError:
            return _INCOMPLETE if not force else (None, 1)
        return KeyEvent(text, text=text), needed

    def _decode_escape(self, force: bool) -> tuple[object, ...]:
        buf = self._buf
        if len(buf) == 1:
            if force:
                return KeyEvent("esc"), 1
            return _INCOMPLETE
        second = buf[1]
        if second == 0x1B:  # ESC ESC → one esc; the rest reprocesses next round
            return KeyEvent("esc"), 1
        if second == 0x50:  # DCS (Device Control String) — tmux passthrough or graphics
            return self._decode_dcs(force)
        if second == 0x5B:  # CSI
            return self._decode_csi(force)
        if second == 0x5D:  # OSC (Operating System Command)
            return self._decode_osc(force)
        if second == 0x4F:  # SS3
            if len(buf) < 3:
                return _INCOMPLETE
            name = _SS3_MAP.get(chr(buf[2]))
            if name is None:
                return (None, 3) if force else _INCOMPLETE
            return KeyEvent(name), 3
        # Alt+key: ESC <char>.
        try:
            ch = bytes(buf[1:2]).decode("utf-8")
        except UnicodeDecodeError:
            return _INCOMPLETE
        return KeyEvent(f"alt-{ch}", text=ch), 2

    def _decode_dcs(self, force: bool) -> tuple[object, ...]:
        """Decode a DCS sequence (ESC P ... ESC \\) — tmux passthrough, sixel, etc."""
        buf = self._buf
        # Look for the ST terminator (ESC \)
        for i in range(2, len(buf)):
            if buf[i] == 0x1B and i + 1 < len(buf) and buf[i + 1] == 0x5C:
                # Found ST at positions i, i+1; consume through i+1
                return KeyEvent("dcs"), i + 2
            if not (0x20 <= buf[i] <= 0x7E) and buf[i] not in (0x0A, 0x0D, 0x09):
                # Non-printable control char (not ST yet) — incomplete
                if force:
                    return KeyEvent("dcs"), len(buf)
                return _INCOMPLETE
        if force:
            return None, len(buf)
        return _INCOMPLETE

    def _decode_osc(self, force: bool) -> tuple[object, ...]:
        """Decode an OSC sequence (ESC ] ... BEL or ESC \\) — iTerm2 images, titles, etc."""
        buf = self._buf
        for i in range(2, len(buf)):
            if buf[i] == 0x07:  # BEL terminator
                return KeyEvent("osc"), i + 1
            if buf[i] == 0x1B and i + 1 < len(buf) and buf[i + 1] == 0x5C:  # ST terminator
                return KeyEvent("osc"), i + 2
        if force:
            return None, len(buf)
        return _INCOMPLETE

    def _decode_csi(self, force: bool) -> tuple[object, ...]:
        buf = self._buf
        for end in range(2, len(buf)):
            final = buf[end]
            if 0x40 <= final <= 0x7E:
                params = bytes(buf[2:end]).decode("ascii", errors="replace")
                if final in (0x4D, 0x6D) and params.startswith("<"):  # 'M' / 'm'
                    # SGR extended mouse report (mode 1006, FR-ANIM-07).
                    mouse = _parse_sgr_mouse(params[1:], press=final == 0x4D)  # 'M'
                    if mouse is not None:
                        return KeyEvent("mouse", mouse=mouse), end + 1
                return self._classify_csi(params, chr(final)), end + 1
            if not (0x30 <= final <= 0x3F):
                return (None, end + 1) if force else _INCOMPLETE
        if force:
            return None, len(buf)
        return _INCOMPLETE

    @staticmethod
    def _classify_csi(params: str, final: str) -> KeyEvent:
        if final == "~":
            base = params.split(";")[0]
            return KeyEvent(_TILDE_MAP.get(base, f"csi-{params}~"))
        if final in _CSI_MAP:
            return KeyEvent(_CSI_MAP[final])
        return KeyEvent(f"csi-{params}{final}")


def _parse_sgr_mouse(body: str, press: bool) -> MouseEvent | None:
    """Parse ``b;x;y`` of an SGR mouse report; None when malformed.

    Button-code bits (SGR/1006): low 3 bits select the button (0 left,
    1 middle, 2 right, 3/4 wheel), bit 5 marks motion reports.
    """
    parts = body.split(";")
    if len(parts) != 3:
        return None
    try:
        code, x, y = (int(part) for part in parts)
    except ValueError:
        return None
    return MouseEvent(
        button=code & 7,
        x=x,
        y=y,
        press=press,
        motion=bool(code & 32),
    )


class RawInput:
    """termios raw-mode stdin reader (FR-NAV-01). Used by the live session."""

    def __init__(self, stream=None) -> None:
        self._stream = stream or sys.stdin.buffer
        self._fd = self._stream.fileno()
        self._saved: list[object] | None = None

    def __enter__(self) -> RawInput:
        if os.isatty(self._fd):
            self._saved = termios.tcgetattr(self._fd)
            tty.setraw(self._fd)
        return self

    def __exit__(self, *exc: object) -> None:
        if self._saved is not None:
            termios.tcsetattr(self._fd, termios.TCSADRAIN, self._saved)
            self._saved = None

    def read(self, timeout: float = 0.05) -> bytes:
        """Read available bytes, waiting up to *timeout* seconds."""
        ready, _, _ = select.select([self._fd], [], [], timeout)
        if not ready:
            return b""
        try:
            return os.read(self._fd, 4096)
        except OSError:
            return b""
