"""Mermaid diagram plugin (FR-DIAGRAM-04).

The ``mmdc`` (mermaid-cli) binary rasterizes ``.mmd`` sources to PNG on a
transparent background. mermaid-cli 12 replaced ``-w``/``-H`` with
``--size WxH`` (a maximum box; the plugin resamples to the exact requested
size regardless), so the size flags are feature-detected once per process
from ``mmdc --help``. Like every reference plugin the binary is
runtime-detected (NFR-01); a missing ``mmdc`` degrades to the placeholder
box naming it (FR-DIAGRAM-05, NFR-07).
"""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

from tpres.canvas.image import RasterImage, transparentize_background
from tpres.diagrams.plugin_api import RenderRequest, SubprocessDiagramPlugin

_SIZE_SUPPORT: bool | None = None


def _supports_size() -> bool:
    """Whether this ``mmdc`` accepts ``--size`` (12+) instead of ``-w``/``-H``."""
    global _SIZE_SUPPORT
    if _SIZE_SUPPORT is None:
        try:
            completed = subprocess.run(
                ["mmdc", "--help"],
                capture_output=True,
                timeout=30,
                check=False,
                cwd=tempfile.gettempdir(),
            )
            _SIZE_SUPPORT = "--size" in completed.stdout.decode("utf-8", "replace")
        except (OSError, subprocess.SubprocessError):
            _SIZE_SUPPORT = False
    return _SIZE_SUPPORT


class MermaidPlugin(SubprocessDiagramPlugin):
    """Reference plugin: ``mermaid`` diagrams (FR-DIAGRAM-04)."""

    name = "mermaid"
    fence_languages = ("mermaid",)
    binary = "mmdc"
    source_suffix = ".mmd"

    def build_command(
        self, source_path: Path, output_path: Path, request: RenderRequest
    ) -> list[str]:
        size_args = (
            ["--size", f"{request.width_px}x{request.height_px}"]
            if _supports_size()
            else ["-w", str(request.width_px), "-H", str(request.height_px)]
        )
        return [
            self.binary,
            "-i",
            str(source_path),
            "-o",
            str(output_path),
            "-b",
            "transparent",
            *size_args,
        ]

    def postprocess(self, img: RasterImage) -> RasterImage:
        # ``-b transparent`` already alphas the background; trim its padding.
        return transparentize_background(img)


PLUGIN = MermaidPlugin()
