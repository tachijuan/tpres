"""Mermaid diagram plugin (FR-DIAGRAM-04).

The ``mmdc`` (mermaid-cli) binary rasterizes ``.mmd`` sources to PNG at the
requested pixel size (``-w``/``-H``) on a transparent background. Like every
reference plugin the binary is runtime-detected (NFR-01); a missing ``mmdc``
degrades to the placeholder box naming it (FR-DIAGRAM-05, NFR-07).
"""

from __future__ import annotations

from pathlib import Path

from tpres.diagrams.plugin_api import RenderRequest, SubprocessDiagramPlugin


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
            "-w",
            str(request.width_px),
            "-H",
            str(request.height_px),
        ]


PLUGIN = MermaidPlugin()
