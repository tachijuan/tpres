"""Chemistry diagram plugin (FR-DIAGRAM-04): an ``obabel`` stub.

Open Babel converts molecular sources (MOL/SMILES/...) to images; PNG output
requires an obabel build with a raster renderer, so this plugin deliberately
demonstrates the graceful-contract side of FR-DIAGRAM-04: a missing binary —
or a binary that cannot emit PNG — degrades to the placeholder box naming
it (FR-DIAGRAM-05, NFR-07), never a crash.
"""

from __future__ import annotations

from pathlib import Path

from tpres.diagrams.plugin_api import RenderRequest, SubprocessDiagramPlugin


class ChemPlugin(SubprocessDiagramPlugin):
    """Reference plugin: ``chem``/``chemistry`` fences (FR-DIAGRAM-04)."""

    name = "chemistry"
    fence_languages = ("chem", "chemistry")
    binary = "obabel"
    source_suffix = ".mol"

    def build_command(
        self, source_path: Path, output_path: Path, request: RenderRequest
    ) -> list[str]:
        return [self.binary, str(source_path), "-O", str(output_path)]


PLUGIN = ChemPlugin()
