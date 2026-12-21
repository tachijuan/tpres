"""Unit tests for the directive grammar (FR-PARSE-04,05,09)."""

from __future__ import annotations

from tpres.deck.directives import (
    PendingDirectives,
    apply_element_directives,
    apply_slide_directive,
    parse_directive,
    split_directive_keys,
)
from tpres.deck.model import Element, ElementKind, Slide


def test_parse_key_equals_value() -> None:
    d = parse_directive("<!-- tpres id=hero anim=fade-in -->", "f.md", 3)
    assert d is not None
    assert d.keys == {"id": "hero", "anim": "fade-in"}
    assert d.line == 3


def test_parse_colon_form_and_whitespace() -> None:
    d = parse_directive("   <!--tpres id:hero   x:50-->   ")
    assert d is not None
    assert d.keys == {"id": "hero", "x": "50"}


def test_parse_bare_flag_and_multiword_value() -> None:
    d = parse_directive("<!-- tpres skip notes=hello great world -->")
    assert d is not None
    assert d.keys["skip"] == "true"
    assert d.keys["notes"] == "hello great world"


def test_parse_non_directive_returns_none() -> None:
    assert parse_directive("<!-- just a comment -->") is None
    assert parse_directive("text <!-- tpres x=1 --> text") is None


def test_split_buckets() -> None:
    d = parse_directive("<!-- tpres id=x layout=title include=a.md -->")
    assert d is not None
    element, slide, deck = split_directive_keys(d)
    assert element == {"id": "x"}
    assert slide == {"layout": "title"}
    assert deck == {"include": "a.md"}


class TestElementDirectives:
    def _apply(self, keys: dict[str, str], diagnostics: list) -> Element:
        element = Element(kind=ElementKind.TEXT)
        apply_element_directives(
            element, PendingDirectives(values=keys, file="f.md", line=1), diagnostics
        )
        return element

    def test_geometry_and_identity(self) -> None:
        diags: list = []
        element = self._apply({"id": "hero", "x": "10", "y": "20", "w": "50", "h": "30"}, diags)
        assert element.element_id == "hero"
        assert element.rect is not None
        assert (element.rect.x, element.rect.y, element.rect.w, element.rect.h) == (10, 20, 50, 30)
        assert not diags

    def test_anim_and_durations(self) -> None:
        diags: list = []
        element = self._apply({"anim": "typewriter", "dur": "500", "delay": "1.5s"}, diags)
        assert element.anim is not None
        assert element.anim.name == "typewriter"
        assert element.anim.dur_ms == 500
        assert element.anim.delay_ms == 1500
        assert not diags

    def test_tte_names_accepted(self) -> None:
        diags: list = []
        element = self._apply({"anim": "tte:matrix"}, diags)
        assert element.anim is not None and element.anim.name == "tte:matrix"
        assert not diags

    def test_opacity_and_fit(self) -> None:
        diags: list = []
        element = self._apply({"opacity": "0.5", "fit": "cover"}, diags)
        assert element.opacity == 0.5
        assert element.fit == "cover"
        assert not diags

    def test_unknown_key_warns(self) -> None:
        diags: list = []
        self._apply({"bogus": "1"}, diags)
        assert any("bogus" in d.message for d in diags)
        assert all(d.severity == "warning" for d in diags)

    def test_invalid_values_warn_not_raise(self) -> None:
        diags: list = []
        element = self._apply({"x": "abc", "opacity": "9", "fit": "squish"}, diags)
        assert len(diags) == 3
        assert element.rect is None
        assert element.opacity == 1.0
        assert element.fit is None

    def test_out_of_range_percentage_warns(self) -> None:
        diags: list = []
        self._apply({"x": "150"}, diags)
        assert diags and diags[0].severity == "warning"


class TestSlideDirectives:
    def _apply(self, keys: dict[str, str], diagnostics: list) -> Slide:
        slide = Slide()
        from tpres.deck.directives import Directive

        apply_slide_directive(slide, Directive(keys=keys, file="f.md", line=1), diagnostics)
        return slide

    def test_layout_transition_dur_notes_skip(self) -> None:
        diags: list = []
        slide = self._apply(
            {
                "layout": "blank",
                "transition": "wipe",
                "dur": "2s",
                "notes": "say this",
                "skip": "true",
            },
            diags,
        )
        assert slide.layout == "blank"
        assert slide.transition.name == "wipe"
        assert slide.transition.dur_ms == 2000
        assert slide.notes.text == "say this"
        assert slide.skip is True
        assert not diags

    def test_morph_and_tte_transitions(self) -> None:
        diags: list = []
        assert self._apply({"transition": "morph"}, diags).transition.name == "morph"
        assert self._apply({"transition": "tte:rain"}, diags).transition.name == "tte:rain"
        assert not diags

    def test_unknown_key_and_value_warn(self) -> None:
        diags: list = []
        self._apply({"nope": "1", "layout": "sidebar"}, diags)
        assert len(diags) == 2
        assert all(d.severity == "warning" for d in diags)

    def test_slide_keys_do_not_leak_into_element_keys(self) -> None:
        d = parse_directive("<!-- tpres layout=title x=10 -->")
        assert d is not None
        element, slide, _ = split_directive_keys(d)
        assert element == {"x": "10"}
        assert slide == {"layout": "title"}
