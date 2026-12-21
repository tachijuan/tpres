"""Cell and text-style primitives for the cell canvas (FR-RENDER-01,02).

A :class:`Cell` is one terminal cell: a character plus foreground, background,
and attribute state. Colors are truecolor RGB; SGR encoding degrades to
256-color only when the terminal reports no truecolor support (M5, FR-RENDER-02).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntFlag

RGB = tuple[int, int, int]


class Attrs(IntFlag):
    """SGR character attributes."""

    NONE = 0
    BOLD = 1
    FAINT = 2
    ITALIC = 4
    UNDERLINE = 8
    REVERSE = 64


@dataclass(frozen=True)
class TextStyle:
    """Character style for canvas blits.

    ``fg=None``/``bg=None`` mean terminal default. ``truecolor=False`` encodes
    colors as 256-color approximations (FR-RENDER-02 degrade path).
    """

    fg: RGB | None = None
    bg: RGB | None = None
    attrs: Attrs = Attrs.NONE
    truecolor: bool = True

    def sgr(self) -> str:
        """Encode this style as an SGR escape sequence (always includes reset)."""
        codes: list[str] = ["0"]
        if self.attrs & Attrs.BOLD:
            codes.append("1")
        if self.attrs & Attrs.FAINT:
            codes.append("2")
        if self.attrs & Attrs.ITALIC:
            codes.append("3")
        if self.attrs & Attrs.UNDERLINE:
            codes.append("4")
        if self.attrs & Attrs.REVERSE:
            codes.append("7")
        if self.fg is not None:
            codes.append(_color_code(self.fg, foreground=True, truecolor=self.truecolor))
        if self.bg is not None:
            codes.append(_color_code(self.bg, foreground=False, truecolor=self.truecolor))
        return "\x1b[" + ";".join(codes) + "m"


def _color_code(color: RGB, foreground: bool, truecolor: bool) -> str:
    r, g, b = color
    if truecolor:
        base = "38" if foreground else "48"
        return f"{base};2;{r};{g};{b}"
    return f"{'3' if foreground else '4'}8;5;{_rgb_to_256(r, g, b)}"


def _rgb_to_256(r: int, g: int, b: int) -> int:
    """Map RGB to the xterm 6x6x6 + grayscale cube (indices 16..231)."""
    if abs(r - g) < 8 and abs(g - b) < 8 and abs(r - b) < 8:
        gray = (r + g + b) // 3
        if gray < 8:
            return 16  # falls back to cube corner; grayscale ramp omitted
        return 232 + min(23, (gray - 3) // 10)
    ri = _cube_index(r)
    gi = _cube_index(g)
    bi = _cube_index(b)
    return 16 + 36 * ri + 6 * gi + bi


def _cube_index(channel: int) -> int:
    if channel < 48:
        return 0
    return min(5, round((channel - 35) / 40))


def blend(dst: RGB | None, src: RGB, opacity: float, base: RGB) -> RGB:
    """Blend *src* over *dst* (or *base* when dst is None) by *opacity*."""
    if opacity >= 1.0:
        return src
    if opacity <= 0.0:
        return dst if dst is not None else base
    effective = dst if dst is not None else base
    return tuple(round(effective[c] * (1.0 - opacity) + src[c] * opacity) for c in range(3))  # type: ignore[return-value]


@dataclass(frozen=True)
class Cell:
    """One terminal cell."""

    char: str = " "
    fg: RGB | None = None
    bg: RGB | None = None
    attrs: Attrs = Attrs.NONE

    def style(self) -> TextStyle:
        return TextStyle(fg=self.fg, bg=self.bg, attrs=self.attrs)

    def equals(self, other: Cell) -> bool:
        return (
            self.char == other.char
            and self.fg == other.fg
            and self.bg == other.bg
            and self.attrs == other.attrs
        )


BLANK = Cell()
