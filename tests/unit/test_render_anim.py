"""Unit tests for animated slide rendering (FR-ANIM-03)."""

from __future__ import annotations

from tpres.deck.model import AnimSpec, Element, ElementKind, Slide
from tpres.deck.parser import parse_text
from tpres.render.slide import SLIDE_IN_COLUMNS, RenderOptions, SlideRenderer

DECK = """---
title: Anim Render
---

## Title

Body text here

---

<!-- tpres anim=fade-in dur=200 -->

```py
fragment_one = 1
```

<!-- tpres anim=typewriter dur=400 delay=100 -->

## Fragment two
"""

WIDTH, HEIGHT = 40, 12
CONTENT_ROWS = HEIGHT - 1  # everything above the status bar


def _renderer() -> SlideRenderer:
    return SlideRenderer(WIDTH, HEIGHT, RenderOptions())


def _deck():
    return parse_text(DECK, file="anim.md")


def _blank_grid() -> list[str]:
    return [" " * WIDTH for _ in range(CONTENT_ROWS)]


class TestStaticParity:
    def test_full_progress_equals_static_render(self) -> None:
        """progress=1.0 everywhere reproduces render() byte-for-byte."""
        deck = _deck()
        renderer = _renderer()
        for index, slide in enumerate(deck.slides):
            static = renderer.render(deck, slide, index)
            animated = renderer.render_anim(
                deck,
                slide,
                index,
                reveals={i: 1.0 for i in range(len(slide.elements))},
            )
            assert animated.render() == static.render()

    def test_empty_reveals_equals_static_render(self) -> None:
        deck = _deck()
        renderer = _renderer()
        for index, slide in enumerate(deck.slides):
            assert renderer.render_anim(deck, slide, index).render() == (
                renderer.render(deck, slide, index).render()
            )


class TestEntranceEffects:
    def test_hidden_element_draws_nothing(self) -> None:
        deck = _deck()
        renderer = _renderer()
        slide = deck.slides[1]
        hidden = renderer.render_anim(deck, slide, 1, reveals={0: 0.0, 1: 0.0})
        static = renderer.render(deck, slide, 1)
        lines = hidden.text_grid().splitlines()
        # Only the status bar row survives (layout is static, content hidden).
        assert lines[:-1] == _blank_grid(), "hidden fragments must leave blank rows"
        assert lines[-1] == static.text_grid().splitlines()[-1]

    def test_partial_reveal_differs_from_full(self) -> None:
        deck = _deck()
        renderer = _renderer()
        slide = deck.slides[1]
        partial = renderer.render_anim(deck, slide, 1, reveals={0: 0.5})
        full = renderer.render_anim(deck, slide, 1, reveals={0: 1.0})
        none = renderer.render_anim(deck, slide, 1, reveals={0: 0.0, 1: 0.0})
        assert partial.render() != full.render()
        assert partial.render() != none.render()
        assert none.text_grid().splitlines()[:-1] == _blank_grid()

    def test_typewriter_reveals_a_prefix(self) -> None:
        deck = _deck()
        renderer = _renderer()
        slide = deck.slides[1]
        typed = renderer.render_anim(deck, slide, 1, reveals={1: 0.5})
        grid = typed.text_grid()
        # "Fragment two" is 12 chars; at 50% the typewriter shows "Fragme".
        assert "Fragme" in grid  # the revealed prefix
        assert "Fragment two" not in grid  # not yet complete

    def test_slide_in_shifts_from_the_left(self) -> None:
        element = Element(
            kind=ElementKind.TEXT, text="moving", level=1, anim=AnimSpec(name="slide-in")
        )
        slide = Slide(elements=[element])
        renderer = _renderer()
        deck = parse_text("x\n\n---\n\ny\n", file="x.md")
        deck.slides.append(slide)
        shifted = renderer.render_anim(deck, slide, 1, reveals={0: 0.0}).text_grid()
        entering = renderer.render_anim(deck, slide, 1, reveals={0: 0.5}).text_grid()
        settled = renderer.render_anim(deck, slide, 1, reveals={0: 1.0}).text_grid()
        assert shifted.splitlines()[:-1] == _blank_grid()
        # At half progress the element sits half of SLIDE_IN_COLUMNS right of
        # its final position (margin 2 + ceil(10 * 0.5)).
        line = next(line for line in entering.splitlines() if "moving" in line)
        assert line.index("moving") == 2 + (SLIDE_IN_COLUMNS + 1) // 2
        final = next(line for line in settled.splitlines() if "moving" in line)
        assert final.index("moving") == 2

    def test_tte_matrix_overlays_effect(self) -> None:
        """FR-ANIM-06: tte:matrix drives the adapter and overlays the effect."""
        deck = _deck()
        renderer = _renderer()
        slide = deck.slides[1]
        slide.elements[0].anim = AnimSpec(name="tte:matrix", dur_ms=200)
        tte = renderer.render_anim(deck, slide, 1, reveals={0: 0.5})
        slide.elements[0].anim = AnimSpec(name="fade-in", dur_ms=200)
        fade = renderer.render_anim(deck, slide, 1, reveals={0: 0.5})
        # The driven effect adds glyphs over the faded-in text — strictly
        # more content than the plain fade-in degradation.
        assert tte.render() != fade.render()
        assert tte.text_grid() != fade.text_grid()

    def test_unknown_tte_degrades_to_fade_in(self) -> None:
        """FR-ANIM-06/NFR-07: a failing tte effect degrades to fade-in."""
        deck = _deck()
        renderer = _renderer()
        slide = deck.slides[1]
        slide.elements[0].anim = AnimSpec(name="tte:no_such_effect", dur_ms=200)
        tte = renderer.render_anim(deck, slide, 1, reveals={0: 0.5})
        slide.elements[0].anim = AnimSpec(name="fade-in", dur_ms=200)
        fade = renderer.render_anim(deck, slide, 1, reveals={0: 0.5})
        assert tte.render() == fade.render()

    def test_tte_settled_equals_static(self) -> None:
        """FR-ANIM-06: at progress 1.0 the tte overlay is identity (static)."""
        deck = _deck()
        renderer = _renderer()
        slide = deck.slides[1]
        slide.elements[0].anim = AnimSpec(name="tte:matrix", dur_ms=200)
        settled = renderer.render_anim(deck, slide, 1, reveals={0: 1.0})
        assert settled.render() == renderer.render(deck, slide, 1).render()

    def test_placeholder_image_fades_in(self) -> None:
        deck = parse_text("<!-- tpres anim=fade-in -->\n\n![pic](pic.png)\n", file="img.md")
        renderer = _renderer()
        slide = deck.slides[0]
        assert slide.elements[0].kind is ElementKind.IMAGE
        hidden = renderer.render_anim(deck, slide, 0, reveals={0: 0.0})
        partial = renderer.render_anim(deck, slide, 0, reveals={0: 0.5})
        full = renderer.render(deck, slide, 0)
        # The box glyph is drawn from the first visible progress; only its
        # color fades, so compare serialized bytes, not the char grid.
        assert hidden.render() != partial.render()
        assert partial.render() != full.render()


class TestInlineStyleBlits:
    """The animated/placed blit path also lays styled runs out left-to-right.

    ``_blit_element`` (flow) and ``_blit_lines`` (placed elements) are separate
    loops; both used to blit every styled run of a line at the same x, so a
    mixed-style line collapsed to its last run.
    """

    MARKDOWN = "Plain **bold** `code` tail\n"

    def _line(self, canvas, needle: str = "Plain") -> str:
        # The status bar echoes the slide title, so search content rows only.
        rows = canvas.text_grid().splitlines()[:-1]
        return next(line for line in rows if needle in line)

    def test_placed_mixed_style_line_renders_in_order(self) -> None:
        """The placed-element path (``_blit_lines``) keeps every run."""
        deck = parse_text("<!-- tpres x=0 y=0 w=80 h=30 -->\n\n" + self.MARKDOWN, file="t.md")
        renderer = _renderer()
        canvas = renderer.render(deck, deck.slides[0], 0)
        assert self._line(canvas).strip() == "Plain bold code tail"

    def test_placed_line_is_clipped_at_the_box_width(self) -> None:
        """Runs advance the cursor but never spill past the element's box."""
        deck = parse_text("<!-- tpres x=0 y=0 w=8 h=30 -->\n\n" + self.MARKDOWN, file="t.md")
        renderer = _renderer()
        canvas = renderer.render(deck, deck.slides[0], 0)
        rows = canvas.text_grid().splitlines()[:-1]  # drop the status bar
        content = next(row for row in rows if row.strip())
        # 8% of the content width is three columns: the line is cut inside
        # the first run and no later run is painted.
        assert content.strip() == "Pla"
        assert "bold" not in "\n".join(rows)
        assert "tail" not in "\n".join(rows)

    def test_mixed_style_full_reveal_matches_static(self) -> None:
        deck = parse_text("<!-- tpres anim=fade-in dur=200 -->\n\n" + self.MARKDOWN, file="t.md")
        renderer = _renderer()
        slide = deck.slides[0]
        settled = renderer.render_anim(deck, slide, 0, reveals={0: 1.0})
        assert settled.text_grid() == renderer.render(deck, slide, 0).text_grid()

    def test_typewriter_prefix_is_contiguous_across_runs(self) -> None:
        """A partial typewriter reveal spans run boundaries without gaps."""
        deck = parse_text("<!-- tpres anim=typewriter dur=200 -->\n\n" + self.MARKDOWN, file="t.md")
        renderer = _renderer()
        slide = deck.slides[0]
        # 20 characters in total; 40% reveals the first 8: "Plain " + "bo".
        partial = self._line(renderer.render_anim(deck, slide, 0, reveals={0: 0.4}))
        assert partial.strip() == "Plain bo"
        settled = self._line(renderer.render_anim(deck, slide, 0, reveals={0: 1.0}))
        assert settled.strip() == "Plain bold code tail"


class TestLayoutStability:
    def test_hidden_elements_still_reserve_space(self) -> None:
        """Revealing a later fragment never shifts earlier content."""
        deck = _deck()
        renderer = _renderer()
        slide = deck.slides[1]
        first = renderer.render_anim(deck, slide, 1, reveals={0: 1.0, 1: 0.0})
        both = renderer.render_anim(deck, slide, 1, reveals={0: 1.0, 1: 1.0})
        first_lines = first.text_grid().splitlines()
        both_lines = both.text_grid().splitlines()
        # The first fragment's rows are identical in both frames.
        for a, b in zip(first_lines, both_lines, strict=True):
            if "Fragment one" in a:
                assert a == b
