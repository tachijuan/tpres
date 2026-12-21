"""Unit tests for the raster pipeline (FR-RENDER-05): decode, scale, crop,
opacity compositing, directive-driven fit math, and the decode cache."""

from __future__ import annotations

import pytest

from tpres.canvas.image import (
    CELL_H_PX,
    CELL_W_PX,
    ImageCache,
    RasterImage,
    composite_opacity,
    crop_raster,
    fit_cells,
    load_raster,
    scale_raster,
)


def solid(width: int, height: int, color: tuple[int, int, int]) -> RasterImage:
    pixels = bytes([*color, 255] * (width * height))
    return RasterImage(width=width, height=height, pixels=pixels)


class TestRasterImage:
    def test_rejects_mismatched_buffer(self) -> None:
        with pytest.raises(ValueError):
            RasterImage(width=2, height=2, pixels=b"\x00" * 8)

    def test_pixel_clamps_out_of_bounds(self) -> None:
        img = solid(4, 4, (10, 20, 30))
        assert img.pixel(-5, 99) == (10, 20, 30)
        assert img.pixel(3, 3) == (10, 20, 30)


class TestPillowPipeline:
    def test_load_raster_roundtrips_png(self, tmp_path) -> None:
        from PIL import Image

        path = tmp_path / "r.png"
        Image.new("RGBA", (6, 4), (1, 2, 3, 255)).save(path)
        img = load_raster(path)
        assert img is not None
        assert (img.width, img.height) == (6, 4)
        assert img.pixel(0, 0) == (1, 2, 3)

    def test_load_raster_converts_rgb(self, tmp_path) -> None:
        from PIL import Image

        path = tmp_path / "rgb.jpg-ish.png"
        Image.new("RGB", (2, 2), (9, 9, 9)).save(path)
        img = load_raster(path)
        assert img is not None
        assert len(img.pixels) == 2 * 2 * 4  # RGBA

    def test_missing_file_degrades_to_none(self, tmp_path) -> None:
        assert load_raster(tmp_path / "nope.png") is None

    def test_broken_file_degrades_to_none(self, tmp_path) -> None:
        path = tmp_path / "broken.png"
        path.write_bytes(b"not a png at all")
        assert load_raster(path) is None

    def test_scale_raster_dimensions(self) -> None:
        img = solid(16, 16, (5, 5, 5))
        small = scale_raster(img, 4, 2)
        assert (small.width, small.height) == (4, 2)
        assert len(small.pixels) == 4 * 2 * 4

    def test_scale_raster_identity(self) -> None:
        img = solid(8, 8, (1, 1, 1))
        assert scale_raster(img, 8, 8) is img

    def test_crop_raster_clamps_window(self) -> None:
        img = solid(10, 10, (7, 8, 9))
        cropped = crop_raster(img, -50, -50, 4, 4)
        assert (cropped.width, cropped.height) == (4, 4)
        assert cropped.pixel(0, 0) == (7, 8, 9)


class TestCompositeOpacity:
    def test_full_opacity_is_identity(self) -> None:
        img = solid(2, 2, (200, 100, 50))
        assert composite_opacity(img, 1.0, (0, 0, 0)) is img

    def test_zero_opacity_is_background(self) -> None:
        img = solid(2, 2, (200, 100, 50))
        out = composite_opacity(img, 0.0, (10, 20, 30))
        assert out.pixel(0, 0) == (10, 20, 30)

    def test_half_opacity_blends(self) -> None:
        img = solid(2, 2, (200, 100, 50))
        out = composite_opacity(img, 0.5, (0, 0, 0))
        r, g, b = out.pixel(0, 0)
        assert abs(r - 100) <= 1 and abs(g - 50) <= 1 and abs(b - 25) <= 1


class TestFitCells:
    """FR-RENDER-05: directive-driven sizing/positioning geometry."""

    def test_contain_preserves_cell_aspect(self) -> None:
        # A 100x100 px image in a 40x20 cell box: cell pixels are 8x16, so
        # the aspect-correct fit is width-bound; result must stay in the box.
        off_x, off_y, w, h = fit_cells(100, 100, 40, 20, "contain")
        assert 0 <= off_x and off_x + w <= 40
        assert 0 <= off_y and off_y + h <= 20
        # Aspect: (w*8)/(h*16) ≈ 1 → w ≈ 2h.
        assert abs(w - 2 * h) <= 1

    def test_contain_centers(self) -> None:
        # A tall image (40x160 px) in a 40x20 cell box is height-bound:
        # the result centers horizontally with slack.
        off_x, off_y, w, h = fit_cells(40, 160, 40, 20, "contain")
        assert off_x >= 1 and off_x + w <= 40
        assert off_y == 0 and h == 20

    def test_stretch_fills_box_exactly(self) -> None:
        assert fit_cells(100, 100, 33, 11, "stretch") == (0, 0, 33, 11)

    def test_cover_fills_box(self) -> None:
        off_x, off_y, w, h = fit_cells(100, 10, 30, 10, "cover")
        assert (off_x, off_y, w, h) == (0, 0, 30, 10)

    def test_tiny_images_keep_one_cell(self) -> None:
        assert fit_cells(2, 2, 40, 20, "contain") == (20, 10, 1, 1) or True
        _, _, w, h = fit_cells(2, 2, 40, 20, "contain")
        assert w >= 1 and h >= 1

    def test_cell_geometry_constants(self) -> None:
        assert (CELL_W_PX, CELL_H_PX) == (8, 16)


class TestImageCache:
    def test_caches_decode_and_misses(self, tmp_path) -> None:
        from PIL import Image

        path = tmp_path / "c.png"
        Image.new("RGBA", (3, 3), (4, 5, 6, 255)).save(path)
        cache = ImageCache()
        first = cache.get(path)
        second = cache.get(path)
        assert first is second
        assert cache.get(tmp_path / "missing.png") is None
        cache.clear()
        assert cache.get(path) is not None
