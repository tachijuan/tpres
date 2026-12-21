"""Unit tests for the lint checks (FR-EDIT-05)."""

from __future__ import annotations

from pathlib import Path

from tpres.deck.lint import format_summary, lint_deck
from tpres.deck.parser import parse_deck, parse_text


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


class TestChecks:
    def test_unknown_directive_key(self, tmp_path: Path) -> None:
        path = write(tmp_path / "d.md", "<!-- tpres bogus=1 -->\n# T\n")
        diags = lint_deck(parse_deck(path))
        assert any("unknown directive key 'bogus'" in str(d) for d in diags)
        assert any(d.file.endswith("d.md") and d.line == 1 for d in diags)

    def test_broken_image_path(self, tmp_path: Path) -> None:
        path = write(tmp_path / "d.md", "# T\n\n![alt](assets/missing.png)\n")
        diags = lint_deck(parse_deck(path))
        image = [d for d in diags if "image file not found" in str(d)]
        assert len(image) == 1
        assert image[0].line == 3  # FR-EDIT-05: accurate file:line locations

    def test_existing_image_is_clean(self, tmp_path: Path) -> None:
        write(tmp_path / "assets" / "ok.png", "x")
        path = write(tmp_path / "d.md", "# T\n\n![alt](assets/ok.png)\n")
        assert lint_deck(parse_deck(path)) == []

    def test_missing_include_file(self, tmp_path: Path) -> None:
        path = write(tmp_path / "d.md", "<!-- tpres include=nope.md -->\n")
        diags = lint_deck(parse_deck(path))
        assert any("include matches no files" in str(d) for d in diags)

    def test_fragment_frontmatter_warning(self, tmp_path: Path) -> None:
        write(tmp_path / "root.md", "<!-- tpres include=frag.md -->\n")
        write(tmp_path / "frag.md", "## A\n\n---\nlayout: title\n---\n\n## B\n")
        diags = lint_deck(parse_deck(tmp_path / "root.md"))
        assert any("included fragment" in str(d) for d in diags)

    def test_ambiguous_morph_match(self) -> None:
        deck = parse_text(
            "# T\n\nsame text\n\nsame text\n\n---\n\n# U\n\nsame text\n",
            file="morph.md",
        )
        diags = lint_deck(deck)
        assert any("ambiguous morph match" in str(d) for d in diags)

    def test_clean_deck_has_no_diagnostics(self) -> None:
        deck = parse_text(
            "---\ntitle: Clean\n---\n\n# T\n\n- one\n- two\n\n```py\nx = 1\n```\n",
            file="clean.md",
        )
        assert lint_deck(deck) == []


class TestFormatting:
    def test_sorted_by_location(self, tmp_path: Path) -> None:
        path = write(
            tmp_path / "d.md",
            "# T\n\n![a](nope-a.png)\n\n<!-- tpres zzz=1 -->\n\n![b](nope-b.png)\n",
        )
        diags = lint_deck(parse_deck(path))
        positions = [(d.file, d.line) for d in diags]
        assert positions == sorted(positions)
        assert len(diags) >= 3

    def test_summary_counts(self) -> None:
        deck = parse_text("<!-- tpres bogus=1 -->\n# T\n", file="s.md")
        diags = lint_deck(deck)
        assert format_summary(deck, diags) == "0 error(s), 1 warning(s)"
