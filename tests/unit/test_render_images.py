"""Unit tests for image rendering in slides (FR-RENDER-03, FR-RENDER-05,
FR-ANIM-03/04 integration)."""

from __future__ import annotations

import pytest

from tpres.deck.model import AnimSpec, ElementKind
from tpres.deck.parser import parse_text
from tpres.gfx.halfblock import FULL, LOWER, UPPER
from tpres.gfx.protocol import FrameEncoder, get_protocol
from tpres.render.slide import RenderOptions, SlideRenderer


def make_png(path, width: int = 32, height: int = 24, color=(200, 60, 60)) -> None:
    from PIL import Image

    img = Image.new("RGBA", (width, height), (*color, 255))
    img.save(path)


@pytest.fixture()
def deck_dir(tmp_path):
    make_png(tmp_path / "pic.png")
    return tmp_path


def render_markdown(markdown: str, deck_dir, width: int = 60, height: int = 20, **renderer_kwargs):
    deck = parse_text(markdown, file="t.md", deck_dir=deck_dir)
    renderer = SlideRenderer(width, height, RenderOptions(), **renderer_kwargs)
    return renderer, deck


class TestHalfblockPath:
    """FR-RENDER-03: half-block is the default, cell-only path."""

    def test_image_renders_halfblock_glyphs(self, deck_dir) -> None:
        renderer, deck = render_markdown("![pic](pic.png)\n", deck_dir)
        canvas = renderer.render(deck, deck.slides[0], 0)
        grid = canvas.text_grid()
        assert UPPER in grid or FULL in grid or LOWER in grid
        # The payload reference is NOT stored on the half-block path.
        assert not canvas.image_payloads()

    def test_image_pixels_appear_as_cells(self, deck_dir) -> None:
        renderer, deck = render_markdown("![pic](pic.png)\n", deck_dir)
        canvas = renderer.render(deck, deck.slides[0], 0)
        found = any(
            canvas.get(x, y).fg == (200, 60, 60)
            for y in range(canvas.height)
            for x in range(canvas.width)
        )
        assert found

    def test_determinism(self, deck_dir) -> None:
        renderer, deck = render_markdown("![pic](pic.png)\n", deck_dir)
        first = renderer.render(deck, deck.slides[0], 0).render()
        second = renderer.render(deck, deck.slides[0], 0).render()
        assert first == second  # NFR-05

    def test_missing_image_degrades_to_placeholder(self, deck_dir) -> None:
        renderer, deck = render_markdown("![ghost](ghost.png)\n", deck_dir)
        grid = renderer.render(deck, deck.slides[0], 0).text_grid()
        assert "ghost" in grid  # placeholder names the source (NFR-07)


class TestDirectiveSizing:
    """FR-RENDER-05: w=/h=/fit= drive sizing; default centers and clamps."""

    def _cells_with(self, canvas, color) -> list[tuple[int, int]]:
        return [
            (x, y)
            for y in range(canvas.height)
            for x in range(canvas.width)
            if canvas.get(x, y).fg == color
        ]

    def test_directive_rect_controls_placement(self, deck_dir) -> None:
        renderer, deck = render_markdown(
            "<!-- tpres x=0 y=0 w=50 h=30 -->\n\n![pic](pic.png)\n", deck_dir
        )
        canvas = renderer.render(deck, deck.slides[0], 0)
        cells = self._cells_with(canvas, (200, 60, 60))
        assert cells
        xs = [x for x, _ in cells]
        ys = [y for _, y in cells]
        # Contained within the left-top quadrant of the content area.
        assert max(xs) < 32 and max(ys) < 11

    def test_fit_stretch_fills_box(self, deck_dir) -> None:
        renderer, deck = render_markdown(
            "<!-- tpres x=0 y=0 w=40 h=20 fit=stretch -->\n\n![pic](pic.png)\n",
            deck_dir,
        )
        canvas = renderer.render(deck, deck.slides[0], 0)
        cells = self._cells_with(canvas, (200, 60, 60))
        xs = [x for x, _ in cells]
        ys = [y for _, y in cells]
        assert min(xs) == 2 and min(ys) == 0
        assert max(xs) - min(xs) >= 20  # 40% of the 56-wide content area

    def test_default_is_centered_and_clamped(self, deck_dir) -> None:
        renderer, deck = render_markdown("![pic](pic.png)\n", deck_dir)
        canvas = renderer.render(deck, deck.slides[0], 0)
        cells = self._cells_with(canvas, (200, 60, 60))
        xs = [x for x, _ in cells]
        assert all(2 <= x < 58 for x in xs)  # clamped to the content area
        center = (min(xs) + max(xs)) / 2
        assert abs(center - 29) <= 2  # centered in the 60-wide slide

    def test_aspect_preserved_without_fit(self, deck_dir) -> None:
        # A wide image must not become square: cells stay within the
        # 1:2 cell-aspect envelope of the source pixels.
        make_png(deck_dir / "wide.png", width=64, height=16, color=(60, 200, 60))
        renderer, deck = render_markdown("![w](wide.png)\n", deck_dir)
        canvas = renderer.render(deck, deck.slides[0], 0)
        cells = self._cells_with(canvas, (60, 200, 60))
        xs = [x for x, _ in cells]
        ys = [y for _, y in cells]
        width = max(xs) - min(xs) + 1
        height = max(ys) - min(ys) + 1
        assert width >= 2 * height  # 4:1 pixel source → wide cells


class TestProtocolPath:
    """FR-RENDER-03: protocol modes store payload references + raster."""

    @pytest.mark.parametrize("protocol", ["iterm2", "kitty", "sixel"])
    def test_payload_reference_stored_raster_skipped(self, deck_dir, protocol) -> None:
        renderer, deck = render_markdown("![pic](pic.png)\n", deck_dir, protocol=protocol)
        canvas = renderer.render(deck, deck.slides[0], 0)
        assert canvas.image_payloads()
        # Protocol path: no half-block rasterization (the terminal paints the
        # image over the cells, so rendering both caused the half-block layer
        # to show through in iTerm2/WezTerm — field report, v0.1.3).
        grid = canvas.text_grid()
        assert not (UPPER in grid or FULL in grid or LOWER in grid)
        encoder = FrameEncoder(protocol=get_protocol(protocol))
        assert len(canvas.render(encoder)) > len(canvas.render())

    def test_tmux_wraps_payloads(self, deck_dir) -> None:
        renderer, deck = render_markdown("![pic](pic.png)\n", deck_dir, protocol="sixel")
        canvas = renderer.render(deck, deck.slides[0], 0)
        encoder = FrameEncoder(protocol=get_protocol("sixel"), tmux=True)
        out = canvas.render(encoder)
        assert b"\x1bPtmux;" in out


class TestImageAnimation:
    """FR-ANIM-03: images participate in entrance fragments."""

    def test_fade_in_frames_differ(self, deck_dir) -> None:
        renderer, deck = render_markdown(
            "<!-- tpres anim=fade-in dur=300 -->\n\n![pic](pic.png)\n", deck_dir
        )
        slide = deck.slides[0]
        hidden = renderer.render_anim(deck, slide, 0, reveals={0: 0.0})
        partial = renderer.render_anim(deck, slide, 0, reveals={0: 0.5})
        full = renderer.render(deck, slide, 0)
        assert hidden.render() != partial.render()
        assert partial.render() != full.render()
        # Hidden frame shows no image pixels at all.
        assert not any(
            hidden.get(x, y).fg == (200, 60, 60)
            for y in range(hidden.height)
            for x in range(hidden.width)
        )

    def test_image_element_rects_track_raster(self, deck_dir) -> None:
        renderer, deck = render_markdown("![pic](pic.png)\n", deck_dir)
        rects = renderer.element_rects(deck, deck.slides[0])
        assert len(rects) == 1
        rect = rects[0]
        assert rect.w > 0 and rect.h > 0
        placements = renderer.placements(deck, deck.slides[0])
        assert placements[0].kind is ElementKind.IMAGE

    def test_slide_in_shifts_image(self, deck_dir) -> None:
        renderer, deck = render_markdown(
            "<!-- tpres anim=slide-in dur=300 -->\n\n![pic](pic.png)\n", deck_dir
        )
        slide = deck.slides[0]
        slide.elements[0].anim = AnimSpec(name="slide-in", dur_ms=300)
        early = renderer.render_anim(deck, slide, 0, reveals={0: 0.1})
        late = renderer.render_anim(deck, slide, 0, reveals={0: 1.0})

        def min_x(canvas):
            xs = [
                x
                for y in range(canvas.height)
                for x in range(canvas.width)
                if canvas.get(x, y).fg == (200, 60, 60)
            ]
            return min(xs) if xs else None

        assert min_x(early) > min_x(late)
