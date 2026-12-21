"""Unit tests for the diagram postprocessing image helpers (field fixes).

d2/obabel/TeX export opaque white backgrounds that read as a white box on
dark slide styles; :func:`transparentize_background` flood-fills them to
alpha 0 (never a global chroma key), and :func:`invert_rgb` flips TeX's
black-on-white for dark slides.
"""

from __future__ import annotations

from tpres.canvas.image import (
    RasterImage,
    invert_rgb,
    levels,
    lift_dark_neutrals,
    transparentize_background,
    trim_transparent,
)


def _alpha(img: RasterImage, x: int, y: int) -> int:
    return img.pixels[(y * img.width + x) * 4 + 3]


def _white_border_image() -> RasterImage:
    """12x10 white field with a 4x2 blue block at (4,4)."""
    w, h = 12, 10
    px = bytearray()
    for y in range(h):
        for x in range(w):
            if 4 <= x < 8 and 4 <= y < 6:
                px += bytes([0, 0, 220, 255])
            else:
                px += bytes([255, 255, 255, 255])
    return RasterImage(width=w, height=h, pixels=bytes(px))


def _blue_ring_image() -> RasterImage:
    """6x6 blue ring around an enclosed white center."""
    w = h = 6
    px = bytearray()
    for y in range(h):
        for x in range(w):
            edge = x in (0, w - 1) or y in (0, h - 1)
            px += bytes([0, 0, 220, 255] if edge else [255, 255, 255, 255])
    return RasterImage(width=w, height=h, pixels=bytes(px))


class TestTransparentizeBackground:
    def test_white_corners_become_transparent(self) -> None:
        out = transparentize_background(_white_border_image())
        assert _alpha(out, 0, 0) == 0
        assert _alpha(out, out.width - 1, out.height - 1) == 0  # post-trim bounds

    def test_enclosed_white_survives(self) -> None:
        # The white center is not connected to a corner: flood-fill must not
        # eat it (a global chroma key would).
        out = transparentize_background(_blue_ring_image())
        assert _alpha(out, 2, 2) == 255  # enclosed white center kept
        assert _alpha(out, 0, 0) == 255  # blue ring kept

    def test_trims_to_content_with_margin(self) -> None:
        out = transparentize_background(_white_border_image())
        # Content block (4,4)-(8,6) plus the 2px trim margin.
        assert (out.width, out.height) == (8, 6)

    def test_dark_mode_floods_black(self) -> None:
        w = h = 6
        px = bytearray()
        for y in range(h):
            for x in range(w):
                if x == 2 and y == 2:
                    px += bytes([255, 255, 255, 255])  # white "ink"
                else:
                    px += bytes([0, 0, 0, 255])  # black background
        img = RasterImage(width=w, height=h, pixels=bytes(px))
        out = transparentize_background(img, dark=True)
        assert _alpha(out, 0, 0) == 0
        assert _alpha(out, 2, 2) == 255


class TestInvertRgb:
    def test_channels_inverted_alpha_preserved(self) -> None:
        img = RasterImage(width=2, height=1, pixels=bytes([10, 20, 30, 200, 200, 100, 50, 255]))
        out = invert_rgb(img)
        assert out.pixels[:3] == bytes([245, 235, 225])
        assert out.pixels[3] == 200


class TestTrimTransparent:
    def test_crops_fully_transparent_border(self) -> None:
        w = h = 8
        px = bytearray()
        for y in range(h):
            for x in range(w):
                if 3 <= x < 5 and 3 <= y < 5:
                    px += bytes([9, 9, 9, 255])
                else:
                    px += bytes([9, 9, 9, 0])  # transparent, rgb kept
        img = RasterImage(width=w, height=h, pixels=bytes(px))
        out = trim_transparent(img, margin=0)
        assert (out.width, out.height) == (2, 2)

    def test_fully_transparent_is_unchanged(self) -> None:
        img = RasterImage(width=4, height=4, pixels=bytes([1, 2, 3, 0] * 16))
        assert trim_transparent(img) is img


class TestLevels:
    def test_boosts_above_knee_toward_white(self) -> None:
        img = RasterImage(
            width=3,
            height=1,
            pixels=bytes([128, 150, 0, 255, 255, 255, 255, 255, 0, 0, 0, 255]),
        )
        out = levels(img, knee=150)
        assert out.pixels[0] == 217  # 128*255//150
        assert out.pixels[1] == 255
        assert out.pixels[8] == 0  # black background untouched


class TestLiftDarkNeutrals:
    def test_gray_label_whitens_colored_atom_kept(self) -> None:
        img = RasterImage(
            width=3,
            height=1,
            pixels=bytes(
                [
                    120,
                    120,
                    120,
                    255,  # gray label -> white
                    200,
                    30,
                    30,
                    255,  # CPK red -> kept
                    10,
                    10,
                    10,
                    0,  # transparent -> kept
                ]
            ),
        )
        out = lift_dark_neutrals(img)
        assert out.pixels[0:3] == bytes([255, 255, 255])
        assert out.pixels[4:7] == bytes([200, 30, 30])
        assert out.pixels[11] == 0  # transparent pixel untouched
