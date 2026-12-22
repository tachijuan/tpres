"""Unit tests for the M9 CLI surface: edit, lint, present --watch, $TPRES_SLIDE
(FR-EDIT-01..05, FR-CLI-01/02)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from tpres.cli import main

DECK = """## Alpha

alpha body

---

## Beta

beta body
"""


@pytest.fixture()
def deck_file(tmp_path: Path) -> Path:
    path = tmp_path / "deck.md"
    path.write_text(DECK, encoding="utf-8")
    return path


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TPRES_SLIDE", raising=False)
    monkeypatch.delenv("EDITOR", raising=False)
    monkeypatch.setenv("TPRES_GFX", "halfblock")


class TestLintCommand:
    def test_clean_deck_exits_zero(self, deck_file: Path, capsys: pytest.CaptureFixture) -> None:
        assert main(["lint", str(deck_file)]) == 0
        assert "0 error(s), 0 warning(s)" in capsys.readouterr().out

    def test_findings_exit_one_with_locations(
        self, tmp_path: Path, capsys: pytest.CaptureFixture
    ) -> None:
        path = tmp_path / "bad.md"
        path.write_text(
            "# T\n\n<!-- tpres bogus=1 -->\n\n"
            "![x](missing.png)\n\n"
            "<!-- tpres include=nope.md -->\n",
            encoding="utf-8",
        )
        assert main(["lint", str(path)]) == 1
        out = capsys.readouterr().out
        assert f"{path}:3:1" in out  # unknown directive key
        assert f"{path}:5:1" in out  # broken image
        assert "include matches no files" in out

    def test_missing_deck_is_a_runtime_error(
        self, tmp_path: Path, capsys: pytest.CaptureFixture
    ) -> None:
        assert main(["lint", str(tmp_path / "nope.md")]) == 1
        out = capsys.readouterr().out
        assert "error:" in out and "nope.md" in out  # reported, not a traceback


class TestPresentStartSlide:
    def test_tpres_slide_env_starts_the_run(
        self, deck_file: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
    ) -> None:
        monkeypatch.setenv("TPRES_SLIDE", "2")
        assert main(["present", str(deck_file)]) == 0
        out = capsys.readouterr().out
        # Headless present renders the start slide once. Assert on the body:
        # level-1 headings render as FIGlet ASCII art (FR-RENDER-08), so the
        # literal word "Beta" does not appear in the frame.
        assert "beta body" in out

    def test_malformed_env_is_ignored(
        self, deck_file: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
    ) -> None:
        monkeypatch.setenv("TPRES_SLIDE", "not-a-number")
        assert main(["present", str(deck_file)]) == 0
        assert "Alpha" in capsys.readouterr().out

    def test_watch_flag_runs_headless(self, deck_file: Path, capsys: pytest.CaptureFixture) -> None:
        assert main(["present", str(deck_file), "--watch"]) == 0
        assert "Alpha" in capsys.readouterr().out


class TestPresentSizeFlag:
    def test_invalid_size_is_a_usage_error(
        self, deck_file: Path, capsys: pytest.CaptureFixture
    ) -> None:
        assert main(["present", str(deck_file), "--size", "big"]) == 2
        assert "invalid size" in capsys.readouterr().err

    def test_valid_size_presents_headless(
        self, deck_file: Path, capsys: pytest.CaptureFixture
    ) -> None:
        # Headless (no terminal): the request stands unclamped.
        assert main(["present", str(deck_file), "--size", "60x20"]) == 0
        assert "alpha body" in capsys.readouterr().out

    def test_size_flag_beats_frontmatter(
        self, tmp_path: Path, capsys: pytest.CaptureFixture
    ) -> None:
        path = tmp_path / "deck.md"
        path.write_text(
            "---\ntitle: T\nsize: 100x30\n---\n\n## Big\n\nbig body\n", encoding="utf-8"
        )
        assert main(["present", str(path), "--size", "40x12"]) == 0
        assert "big body" in capsys.readouterr().out


class TestEditCommand:
    def _fake_editor(self, tmp_path: Path, script: str) -> Path:
        editor = tmp_path / "fake_editor.sh"
        editor.write_text(f"#!/bin/sh\n{script}\n", encoding="utf-8")
        editor.chmod(0o755)
        return editor

    def test_edit_presents_at_the_slide_index_comment(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
    ) -> None:
        path = tmp_path / "deck.md"
        path.write_text("## One\n\n---\n\n<!-- slide-index: 2 -->\n\n## Two\n", encoding="utf-8")
        editor = self._fake_editor(tmp_path, ": # valid deck: no-op save")
        monkeypatch.setenv("EDITOR", str(editor))
        assert main(["edit", str(path)]) == 0
        out = capsys.readouterr().out
        assert "Two" in out  # FR-EDIT-03: the comment convention targets the run
        assert os.environ.get("TPRES_SLIDE") == "2"  # published for present
        os.environ.pop("TPRES_SLIDE", None)

    def test_edit_error_loop_then_present(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
    ) -> None:
        path = tmp_path / "deck.md"
        path.write_text("---\ntitle: Broken\n", encoding="utf-8")  # FR-PARSE-10 error
        log = tmp_path / "calls"
        # A directly-executed editor script receives the deck path as $1.
        editor = self._fake_editor(
            tmp_path,
            'echo x >> "$LOG"\n'
            'n=$(wc -l < "$LOG" | tr -dc 0-9)\n'
            'if [ "$n" = 1 ]; then\n'
            '  printf "title: still broken\\n" >> "$1"\n'
            "else\n"
            '  printf -- "\\n---\\n\\n## Fixed deck\\n" >> "$1"\n'
            "fi\n",
        )
        monkeypatch.setenv("EDITOR", str(editor))
        monkeypatch.setenv("LOG", str(log))
        assert main(["edit", str(path)]) == 0
        captured = capsys.readouterr()
        assert "unterminated frontmatter" in captured.err  # FR-EDIT-02: errors shown
        assert f"{path}:1:1" in captured.err
        assert len(log.read_text().splitlines()) == 2  # reopened exactly once
        assert "Fixed" in captured.out  # the valid deck then presents (headless)
        os.environ.pop("TPRES_SLIDE", None)

    def test_edit_abandon_exits_one(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
    ) -> None:
        path = tmp_path / "deck.md"
        path.write_text(DECK, encoding="utf-8")
        editor = self._fake_editor(tmp_path, "exit 1")
        monkeypatch.setenv("EDITOR", str(editor))
        assert main(["edit", str(path)]) == 1
        assert "abandoned" in capsys.readouterr().err

    def test_missing_deck_exits_one(self, tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
        assert main(["edit", str(tmp_path / "nope.md")]) == 1
        assert "no such deck" in capsys.readouterr().err
