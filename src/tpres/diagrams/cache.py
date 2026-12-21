"""Persistent diagram render cache (FR-DIAGRAM-03).

Rendered diagrams are cached on disk keyed ``sha256(plugin + source + fmt +
w + h)`` — exactly the plugin identity plus the full render request — so any
change to the diagram source, the negotiated format, or the element's cell
size misses and re-renders. Entries are PNG files (Pillow, a core dependency,
NFR-01) under ``~/.cache/tpres/diagrams/``; ``$XDG_CACHE_HOME`` is honored
when set, mirroring the style system's XDG-awareness (FR-STYLE-02
precedent).

Cache problems never break a presentation (NFR-07): a missing or corrupt
entry is a miss, and an unwritable cache directory degrades to
render-every-time with a single logged warning.
"""

from __future__ import annotations

import hashlib
import logging
import os
from pathlib import Path

from tpres.canvas.image import RasterImage, load_raster

logger = logging.getLogger("tpres.diagrams.cache")


def cache_home() -> Path:
    """XDG-aware cache base: ``$XDG_CACHE_HOME`` or ``~/.cache``."""
    override = os.environ.get("XDG_CACHE_HOME", "")
    if override:
        candidate = Path(override)
        if candidate.is_absolute():
            return candidate
    return Path.home() / ".cache"


def default_cache_dir() -> Path:
    """FR-DIAGRAM-03: ``~/.cache/tpres/diagrams/`` (XDG-aware)."""
    return cache_home() / "tpres" / "diagrams"


class DiagramCache:
    """Disk cache for rendered diagram rasters (FR-DIAGRAM-03)."""

    def __init__(self, directory: Path | None = None) -> None:
        self._dir = default_cache_dir() if directory is None else Path(directory)
        self._warned = False

    @property
    def directory(self) -> Path:
        return self._dir

    @staticmethod
    def cache_key(plugin: str, source: str, fmt: str, width: int, height: int) -> str:
        """``sha256(schema + plugin + source + fmt + w + h)`` (FR-DIAGRAM-03).

        The leading schema token invalidates entries cached before a
        postprocessing change (field fix: white diagram backgrounds).
        """
        payload = "\x00".join(("3", plugin, source, fmt, str(width), str(height)))
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def path(self, key: str) -> Path:
        return self._dir / f"{key}.png"

    def get(self, key: str) -> RasterImage | None:
        """Cached raster for *key*; ``None`` on miss or corrupt entry."""
        path = self.path(key)
        img = load_raster(path)
        if img is None and path.exists():
            try:
                path.unlink()  # corrupt entry: drop it; the next render repopulates
            except OSError:
                pass
        return img

    def put(self, key: str, img: RasterImage) -> None:
        """Store *img* under *key*; a broken cache degrades silently (NFR-07)."""
        try:
            self._dir.mkdir(parents=True, exist_ok=True)
            _write_png(self.path(key), img)
        except OSError as exc:
            if not self._warned:
                logger.warning(
                    "diagram cache %s is unwritable (%s) — rendering without cache",
                    self._dir,
                    exc,
                )
                self._warned = True

    def clear(self) -> int:
        """Remove every cached entry; returns the number removed."""
        removed = 0
        try:
            for path in self._dir.glob("*.png"):
                try:
                    path.unlink()
                    removed += 1
                except OSError:
                    pass
        except OSError:
            pass
        return removed


def _write_png(path: Path, img: RasterImage) -> None:
    from PIL import Image

    Image.frombytes("RGBA", (img.width, img.height), img.pixels).save(path, format="PNG")
