"""Unit tests for the deck parser (FR-PARSE-01..11)."""

from __future__ import annotations

from pathlib import Path

from tpres.deck.model import ElementKind
from tpres.deck.parser import parse_deck, parse_text, register_diagram_language


class TestSlideSplitting:
    def test_no_separator_is_one_slide(self) -> None:
        deck = parse_text("# Only\n\none slide\n")
        assert len(deck.slides) == 1
        assert deck.slides[0].heading == "Only"

    def test_hr_separates_slides(self) -> None:
        deck = parse_text("A\n\n---\n\nB\n")
        assert len(deck.slides) == 2
        assert deck.slides[0].title == "A"
        assert deck.slides[1].title == "B"

    def test_hr_inside_code_fence_does_not_split(self) -> None:
        deck = parse_text("before\n\n```\n---\n```\n\nafter\n")
        assert len(deck.slides) == 1
        code = [el for el in deck.slides[0].elements if el.kind is ElementKind.CODE]
        assert code and code[0].text == "---"

    def test_empty_deck_is_one_slide(self) -> None:
        deck = parse_text("")
        assert len(deck.slides) == 1


class TestFrontmatter:
    def test_deck_frontmatter(self) -> None:
        deck = parse_text("---\ntitle: My Deck\nstyle: tech\nsize: 100x30\n---\n\n# Hi\n")
        assert deck.title == "My Deck"
        assert deck.style == "tech"
        assert deck.size == (100, 30)

    def test_unknown_frontmatter_key_warns(self) -> None:
        deck = parse_text("---\ntitle: T\nbogus: 1\n---\n\nX\n")
        assert any("bogus" in w.message for w in deck.warnings)

    def test_bad_size_warns_not_errors(self) -> None:
        deck = parse_text("---\nsize: huge\n---\n\nX\n")
        assert deck.size is None
        assert any("size" in w.message for w in deck.warnings)
        assert not deck.errors

    def test_malformed_frontmatter_is_placeholder_not_traceback(self) -> None:
        deck = parse_text("---\nthis is not yaml: :\n  - broken\n---\n\nX\n")
        assert deck.errors
        assert len(deck.slides) == 1
        assert deck.slides[0].placeholder is not None
        err = deck.errors[0]
        assert err.file and err.line >= 1
        assert "this is not yaml" in err.source_line or "broken" in err.source_line

    def test_slide_frontmatter(self) -> None:
        deck = parse_text("A\n\n---\nlayout: title\ntransition: fade\nskip: true\n---\n\n# B\n")
        slide = deck.slides[1]
        assert slide.layout == "title"
        assert slide.transition.name == "fade"
        assert slide.skip is True
        assert slide.heading == "B"


class TestBodyVsFrontmatter:
    """Chunks that look like frontmatter but are slide bodies stay slides.

    Regression cover for the divider bug: ``#`` lines are YAML comments, so
    a heading-only chunk passed the old line test, was merged into the
    following chunk by ``_rejoin_slide_frontmatter`` and silently dropped
    (FR-PARSE-01, FR-PARSE-07).
    """

    def test_heading_only_slide_is_not_dropped(self) -> None:
        deck = parse_text("# Deck\n\n---\n\n# Divider\n\n---\n\n# End\n")
        assert len(deck.slides) == 3
        assert [s.heading for s in deck.slides] == ["Deck", "Divider", "End"]
        assert not deck.errors and not deck.warnings

    def test_multi_heading_slide_is_not_dropped(self) -> None:
        deck = parse_text("# Deck\n\n---\n\n# One\n## Two\n\n---\n\n# End\n")
        assert len(deck.slides) == 3
        assert deck.slides[1].heading == "One"
        assert any(el.level == 2 for el in deck.slides[1].elements)

    def test_key_value_only_slide_is_not_dropped(self) -> None:
        deck = parse_text("# Deck\n\n---\n\nNote: remember to demo this\n\n---\n\n# End\n")
        assert len(deck.slides) == 3
        texts = " ".join(el.text for slide in deck.slides for el in slide.elements)
        assert "Note: remember to demo this" in texts
        assert not deck.errors and not deck.warnings

    def test_unknown_key_chunk_without_known_keys_is_body(self) -> None:
        # 'foo' is not a slide frontmatter key (FR-PARSE-03), so the chunk
        # renders as body text instead of vanishing into the next slide.
        deck = parse_text("A\n\n---\nfoo: bar\n---\n\nB\n")
        assert len(deck.slides) == 3
        assert any("foo: bar" in el.text for el in deck.slides[1].elements)

    def test_blank_padded_slide_frontmatter_still_applies(self) -> None:
        deck = parse_text("A\n\n---\n\nlayout: blank\n\n---\n\n# B\n")
        assert len(deck.slides) == 2
        assert deck.slides[1].layout == "blank"
        assert deck.slides[1].heading == "B"


class TestBlockParsing:
    def test_headings_paragraphs_lists_code(self) -> None:
        deck = parse_text("# Title\n\nSome paragraph.\n\n- a\n- b\n\n```python\nx = 1\n```\n")
        slide = deck.slides[0]
        kinds = [el.kind for el in slide.elements]
        assert ElementKind.TEXT in kinds
        assert ElementKind.CODE in kinds
        code = next(el for el in slide.elements if el.kind is ElementKind.CODE)
        assert code.lang == "python"
        assert code.text == "x = 1"
        heading = next(el for el in slide.elements if el.level == 1)
        assert heading.text == "Title"

    def test_diagram_fence_languages(self) -> None:
        register_diagram_language("plantuml")
        deck = parse_text("```d2\na -> b\n```\n\n```plantuml\nX\n```\n\n```rust\nfn m(){}\n```\n")
        kinds = {el.lang: el.kind for el in deck.slides[0].elements}
        assert kinds["d2"] is ElementKind.DIAGRAM
        assert kinds["plantuml"] is ElementKind.DIAGRAM
        assert kinds["rust"] is ElementKind.CODE

    def test_ordered_list_items(self) -> None:
        deck = parse_text("1. one\n2. two\n")
        text = next(el for el in deck.slides[0].elements if el.kind is ElementKind.TEXT)
        assert "one" in text.text and "two" in text.text


class TestInlineParsing:
    def test_inline_image_becomes_image_element(self, tmp_path: Path) -> None:
        img = tmp_path / "pic.png"
        img.write_bytes(b"\x89PNG")
        deck = parse_text(
            "See ![the pic](pic.png) here\n", file=str(tmp_path / "d.md"), deck_dir=tmp_path
        )
        image = next(el for el in deck.slides[0].elements if el.kind is ElementKind.IMAGE)
        assert image.image_alt == "the pic"
        assert image.image_path == img
        texts = [el for el in deck.slides[0].elements if el.kind is ElementKind.TEXT]
        assert any("See" in el.text for el in texts)
        assert any("here" in el.text for el in texts)

    def test_link_renders_text_plus_url(self) -> None:
        deck = parse_text("Go [tpres](https://example.com) now\n")
        text = next(el for el in deck.slides[0].elements if el.kind is ElementKind.TEXT)
        assert "tpres (https://example.com)" in text.text

    def test_inline_code_and_bold_spans(self) -> None:
        deck = parse_text("Use `git push` and **bold** words\n")
        text = next(el for el in deck.slides[0].elements if el.kind is ElementKind.TEXT)
        assert text.spans
        code_spans = [s for s in text.spans if s.code]
        bold_spans = [s for s in text.spans if s.bold]
        assert any("git push" in s.text for s in code_spans)
        assert any("bold" in s.text for s in bold_spans)
        assert "Use" in text.text and "words" in text.text

    def test_list_items_parse_inline_styles(self) -> None:
        """FR-PARSE-07 applies inside bullets, not just paragraphs."""
        deck = parse_text("- one **bold** item\n- two `code` here\n")
        text = next(el for el in deck.slides[0].elements if el.kind is ElementKind.TEXT)
        assert any(s.bold and s.text == "bold" for s in text.spans)
        assert any(s.code and s.text == "code" for s in text.spans)
        # Bullets keep their marker and each item stays on its own line.
        assert text.text == "- one bold item\n- two code here"
        assert "*" not in text.text and "`" not in text.text

    def test_list_item_with_image_stays_literal(self) -> None:
        """An inline image never splits a bullet; the line is kept verbatim."""
        deck = parse_text("- see ![the pic](pic.png)\n")
        text = next(el for el in deck.slides[0].elements if el.kind is ElementKind.TEXT)
        assert text.text == "- see ![the pic](pic.png)"


class TestErrorPaths:
    def test_unreadable_file_is_placeholder_deck(self, tmp_path: Path) -> None:
        deck = parse_deck(tmp_path / "missing.md")
        assert deck.errors
        assert len(deck.slides) == 1
        assert deck.slides[0].placeholder is not None

    def test_unterminated_directive_errors_with_location(self) -> None:
        deck = parse_text("<!-- tpres layout=title\n\n# Hi\n", file="deck.md")
        errs = [e for e in deck.errors if "tpres directive" in e.message]
        assert errs
        assert errs[0].file == "deck.md"
        assert errs[0].line >= 1

    def test_diagnostic_str_has_file_line_col(self) -> None:
        deck = parse_text("---\nbroken\n---\nX\n", file="deck.md")
        assert deck.errors
        assert "deck.md:" in str(deck.errors[0])

    def test_never_raises_on_adversarial_input(self) -> None:
        for text in [
            "```\n```\n---\n---\n---\n",
            "<!-- tpres -->\n",
            "#\n##\n###\n",
            "- \n- \n",
            "![alt]()\n",
            "[link()]\n",
            "~~~\n---\n~~~\n",
        ]:
            deck = parse_text(text, file="adv.md")
            assert deck.slides


class TestTitleLayout:
    def test_first_heading_promoted_to_figlet(self) -> None:
        deck = parse_text("<!-- tpres layout=title -->\n\n# Big\n\nsub\n")
        slide = deck.slides[0]
        assert slide.layout == "title"
        first = slide.elements[0]
        assert first.kind is ElementKind.FIGLET
        assert first.text == "Big"


class TestDurRouting:
    """FR-PARSE-04/05: `dur` is both an element and a slide key (M3 wiring).

    A slide-start directive configures the slide (its `dur` sets the
    transition duration and must not leak an entrance anim onto the first
    element); a mid-slide directive configures the next block element (its
    `dur` must not stomp the slide's transition duration).
    """

    def test_slide_start_dur_sets_transition_not_element_anim(self) -> None:
        deck = parse_text(
            "A\n\n---\n\n<!-- tpres transition=fade dur=300 -->\n\n# B\n", file="dur.md"
        )
        slide = deck.slides[1]
        assert slide.transition.name == "fade"
        assert slide.transition.dur_ms == 300
        assert slide.elements[0].anim is None  # no leaked entrance anim

    def test_mid_slide_dur_belongs_to_the_element(self) -> None:
        deck = parse_text(
            "<!-- tpres transition=fade dur=300 -->\n\nA\n\n"
            "<!-- tpres anim=fade-in dur=150 -->\n\nB\n",
            file="dur.md",
        )
        slide = deck.slides[0]
        assert slide.transition.dur_ms == 300  # not stomped by the mid-slide dur
        animated = [el for el in slide.elements if el.anim is not None]
        assert len(animated) == 1
        assert animated[0].text.startswith("B")
        assert animated[0].anim.dur_ms == 150

    def test_slide_start_anim_directive_keeps_its_durations(self) -> None:
        deck = parse_text("<!-- tpres anim=fade-in delay=100 dur=200 -->\n\nA\n", file="dur.md")
        element = deck.slides[0].elements[0]
        assert element.anim is not None
        assert element.anim.name == "fade-in"
        assert element.anim.delay_ms == 100
        assert element.anim.dur_ms == 200


class TestIndentedCodeBlocks:
    """FR-PARSE-07: 4-space indented blocks are code, not wrapped paragraphs."""

    def test_indented_block_becomes_code(self) -> None:
        deck = parse_text("para\n\n    brew install d2\n    npm i -g x\n\nafter\n", file="t.md")
        elements = deck.slides[0].elements
        code = next(el for el in elements if el.kind is ElementKind.CODE)
        assert code.text == "brew install d2\nnpm i -g x"

    def test_dedent_is_four_spaces_only(self) -> None:
        deck = parse_text("    one\n      two\n", file="t.md")
        code = next(el for el in deck.slides[0].elements if el.kind is ElementKind.CODE)
        assert code.text == "one\n  two"

    def test_blank_inside_block_preserved_when_followed(self) -> None:
        deck = parse_text("    one\n\n    two\n", file="t.md")
        code = next(el for el in deck.slides[0].elements if el.kind is ElementKind.CODE)
        assert code.text == "one\n\ntwo"

    def test_trailing_blank_does_not_extend_block(self) -> None:
        deck = parse_text("    one\n\npara\n", file="t.md")
        elements = deck.slides[0].elements
        code = next(el for el in elements if el.kind is ElementKind.CODE)
        assert code.text == "one"
        assert any(el.kind is ElementKind.TEXT for el in elements)

    def test_indented_line_mid_paragraph_stays_paragraph(self) -> None:
        deck = parse_text("para\n    cont\n", file="t.md")
        texts = [el.text for el in deck.slides[0].elements if el.kind is ElementKind.TEXT]
        assert texts == ["para cont"]

    def test_indented_lines_in_list_stay_list(self) -> None:
        deck = parse_text("- item\n    more\n", file="t.md")
        kinds = [el.kind for el in deck.slides[0].elements]
        assert ElementKind.CODE not in kinds
