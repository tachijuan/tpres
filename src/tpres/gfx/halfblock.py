"""Half-block truecolor rasterization (FR-RENDER-03).

The CI-tested default path: every protocol degrade chain ends here, and the
half-block path works in *any* truecolor terminal. Each terminal cell shows
two pixel rows via the half-block glyphs ``▀`` (upper half), ``▄`` (lower
half), and ``█`` (both halves), with the pixel colors as truecolor fg/bg.

Output is plain canvas cells — no escape-sequence payloads — so canvas
diffing, morph tweening (FR-ANIM-04 image box tweens), and opacity fades all
work unchanged.
"""

from __future__ import annotations

from tpres.canvas.cell import RGB, Cell
from tpres.canvas.image import RasterImage, composite_opacity, scale_raster

# Half-block glyphs (FR-RENDER-03).
UPPER = "▀"
LOWER = "▄"
FULL = "█"


def rasterize_halfblock(
    img: RasterImage,
    w_cells: int,
    h_cells: int,
    base: RGB | None = None,
    opacity: float = 1.0,
) -> list[list[Cell]]:
    """Rasterize *img* into ``w_cells``×``h_cells`` half-block cells.

    The image is resampled to ``w_cells``×``(2*h_cells)`` pixels first (one
    sample per half-cell row), alpha is composited over *base* (the slide
    background), and *opacity* fades the result toward *base* (FR-ANIM-03
    entrance fades apply identically to images and text).

    Cells carry truecolor RGB; the canvas serializer degrades them to
    256 colors at SGR-encode time when the terminal reports none
    (FR-RENDER-02).
    """
    base_rgb = base if base is not None else (0, 0, 0)
    sampled = scale_raster(img, w_cells, h_cells * 2)
    if opacity < 1.0:
        sampled = composite_opacity(sampled, opacity, base_rgb)
    rows: list[list[Cell]] = []
    for cell_y in range(h_cells):
        row: list[Cell] = []
        for cell_x in range(w_cells):
            top = _composite(sampled, cell_x, cell_y * 2, base_rgb)
            bottom = _composite(sampled, cell_x, cell_y * 2 + 1, base_rgb)
            row.append(_halfblock_cell(top, bottom))
        rows.append(row)
    return rows


def _composite(img: RasterImage, x: int, y: int, base: RGB) -> RGB:
    """Sample one pixel, alpha-composited over *base*."""
    offset = (y * img.width + x) * 4
    pixels = img.pixels
    alpha = pixels[offset + 3] / 255.0
    if alpha >= 1.0:
        return (pixels[offset], pixels[offset + 1], pixels[offset + 2])
    return tuple(
        round(base[c] * (1.0 - alpha) + pixels[offset + c] * alpha)
        for c in range(3)  # type: ignore[return-value]
    )


def _halfblock_cell(top: RGB, bottom: RGB) -> Cell:
    """One cell from two pixel-row colors (FR-RENDER-03 half-block glyphs).

    Deterministic encoding: ``█`` when both halves share a color, blank when
    both are black, otherwise ``▀`` with the top color as fg and the bottom
    color as bg. (``▄`` is the mirror encoding; ``▀`` keeps fg/bg stable for
    goldens.)
    """
    if top == bottom:
        return Cell(char=FULL, fg=top, bg=bottom)
    if top == (0, 0, 0) and bottom == (0, 0, 0):
        return Cell(char=" ", fg=None, bg=None)
    return Cell(char=UPPER, fg=top, bg=bottom)
