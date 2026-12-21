"""Unit tests for the reference diagram plugins (FR-DIAGRAM-04).

The subprocess mechanics live in :mod:`tpres.diagrams.plugin_api` (covered by
``test_diagram_plugin_api``); here each reference plugin's *contract* is
checked: metadata, runtime detection (NFR-01/07), the command templates, and
an end-to-end render against a fake binary standing in for the real tool.
"""

from __future__ import annotations

import shutil
import stat
import sys
from pathlib import Path

import pytest

from tpres.diagrams.builtin.chem import PLUGIN as CHEM_PLUGIN
from tpres.diagrams.builtin.d2 import PLUGIN as D2_PLUGIN
from tpres.diagrams.builtin.latex import PLUGIN as LATEX_PLUGIN
from tpres.diagrams.builtin.mermaid import PLUGIN as MERMAID_PLUGIN
from tpres.diagrams.plugin_api import RenderRequest

ALL_PLUGINS = [D2_PLUGIN, MERMAID_PLUGIN, LATEX_PLUGIN, CHEM_PLUGIN]


def _request(width: int = 6, height: int = 4) -> RenderRequest:
    return RenderRequest(source="a -> b", fmt="png", width_cells=width, height_cells=height)


def _write_script(path: Path, body: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!{sys.executable}\n{body}", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


class TestPluginMetadata:
    def test_reference_set_and_fences(self) -> None:
        by_name = {plugin.name: plugin for plugin in ALL_PLUGINS}
        assert set(by_name) == {"d2", "mermaid", "latex", "chemistry"}
        assert by_name["d2"].fence_languages == ("d2",)
        assert by_name["mermaid"].fence_languages == ("mermaid",)
        assert by_name["latex"].fence_languages == ("latex", "math")
        assert by_name["chemistry"].fence_languages == ("chem", "chemistry")

    def test_availability_matches_runtime_detection(self) -> None:
        for plugin in ALL_PLUGINS:
            if plugin.available():
                assert plugin.unavailable_reason() is None
            else:
                # FR-DIAGRAM-05: the reason names what is missing.
                assert plugin.unavailable_reason()


class TestCommandTemplates:
    def test_d2_template(self) -> None:
        argv = D2_PLUGIN.build_command(Path("in.d2"), Path("out.png"), _request())
        assert argv == [D2_PLUGIN.binary, "in.d2", "out.png"]

    def test_mermaid_template_carries_the_request_size(self) -> None:
        argv = MERMAID_PLUGIN.build_command(Path("in.mmd"), Path("out.png"), _request(6, 4))
        assert argv[0] == "mmdc"
        assert argv[argv.index("-i") + 1] == "in.mmd"
        assert argv[argv.index("-o") + 1] == "out.png"
        assert argv[argv.index("-w") + 1] == str(6 * 8)
        assert argv[argv.index("-H") + 1] == str(4 * 16)

    def test_chemistry_template(self) -> None:
        argv = CHEM_PLUGIN.build_command(Path("in.mol"), Path("out.png"), _request())
        assert argv == [CHEM_PLUGIN.binary, "in.mol", "-O", "out.png"]

    def test_latex_wraps_bare_sources(self) -> None:
        wrapped = LATEX_PLUGIN.prepare_source("x^2 + y^2 = z^2")
        assert "\\documentclass" in wrapped
        assert "x^2 + y^2 = z^2" in wrapped

    def test_latex_keeps_full_documents(self) -> None:
        source = "\\documentclass{standalone}\nbegin{tikzpicture}\n\\end{tikzpicture}"
        assert LATEX_PLUGIN.prepare_source(source) == source

    def test_latex_reason_names_every_missing_piece(self, monkeypatch) -> None:
        monkeypatch.setattr(shutil, "which", lambda name: None)
        reason = LATEX_PLUGIN.unavailable_reason()
        assert reason is not None
        assert "tectonic" in reason and "pdflatex" in reason and "pdftoppm" in reason


class TestFakeBinaryRenders:
    """End-to-end renders against fake binaries shaped like the real CLIs."""

    def test_d2_renders(self, monkeypatch, tmp_path) -> None:
        _write_script(
            tmp_path / "bin" / "d2",
            """
import sys
from PIL import Image

Image.new("RGBA", (8, 16), (0, 200, 0, 255)).save(sys.argv[-1], format="PNG")
""",
        )
        monkeypatch.setenv("PATH", str(tmp_path / "bin"))
        assert D2_PLUGIN.available() is True
        img = D2_PLUGIN.render(_request(6, 4))
        assert img is not None
        assert (img.width, img.height) == (48, 64)  # exact requested pixels
        assert img.pixel(0, 0) == (0, 200, 0)

    def test_mermaid_renders_at_requested_size(self, monkeypatch, tmp_path) -> None:
        _write_script(
            tmp_path / "bin" / "mmdc",
            """
import sys
from PIL import Image

argv = sys.argv
width = int(argv[argv.index("-w") + 1])
height = int(argv[argv.index("-H") + 1])
out = argv[argv.index("-o") + 1]
Image.new("RGBA", (width, height), (200, 0, 200, 255)).save(out, format="PNG")
""",
        )
        monkeypatch.setenv("PATH", str(tmp_path / "bin"))
        assert MERMAID_PLUGIN.available() is True
        img = MERMAID_PLUGIN.render(_request(5, 3))
        assert img is not None
        assert (img.width, img.height) == (40, 48)
        assert img.pixel(0, 0) == (200, 0, 200)

    def test_chemistry_renders(self, monkeypatch, tmp_path) -> None:
        _write_script(
            tmp_path / "bin" / "obabel",
            """
import sys
from PIL import Image

out = sys.argv[sys.argv.index("-O") + 1]
Image.new("RGBA", (8, 8), (0, 0, 220, 255)).save(out, format="PNG")
""",
        )
        monkeypatch.setenv("PATH", str(tmp_path / "bin"))
        assert CHEM_PLUGIN.available() is True
        img = CHEM_PLUGIN.render(_request(4, 4))
        assert img is not None
        assert img.pixel(0, 0) == (0, 0, 220)

    def test_latex_chain_renders(self, monkeypatch, tmp_path) -> None:
        _write_script(
            tmp_path / "bin" / "tectonic",
            """
import sys
from pathlib import Path

src = Path(sys.argv[1])
pdf = b"%PDF-1.4\\ntrailer<</Root 1 0 R>>\\n"
src.with_suffix(".pdf").write_bytes(pdf)
""",
        )
        _write_script(
            tmp_path / "bin" / "pdftoppm",
            """
import sys
from PIL import Image

stem = sys.argv[-1]
Image.new("RGBA", (16, 16), (220, 120, 0, 255)).save(stem + ".png", format="PNG")
""",
        )
        monkeypatch.setenv("PATH", str(tmp_path / "bin"))
        assert LATEX_PLUGIN.available() is True
        img = LATEX_PLUGIN.render(_request(5, 5))
        assert img is not None
        assert (img.width, img.height) == (40, 80)
        assert img.pixel(0, 0) == (220, 120, 0)

    def test_latex_without_a_rasterizer_is_unavailable(self, monkeypatch, tmp_path) -> None:
        # Only the LaTeX engine exists: the chain still degrades (NFR-07).
        _write_script(tmp_path / "bin" / "tectonic", "raise SystemExit(0)\n")
        monkeypatch.setenv("PATH", str(tmp_path / "bin"))
        assert LATEX_PLUGIN.available() is False
        reason = LATEX_PLUGIN.unavailable_reason()
        assert reason is not None and "pdftoppm" in reason


@pytest.mark.parametrize("plugin", ALL_PLUGINS)
def test_degradation_without_any_binaries(plugin, monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))  # nothing on PATH
    assert plugin.available() is False
    assert plugin.render(_request()) is None  # placeholder path, never a crash
