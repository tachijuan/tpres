"""Unit tests for the authoring edit loop (FR-EDIT-01..03)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from tpres.present.editor import edit_loop, resolve_editor, start_slide_index

VALID_DECK = "# One\n\nbody\n"
# FR-PARSE-10 error case: unterminated frontmatter is a parse *error*.
BROKEN_DECK = "---\ntitle: Broken\n"


def sh_editor(script: str) -> list[str]:
    """An editor command whose script receives the deck path as ``$0``.

    ``run_editor`` invokes ``[*cmd, path]``; ``sh -c script name`` binds
    ``$0`` to *name*, so the script can edit ``"$0"`` — no temp file needed.
    """
    return ["/bin/sh", "-c", script]


class TestResolveEditor:
    def test_editor_env_is_used(self) -> None:
        assert resolve_editor({"EDITOR": "code -w"}) == ["code", "-w"]

    def test_vi_fallback(self) -> None:
        assert resolve_editor({}) == ["vi"]
        assert resolve_editor({"EDITOR": "   "}) == ["vi"]

    def test_quoted_args(self) -> None:
        assert resolve_editor({"EDITOR": '"/path/my editor" --wait'}) == [
            "/path/my editor",
            "--wait",
        ]


class TestStartSlideIndex:
    def test_env_var_wins(self, tmp_path: Path) -> None:
        path = tmp_path / "d.md"
        path.write_text("<!-- slide-index: 3 -->\n", encoding="utf-8")
        assert start_slide_index(path, {"TPRES_SLIDE": "2"}) == 1

    def test_slide_index_comment_colon(self, tmp_path: Path) -> None:
        path = tmp_path / "d.md"
        path.write_text("# A\n\n<!-- slide-index: 2 -->\n\n# B\n", encoding="utf-8")
        assert start_slide_index(path, {}) == 1

    def test_slide_index_comment_equals(self, tmp_path: Path) -> None:
        path = tmp_path / "d.md"
        path.write_text("<!-- slide-index=4 -->\n", encoding="utf-8")
        assert start_slide_index(path, {}) == 3

    def test_default_is_first_slide(self, tmp_path: Path) -> None:
        path = tmp_path / "d.md"
        path.write_text("# A\n", encoding="utf-8")
        assert start_slide_index(path, {}) == 0

    def test_malformed_env_ignored(self, tmp_path: Path) -> None:
        path = tmp_path / "d.md"
        path.write_text("<!-- slide-index: 2 -->\n", encoding="utf-8")
        assert start_slide_index(path, {"TPRES_SLIDE": "abc"}) == 1

    def test_unreadable_deck_starts_at_zero(self, tmp_path: Path) -> None:
        assert start_slide_index(tmp_path / "missing.md", {}) == 0


class TestEditLoop:
    def test_valid_deck_opens_editor_once(self, tmp_path: Path) -> None:
        path = tmp_path / "d.md"
        path.write_text(VALID_DECK, encoding="utf-8")
        log = tmp_path / "calls"
        ok = edit_loop(
            path,
            editor_cmd=sh_editor('echo "$0" >> "$TPRES_LOG"'),
            env={"TPRES_LOG": str(log), "PATH": os.environ.get("PATH", "")},
            out=lambda _: None,
        )
        assert ok is True
        assert log.read_text().splitlines() == [str(path)]  # FR-EDIT-01: one launch

    def test_error_reopens_editor_until_valid(self, tmp_path: Path) -> None:
        path = tmp_path / "d.md"
        path.write_text(BROKEN_DECK, encoding="utf-8")
        log = tmp_path / "calls"
        # First save stays broken (FR-EDIT-02: errors -> reopen); second fixes.
        script = (
            'echo "$0" >> "$TPRES_LOG"; '
            'n=$(wc -l < "$TPRES_LOG" | tr -dc 0-9); '
            'if [ "$n" = 1 ]; then '
            'printf "title: still broken\\n" >> "$0"; '
            'else printf -- "\\n---\\n\\n# Fixed\\n" >> "$0"; fi'
        )
        messages: list[str] = []
        ok = edit_loop(
            path,
            editor_cmd=sh_editor(script),
            env={"TPRES_LOG": str(log), "PATH": os.environ.get("PATH", "")},
            out=messages.append,
        )
        assert ok is True
        assert len(log.read_text().splitlines()) == 2
        # FR-EDIT-02: the error was shown with file:line + message.
        assert any("unterminated frontmatter" in m for m in messages)
        assert any(f"{path}:1:1" in m for m in messages)
        assert "Fixed" in path.read_text(encoding="utf-8")

    def test_editor_failure_abandons(self, tmp_path: Path) -> None:
        path = tmp_path / "d.md"
        path.write_text(BROKEN_DECK, encoding="utf-8")
        messages: list[str] = []
        ok = edit_loop(
            path,
            editor_cmd=sh_editor("exit 1"),
            env={"PATH": os.environ.get("PATH", "")},
            out=messages.append,
        )
        assert ok is False
        assert any("abandoned" in m for m in messages)

    def test_unlaunchable_editor_abandons(self, tmp_path: Path) -> None:
        path = tmp_path / "d.md"
        path.write_text(VALID_DECK, encoding="utf-8")
        ok = edit_loop(
            path,
            editor_cmd=["/nonexistent/tpres-test-editor"],
            env={"PATH": os.environ.get("PATH", "")},
            out=lambda _: None,
        )
        assert ok is False

    @pytest.mark.parametrize("exit_code", ["1", "2"])
    def test_nonzero_editor_exit_is_quit(self, tmp_path: Path, exit_code: str) -> None:
        path = tmp_path / "d.md"
        path.write_text(VALID_DECK, encoding="utf-8")
        ok = edit_loop(
            path,
            editor_cmd=sh_editor(f"exit {exit_code}"),
            env={"PATH": os.environ.get("PATH", "")},
            out=lambda _: None,
        )
        assert ok is False
