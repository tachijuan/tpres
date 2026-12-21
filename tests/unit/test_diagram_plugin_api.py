"""Unit tests for the diagram plugin API (FR-DIAGRAM-01, -07)."""

from __future__ import annotations

import stat
import sys
from pathlib import Path

import pytest

from tpres.canvas.image import CELL_H_PX, CELL_W_PX
from tpres.diagrams.plugin_api import (
    PluginHints,
    RenderRequest,
    SubprocessDiagramPlugin,
    negotiate_format,
)


def _request(width: int = 5, height: int = 3) -> RenderRequest:
    return RenderRequest(source="a -> b", fmt="png", width_cells=width, height_cells=height)


def _write_script(path: Path, body: str) -> Path:
    """An executable fake binary: ``sys.executable`` runs the body."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!{sys.executable}\n{body}", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


_PNG_BINARY = """
import sys
from PIL import Image

Image.new("RGBA", (8, 16), (255, 0, 0, 255)).save(sys.argv[-1], format="PNG")
"""

_FAIL_BINARY = "raise SystemExit(3)\n"

_GARBAGE_BINARY = """
import sys

with open(sys.argv[-1], "w") as handle:
    handle.write("definitely not a png")
"""


class TestRenderRequest:
    def test_pixel_size_follows_cell_geometry(self) -> None:
        request = _request(7, 4)
        assert request.width_px == 7 * CELL_W_PX
        assert request.height_px == 4 * CELL_H_PX

    def test_degenerate_sizes_rejected(self) -> None:
        with pytest.raises(ValueError):
            RenderRequest(source="x", fmt="png", width_cells=0, height_cells=3)
        with pytest.raises(ValueError):
            RenderRequest(source="x", fmt="png", width_cells=3, height_cells=-1)

    def test_request_is_the_pixels_only_contract(self) -> None:
        # FR-DIAGRAM-01: source + fmt + cell size is everything a plugin needs.
        request = _request()
        assert request.source == "a -> b"
        assert request.fmt == "png"


class TestNegotiateFormat:
    @pytest.mark.parametrize("protocol", ["iterm2", "kitty", "sixel", "halfblock", None, "weird"])
    def test_every_protocol_gets_a_safe_format(self, protocol: str | None) -> None:
        assert negotiate_format(protocol) == "png"

    def test_negotiation_is_caller_owned(self) -> None:
        # FR-DIAGRAM-07: the renderer names the format on the request; the
        # plugin merely consumes it — negotiation is a pure function here.
        assert negotiate_format("kitty") == negotiate_format("halfblock")


class TestPluginHints:
    def test_defaults(self) -> None:
        hints = PluginHints()
        assert hints.preferred_aspect is None
        assert hints.min_width_cells >= 1
        assert hints.min_height_cells >= 1


class _RecordingPlugin(SubprocessDiagramPlugin):
    """A plugin driving a controllable fake binary on PATH."""

    name = "recording"
    fence_languages = ("record",)
    binary = "tpres-fake-diagram"
    source_suffix = ".d2"

    def build_command(self, source_path, output_path, request):
        return [self.binary, str(source_path), str(output_path)]


class TestSubprocessPlugin:
    def test_missing_binary_reports_and_degrades(self, monkeypatch, tmp_path) -> None:
        monkeypatch.setenv("PATH", str(tmp_path))  # empty dir: no binary anywhere
        plugin = _RecordingPlugin()
        assert plugin.available() is False
        reason = plugin.unavailable_reason()
        assert reason is not None
        assert "tpres-fake-diagram" in reason  # FR-DIAGRAM-05: names the binary
        assert plugin.render(_request()) is None  # NFR-07: never raises

    def test_render_round_trips_pixels_of_requested_size(self, monkeypatch, tmp_path) -> None:
        _write_script(tmp_path / "bin" / "tpres-fake-diagram", _PNG_BINARY)
        monkeypatch.setenv("PATH", str(tmp_path / "bin"))
        plugin = _RecordingPlugin()
        assert plugin.available() is True
        assert plugin.unavailable_reason() is None
        img = plugin.render(_request(5, 3))
        assert img is not None
        # The pixels-only contract: exact requested pixel size.
        assert (img.width, img.height) == (5 * CELL_W_PX, 3 * CELL_H_PX)

    def test_nonzero_exit_degrades_to_none(self, monkeypatch, tmp_path, caplog) -> None:
        _write_script(tmp_path / "bin" / "tpres-fake-diagram", _FAIL_BINARY)
        monkeypatch.setenv("PATH", str(tmp_path / "bin"))
        assert _RecordingPlugin().render(_request()) is None

    def test_undecodable_output_degrades_to_none(self, monkeypatch, tmp_path) -> None:
        _write_script(tmp_path / "bin" / "tpres-fake-diagram", _GARBAGE_BINARY)
        monkeypatch.setenv("PATH", str(tmp_path / "bin"))
        assert _RecordingPlugin().render(_request()) is None

    def test_timeout_degrades_to_none(self, monkeypatch, tmp_path) -> None:
        _write_script(
            tmp_path / "bin" / "tpres-fake-diagram",
            "import time\n\ntime.sleep(30)\n",
        )
        monkeypatch.setenv("PATH", str(tmp_path / "bin"))
        plugin = _RecordingPlugin()
        plugin.timeout_s = 0.25
        assert plugin.render(_request()) is None

    def test_prepared_source_reaches_the_binary(self, monkeypatch, tmp_path) -> None:
        _write_script(
            tmp_path / "bin" / "tpres-fake-diagram",
            """
import sys
from PIL import Image

source = open(sys.argv[1]).read()
code = ord(source[0]) if source else 0
Image.new("RGBA", (8, 16), (code, 0, 0, 255)).save(sys.argv[-1], format="PNG")
""",
        )
        monkeypatch.setenv("PATH", str(tmp_path / "bin"))

        class _UpperPlugin(_RecordingPlugin):
            def prepare_source(self, source: str) -> str:
                return source.upper()

        img = _UpperPlugin().render(RenderRequest("abc", "png", 2, 2))
        assert img is not None
        # The raster's color encodes the first source char: "abc" was
        # transformed to "ABC" by prepare_source before hitting the binary.
        assert img.pixel(0, 0) == (ord("A"), 0, 0)
