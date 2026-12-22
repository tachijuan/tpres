"""Unit tests for diagram rendering through SlideRenderer (FR-DIAGRAM-05, -07;
FR-RENDER-03/05 and FR-ANIM-03 integration)."""

from __future__ import annotations

from tpres.canvas.canvas import Rect
from tpres.canvas.image import RasterImage
from tpres.deck.parser import parse_text, register_diagram_language
from tpres.diagrams.cache import DiagramCache
from tpres.diagrams.plugin_api import PluginHints, RenderRequest
from tpres.diagrams.registry import DiagramRegistry
from tpres.render.slide import RenderOptions, SlideRenderer

BLOCKS = "█▀▄"  # half-block raster glyphs (FR-RENDER-03)


class FakePlugin:
    """In-process fake plugin: a solid-color raster of the requested size."""

    def __init__(
        self,
        name: str = "fake",
        languages: tuple[str, ...] = ("d2",),
        available: bool = True,
        fails: bool = False,
        color=(0x78, 0xC8, 0xFF, 255),
    ) -> None:
        self.name = name
        self.fence_languages = languages
        self._available = available
        self._fails = fails
        self._color = color
        self.calls: list[RenderRequest] = []

    def available(self) -> bool:
        return self._available

    def unavailable_reason(self) -> str | None:
        return None if self._available else f"binary 'nope-{self.name}' not found"

    def render(self, request: RenderRequest) -> RasterImage | None:
        self.calls.append(request)
        if self._fails:
            return None
        return RasterImage(
            width=request.width_px,
            height=request.height_px,
            pixels=bytes(self._color) * (request.width_px * request.height_px),
        )

    def hints(self) -> PluginHints:
        return PluginHints()


def _registry(plugin: FakePlugin | None, cache_dir) -> DiagramRegistry:
    registry = DiagramRegistry(cache=DiagramCache(cache_dir))
    if plugin is not None:
        registry.register(plugin)
    return registry


def _renderer(registry: DiagramRegistry, **kwargs) -> SlideRenderer:
    return SlideRenderer(60, 20, RenderOptions(), diagrams=registry, **kwargs)


DECK = "## Title\n\n```d2\na -> b\n```\n\nAFTER\n"


class TestRenderedDiagram:
    def test_flow_diagram_paints_raster_cells(self, tmp_path) -> None:
        plugin = FakePlugin()
        renderer = _renderer(_registry(plugin, tmp_path / "cache"))
        deck = parse_text(DECK, file="t.md")
        grid = renderer.render(deck, deck.slides[0], 0).text_grid()
        assert any(glyph in grid for glyph in BLOCKS)  # pixels, not a box
        assert "diagram:" not in grid  # no placeholder
        assert "AFTER" in grid

    def test_request_uses_style_diagram_size_and_negotiated_format(self, tmp_path) -> None:
        plugin = FakePlugin()
        renderer = _renderer(_registry(plugin, tmp_path / "cache"))
        deck = parse_text(DECK, file="t.md")
        renderer.render(deck, deck.slides[0], 0)
        assert len(plugin.calls) == 1
        request = plugin.calls[0]
        # [diagram] defaults (FR-STYLE-01) and FR-DIAGRAM-07 negotiation.
        assert (request.width_cells, request.height_cells) == (40, 10)
        assert request.fmt == "png"
        assert request.source == "a -> b"

    def test_diagram_advances_the_flow_below_following_content(self, tmp_path) -> None:
        plugin = FakePlugin()
        renderer = _renderer(_registry(plugin, tmp_path / "cache"))
        deck = parse_text(DECK, file="t.md")
        grid = renderer.render(deck, deck.slides[0], 0).text_grid().splitlines()
        block_rows = [index for index, row in enumerate(grid) if any(g in row for g in BLOCKS)]
        after_row = next(index for index, row in enumerate(grid) if "AFTER" in row)
        assert block_rows and after_row > max(block_rows)

    def test_protocol_payloads_are_stored_for_rendered_diagrams(self, tmp_path) -> None:
        # FR-RENDER-03/06: a rendered diagram rides the image payload path.
        plain = _renderer(_registry(FakePlugin(), tmp_path / "a"))
        deck = parse_text("```d2\na -> b\n```\n", file="t.md")
        assert not plain.render(deck, deck.slides[0], 0).image_payloads()
        payload = _renderer(_registry(FakePlugin(), tmp_path / "b"), protocol="iterm2")
        assert payload.render(deck, deck.slides[0], 0).image_payloads()

    def test_absolute_rect_diagram_renders_in_its_rect(self, tmp_path) -> None:
        plugin = FakePlugin()
        renderer = _renderer(_registry(plugin, tmp_path / "cache"))
        deck = parse_text("<!-- tpres x=10 y=2 w=50 h=40 -->\n\n```d2\na -> b\n```\n", file="t.md")
        grid = renderer.render(deck, deck.slides[0], 0).text_grid()
        assert any(glyph in grid for glyph in BLOCKS)
        assert "diagram:" not in grid
        assert plugin.calls and plugin.calls[0].width_cells == 28  # 50% of 56

    def test_entrance_animation_hides_then_reveals(self, tmp_path) -> None:
        plugin = FakePlugin()
        renderer = _renderer(_registry(plugin, tmp_path / "cache"))
        deck = parse_text(
            "<!-- tpres anim=fade-in dur=100 -->\n\n```d2\na -> b\n```\n", file="t.md"
        )
        slide = deck.slides[0]
        hidden = renderer.render_anim(deck, slide, 0, reveals={0: 0.0}).text_grid()
        assert not any(glyph in hidden for glyph in BLOCKS)
        settled = renderer.render_anim(deck, slide, 0, reveals={0: 1.0})
        assert renderer.render(deck, slide, 0).render() == settled.render()

    def test_morph_placement_tracks_the_rendered_diagram(self, tmp_path) -> None:
        plugin = FakePlugin()
        renderer = _renderer(_registry(plugin, tmp_path / "cache"))
        deck = parse_text("```d2\na -> b\n```\n", file="t.md")
        rects = renderer.element_rects(deck, deck.slides[0])
        assert rects[0] == Rect(2, 0, 40, 10)  # the style-default flow box
        placements = renderer.placements(deck, deck.slides[0])
        assert placements[0].kind.value == "diagram"

    def test_cache_hit_skips_re_render_across_renderers(self, tmp_path) -> None:
        cache_dir = tmp_path / "cache"
        first = FakePlugin()
        second = FakePlugin()
        deck = parse_text("```d2\na -> b\n```\n", file="t.md")
        _renderer(_registry(first, cache_dir)).render(deck, deck.slides[0], 0)
        _renderer(_registry(second, cache_dir)).render(deck, deck.slides[0], 0)
        assert len(first.calls) == 1
        assert second.calls == []  # FR-DIAGRAM-03: cache hit skips the plugin


class TestPlaceholderDegradation:
    def test_missing_binary_placeholder_names_the_binary(self, tmp_path) -> None:
        # FR-DIAGRAM-05: the placeholder names the missing binary + language.
        plugin = FakePlugin(name="mkd2", available=False)
        renderer = _renderer(_registry(plugin, tmp_path / "cache"))
        deck = parse_text(DECK, file="t.md")
        grid = renderer.render(deck, deck.slides[0], 0).text_grid()
        assert "diagram" in grid
        assert "d2" in grid
        assert "nope-mkd2" in grid
        assert "not found" in grid
        assert "AFTER" in grid  # the deck still presents (NFR-07)

    def test_missing_plugin_placeholder_names_the_language(self, tmp_path) -> None:
        register_diagram_language("zzzm7")
        renderer = _renderer(_registry(FakePlugin(languages=("d2",)), tmp_path / "cache"))
        deck = parse_text("```zzzm7\nx\n```\n", file="t.md")
        grid = renderer.render(deck, deck.slides[0], 0).text_grid()
        assert "diagram" in grid
        assert "zzzm7" in grid

    def test_failing_plugin_placeholder_does_not_crash(self, tmp_path) -> None:
        renderer = _renderer(_registry(FakePlugin(fails=True), tmp_path / "cache"))
        deck = parse_text(DECK, file="t.md")
        grid = renderer.render(deck, deck.slides[0], 0).text_grid()
        assert "diagram" in grid
        assert "AFTER" in grid

    def test_absolute_placeholder_keeps_m1_geometry(self, tmp_path) -> None:
        renderer = _renderer(_registry(FakePlugin(available=False), tmp_path / "cache"))
        deck = parse_text("<!-- tpres x=10 y=2 w=50 h=40 -->\n\n```d2\na -> b\n```\n", file="t.md")
        grid = renderer.render(deck, deck.slides[0], 0).text_grid()
        assert "╭" in grid  # box border, unchanged placeholder shape
        assert "d2" in grid
