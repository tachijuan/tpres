"""Unit tests for include expansion (FR-PARSE-06, FR-PARSE-03)."""

from __future__ import annotations

from pathlib import Path

import pytest

from tpres.deck.parser import parse_deck
from tpres.gfx.detect import GfxSupport
from tpres.present.session import Session

HALFBLOCK = GfxSupport(protocol="halfblock", truecolor=True)


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


@pytest.fixture()
def deck_tree(tmp_path: Path) -> Path:
    """A root deck including a fragment that chains to another fragment."""
    write(
        tmp_path / "root.md",
        """---
title: Root Deck
---

## Home

---

<!-- tpres include=fragments/team.md -->
""",
    )
    write(
        tmp_path / "fragments" / "team.md",
        """## Team

we are the team

<!-- tpres include=metrics.md -->
""",
    )
    write(
        tmp_path / "fragments" / "metrics.md",
        """## Metrics

numbers go up
""",
    )
    return tmp_path / "root.md"


class TestSplicing:
    def test_included_slides_splice_in_place(self, deck_tree: Path) -> None:
        deck = parse_deck(deck_tree)
        titles = [slide.title for slide in deck.slides]
        assert titles == ["Home", "Team", "Metrics"]

    def test_fragment_slides_are_marked(self, deck_tree: Path) -> None:
        deck = parse_deck(deck_tree)
        assert deck.slides[0].from_fragment is False
        assert all(slide.from_fragment for slide in deck.slides[1:])

    def test_fragment_elements_keep_their_own_file(self, deck_tree: Path) -> None:
        deck = parse_deck(deck_tree)
        team = next(s for s in deck.slides if s.title == "Team")
        assert all(el.file.endswith("team.md") for el in team.elements)

    def test_chained_includes_resolve(self, deck_tree: Path) -> None:
        # team.md includes metrics.md: the chain splices transitively.
        deck = parse_deck(deck_tree)
        assert [s.title for s in deck.slides] == ["Home", "Team", "Metrics"]

    def test_glob_includes_sorted(self, tmp_path: Path) -> None:
        write(tmp_path / "root.md", "<!-- tpres include=parts/*.md -->\n")
        write(tmp_path / "parts" / "b.md", "## B\n\nbee\n")
        write(tmp_path / "parts" / "a.md", "## A\n\nayy\n")
        deck = parse_deck(tmp_path / "root.md")
        assert [s.title for s in deck.slides] == ["A", "B"]  # sorted, not creation order

    def test_images_in_fragments_resolve_against_fragment_dir(self, tmp_path: Path) -> None:
        write(tmp_path / "root.md", "<!-- tpres include=frag/x.md -->\n")
        write(tmp_path / "frag" / "x.md", "![pic](../assets/pic.png)\n")
        (tmp_path / "assets").mkdir()
        (tmp_path / "assets" / "pic.png").write_bytes(b"\x89PNG")
        deck = parse_deck(tmp_path / "root.md")
        images = [el for s in deck.slides for el in s.elements if el.kind.value == "image"]
        assert images and images[0].image_path is not None
        # The path joins against the *fragment's* directory (frag/../assets).
        assert images[0].image_path.resolve() == (tmp_path / "assets" / "pic.png").resolve()

    def test_marker_with_content_keeps_content_first(self, tmp_path: Path) -> None:
        # The ARCH §4 pattern: content, then the include splices after it.
        write(tmp_path / "root.md", "## Where we're going\n\n<!-- tpres include=part.md -->\n")
        write(tmp_path / "part.md", "## Included\n\ncontents\n")
        deck = parse_deck(tmp_path / "root.md")
        assert [s.title for s in deck.slides] == ["Where we're going", "Included"]

    def test_config_only_marker_transfers_to_first_spliced(self, tmp_path: Path) -> None:
        write(
            tmp_path / "root.md",
            "<!-- tpres transition=fade skip=true -->\n<!-- tpres include=part.md -->\n",
        )
        write(tmp_path / "part.md", "## Included\n\ncontents\n")
        deck = parse_deck(tmp_path / "root.md")
        assert len(deck.slides) == 1
        first = deck.slides[0]
        assert first.transition.name == "fade" and first.transition.explicit
        assert first.skip is True


class TestDiagnostics:
    def test_missing_include_warns(self, tmp_path: Path) -> None:
        write(tmp_path / "root.md", "<!-- tpres include=nope/*.md -->\n")
        deck = parse_deck(tmp_path / "root.md")
        assert any("matches no files" in str(d) for d in deck.diagnostics)
        assert all(d.severity == "warning" for d in deck.diagnostics)

    def test_missing_include_keeps_marker(self, tmp_path: Path) -> None:
        write(tmp_path / "root.md", "# Keep\n\n---\n\n<!-- tpres include=nope.md -->\n")
        deck = parse_deck(tmp_path / "root.md")
        assert [s.title for s in deck.slides] == ["Keep", ""]

    def test_self_include_cycle_warns(self, tmp_path: Path) -> None:
        write(tmp_path / "root.md", "# Home\n\n<!-- tpres include=root.md -->\n")
        deck = parse_deck(tmp_path / "root.md")
        cycles = [d for d in deck.diagnostics if "include cycle" in str(d)]
        assert len(cycles) == 1
        assert "root.md -> " in cycles[0].message  # the chain is reported

    def test_mutual_cycle_warns_once(self, tmp_path: Path) -> None:
        write(tmp_path / "root.md", "<!-- tpres include=a.md -->\n")
        write(tmp_path / "a.md", "## A\n\n<!-- tpres include=b.md -->\n")
        write(tmp_path / "b.md", "## B\n\n<!-- tpres include=a.md -->\n")
        deck = parse_deck(tmp_path / "root.md")
        assert [s.title for s in deck.slides] == ["A", "B"]
        cycles = [d for d in deck.diagnostics if "include cycle" in str(d)]
        assert len(cycles) == 1

    def test_diamond_includes_are_not_cycles(self, tmp_path: Path) -> None:
        write(
            tmp_path / "root.md",
            "<!-- tpres include=left.md -->\n\n---\n\n<!-- tpres include=right.md -->\n",
        )
        write(tmp_path / "left.md", "## Left\n\n<!-- tpres include=shared.md -->\n")
        write(tmp_path / "right.md", "## Right\n\n<!-- tpres include=shared.md -->\n")
        write(tmp_path / "shared.md", "## Shared\n\nboth reach me\n")
        deck = parse_deck(tmp_path / "root.md")
        assert [s.title for s in deck.slides] == ["Left", "Shared", "Right", "Shared"]
        assert not any("cycle" in str(d) for d in deck.diagnostics)


class TestFragmentRules:
    def test_per_slide_frontmatter_in_fragment_ignored_with_warning(self, tmp_path: Path) -> None:
        # FR-PARSE-03: slide-level frontmatter in included fragments is
        # ignored with a warning (mid-file, i.e. not deck-level frontmatter).
        write(tmp_path / "root.md", "<!-- tpres include=frag.md -->\n")
        write(
            tmp_path / "frag.md",
            "## One\n\n---\nlayout: title\ntransition: fade\n---\n\n## Two\n",
        )
        deck = parse_deck(tmp_path / "root.md")
        assert [s.title for s in deck.slides] == ["One", "Two"]
        assert all(s.layout == "content" for s in deck.slides)  # ignored
        assert all(not s.transition.explicit for s in deck.slides)
        warnings = [d for d in deck.diagnostics if "included fragment" in str(d)]
        assert len(warnings) == 1
        assert warnings[0].file.endswith("frag.md")

    def test_per_slide_frontmatter_in_root_deck_still_applies(self, tmp_path: Path) -> None:
        write(
            tmp_path / "root.md",
            "# One\n\n---\nlayout: blank\n---\n\n## Two\n",
        )
        deck = parse_deck(tmp_path / "root.md")
        assert deck.slides[1].layout == "blank"

    def test_fragment_deck_frontmatter_fills_blanks(self, tmp_path: Path) -> None:
        write(tmp_path / "root.md", "<!-- tpres include=frag.md -->\n")
        write(tmp_path / "frag.md", "---\ntitle: From Fragment\nsize: 100x30\n---\n\n## F\n")
        deck = parse_deck(tmp_path / "root.md")
        assert deck.title == "From Fragment"
        assert deck.size == (100, 30)

    def test_parent_deck_frontmatter_wins(self, tmp_path: Path) -> None:
        write(
            tmp_path / "root.md",
            "---\ntitle: Root Wins\nstyle: tech\n---\n\n<!-- tpres include=frag.md -->\n",
        )
        write(tmp_path / "frag.md", "---\ntitle: Fragment Loses\nstyle: dark-lead\n---\n\n## F\n")
        deck = parse_deck(tmp_path / "root.md")
        assert deck.title == "Root Wins"
        assert deck.style == "tech"  # a fragment cannot restyle the deck


class TestPresentationOfChainedDeck:
    """M9 test item: a chained multi-file deck presents."""

    def test_chained_deck_presents_end_to_end(self, deck_tree: Path) -> None:
        deck = parse_deck(deck_tree)
        session = Session(deck, width=60, height=18, gfx=HALFBLOCK)
        assert session.index == 0
        assert "Home" in session.current_canvas().text_grid()
        for expected in ("Team", "Metrics"):
            assert session.feed_key("n")
            assert expected in session.current_canvas().text_grid()
        last = session.index
        session.feed_key("n")  # end of the spliced deck: navigation stops
        assert session.index == last

    def test_start_index_targets_a_slide(self, deck_tree: Path) -> None:
        deck = parse_deck(deck_tree)
        session = Session(deck, width=60, height=18, gfx=HALFBLOCK, start_index=2)
        assert session.index == 2
        assert "Metrics" in session.current_canvas().text_grid()

    def test_start_index_clamps(self, deck_tree: Path) -> None:
        deck = parse_deck(deck_tree)
        session = Session(deck, width=60, height=18, gfx=HALFBLOCK, start_index=99)
        assert session.index == len(deck.slides) - 1
