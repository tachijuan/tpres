"""Sixel graphics protocol encoder (FR-RENDER-03).

Emits a classic sixel raster inside a DCS::

    ESC P q  ESC " q  <color registers> <band data>  ESC \\

- Color registers: ``#n;2;R;G;B`` (truecolor specifiers, FR-RENDER-02).
  Images with more than 256 distinct colors are quantized to a deterministic
  6×6×6 color cube so the payload stays bounded.
- Band data: six pixel rows per band; each row is ``#n;<run>;...`` with
  run lengths encoded as ``chr(63 + count)`` (the sixel convention), rows
  terminated by ``$`` (DEC's row advance; ``~`` would collide with a 63-pixel
  run character).
- The image is emitted at its natural pixel size; the canvas serializer
  places the cursor first (FR-RENDER-05: tpres owns sizing).

Alpha is pre-composited over the slide background by the caller
(:func:`~tpres.canvas.image.composite_opacity`), so the encoder only sees
opaque RGBA.
"""

from __future__ import annotations

from tpres.canvas.cell import RGB
from tpres.canvas.image import RasterImage

DCS_START = '\x1bPq\x1b"q'  # DCS q + DECSIXEL private mode
ST = "\x1b\\"
_MAX_COLORS = 256
_BAND_ROWS = 6
_MAX_RUN = 192  # chr(63 + 192) = chr(255): the widest single-byte run char


def encode(img: RasterImage, base: RGB = (0, 0, 0)) -> bytes:
    """Encode *img* as a sixel raster at its natural pixel size."""
    palette, indexed = _quantize(img, base)
    out = bytearray(DCS_START.encode("ascii"))
    for index, color in enumerate(palette):
        out += f"#{index};2;{color[0]};{color[1]};{color[2]}".encode("ascii")
    width = img.width
    for band_start in range(0, img.height, _BAND_ROWS):
        band_end = min(band_start + _BAND_ROWS, img.height)
        for y in range(band_start, band_end):
            row = indexed[y * width : (y + 1) * width]
            out += _encode_row(row)
            out += b"$"  # DEC sixel row advance
        # Bands are implicitly delimited by the $-terminated rows above.
    out += ST.encode("ascii")
    return bytes(out)


def _encode_row(row: list[int]) -> bytes:
    """One sixel row: ``#n;<run>`` over consecutive same-color runs.

    Run lengths cap at :data:`_MAX_RUN` so ``chr(63 + count)`` stays a single
    byte (the sixel run character is one byte wide).
    """
    if not row:
        return b""
    out = bytearray()
    current = row[0]
    count = 1
    for value in row[1:]:
        if value == current and count < _MAX_RUN:
            count += 1
            continue
        out += f"#{current};".encode("ascii")
        out += bytes([63 + count])
        current = value
        count = 1
    out += f"#{current};".encode("ascii")
    out += bytes([63 + count])
    return bytes(out)


def _quantize(img: RasterImage, base: RGB) -> tuple[list[RGB], list[int]]:
    """Map the image to at most 256 palette entries (deterministic).

    Exact colors are kept when the image uses ≤256 of them (register order =
    first appearance); otherwise every pixel snaps to the nearest color of a
    fixed 6×6×6 cube, which keeps encoding cheap and output stable (NFR-05).
    """
    pixels = img.pixels
    colors: list[RGB] = []
    index_of: dict[RGB, int] = {}
    for offset in range(0, len(pixels), 4):
        alpha = pixels[offset + 3] / 255.0
        color = tuple(round(base[c] * (1.0 - alpha) + pixels[offset + c] * alpha) for c in range(3))  # type: ignore[assignment]
        if color not in index_of:
            if len(colors) < _MAX_COLORS:
                index_of[color] = len(colors)
                colors.append(color)  # type: ignore[arg-type]
            else:
                index_of[color] = -1  # marker: needs cube quantization
    if -1 not in index_of.values():
        indexed = [index_of[_rgb(pixels, offset, base)] for offset in range(0, len(pixels), 4)]
        return colors, indexed
    cube = _cube_palette()
    cube_index = {color: i for i, color in enumerate(cube)}
    indexed = []
    for offset in range(0, len(pixels), 4):
        color = _rgb(pixels, offset, base)
        nearest = min(cube, key=lambda candidate: _distance(candidate, color))
        indexed.append(cube_index[nearest])
    return cube, indexed


def _rgb(pixels: bytes, offset: int, base: RGB) -> RGB:
    alpha = pixels[offset + 3] / 255.0
    return tuple(
        round(base[c] * (1.0 - alpha) + pixels[offset + c] * alpha)
        for c in range(3)  # type: ignore[return-value]
    )


def _cube_palette() -> list[RGB]:
    """Deterministic 6×6×6 color cube (levels 0, 51, 102, 153, 204, 255)."""
    levels = (0, 51, 102, 153, 204, 255)
    return [(r, g, b) for r in levels for g in levels for b in levels]


def _distance(a: RGB, b: RGB) -> int:
    return (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2
