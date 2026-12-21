"""d2 diagram plugin (FR-DIAGRAM-04).

The ``d2`` binary rasterizes ``.d2`` sources; the command template is
``d2 <input.d2> <output.png>``. The binary is runtime-detected (NFR-01) —
when it is missing, :meth:`SubprocessDiagramPlugin.unavailable_reason` names
it and the renderer draws the placeholder box (FR-DIAGRAM-05, NFR-07).
"""

from __future__ import annotations

from pathlib import Path

from tpres.canvas.image import RasterImage, transparentize_background
from tpres.diagrams.plugin_api import RenderRequest, SubprocessDiagramPlugin


class D2Plugin(SubprocessDiagramPlugin):
    """Reference plugin: ``d2`` diagrams (FR-DIAGRAM-04)."""

    name = "d2"
    fence_languages = ("d2",)
    binary = "d2"
    source_suffix = ".d2"

    def build_command(
        self, source_path: Path, output_path: Path, request: RenderRequest
    ) -> list[str]:
        return [self.binary, str(source_path), str(output_path)]

    def postprocess(self, img: RasterImage) -> RasterImage:
        # d2's PNG export flattens onto an opaque white background; make it
        # transparent so dark slide styles show through (field fix).
        return transparentize_background(img)


PLUGIN = D2Plugin()
