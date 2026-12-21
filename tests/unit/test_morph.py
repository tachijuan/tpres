"""Unit tests for Magic Move: identity resolution + morph tweening.

FR-ANIM-04 (identity: explicit id > content-hash fallback, greedy 1:1,
lint warning on ambiguity; tweening: rect interpolation cubic ease-in-out,
text cross-fade, image box tween, RGB lerp) and NFR-05 (determinism).
"""

from __future__ import annotations

from pathlib import Path

from tpres.anim.morph import (
    ElementPlacement,
    content_hash,
    deck_morph_diagnostics,
    lerp_rect,
    match_slides,
    morph_frame,
    morph_lint_diagnostics,
    normalize_text,
)
from tpres.canvas.canvas import Canvas, Rect
from tpres.canvas.cell import Cell, TextStyle
from tpres.deck.model import Element, ElementKind, Slide
from tpres.deck.parser import parse_text
from tpres.render.slide import RenderOptions, SlideRenderer


def _text(text: str, **kwargs) -> Element:
    return Element(kind=ElementKind.TEXT, text=text, **kwargs)


def _code(source: str, **kwargs) -> Element:
    return Element(kind=ElementKind.CODE, text=source, lang="python", **kwargs)


def _image(path: str, **kwargs) -> Element:
    return Element(kind=ElementKind.IMAGE, image_raw=path, **kwargs)


class TestNormalize:
    def test_whitespace_and_punctuation_normalized(self) -> None:
        # FR-ANIM-04: whitespace/punctuation-normalized (case preserved).
        assert normalize_text("Hello,  World!\n") == normalize_text("Hello World")
        assert normalize_text("A,  b!\nC") == "A b C"

    def test_empty(self) -> None:
        assert normalize_text("   !!! \n") == ""


class TestContentHash:
    def test_text_punctuation_insensitive(self) -> None:
        a = _text("The quick brown fox!")
        b = _text("The  quick  brown  fox")
        assert content_hash(a) == content_hash(b)

    def test_text_differs(self) -> None:
        assert content_hash(_text("alpha")) != content_hash(_text("beta"))

    def test_code_hashes_source(self) -> None:
        assert content_hash(_code("x = 1")) == content_hash(_code("x = 1"))
        assert content_hash(_code("x = 1")) != content_hash(_code("x = 2"))

    def test_image_hashes_resolved_path(self) -> None:
        resolved = Path("/deck/assets/rocket.png")
        a = Element(kind=ElementKind.IMAGE, image_raw="assets/rocket.png", image_path=resolved)
        b = Element(kind=ElementKind.IMAGE, image_raw="./assets/rocket.png", image_path=resolved)
        assert content_hash(a) == content_hash(b)

    def test_empty_content_does_not_match(self) -> None:
        assert content_hash(_text("   \n ")) is None
        assert content_hash(_image("")) is None

    def test_figlet_treated_as_text(self) -> None:
        fig = Element(kind=ElementKind.FIGLET, text="Hi!!")
        assert content_hash(fig) == content_hash(_text("Hi"))


class TestMatchSlides:
    def test_explicit_id_beats_hash(self) -> None:
        a = Slide(elements=[_text("shared", element_id="hero"), _text("other")])
        b = Slide(elements=[_text("different content", element_id="hero")])
        match = match_slides(a, b)
        assert [(p.a_index, p.b_index, p.method) for p in match.pairs] == [(0, 0, "id")]
        assert match.unmatched_a == [1]
        assert match.unmatched_b == []

    def test_id_first_duplicate_wins(self) -> None:
        a = Slide(elements=[_text("x", element_id="dup")])
        b = Slide(elements=[_text("first", element_id="dup"), _text("second", element_id="dup")])
        match = match_slides(a, b)
        assert match.pairs[0].b_index == 0
        assert match.pairs[0].method == "id"

    def test_hash_fallback_greedy_one_to_one(self) -> None:
        a = Slide(elements=[_text("same"), _text("same")])
        b = Slide(elements=[_text("same")])
        match = match_slides(a, b)
        assert len(match.pairs) == 1
        assert match.pairs[0].method == "hash"
        assert match.pairs[0].a_index == 0  # document-order tiebreak
        assert match.unmatched_a == [1]

    def test_kind_must_match(self) -> None:
        a = Slide(elements=[_text("payload")])
        b = Slide(elements=[_code("payload")])
        assert match_slides(a, b).pairs == []

    def test_ambiguity_b_side_recorded(self) -> None:
        a = Slide(elements=[_text("same")])
        b = Slide(elements=[_text("same"), _text("same")])
        match = match_slides(a, b)
        assert len(match.pairs) == 1
        assert any(
            amb.side == "b" and amb.a_index == 0 and amb.other_indices == (1,)
            for amb in match.ambiguous
        )

    def test_ambiguity_a_side_recorded(self) -> None:
        a = Slide(elements=[_text("same"), _text("same")])
        b = Slide(elements=[_text("same")])
        match = match_slides(a, b)
        assert any(amb.side == "a" and amb.other_indices == (1,) for amb in match.ambiguous)

    def test_empty_elements_never_match(self) -> None:
        a = Slide(elements=[_text("")])
        b = Slide(elements=[_text("")])
        match = match_slides(a, b)
        assert match.pairs == []
        assert match.unmatched_a == [0]
        assert match.unmatched_b == [0]

    def test_no_match_all_fade(self) -> None:
        a = Slide(elements=[_text("alpha")])
        b = Slide(elements=[_text("beta")])
        match = match_slides(a, b)
        assert match.pairs == []
        assert match.unmatched_a == [0] and match.unmatched_b == [0]


class TestMorphLint:
    DECK = """---
title: Lint
---

# Same heading

<!-- tpres id=x -->

body one

---

# Same heading

body two

# Same heading
"""

    def test_ambiguous_hash_match_warns_with_location(self) -> None:
        deck = parse_text(self.DECK, file="lint.md")
        diagnostics = morph_lint_diagnostics(deck.slides[0], deck.slides[1])
        assert diagnostics, "ambiguous match must warn (FR-ANIM-04)"
        warning = diagnostics[0]
        assert warning.severity == "warning"
        assert warning.file == "lint.md"
        assert warning.line >= 1
        assert "ambiguous morph match" in warning.message

    def test_clean_pair_has_no_warnings(self) -> None:
        a = Slide(elements=[_text("unique"), _text("other")], file="a.md", line=1)
        b = Slide(elements=[_text("unique")], file="b.md", line=1)
        assert morph_lint_diagnostics(a, b) == []

    def test_deck_scan_covers_adjacent_pairs(self) -> None:
        deck = parse_text(self.DECK, file="lint.md")
        assert deck_morph_diagnostics(deck) == morph_lint_diagnostics(
            deck.slides[0], deck.slides[1]
        )


class TestLerpRect:
    def test_midpoint(self) -> None:
        mid = lerp_rect(Rect(0, 0, 10, 4), Rect(10, 8, 20, 12), 0.5)
        assert (mid.x, mid.y, mid.w, mid.h) == (5, 4, 15, 8)

    def test_endpoints(self) -> None:
        r = Rect(1, 2, 3, 4)
        assert lerp_rect(r, Rect(9, 9, 9, 9), 0.0) == r
        assert lerp_rect(r, Rect(9, 9, 9, 9), 1.0) == Rect(9, 9, 9, 9)


def _paint(canvas: Canvas, rect: Rect, char: str, fg) -> None:
    style = TextStyle(fg=fg)
    for y in range(rect.y, rect.y + rect.h):
        for x in range(rect.x, rect.x + rect.w):
            canvas.blit_text(char * rect.w, x, y, style)


class TestMorphFrame:
    def _setup(self, kind: ElementKind = ElementKind.TEXT):
        a = Canvas(20, 5, bg=(0, 0, 0))
        b = Canvas(20, 5, bg=(0, 0, 0))
        ra = Rect(1, 1, 4, 1)
        rb = Rect(10, 3, 4, 1)
        _paint(a, ra, "A", (255, 0, 0))
        _paint(b, rb, "B", (0, 0, 255))
        placements_a = [ElementPlacement(kind=kind, rect=ra)]
        placements_b = [ElementPlacement(kind=kind, rect=rb)]
        match = match_slides(
            Slide(elements=[Element(kind=kind, text="A", element_id="m")]),
            Slide(elements=[Element(kind=kind, text="B", element_id="m")]),
        )
        assert len(match.pairs) == 1
        return a, b, placements_a, placements_b, match

    def test_endpoints_exact(self) -> None:
        a, b, pa, pb, match = self._setup()
        assert morph_frame(a, b, pa, pb, match, 0.0).render() == a.render()
        assert morph_frame(a, b, pa, pb, match, 1.0).render() == b.render()

    def test_out_of_range_clamped(self) -> None:
        a, b, pa, pb, match = self._setup()
        assert morph_frame(a, b, pa, pb, match, -0.5).render() == a.render()
        assert morph_frame(a, b, pa, pb, match, 1.5).render() == b.render()

    def test_midpoint_is_intermediate_and_deterministic(self) -> None:
        a, b, pa, pb, match = self._setup()
        first = morph_frame(a, b, pa, pb, match, 0.5)
        second = morph_frame(a, b, pa, pb, match, 0.5)
        assert first.render() == second.render()  # NFR-05
        assert first.render() not in (a.render(), b.render())

    def test_moving_text_crossfades_at_interpolated_position(self) -> None:
        """The moving box sits between the endpoints mid-tween (FR-ANIM-04)."""
        a, b, pa, pb, match = self._setup()
        mid = morph_frame(a, b, pa, pb, match, 0.5)
        # Interpolated rect at p=0.5 is (6, 2, 4, 1): the box is visible
        # between the endpoints, and its vacated source position is cleared.
        row = mid.text_grid().splitlines()[2]
        assert row[6:10].strip() != "", "moving text must be visible mid-tween"
        assert mid.get(1, 1).char == " ", "source region must not linger"

    def test_image_box_tweens_with_rgb_lerp(self) -> None:
        """Image/diagram pairs lerp colors in RGB, no glyph dip (FR-ANIM-04)."""
        a, b, pa, pb, match = self._setup(ElementKind.IMAGE)
        mid = morph_frame(a, b, pa, pb, match, 0.5)
        # Mid-tween cells mix the red source and blue destination channels.
        found = False
        for y in range(mid.height):
            for x in range(mid.width):
                fg = mid.get(x, y).fg
                if fg is not None and fg[0] > 0 and fg[2] > 0 and fg[1] == 0:
                    found = True
        assert found, "image tween must lerp fg colors in RGB"

    def test_unmatched_fade_out_and_in(self) -> None:
        a = Canvas(20, 5, bg=(0, 0, 0))
        b = Canvas(20, 5, bg=(0, 0, 0))
        _paint(a, Rect(1, 1, 3, 1), "X", (255, 255, 255))
        _paint(b, Rect(8, 1, 3, 1), "Y", (255, 255, 255))
        match = match_slides(Slide(elements=[_text("alpha")]), Slide(elements=[_text("beta")]))
        placements_a = [ElementPlacement(kind=ElementKind.TEXT, rect=Rect(1, 1, 3, 1))]
        placements_b = [ElementPlacement(kind=ElementKind.TEXT, rect=Rect(8, 1, 3, 1))]
        mid = morph_frame(a, b, placements_a, placements_b, match, 0.75)
        # X fades out (glyph gone past the midpoint), Y fades in (glyph
        # arriving, color still ramping up from the base).
        assert mid.get(1, 1).char == " ", "unmatched-A glyph fades out"
        incoming = mid.get(8, 1)
        assert incoming.char == "Y"
        assert incoming.fg is not None and 0 < incoming.fg[0] < 255


class TestElementRects:
    DECK = """---
title: R
---

<!-- tpres id=hero x=25 y=25 w=50 h=25 -->

# Placed

plain flow text

"""

    def test_absolute_and_flow_rects(self) -> None:
        deck = parse_text(self.DECK, file="r.md")
        renderer = SlideRenderer(40, 12, RenderOptions())
        rects = renderer.element_rects(deck, deck.slides[0])
        assert len(rects) == 2
        placed, flow = rects
        # Percent rect maps into the content area (margin 2).
        assert placed.x >= 2 and placed.y >= 0
        assert placed.w > 0 and placed.h > 0
        # Flow elements stack from the area top at the margin x, tight width.
        assert flow.x == 2 and flow.y == 0
        assert flow.w == len("plain flow text") and flow.h == 1

    def test_clipped_element_gets_zero_rect(self) -> None:
        deck = parse_text(
            "# one\n\n# two\n\n# three\n\n# four\n\n# five\n\n# six\n\n# seven\n", file="r.md"
        )
        renderer = SlideRenderer(20, 6, RenderOptions(margin=0))
        rects = renderer.element_rects(deck, deck.slides[0])
        assert any(rect.w == 0 and rect.h == 0 for rect in rects)

    def test_placements_parallel_to_elements(self) -> None:
        deck = parse_text(self.DECK, file="r.md")
        renderer = SlideRenderer(40, 12, RenderOptions())
        placements = renderer.placements(deck, deck.slides[0])
        assert [p.kind for p in placements] == [el.kind for el in deck.slides[0].elements]


def test_lerp_cell_colors_blend() -> None:
    """RGB lerp sanity used by morph frames (FR-ANIM-04 color tween)."""
    from tpres.anim.tween import lerp_cell

    a = Cell(char="X", fg=(200, 0, 0))
    b = Cell(char="X", fg=(0, 0, 100))
    mid = lerp_cell(a, b, 0.5)
    assert mid.fg is not None
    assert 0 < mid.fg[2] < 100
