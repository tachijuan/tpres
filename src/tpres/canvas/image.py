"""Raster image model and the Pillow decode/scale pipeline (FR-RENDER-05).

A :class:`RasterImage` is raw RGBA pixels — the single currency between the
deck parser, the graphics protocol encoders (M5, FR-RENDER-03), and the M7
diagram plugins (FR-DIAGRAM-01: "plugins always return pixels"). Pillow does
all decode/scaling; a failing decode never crashes a presentation — it
degrades to the placeholder box (NFR-07).

Cell geometry: a terminal cell is assumed to be ``CELL_W_PX``×``CELL_H_PX``
pixels (a 1:2 aspect, the universal terminal-cell approximation). All
directive-driven sizing (``w=``/``h=``/``fit=``, FR-PARSE-05) is computed in
cells and converted to pixels here.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

from tpres.canvas.cell import RGB

# Terminal cell geometry assumption (FR-RENDER-05): cells are twice as tall
# as wide. Used to convert between cell rects and pixel sizes deterministically.
CELL_W_PX = 8
CELL_H_PX = 16


@dataclass(frozen=True)
class RasterImage:
    """An RGBA raster: *width*×*height* pixels, *pixels* row-major RGBA."""

    width: int
    height: int
    pixels: bytes  # width * height * 4 bytes, RGBA, row-major

    def __post_init__(self) -> None:
        expected = self.width * self.height * 4
        if self.width <= 0 or self.height <= 0:
            raise ValueError(f"image size must be positive, got {self.width}x{self.height}")
        if len(self.pixels) != expected:
            raise ValueError(f"pixel buffer is {len(self.pixels)} bytes, expected {expected}")

    def pixel(self, x: int, y: int) -> RGB:
        """Sample one pixel as RGB (out-of-bounds clamps to the edge)."""
        x = min(max(x, 0), self.width - 1)
        y = min(max(y, 0), self.height - 1)
        offset = (y * self.width + x) * 4
        return (self.pixels[offset], self.pixels[offset + 1], self.pixels[offset + 2])

    def cache_key(self) -> str:
        """Stable identity for the in-process decode cache."""
        digest = hashlib.sha256(self.pixels).hexdigest()[:16]
        return f"{self.width}x{self.height}:{digest}"


def load_raster(path: Path) -> RasterImage | None:
    """Decode an image file to RGBA via Pillow; ``None`` when undecodable.

    FR-RENDER-05: images are decoded with Pillow. NFR-07: a missing or broken
    file degrades gracefully (the caller draws the placeholder box) — this
    never raises for I/O or format problems.
    """
    try:
        from PIL import Image
    except ImportError:  # pragma: no cover — pillow is a core dependency (NFR-01)
        return None
    try:
        with Image.open(path) as img:
            img = img.convert("RGBA")
            return RasterImage(
                width=img.width,
                height=img.height,
                pixels=img.tobytes("raw", "RGBA"),
            )
    except (OSError, ValueError, KeyError):
        return None


def scale_raster(img: RasterImage, width: int, height: int) -> RasterImage:
    """Scale *img* to *width*×*height* pixels (Pillow, deterministic).

    Downscaling uses Lanczos (photo quality); upscaling uses nearest-neighbour
    (crisp, and cheap for the small half-block sampling grid).
    """
    width = max(1, width)
    height = max(1, height)
    if (img.width, img.height) == (width, height):
        return img
    from PIL import Image

    source = Image.frombytes("RGBA", (img.width, img.height), img.pixels)
    resample = (
        Image.Resampling.LANCZOS
        if (width, height) <= (img.width, img.height)
        else (Image.Resampling.NEAREST)
    )
    scaled = source.resize((width, height), resample)
    return RasterImage(width=width, height=height, pixels=scaled.tobytes("raw", "RGBA"))


def crop_raster(img: RasterImage, x0: int, y0: int, width: int, height: int) -> RasterImage:
    """Center-crop helper: keep the *width*×*height* window at (*x0*, *y0*).

    Used by ``fit=cover`` (FR-RENDER-05): scale up, then crop the overflow.
    """
    x0 = min(max(x0, 0), max(img.width - width, 0))
    y0 = min(max(y0, 0), max(img.height - height, 0))
    width = min(width, img.width - x0)
    height = min(height, img.height - y0)
    out = bytearray()
    for row in range(y0, y0 + height):
        start = (row * img.width + x0) * 4
        out += img.pixels[start : start + width * 4]
    return RasterImage(width=width, height=height, pixels=bytes(out))


def composite_opacity(img: RasterImage, opacity: float, base: RGB) -> RasterImage:
    """Bake *opacity* into *img* by blending every pixel over *base*.

    Used for the protocol encode path (sixel/iterm2 cannot blend payload
    alpha portably) and for half-block rasterization, so a fading image looks
    identical on every path (FR-RENDER-03, FR-ANIM-03 opacity).
    """
    if opacity >= 1.0:
        return img
    opacity = min(max(opacity, 0.0), 1.0)
    out = bytearray(len(img.pixels))
    src = img.pixels
    for offset in range(0, len(src), 4):
        alpha = src[offset + 3] / 255.0
        weight = alpha * opacity
        for channel in range(3):
            out[offset + channel] = round(
                base[channel] * (1.0 - weight) + src[offset + channel] * weight
            )
        out[offset + 3] = 255
    return RasterImage(width=img.width, height=img.height, pixels=bytes(out))


@dataclass(frozen=True)
class ImageBlit:
    """A stored image reference on a canvas (ARCH §3 ``blit_image``).

    The canvas keeps the reference so the frame serializer can emit a
    protocol payload (iterm2/kitty/sixel, FR-RENDER-03) at the blit rect;
    *base* is the background the payload's alpha/opacity composites over.
    """

    image: RasterImage
    x: int
    y: int
    w: int
    h: int
    base: RGB


@dataclass(frozen=True)
class CellPlacement:
    """Where a scaled image lands: a cell rect plus the pixels to display."""

    x: int
    y: int
    w: int
    h: int
    image: RasterImage  # already scaled to w*CELL_W_PX × h*CELL_H_PX


def fit_cells(
    img_w: int,
    img_h: int,
    box_w: int,
    box_h: int,
    fit: str,
) -> tuple[int, int, int, int]:
    """Compute the destination cell rect for an image of *img_w*×*img_h* px.

    Returns ``(offset_x, offset_y, w_cells, h_cells)`` positioning the image
    inside a ``box_w``×``box_h`` cell box (FR-RENDER-05):

    - ``contain``: aspect preserved (cell aspect 1:2), largest fit, centered;
    - ``cover``: aspect preserved, smallest fill, center-cropped overflow;
    - ``stretch``: exactly the box, aspect ignored.

    The returned rect is always ≥1 cell and inside the box; the caller crops
    *cover* overflow when rasterizing.
    """
    box_w = max(box_w, 1)
    box_h = max(box_h, 1)
    box_px_w = box_w * CELL_W_PX
    box_px_h = box_h * CELL_H_PX
    if fit == "stretch":
        return 0, 0, box_w, box_h
    scale_fit = min if fit == "contain" else max
    scale = scale_fit(box_px_w / img_w, box_px_h / img_h)
    disp_w = max(1, round(img_w * scale))
    disp_h = max(1, round(img_h * scale))
    w_cells = max(1, min(box_w, round(disp_w / CELL_W_PX)))
    h_cells = max(1, min(box_h, round(disp_h / CELL_H_PX)))
    offset_x = (box_w - w_cells) // 2
    offset_y = (box_h - h_cells) // 2
    return offset_x, offset_y, w_cells, h_cells


class ImageCache:
    """In-process decode cache keyed by path + mtime (FR-RENDER-05).

    Keeps repeat renders of one deck cheap; ``--watch`` reloads (M9,
    FR-EDIT-04) see file changes through the mtime component.
    """

    def __init__(self) -> None:
        self._cache: dict[str, RasterImage | None] = {}

    def get(self, path: Path) -> RasterImage | None:
        key = self._key(path)
        if key not in self._cache:
            self._cache[key] = load_raster(path)
        return self._cache[key]

    def clear(self) -> None:
        self._cache.clear()

    @staticmethod
    def _key(path: Path) -> str:
        try:
            stat = path.stat()
            return f"{path}:{stat.st_mtime_ns}:{stat.st_size}"
        except OSError:
            return f"{path}:missing"


def invert_rgb(img: RasterImage) -> RasterImage:
    """Invert every RGB channel (alpha preserved).

    Used to turn TeX's black-on-white output into light-on-dark for the
    dark slide styles before :func:`transparentize_background` removes the
    (now black) background.
    """
    out = bytearray(img.pixels)
    for i in range(0, len(out), 4):
        out[i] = 255 - out[i]
        out[i + 1] = 255 - out[i + 1]
        out[i + 2] = 255 - out[i + 2]
    return RasterImage(width=img.width, height=img.height, pixels=bytes(out))


def trim_transparent(img: RasterImage, margin: int = 2) -> RasterImage:
    """Crop fully transparent border rows/cols, keeping *margin* px around content."""
    from PIL import Image

    im = Image.frombytes("RGBA", (img.width, img.height), img.pixels)
    bbox = im.getchannel("A").getbbox()
    if bbox is None:
        return img
    x0, y0, x1, y1 = bbox
    x0, y0 = max(0, x0 - margin), max(0, y0 - margin)
    x1, y1 = min(img.width, x1 + margin), min(img.height, y1 + margin)
    cropped = im.crop((x0, y0, x1, y1))
    return RasterImage(width=cropped.width, height=cropped.height, pixels=cropped.tobytes())


def transparentize_background(
    img: RasterImage, *, dark: bool = False, tolerance: int = 15
) -> RasterImage:
    """Flood-fill the background from the four corners to alpha 0, then trim.

    Background pixels are fully transparent or (opaque and) near-white
    (*dark=False* — the common case for d2/obabel/TeX exports) or near-black
    (*dark=True*, e.g. after :func:`invert_rgb`). Flood-fill — not a global
    chroma key — so white strokes *inside* the diagram survive.
    """
    from collections import deque

    from PIL import Image

    im = Image.frombytes("RGBA", (img.width, img.height), img.pixels)
    w, h = im.size
    px = im.load()

    def is_bg(x: int, y: int) -> bool:
        r, g, b, a = px[x, y]
        if a <= 8:
            return True
        if a < 248:
            return False
        return max(r, g, b) <= tolerance if dark else min(r, g, b) >= 255 - tolerance

    seen = bytearray(w * h)
    queue: deque[tuple[int, int]] = deque()
    for sx, sy in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)):
        if is_bg(sx, sy):
            seen[sy * w + sx] = 1
            queue.append((sx, sy))
    while queue:
        x, y = queue.popleft()
        for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if 0 <= nx < w and 0 <= ny < h and not seen[ny * w + nx] and is_bg(nx, ny):
                seen[ny * w + nx] = 1
                queue.append((nx, ny))
    out = bytearray(img.pixels)
    for i in range(w * h):
        if seen[i]:
            out[i * 4 + 3] = 0
    return trim_transparent(RasterImage(width=w, height=h, pixels=bytes(out)))


def levels(img: RasterImage, knee: int = 150) -> RasterImage:
    """Brighten every channel at or above *knee* toward full white.

    Rescues anti-aliased mid-tones (TeX strokes at terminal scale render as
    gray mush) while leaving the black background at black.
    """
    out = bytearray(img.pixels)
    for i in range(0, len(out), 4):
        out[i] = min(255, out[i] * 255 // knee)
        out[i + 1] = min(255, out[i + 1] * 255 // knee)
        out[i + 2] = min(255, out[i + 2] * 255 // knee)
    return RasterImage(width=img.width, height=img.height, pixels=bytes(out))


def lift_dark_neutrals(img: RasterImage, max_luma: int = 140, max_sat: int = 50) -> RasterImage:
    """Whiten opaque near-neutral dark pixels (black/gray atom labels).

    Colored elements (CPK reds, blues) keep their hue; this only rescues the
    monochrome labels that vanish on dark slide backgrounds.
    """
    out = bytearray(img.pixels)
    for i in range(0, len(out), 4):
        r, g, b, a = out[i], out[i + 1], out[i + 2], out[i + 3]
        hi = max(r, g, b)
        lo = min(r, g, b)
        if a > 248 and hi <= max_luma and hi - lo <= max_sat:
            out[i] = out[i + 1] = out[i + 2] = 255
    return RasterImage(width=img.width, height=img.height, pixels=bytes(out))
