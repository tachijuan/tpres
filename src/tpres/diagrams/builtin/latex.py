"""LaTeX/math diagram plugin (FR-DIAGRAM-04): a two-stage chain.

A LaTeX engine (``tectonic`` preferred, ``pdflatex`` fallback) compiles the
fenced source to PDF; poppler's ``pdftoppm`` rasterizes the PDF to PNG. Both
stages are runtime-detected (NFR-01/07): when any piece is missing the
plugin names the gap and the renderer draws the placeholder box
(FR-DIAGRAM-05).

Sources that already contain ``\\documentclass`` are compiled as-is; bare
sources are wrapped in a minimal article document (amsmath/amssymb/tikz
available) whose page margins are trimmed after rasterization — TeX's
black-on-white output is inverted so dark slide styles stay readable.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from tpres.canvas.image import RasterImage, invert_rgb, levels, transparentize_background
from tpres.diagrams.plugin_api import PluginHints, RenderRequest, SubprocessDiagramPlugin

_LATEX_ENGINES = ("tectonic", "pdflatex")
_RASTERIZER = "pdftoppm"
# 300 dpi: at 150 the thin math strokes are almost pure anti-aliasing, which
# survives inversion as gray mush at terminal scale (field failure).
_RASTER_DPI = 300

#: article, not standalone: standalone.cls + ``align*`` crashes tectonic's
#: XeTeX with "Missing \endgroup" (field failure); article compiles, and the
#: postprocess step trims the page margins instead of the class doing it.
_DOCUMENT = """\\documentclass{article}
\\usepackage{amsmath}
\\usepackage{amssymb}
\\usepackage{tikz}
\\pagestyle{empty}
\\begin{document}
\\begin{align*}
{source}
\\end{align*}
\\end{document}
"""


class LatexPlugin(SubprocessDiagramPlugin):
    """Reference plugin: ``latex``/``math`` fences (FR-DIAGRAM-04)."""

    name = "latex"
    fence_languages = ("latex", "math")
    source_suffix = ".tex"

    def available(self) -> bool:
        return self._engine() is not None and shutil.which(_RASTERIZER) is not None

    def unavailable_reason(self) -> str | None:
        missing: list[str] = []
        if self._engine() is None:
            missing.append(" or ".join(repr(engine) for engine in _LATEX_ENGINES))
        if shutil.which(_RASTERIZER) is None:
            missing.append(repr(_RASTERIZER))
        if not missing:
            return None
        return "needs " + " and ".join(missing)

    def prepare_source(self, source: str) -> str:
        if "\\documentclass" in source:
            return source
        # Literal replace, not str.format: LaTeX is full of literal braces.
        return _DOCUMENT.replace("{source}", source)

    def output_name(self, request: RenderRequest) -> str:
        # ``pdftoppm -singlefile`` names its output after the PDF stem.
        return "source.png"

    def postprocess(self, img: RasterImage) -> RasterImage:
        # TeX renders black-on-white; slides are dark. Invert, boost the
        # anti-aliased mid-tones to white, then flood the background.
        return transparentize_background(levels(invert_rgb(img), knee=150), dark=True)

    def hints(self) -> PluginHints:
        # Display equations are wide and short; bias the flow box.
        return PluginHints(preferred_aspect=4.5)

    def build_commands(
        self, source_path: Path, output_path: Path, request: RenderRequest
    ) -> list[list[str]]:
        engine = self._engine() or _LATEX_ENGINES[0]
        pdf = source_path.with_suffix(".pdf")
        if engine == "tectonic":
            compile_cmd = [engine, str(source_path)]
        else:
            compile_cmd = [
                engine,
                "-interaction=nonstopmode",
                "-halt-on-error",
                "-output-directory",
                str(source_path.parent),
                str(source_path),
            ]
        rasterizer = shutil.which(_RASTERIZER) or _RASTERIZER
        raster_cmd = [
            rasterizer,
            "-png",
            "-singlefile",
            "-r",
            str(_RASTER_DPI),
            str(pdf),
            # pdftoppm needs an explicit output *prefix* (it appends .png);
            # with only the PDF it writes the raster to stdout instead.
            str(output_path.with_suffix("")),
        ]
        return [compile_cmd, raster_cmd]

    @staticmethod
    def _engine() -> str | None:
        for engine in _LATEX_ENGINES:
            if shutil.which(engine) is not None:
                return engine
        return None


PLUGIN = LatexPlugin()
