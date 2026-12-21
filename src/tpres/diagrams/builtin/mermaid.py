"""Mermaid diagram plugin (FR-DIAGRAM-04).

The ``mmdc`` (mermaid-cli) binary rasterizes ``.mmd`` sources to PNG on a
transparent background at its *natural* size: pinning ``--size``/``-w``/``-H``
to the element box squishes wide flowcharts until labels wrap into vertical
stripes (field failure), so the render stays natural and the plugin template
resamples to the exact requested pixels. The ``preferred_aspect`` hint biases
flow layout toward wide elements to match. Like every reference plugin the
binary is runtime-detected (NFR-01); a missing ``mmdc`` degrades to the
placeholder box naming it (FR-DIAGRAM-05, NFR-07).
"""

from __future__ import annotations

from pathlib import Path

from tpres.canvas.image import RasterImage, transparentize_background
from tpres.diagrams.plugin_api import PluginHints, RenderRequest, SubprocessDiagramPlugin


class MermaidPlugin(SubprocessDiagramPlugin):
    """Reference plugin: ``mermaid`` diagrams (FR-DIAGRAM-04)."""

    name = "mermaid"
    fence_languages = ("mermaid",)
    binary = "mmdc"
    source_suffix = ".mmd"

    def build_command(
        self, source_path: Path, output_path: Path, request: RenderRequest
    ) -> list[str]:
        return [
            self.binary,
            "-i",
            str(source_path),
            "-o",
            str(output_path),
            "-b",
            "transparent",
        ]

    def hints(self) -> PluginHints:
        # LR flowcharts are wide; bias the default flow box accordingly.
        return PluginHints(preferred_aspect=3.5)

    def postprocess(self, img: RasterImage) -> RasterImage:
        # ``-b transparent`` already alphas the background; trim its padding.
        return transparentize_background(img)


PLUGIN = MermaidPlugin()
