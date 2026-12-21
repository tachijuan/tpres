"""Unit tests for the ``tpres style`` CLI and style selection (FR-STYLE-05, FR-STYLE-07)."""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

from tpres.cli import main
from tpres.style.loader import load_style

DECK = """---
title: Styled
style: dark-lead
---

# Styled

body
"""


@pytest.fixture()
def isolated_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    return home


@pytest.fixture()
def deck_file(tmp_path: Path) -> Path:
    path = tmp_path / "deck.md"
    path.write_text(DECK, encoding="utf-8")
    return path


class TestStyleList:
    def test_lists_builtins(self, isolated_home: Path, capsys: pytest.CaptureFixture) -> None:
        assert main(["style", "list"]) == 0
        listed = capsys.readouterr().out.split()
        assert "default" in listed
        assert "dark-lead" in listed
        assert "tech" in listed

    def test_lists_user_styles(self, isolated_home: Path, capsys: pytest.CaptureFixture) -> None:
        styles = isolated_home / ".config" / "tpres" / "styles"
        styles.mkdir(parents=True)
        (styles / "personal.toml").write_text("[palette]\n", encoding="utf-8")
        assert main(["style", "list"]) == 0
        assert "personal" in capsys.readouterr().out.split()


class TestStyleShow:
    def test_show_emits_valid_toml(
        self, isolated_home: Path, capsys: pytest.CaptureFixture
    ) -> None:
        assert main(["style", "show", "tech"]) == 0
        data = tomllib.loads(capsys.readouterr().out)
        assert data["meta"]["name"] == "tech"
        # FR-STYLE-01: all sections serialize.
        for section in ("palette", "typography", "layout", "transition", "diagram", "ink"):
            assert section in data

    def test_show_missing_lists_available(
        self, isolated_home: Path, capsys: pytest.CaptureFixture
    ) -> None:
        assert main(["style", "show", "nope"]) == 1
        captured = capsys.readouterr()
        assert "nope" in captured.err
        assert "available" in captured.err
        assert "tech" in captured.err

    def test_show_invalid_style_errors(
        self, isolated_home: Path, capsys: pytest.CaptureFixture
    ) -> None:
        styles = isolated_home / ".config" / "tpres" / "styles"
        styles.mkdir(parents=True)
        (styles / "bad.toml").write_text("[palette]\npallete = '#fff'\n", encoding="utf-8")
        assert main(["style", "show", "bad"]) == 1
        assert "known keys" in capsys.readouterr().err


class TestStyleNew:
    def test_scaffolds_into_user_dir(
        self, isolated_home: Path, capsys: pytest.CaptureFixture
    ) -> None:
        assert main(["style", "new", "mine", "--from", "default"]) == 0
        target = isolated_home / ".config" / "tpres" / "styles" / "mine.toml"
        assert target.is_file()
        assert "created" in capsys.readouterr().out
        style = load_style("mine")
        assert style.name == "mine"
        assert style.palette.accent == load_style("default").palette.accent

    def test_refuses_overwrite(self, isolated_home: Path, capsys: pytest.CaptureFixture) -> None:
        main(["style", "new", "mine"])
        assert main(["style", "new", "mine"]) == 1
        assert "already exists" in capsys.readouterr().err

    def test_missing_base_errors(self, isolated_home: Path, capsys: pytest.CaptureFixture) -> None:
        assert main(["style", "new", "mine", "--from", "ghost"]) == 1
        captured = capsys.readouterr()
        assert "ghost" in captured.err
        assert "available" in captured.err


class TestPresentStyleSelection:
    """FR-STYLE-07: frontmatter selects; CLI --style overrides; missing errors."""

    def test_frontmatter_style_selects(
        self, deck_file: Path, capsys: pytest.CaptureFixture
    ) -> None:
        assert main(["present", str(deck_file)]) == 0
        out = capsys.readouterr().out
        assert "dark-lead" in out  # status bar shows the resolved style name

    def test_cli_style_overrides_frontmatter(
        self, deck_file: Path, capsys: pytest.CaptureFixture
    ) -> None:
        assert main(["present", str(deck_file), "--style", "tech"]) == 0
        out = capsys.readouterr().out
        assert "tech" in out
        assert "dark-lead" not in out

    def test_missing_style_exits_one_with_available(
        self, deck_file: Path, capsys: pytest.CaptureFixture
    ) -> None:
        assert main(["present", str(deck_file), "--style", "nope"]) == 1
        captured = capsys.readouterr()
        assert "style error" in captured.err
        assert "available" in captured.err
        assert "tech" in captured.err
