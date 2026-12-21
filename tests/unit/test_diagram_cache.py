"""Unit tests for the diagram render cache (FR-DIAGRAM-03)."""

from __future__ import annotations

import logging

from tpres.canvas.image import RasterImage
from tpres.diagrams.cache import DiagramCache, cache_home, default_cache_dir


def _img(color=(1, 2, 3, 255), size=(3, 2)) -> RasterImage:
    width, height = size
    return RasterImage(width=width, height=height, pixels=bytes(color) * (width * height))


class TestCacheKey:
    def test_key_is_sha256_hex(self) -> None:
        key = DiagramCache.cache_key("d2", "a -> b", "png", 10, 5)
        assert len(key) == 64
        assert all(char in "0123456789abcdef" for char in key)

    def test_key_covers_every_request_component(self) -> None:
        base = DiagramCache.cache_key("p", "s", "png", 4, 4)
        assert DiagramCache.cache_key("q", "s", "png", 4, 4) != base  # plugin
        assert DiagramCache.cache_key("p", "t", "png", 4, 4) != base  # source
        assert DiagramCache.cache_key("p", "s", "jpeg", 4, 4) != base  # fmt
        assert DiagramCache.cache_key("p", "s", "png", 5, 4) != base  # width
        assert DiagramCache.cache_key("p", "s", "png", 4, 5) != base  # height

    def test_key_is_stable(self) -> None:
        assert DiagramCache.cache_key("p", "s", "png", 4, 4) == DiagramCache.cache_key(
            "p", "s", "png", 4, 4
        )


class TestCacheRoundTrip:
    def test_put_get_round_trips_pixels(self, tmp_path) -> None:
        cache = DiagramCache(tmp_path / "cache")
        img = _img()
        cache.put("k" * 64, img)
        got = cache.get("k" * 64)
        assert got is not None
        assert (got.width, got.height, got.pixels) == (img.width, img.height, img.pixels)

    def test_miss_returns_none(self, tmp_path) -> None:
        assert DiagramCache(tmp_path).get("n" * 64) is None

    def test_corrupt_entry_is_a_miss_and_gets_dropped(self, tmp_path) -> None:
        cache = DiagramCache(tmp_path)
        cache.put("c" * 64, _img())
        cache.path("c" * 64).write_bytes(b"definitely not a png")
        assert cache.get("c" * 64) is None
        assert not cache.path("c" * 64).exists()

    def test_unwritable_directory_degrades_without_raising(
        self, tmp_path, caplog, monkeypatch
    ) -> None:
        blocker = tmp_path / "blocker"
        blocker.write_text("i am a file, not a directory")
        cache = DiagramCache(blocker / "sub")
        with caplog.at_level(logging.WARNING, logger="tpres.diagrams.cache"):
            cache.put("u" * 64, _img())  # must not raise (NFR-07)
            cache.put("u" * 64, _img())
        assert cache.get("u" * 64) is None
        warnings = [r for r in caplog.records if "unwritable" in r.getMessage()]
        assert len(warnings) == 1  # one warning, not one per put

    def test_clear_removes_entries(self, tmp_path) -> None:
        cache = DiagramCache(tmp_path)
        cache.put("a" * 64, _img())
        cache.put("b" * 64, _img())
        assert cache.clear() == 2
        assert cache.get("a" * 64) is None


class TestCacheHome:
    def test_xdg_cache_home_honored(self, monkeypatch, tmp_path) -> None:
        monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg"))
        assert cache_home() == tmp_path / "xdg"
        assert default_cache_dir() == tmp_path / "xdg" / "tpres" / "diagrams"

    def test_default_is_dot_cache(self, monkeypatch, tmp_path) -> None:
        monkeypatch.delenv("XDG_CACHE_HOME", raising=False)
        monkeypatch.setenv("HOME", str(tmp_path))
        assert cache_home() == tmp_path / ".cache"
        assert default_cache_dir() == tmp_path / ".cache" / "tpres" / "diagrams"
