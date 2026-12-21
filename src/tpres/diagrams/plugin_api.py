"""Diagram plugin API: the ``RenderRequest`` contract (FR-DIAGRAM-01, -07).

A plugin is the single bridge between diagram source text and terminal
pixels: it always returns a :class:`~tpres.canvas.image.RasterImage` —
pixels, never vectors — so core carries no rendering dependency (ARCH §7,
NFR-01). Everything a plugin needs arrives in one
:class:`RenderRequest`; the output *format* is chosen by capability
negotiation (:func:`negotiate_format`) — plugins never pick the terminal
protocol (FR-DIAGRAM-07).

Failure never crashes a live presentation (FR-DIAGRAM-05, NFR-07):
``render`` returns ``None`` on any failure and the renderer draws a
placeholder box naming the missing binary and the fence language.

Plugins are discovered by :mod:`tpres.diagrams.registry` (FR-DIAGRAM-02);
a plugin module exposes its instance as ``PLUGIN``.
"""

from __future__ import annotations

import logging
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from tpres.canvas.image import CELL_H_PX, CELL_W_PX, RasterImage, load_raster, scale_raster

logger = logging.getLogger("tpres.diagrams")

#: Default subprocess budget for an external diagram binary (NFR-03 sanity).
DEFAULT_TIMEOUT_S = 60.0


@dataclass(frozen=True)
class RenderRequest:
    """One diagram render job (FR-DIAGRAM-01).

    *source* is the fenced code's text; *fmt* is the negotiated output
    format (:func:`negotiate_format` — never chosen by the plugin);
    *width_cells*×*height_cells* is the element's cell rect, converted to
    pixels through the terminal-cell geometry (FR-RENDER-05).
    """

    source: str
    fmt: str
    width_cells: int
    height_cells: int

    def __post_init__(self) -> None:
        if self.width_cells < 1 or self.height_cells < 1:
            raise ValueError(
                f"diagram request size must be positive, got {self.width_cells}x{self.height_cells}"
            )

    @property
    def width_px(self) -> int:
        return self.width_cells * CELL_W_PX

    @property
    def height_px(self) -> int:
        return self.height_cells * CELL_H_PX


@dataclass(frozen=True)
class PluginHints:
    """Renderer guidance a plugin publishes through ``hints()`` (FR-DIAGRAM-01).

    *preferred_aspect* (width/height) biases default flow sizing when the
    plugin knows the natural shape of its diagrams; the ``min_*_cells``
    bounds stop the registry from requesting a degenerate raster.
    """

    preferred_aspect: float | None = None
    min_width_cells: int = 4
    min_height_cells: int = 2


class DiagramPlugin(Protocol):
    """The plugin contract (FR-DIAGRAM-01).

    Every method is total: ``available``/``unavailable_reason`` report the
    runtime-detected state of external binaries (FR-DIAGRAM-04, NFR-07),
    ``render`` returns pixels or ``None``, and ``hints`` is pure data.
    """

    name: str
    fence_languages: tuple[str, ...]

    def available(self) -> bool: ...

    def unavailable_reason(self) -> str | None: ...

    def render(self, request: RenderRequest) -> RasterImage | None: ...

    def hints(self) -> PluginHints: ...


#: Output format per protocol (FR-DIAGRAM-07). Capability negotiation owns
#: the choice; every protocol tpres speaks consumes PNG pixels today
#: (``RasterImage`` is the currency), and an unknown/absent protocol
#: degrades to the safe half-block format rather than failing (NFR-07).
_PROTOCOL_FORMATS: dict[str, str] = dict.fromkeys(("iterm2", "kitty", "sixel", "halfblock"), "png")


def negotiate_format(protocol: str | None) -> str:
    """The raster format the active *protocol* consumes (FR-DIAGRAM-07).

    The renderer asks; plugins never choose protocols. This mapping is the
    single seam where a future vector-capable or density-aware protocol
    would request a different format.
    """
    return _PROTOCOL_FORMATS.get(protocol or "halfblock", "png")


class SubprocessDiagramPlugin:
    """Shared template for plugins that shell out to an external binary
    (FR-DIAGRAM-04).

    The binary is runtime-detected via ``shutil.which`` — never a hard
    dependency (NFR-01) — and any failure (missing binary, non-zero exit,
    timeout, undecodable output) logs a warning and returns ``None``; the
    caller draws the placeholder (FR-DIAGRAM-05, NFR-07). On success the
    raster is resampled to the exact requested pixel size, so the
    pixels-only contract holds for every plugin.
    """

    name: str = ""
    fence_languages: tuple[str, ...] = ()
    binary: str = ""
    source_suffix: str = ".txt"
    output_suffix: str = ".png"
    timeout_s: float = DEFAULT_TIMEOUT_S

    # -- contract ------------------------------------------------------------

    def available(self) -> bool:
        return bool(self.binary) and shutil.which(self.binary) is not None

    def unavailable_reason(self) -> str | None:
        if self.available():
            return None
        return f"binary {self.binary!r} not found"

    def hints(self) -> PluginHints:
        return PluginHints()

    def postprocess(self, img: RasterImage) -> RasterImage:
        """Hook: adjust decoded pixels before resampling (default identity).

        Reference plugins override this so opaque tool backgrounds (d2 and
        obabel flatten onto white; TeX onto white) read correctly on dark
        slide styles — flood-filled to transparency, then trimmed.
        """
        return img

    def render(self, request: RenderRequest) -> RasterImage | None:
        if not self.available():
            logger.warning(
                "diagram plugin %r unavailable (%s)", self.name, self.unavailable_reason()
            )
            return None
        return self._run(request)

    # -- subprocess template (override the hooks below) -----------------------

    def prepare_source(self, source: str) -> str:
        """Hook: transform the fenced source before writing it to disk."""
        return source

    def output_name(self, request: RenderRequest) -> str:
        """Hook: the produced file's name inside the temp directory."""
        return "output" + self.output_suffix

    def build_commands(
        self, source_path: Path, output_path: Path, request: RenderRequest
    ) -> list[list[str]]:
        """The command chain producing *output_path*; defaults to one command."""
        return [self.build_command(source_path, output_path, request)]

    def build_command(
        self, source_path: Path, output_path: Path, request: RenderRequest
    ) -> list[str]:
        raise NotImplementedError

    def _run(self, request: RenderRequest) -> RasterImage | None:
        try:
            with tempfile.TemporaryDirectory(prefix="tpres-diagram-") as tmp:
                source_path = Path(tmp) / ("source" + self.source_suffix)
                source_path.write_text(self.prepare_source(request.source), encoding="utf-8")
                output_path = Path(tmp) / self.output_name(request)
                for argv in self.build_commands(source_path, output_path, request):
                    if not self._execute(argv):
                        return None
                img = load_raster(output_path)
        except (OSError, ValueError) as exc:
            logger.warning("diagram plugin %r failed: %s", self.name, exc)
            return None
        if img is None:
            logger.warning(
                "diagram plugin %r produced no decodable image (%s)",
                self.name,
                self.output_suffix,
            )
            return None
        return scale_raster(self.postprocess(img), request.width_px, request.height_px)

    def _execute(self, argv: list[str]) -> bool:
        """Run one command; False on any failure (already logged)."""
        try:
            completed = subprocess.run(
                argv, capture_output=True, timeout=self.timeout_s, check=False
            )
        except (OSError, subprocess.SubprocessError) as exc:
            logger.warning("diagram plugin %r failed: %s", self.name, exc)
            return False
        if completed.returncode != 0:
            detail = (completed.stderr or b"").decode("utf-8", "replace").strip()
            tail = detail.splitlines()[-1] if detail else ""
            logger.warning(
                "diagram plugin %r exited %d%s",
                self.name,
                completed.returncode,
                f": {tail}" if tail else "",
            )
            return False
        return True
