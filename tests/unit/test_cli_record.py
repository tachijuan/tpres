"""Unit tests for the `tpres export` / `tpres play` CLI surface
(FR-RECORD-02, FR-RECORD-04, FR-CLI-01/02)."""

from __future__ import annotations

import json

import pytest

from tpres.cli import main

DECK = """---
title: CLI Deck
---

## Slide One

body

---

## Slide Two
"""


@pytest.fixture()
def deck_file(tmp_path):
    path = tmp_path / "deck.md"
    path.write_text(DECK, encoding="utf-8")
    return path


class TestExportCommand:
    def test_exports_a_valid_cast(
        self, deck_file, tmp_path, capsys, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("TPRES_GFX", raising=False)
        monkeypatch.delenv("TERM_PROGRAM", raising=False)
        out = tmp_path / "out.cast"
        code = main(
            [
                "export",
                str(deck_file),
                "-o",
                str(out),
                "--size",
                "40x12",
                "--fps",
                "10",
                "--hold",
                "0.1s",
            ]
        )
        assert code == 0
        assert "exported" in capsys.readouterr().out
        lines = out.read_text(encoding="utf-8").splitlines()
        header = json.loads(lines[0])
        assert header["version"] == 2
        assert (header["width"], header["height"]) == (40, 12)
        assert header["title"] == "CLI Deck"
        assert len(lines) >= 3  # header + one frame per slide
        for line in lines:
            json.loads(line)

    def test_style_override(
        self, deck_file, tmp_path, capsys, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("TPRES_GFX", raising=False)
        out = tmp_path / "out.cast"
        code = main(["export", str(deck_file), "-o", str(out), "--style", "tech"])
        assert code == 0

    @pytest.mark.parametrize(
        "extra",
        [
            ["--size", "bogus"],
            ["--fps", "0"],
            ["--hold", "soon"],
        ],
    )
    def test_usage_errors_exit_2(
        self, deck_file, tmp_path, extra: list[str], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("TPRES_GFX", raising=False)
        assert main(["export", str(deck_file), "-o", str(tmp_path / "o.cast"), *extra]) == 2

    def test_unknown_style_exits_1(
        self, deck_file, tmp_path, capsys, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("TPRES_GFX", raising=False)
        code = main(
            [
                "export",
                str(deck_file),
                "-o",
                str(tmp_path / "o.cast"),
                "--style",
                "no-such-style",
            ]
        )
        assert code == 1
        assert "style error" in capsys.readouterr().err

    def test_missing_deck_exits_1(self, tmp_path, capsys, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("TPRES_GFX", raising=False)
        code = main(["export", str(tmp_path / "nope.md"), "-o", str(tmp_path / "o.cast")])
        assert code == 1

    def test_unwritable_output_exits_1(
        self, deck_file, tmp_path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("TPRES_GFX", raising=False)
        code = main(["export", str(deck_file), "-o", str(tmp_path / "missing" / "o.cast")])
        assert code == 1


class TestPlayCommand:
    def _export(self, deck_file, tmp_path, monkeypatch) -> str:
        monkeypatch.delenv("TPRES_GFX", raising=False)
        out = str(tmp_path / "out.cast")
        code = main(
            ["export", str(deck_file), "-o", out, "--size", "40x12", "--fps", "10", "--hold", "0s"]
        )
        assert code == 0
        return out

    def test_plays_a_recording(
        self, deck_file, tmp_path, capfd, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        cast = self._export(deck_file, tmp_path, monkeypatch)
        capfd.readouterr()  # discard the export summary line
        assert main(["play", cast]) == 0
        out = capfd.readouterr().out
        # Alt-screen entry/exit around the replay (FR-RENDER-10), and the
        # recording's own content passes through untouched (FR-RECORD-04).
        assert out.startswith("\x1b[?1049h")
        assert out.endswith("\x1b[?1049l")
        assert "Slide One" in out or "Slide" in out

    def test_missing_cast_exits_1(self, tmp_path, capsys, monkeypatch: pytest.MonkeyPatch) -> None:
        assert main(["play", str(tmp_path / "nope.cast")]) == 1
        assert "tpres:" in capsys.readouterr().err
