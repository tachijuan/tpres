"""Chemistry diagram plugin (FR-DIAGRAM-04): ``obabel`` 2D depictions.

Open Babel converts molecular sources (SMILES or MDL mol/sdf) to PNG. obabel
otherwise trusts the file extension, so the plugin states the input format
explicitly (``-ismi`` / ``-imol``) — raw SMILES in a ``.mol`` file parses as
nothing (field failure). The PNG flattens onto an opaque white background,
so it is postprocessed to a transparent background. A missing binary, or an
output that will not decode, degrades to the placeholder (FR-DIAGRAM-05,
NFR-07), never a crash.
"""

from __future__ import annotations

import re
from pathlib import Path

from tpres.canvas.image import RasterImage, lift_dark_neutrals, transparentize_background
from tpres.diagrams.plugin_api import RenderRequest, SubprocessDiagramPlugin

_MOL_COUNTS_LINE = re.compile(r"^\s*\d+\s+\d+\s+\d+\s+\d+\s+\d+\s+\d+\s*$", re.M)


def _is_molfile(source: str) -> bool:
    """True for MDL mol/sdf bodies; a bare SMILES line is not a molfile."""
    return "M  END" in source or bool(_MOL_COUNTS_LINE.search(source))


class ChemPlugin(SubprocessDiagramPlugin):
    """Reference plugin: ``chem``/``chemistry`` fences (FR-DIAGRAM-04)."""

    name = "chemistry"
    fence_languages = ("chem", "chemistry")
    binary = "obabel"
    source_suffix = ".mol"

    def build_command(
        self, source_path: Path, output_path: Path, request: RenderRequest
    ) -> list[str]:
        source_fmt = "-imol" if _is_molfile(request.source) else "-ismi"
        return [self.binary, source_fmt, str(source_path), "-opng", "-O", str(output_path)]

    def postprocess(self, img: RasterImage) -> RasterImage:
        # White background to transparent; then whiten the monochrome atom
        # labels (black/gray in CPK depictions) that vanish on dark slides.
        return lift_dark_neutrals(transparentize_background(img))


PLUGIN = ChemPlugin()
